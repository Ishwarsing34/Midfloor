"""Runs saved timers. A timer's effect and its "done" mark are saved in one transaction."""
import asyncio
import logging

from . import rules
from .config import settings
from .db import NotFound, db, session_tx
from .hub import hub
from .rooms import rooms

ASK_AGAIN_SECONDS = 6.0
log = logging.getLogger("midfloor.timers")


async def _agent_watch(t, call_id):
    call = await rules.get_call(t, call_id)
    if call["state"] != "live" or call["agent_state"] in ("lost", "done"):
        return None
    if call["agent_state"] == "starting":
        await rules.agent_lost(t, call_id, "never_joined")
        return None
    silence = await t.conn.fetchval("SELECT extract(epoch FROM clock_timestamp() - agent_seen_at) FROM calls WHERE id = $1", call_id)
    if silence < settings.agent_silence_seconds:
        # This job is still pending until the transaction ends, so ask the runner to move it.
        return float(settings.agent_silence_seconds - float(silence) + 0.5)
    await rules.agent_lost(t, call_id, "stopped_responding")
    hub.later(rooms.remove_agent(call["room"]))
    return None


async def _agent_missing(t, call_id):
    call = await rules.get_call(t, call_id)
    if call["state"] != "live" or call["agent_state"] != "starting":
        return None
    hub.later(rooms.call_agent_again(call["room"], str(call_id)))
    return ASK_AGAIN_SECONDS


async def _call_limit(t, call_id):
    call = await rules.get_call(t, call_id)
    if await rules.end_call(t, call_id, "time_limit"):
        hub.later(rooms.close(call["room"]))


async def _key_expiry(t, key_id):
    await t.conn.execute("DELETE FROM session_keys WHERE id = $1", key_id)


async def _offer_expiry(t, offer_id):
    await rules.answer_offer(t, offer_id, "expired")


HANDLERS = {
    "escalate": rules.escalate,
    "join_check": rules.join_check,
    "safety_check": rules.safety_check,
    "safety_deadline": rules.safety_deadline,
    "offer_expiry": _offer_expiry,
    "agent_watch": _agent_watch,
    "agent_missing": _agent_missing,
    "call_limit": _call_limit,
    "key_expiry": _key_expiry,
}


async def run_job(job_id: int, session_id) -> None:
    async with session_tx(session_id) as t:
        job = await t.conn.fetchrow(
            """SELECT * FROM scheduled_jobs WHERE id = $1 AND status = 'pending' AND due_at <= clock_timestamp()
               FOR UPDATE SKIP LOCKED""", job_id,
        )
        if not job:
            return
        again = await HANDLERS[job["type"]](t, job["ref_id"])
        if again:
            await t.conn.execute(
                "UPDATE scheduled_jobs SET due_at = clock_timestamp() + make_interval(secs => $2) WHERE id = $1", job_id, again
            )
        else:
            await t.conn.execute("UPDATE scheduled_jobs SET status = 'done' WHERE id = $1", job_id)


async def _run_due() -> float | None:
    """Run everything due. Return seconds until the next timer, or None when there is none."""
    for job in await db.pool.fetch(
        "SELECT id, session_id FROM scheduled_jobs WHERE status = 'pending' AND due_at <= clock_timestamp() ORDER BY due_at LIMIT 50"
    ):
        try:
            await run_job(job["id"], job["session_id"])
        except NotFound:
            await db.pool.execute("UPDATE scheduled_jobs SET status = 'cancelled' WHERE id = $1", job["id"])
        except Exception:
            log.exception("timer %s failed", job["id"])
            await db.pool.execute(
                """UPDATE scheduled_jobs SET attempts = attempts + 1, due_at = clock_timestamp() + interval '2 seconds',
                     status = CASE WHEN attempts >= 9 THEN 'failed' ELSE status END WHERE id = $1 AND status = 'pending'""", job["id"],
            )
    wait = await db.pool.fetchval("SELECT extract(epoch FROM min(due_at) - clock_timestamp()) FROM scheduled_jobs WHERE status = 'pending'")
    return None if wait is None else max(float(wait), 0.02)


async def trust_agents_again() -> None:
    """After the backend or database was away, heartbeats are old because nobody could save them.
    Without this, the first check would take every healthy Asha for a crashed one."""
    await db.pool.execute(
        "UPDATE calls SET agent_seen_at = greatest(agent_seen_at, clock_timestamp()) WHERE state = 'live' AND agent_state IN ('live','quiet')")


async def run_forever() -> None:
    """Sleep until the next timer or a new one. With no timers it never touches the database,
    which lets a free Neon database go to sleep."""
    away = True
    while True:
        hub.timers.clear()
        try:
            if away:
                await trust_agents_again()
                away = False
            wait = await _run_due()
        except Exception:
            log.exception("timer loop could not reach the database")
            wait, away = 2, True
        try:
            await asyncio.wait_for(hub.timers.wait(), wait)
        except TimeoutError:
            pass
