import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

import asyncpg

from .config import settings
from .hub import hub

log = logging.getLogger("midfloor.db")
SLOW_SECONDS = 1.0


async def _setup(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


class Database:
    pool: asyncpg.Pool

    async def open(self) -> None:
        self.pool = await asyncpg.create_pool(settings.database_url, min_size=0, max_size=8, init=_setup)
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(727272)")  # one copy sets up at a time
            await conn.execute((Path(__file__).parent / "schema.sql").read_text(encoding="utf-8"))

    async def close(self) -> None:
        try:
            await asyncio.wait_for(self.pool.close(), 10)
        except TimeoutError:
            self.pool.terminate()


db = Database()


class NotFound(Exception):
    pass


class Tx:
    """One transaction for one visitor session.

    It locks the session row first, so changes within a session happen one at a time.
    Nothing is pushed to a page until the save has succeeded.
    """

    def __init__(self, conn: asyncpg.Connection, session_id: UUID):
        self.conn = conn
        self.session_id = session_id
        self.new_jobs = False

    async def event(self, type_: str, *, call=None, incident=None, **details) -> None:
        await self.conn.execute(
            "INSERT INTO incident_events (session_id, call_id, incident_id, type, details) VALUES ($1,$2,$3,$4,$5)",
            self.session_id, call, incident, type_, details,
        )

    async def schedule(self, type_: str, ref_id: UUID, seconds: float) -> None:
        """Save a timer. A pending timer of the same type is moved, not duplicated."""
        await self.conn.execute(
            """INSERT INTO scheduled_jobs (session_id, type, ref_id, due_at)
               VALUES ($1, $2, $3, clock_timestamp() + make_interval(secs => $4))
               ON CONFLICT (type, ref_id) WHERE status = 'pending' DO UPDATE SET due_at = EXCLUDED.due_at""",
            self.session_id, type_, ref_id, float(seconds),
        )
        self.new_jobs = True

    async def unschedule(self, ref_id: UUID, *types: str) -> None:
        await self.conn.execute(
            "UPDATE scheduled_jobs SET status = 'cancelled' WHERE ref_id = $1 AND type = ANY($2) AND status = 'pending'",
            ref_id, list(types),
        )


@asynccontextmanager
async def session_tx(session_id: UUID):
    marks = [time.monotonic()]
    async with db.pool.acquire() as conn:
        marks.append(time.monotonic())
        async with conn.transaction():
            if not await conn.fetchval("SELECT 1 FROM demo_sessions WHERE id = $1 FOR UPDATE", session_id):
                raise NotFound("session")
            marks.append(time.monotonic())
            tx = Tx(conn, session_id)
            yield tx
            marks.append(time.monotonic())
    marks.append(time.monotonic())
    if marks[-1] - marks[0] > SLOW_SECONDS:
        parts = [f"{name} {b - a:.2f}" for name, a, b in zip(("connection", "lock", "work", "commit"), marks, marks[1:])]
        log.warning("slow save, in seconds: %s", ", ".join(parts))
    if tx.new_jobs:
        hub.wake_timers()
    hub.changed(session_id)
