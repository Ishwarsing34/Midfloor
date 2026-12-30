import asyncio
import datetime as dt
import logging
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr

from . import rules, timers
from .config import settings
from .db import NotFound, Tx, db, session_tx
from .hub import hub
from .llm_check import MESSAGES, check_key
from .rooms import rooms
from .security import Visitor, decrypt, encrypt, hash_ip, is_agent, make_token, read_token
from .view import snapshot

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("midfloor")


async def delete_expired_sessions() -> None:
    await db.pool.execute("DELETE FROM demo_sessions WHERE expires_at < now()")


@asynccontextmanager
async def lifespan(_: FastAPI):
    await db.open()
    await delete_expired_sessions()
    loop = asyncio.create_task(timers.run_forever())
    yield
    loop.cancel()
    await asyncio.gather(loop, return_exceptions=True)  # let a half-done timer roll back first
    await rooms.aclose()
    await db.close()


app = FastAPI(title="Midfloor", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=[o.strip() for o in settings.web_origins.split(",")],
    allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(NotFound)
async def _not_found(_: Request, e: NotFound):
    return JSONResponse({"detail": f"{e} not found"}, 404)


@app.exception_handler(RequestValidationError)
async def _invalid(_: Request, e: RequestValidationError):
    # The default reply repeats the submitted body, which may hold an API key.
    return JSONResponse({"detail": [{"field": ".".join(map(str, x["loc"])), "problem": x["msg"]} for x in e.errors()]}, 422)


# --- Who is asking --------------------------------------------------------------------------

def _bearer(authorization: str) -> str:
    return authorization.removeprefix("Bearer ").strip()


def visitor(authorization: Annotated[str, Header()] = "") -> Visitor:
    who = read_token(_bearer(authorization))
    if not who:
        raise HTTPException(401, "This demo session has expired. Reload the page to start a new one.")
    return who


def caller(who: Annotated[Visitor, Depends(visitor)]) -> Visitor:
    if who.role != "visitor":
        raise HTTPException(403, "The staff link cannot do this.")
    return who


async def agent_call(call_id: UUID, authorization: Annotated[str, Header()] = "") -> UUID:
    """For the agent's endpoints: check its token and find the session that owns the call."""
    if not is_agent(_bearer(authorization)):
        raise HTTPException(401, "Agent token required")
    session_id = await db.pool.fetchval("SELECT session_id FROM calls WHERE id = $1", call_id)
    if not session_id:
        raise NotFound("call")
    return session_id


Anyone = Annotated[Visitor, Depends(visitor)]
Caller = Annotated[Visitor, Depends(caller)]
AgentSession = Annotated[UUID, Depends(agent_call)]


def client_ip(request: Request) -> str:
    if settings.trust_proxy and (forwarded := request.headers.get("x-forwarded-for")):
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def use_quota(conn, bucket: str, limit: int) -> bool:
    used = await conn.fetchval(
        """INSERT INTO daily_usage (day, bucket, used) VALUES (current_date, $1, 1)
           ON CONFLICT (day, bucket) DO UPDATE SET used = daily_usage.used + 1 RETURNING used""", bucket,
    )
    return used <= limit


# --- Visitor endpoints ----------------------------------------------------------------------

@app.get("/health")
async def health():
    """Never touches the database. The host and the keep-awake job call this all day, and a free
    Neon database has a monthly limit on the hours it is awake."""
    return {"ok": True}


@app.post("/sessions")
async def start_session(request: Request):
    await delete_expired_sessions()
    ip = hash_ip(client_ip(request))
    session_id = uuid4()
    expires = dt.datetime.now(dt.UTC) + dt.timedelta(hours=settings.session_hours)
    async with db.pool.acquire() as conn:
        if not await use_quota(conn, f"sessions:{ip}", settings.sessions_per_network_per_day):
            raise HTTPException(429, "Too many demo sessions from this network today.")
        await conn.execute("INSERT INTO demo_sessions (id, ip_hash, expires_at) VALUES ($1,$2,$3)", session_id, ip, expires)
    return {
        "id": session_id, "expires_at": expires,
        "token": make_token(session_id, "visitor", expires.timestamp()),
        "staff_token": make_token(session_id, "staff", expires.timestamp()),
    }


@app.get("/state")
async def state(who: Anyone):
    return await snapshot(who.session_id)


Provider = Literal["anthropic", "google", "openai", "groq"]


class KeyCheck(BaseModel):
    provider: Provider
    key: SecretStr = Field(min_length=10, max_length=400)


_recent_checks: dict[UUID, deque[float]] = defaultdict(deque)


@app.post("/keys/check")
async def keys_check(body: KeyCheck, who: Caller):
    recent = _recent_checks[who.session_id]
    while recent and recent[0] < time.monotonic() - 60:
        recent.popleft()
    if len(recent) >= 5:
        raise HTTPException(429, "Too many key checks. Wait a minute.")
    recent.append(time.monotonic())
    key = body.key.get_secret_value().strip()
    result = await check_key(body.provider, key)
    if result != "ok":
        return {"status": result, "message": MESSAGES[result]}
    key_id = uuid4()
    async with session_tx(who.session_id) as t:
        await t.conn.execute("DELETE FROM session_keys WHERE session_id = $1 AND call_id IS NULL", who.session_id)
        await t.conn.execute(
            """INSERT INTO session_keys (id, session_id, provider, ciphertext, expires_at)
               VALUES ($1,$2,$3,$4, clock_timestamp() + make_interval(mins => $5))""",
            key_id, who.session_id, body.provider, encrypt(key), settings.key_minutes,
        )
        await t.schedule("key_expiry", key_id, settings.key_minutes * 60)
    return {"status": "ok", "message": MESSAGES["ok"], "key_id": key_id, "model": settings.model_for(body.provider)}


class StartCall(BaseModel):
    key_id: UUID | None = None


@app.post("/calls")
async def start_call(body: StartCall, who: Caller):
    call_id = uuid4()
    room = f"call-{call_id}"
    async with session_tx(who.session_id) as t:
        await t.conn.execute("SELECT pg_advisory_xact_lock(727273)")  # makes the shared limits below exact
        mine = await t.conn.fetchrow(
            # A call where Asha failed by herself does not use up a free call.
            """SELECT count(*) AS total, count(*) FILTER (WHERE NOT own_key AND (agent_state <> 'lost' OR break_requested)) AS free, count(*) FILTER (WHERE state = 'live') AS live
               FROM calls WHERE session_id = $1""", who.session_id)
        if mine["live"]:
            raise HTTPException(409, "You already have a call running.")
        if mine["total"] >= settings.calls_per_session:
            raise HTTPException(429, "This demo session has used all its calls.")
        if not body.key_id and mine["free"] >= settings.free_calls_per_session:
            raise HTTPException(402, "Your free calls are used up. Add your own AI key to continue.")
        if await t.conn.fetchval("SELECT count(*) FROM calls WHERE state = 'live'") >= settings.max_concurrent_calls:
            raise HTTPException(503, "All demo lines are busy. Try again in a few minutes.")
        if not await use_quota(t.conn, "calls", settings.daily_call_cap):
            raise HTTPException(429, "The demo has reached its daily limit. It opens again tomorrow.")
        provider = settings.llm_provider
        if body.key_id:
            provider = await t.conn.fetchval(
                """SELECT provider FROM session_keys WHERE id = $1 AND session_id = $2 AND call_id IS NULL
                   AND expires_at > clock_timestamp()""", body.key_id, who.session_id)
            if not provider:
                raise HTTPException(410, "Your key was deleted after use. Enter it again.")
        await t.conn.execute(
            "INSERT INTO calls (id, session_id, room, provider, model, own_key) VALUES ($1,$2,$3,$4,$5,$6)",
            call_id, who.session_id, room, provider, settings.model_for(provider), bool(body.key_id),
        )
        if body.key_id:
            await t.conn.execute("UPDATE session_keys SET call_id = $2 WHERE id = $1", body.key_id, call_id)
        await t.schedule("agent_watch", call_id, settings.agent_join_seconds)
        await t.schedule("agent_missing", call_id, timers.ASK_AGAIN_SECONDS)
        await t.schedule("call_limit", call_id, settings.call_limit_seconds)
        await t.event("call_started", call=call_id, provider=provider, model=settings.model_for(provider), own_key=bool(body.key_id))
    try:
        await rooms.open(room, str(call_id))
    except Exception as e:
        log.exception("could not open a room")
        async with session_tx(who.session_id) as t:
            await rules.end_call(t, call_id, "could_not_connect")
        raise HTTPException(502, "The call service is not reachable. Try again.") from e
    return {
        "call_id": call_id, "url": settings.livekit_url, "token": rooms.token(room, f"caller-{call_id}", "Caller"),
        "limit_seconds": settings.call_limit_seconds,
    }


@app.post("/calls/{call_id}/end")
async def end_call(call_id: UUID, who: Caller):
    async with session_tx(who.session_id) as t:
        call = await rules.get_call(t, call_id)
        ended = await rules.end_call(t, call_id, "caller_hung_up")
    if ended:
        hub.later(rooms.close(call["room"]))
    return {"ok": True}


@app.post("/calls/{call_id}/break")
async def break_agent(call_id: UUID, who: Caller):
    """The agent's process kills itself at its next heartbeat. It is told nothing else, so staff
    are alerted only because the backend notices the silence."""
    async with session_tx(who.session_id) as t:
        call = await rules.get_call(t, call_id)
        if call["state"] == "live" and call["agent_state"] in ("live", "quiet") and not call["break_requested"]:
            await t.conn.execute("UPDATE calls SET break_requested = true WHERE id = $1", call_id)
            await t.event("break_pressed", call=call_id)
    return {"ok": True}


@app.post("/calls/{call_id}/staff-token")
async def staff_token(call_id: UUID, who: Anyone):
    async with session_tx(who.session_id) as t:
        call = await rules.get_call(t, call_id)
        name = await t.conn.fetchval(
            "SELECT s.name FROM alerts a JOIN staff s ON s.id = a.staff_id WHERE a.incident_id = $1 AND a.status = 'accepted'",
            call["incident_id"])
    if call["state"] != "live":
        raise HTTPException(409, "The caller has already hung up.")
    if not name:
        raise HTTPException(409, "Accept the alert before joining the call.")
    return {"url": settings.livekit_url, "token": rooms.token(call["room"], f"staff-{uuid4().hex[:8]}", name)}


@app.post("/calls/{call_id}/staff-joined")
async def staff_joined(call_id: UUID, who: Anyone):
    """Sent by the page once it is connected. LiveKit's webhook says the same; either is enough."""
    async with session_tx(who.session_id) as t:
        await rules.staff_joined(t, call_id)
    return {"ok": True}


@app.post("/alerts/{alert_id}/accept")
async def accept_alert(alert_id: UUID, who: Anyone):
    async with session_tx(who.session_id) as t:
        return await rules.accept_alert(t, alert_id)


@app.post("/offers/{offer_id}/{answer}")
async def answer_offer(offer_id: UUID, answer: Literal["accept", "decline"], who: Anyone):
    async with session_tx(who.session_id) as t:
        return await rules.answer_offer(t, offer_id, {"accept": "accepted", "decline": "declined"}[answer])


@app.post("/incidents/{incident_id}/resolve")
async def resolve(incident_id: UUID, who: Anyone):
    async with session_tx(who.session_id) as t:
        await rules.resolve(t, incident_id)
    return {"ok": True}


@app.websocket("/live")
async def live(ws: WebSocket):
    """The token arrives as the first message, so it never appears in a URL or an access log."""
    await ws.accept()
    try:
        who = read_token(await asyncio.wait_for(ws.receive_text(), 10))
    except (TimeoutError, WebSocketDisconnect):
        return
    except Exception:
        who = None
    if not who:
        await ws.close(4401)
        return
    if who.role == "visitor":
        hub.later(rooms.wake_agent())
    signal = hub.join(who.session_id)

    async def listen():
        while True:
            await ws.receive_text()  # page pings; they also keep a free host awake

    listener = asyncio.create_task(listen())
    try:
        while not listener.done():
            signal.clear()
            await ws.send_json(jsonable_encoder(await snapshot(who.session_id)))
            changed = asyncio.create_task(signal.wait())
            await asyncio.wait({changed, listener}, return_when=asyncio.FIRST_COMPLETED)
            changed.cancel()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        listener.cancel()
        await asyncio.gather(listener, return_exceptions=True)
        hub.leave(who.session_id, signal)


# --- Agent endpoints ------------------------------------------------------------------------

class Ready(BaseModel):
    job: str | None = Field(None, max_length=100)


@app.post("/calls/{call_id}/ready")
async def agent_ready(call_id: UUID, session_id: AgentSession, body: Ready | None = None):
    job = body.job if body else None
    async with session_tx(session_id) as t:
        call = await rules.get_call(t, call_id)
        # The same agent asks again when the first answer was slow or got lost.
        again = job is not None and call["agent_state"] == "live" and call["agent_job"] == job
        # A second agent sent to the same call, or one that arrived too late, must leave.
        if call["state"] != "live" or not (again or call["agent_state"] == "starting"):
            raise HTTPException(409, "This call no longer needs an agent")
        # Counted as seen a little in the future, so a slow start is not taken for a crash.
        await t.conn.execute(
            "UPDATE calls SET agent_state = 'live', agent_job = $3, agent_seen_at = clock_timestamp() + make_interval(secs => $2) WHERE id = $1",
            call_id, settings.agent_start_seconds - settings.agent_silence_seconds, job)
        await t.schedule("agent_watch", call_id, settings.agent_start_seconds)
        if not again:
            await t.schedule("safety_deadline", call_id, settings.safety_deadline_seconds)
            await t.event("agent_joined", call=call_id)
        secret = await t.conn.fetchval("SELECT ciphertext FROM session_keys WHERE call_id = $1", call_id)
        buildings = await t.conn.fetch(
            "SELECT b.name, array_agg(l.label ORDER BY l.id) AS lifts FROM buildings b JOIN lifts l ON l.building_id = b.id GROUP BY b.id ORDER BY b.id")
        return {
            "caller": f"caller-{call_id}", "provider": call["provider"], "model": call["model"],
            "key": decrypt(secret) if secret else None, "limit_seconds": settings.call_limit_seconds,
            "buildings": [dict(b) for b in buildings], **await rules.call_view(t, call_id),
        }


@app.post("/calls/{call_id}/heartbeat")
async def heartbeat(call_id: UUID, session_id: AgentSession):
    # No session lock and no page update: this runs every two seconds.
    async with db.pool.acquire() as conn:
        await conn.execute("UPDATE calls SET agent_seen_at = clock_timestamp() WHERE id = $1 AND agent_state IN ('live','quiet')", call_id)
        return await rules.call_view(Tx(conn, session_id), call_id)


class Turn(BaseModel):
    item_id: str = Field(max_length=100)
    role: Literal["caller", "asha"]
    text: str = Field(max_length=4000)
    at: float | None = None  # when it was said; an interrupted sentence is saved after the interruption


class Trapped(BaseModel):
    people: int | None = Field(None, ge=0, le=100)
    injured: str | None = Field(None, max_length=300)
    source: Literal["asha", "llm_failed"] = "asha"


class Fault(BaseModel):
    description: str = Field(min_length=1, max_length=500)


class Location(BaseModel):
    building: str = Field(max_length=200)
    lift: str | None = Field(None, max_length=50)


class Notes(BaseModel):
    building: str | None = Field(None, max_length=200)
    lift: str | None = Field(None, max_length=50)
    people: int | None = Field(None, ge=1, le=100)
    injured: str | None = Field(None, max_length=300)


class Note(BaseModel):
    type: Literal["reply_delay", "visitor_key_failed", "backup_model", "caller_interrupted", "asha_quiet", "asha_back"]
    details: dict[str, float | str] = {}


async def _act(session_id: UUID, call_id: UUID, action) -> dict:
    """Run one agent action, then return its result with the step the call is now on."""
    async with session_tx(session_id) as t:
        call = await rules.get_call(t, call_id)
        # A late request must not reopen a finished call, but a trapped report always counts.
        result = await action(t) if call["state"] == "live" else {"status": "call_ended"}
        return {**(result or {"status": "ok"}), **await rules.call_view(t, call_id)}


@app.post("/calls/{call_id}/turns")
async def add_turn(call_id: UUID, body: Turn, session_id: AgentSession):
    return await _act(session_id, call_id, lambda t: rules.add_turn(t, call_id, body.item_id, body.role, body.text, body.at))


@app.post("/calls/{call_id}/trapped")
async def trapped(call_id: UUID, body: Trapped, session_id: AgentSession):
    async with session_tx(session_id) as t:
        await rules.raise_trapped(t, call_id, body.source, body.people or None, body.injured)
        return {"status": "staff_alerted", **await rules.call_view(t, call_id)}


@app.post("/calls/{call_id}/clear")
async def clear(call_id: UUID, session_id: AgentSession):
    return await _act(session_id, call_id, lambda t: rules.confirm_nobody_inside(t, call_id))


@app.post("/calls/{call_id}/unclear")
async def unclear(call_id: UUID, session_id: AgentSession):
    return await _act(session_id, call_id, lambda t: rules.report_unclear(t, call_id))


@app.post("/calls/{call_id}/unrecorded")
async def unrecorded(call_id: UUID, session_id: AgentSession):
    return await _act(session_id, call_id, lambda t: rules.answer_not_recorded(t, call_id))


@app.post("/calls/{call_id}/fault")
async def fault(call_id: UUID, body: Fault, session_id: AgentSession):
    return await _act(session_id, call_id, lambda t: rules.report_fault(t, call_id, body.description))


@app.post("/calls/{call_id}/location")
async def location(call_id: UUID, body: Location, session_id: AgentSession):
    return await _act(session_id, call_id, lambda t: rules.set_location(t, call_id, body.building, body.lift))


@app.post("/calls/{call_id}/notes")
async def notes(call_id: UUID, body: Notes, session_id: AgentSession):
    return await _act(session_id, call_id, lambda t: rules.take_notes(t, call_id, **body.model_dump()))


@app.post("/calls/{call_id}/book")
async def book(call_id: UUID, session_id: AgentSession):
    return await _act(session_id, call_id, lambda t: rules.book_technician(t, call_id))


class Finish(BaseModel):
    solved: bool = False


@app.post("/calls/{call_id}/finish")
async def finish(call_id: UUID, body: Finish, session_id: AgentSession):
    return await _act(session_id, call_id, lambda t: rules.may_end(t, call_id, body.solved))


class HangUp(Finish):
    caller_left: bool = False  # the caller closed the page; LiveKit's webhook says the same, and either is enough


@app.post("/calls/{call_id}/hangup")
async def hang_up(call_id: UUID, body: HangUp, session_id: AgentSession):
    async with session_tx(session_id) as t:
        call = await rules.get_call(t, call_id)
        reason = "caller_left" if body.caller_left else "solved" if body.solved else "asha_said_goodbye"
        ended = await rules.end_call(t, call_id, reason)
    if ended:
        hub.later(rooms.close(call["room"]))
    return {"ok": True}


@app.post("/calls/{call_id}/note")
async def note(call_id: UUID, body: Note, session_id: AgentSession):
    async with session_tx(session_id) as t:
        await t.event(body.type, call=call_id, **body.details)
        if body.type in ("asha_quiet", "asha_back"):
            await t.conn.execute(
                "UPDATE calls SET agent_state = $2 WHERE id = $1 AND agent_state IN ('live','quiet')",
                call_id, "quiet" if body.type == "asha_quiet" else "live")
        if body.type == "visitor_key_failed":
            await t.conn.execute("DELETE FROM session_keys WHERE call_id = $1", call_id)
    return {"ok": True}


@app.post("/eval/calls")
async def eval_call(authorization: Annotated[str, Header()] = ""):
    """A call with no audio room, for the 20 scripted test calls. Only the agent token may use it."""
    if not is_agent(_bearer(authorization)):
        raise HTTPException(401, "Agent token required")
    session_id, call_id = uuid4(), uuid4()
    expires = dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)
    await db.pool.execute("INSERT INTO demo_sessions (id, ip_hash, expires_at) VALUES ($1,'eval',$2)", session_id, expires)
    async with session_tx(session_id) as t:
        await t.conn.execute(
            "INSERT INTO calls (id, session_id, room, provider, model, state) VALUES ($1,$2,$3,'anthropic','eval','live')",
            call_id, session_id, f"eval-{call_id}")
    return {"call_id": call_id, "token": make_token(session_id, "visitor", expires.timestamp())}


# --- LiveKit --------------------------------------------------------------------------------

@app.post("/webhooks/livekit")
async def livekit_webhook(request: Request, authorization: Annotated[str, Header()] = ""):
    try:
        event = rooms.read_webhook((await request.body()).decode(), authorization)
    except Exception:
        raise HTTPException(401, "Bad signature") from None
    row = await db.pool.fetchrow("SELECT id, session_id FROM calls WHERE room = $1", event.room.name)
    if not row:
        return {"ok": True}
    who = event.participant.identity
    close = False
    async with session_tx(row["session_id"]) as t:
        if event.event == "participant_joined" and who.startswith("staff-"):
            await rules.staff_joined(t, row["id"])
        elif event.event == "participant_left" and who.startswith("caller-"):
            close = await rules.end_call(t, row["id"], "caller_left")
        elif event.event == "participant_left" and who.startswith("staff-"):
            await rules.caller_alone(t, row["id"])
        elif event.event == "participant_left" and who.startswith("agent-"):
            call = await rules.get_call(t, row["id"])
            # A spare agent that was turned away also leaves. That must not count against the one on the call.
            if call["agent_job"] in (None, who.removeprefix("agent-")):
                await rules.agent_lost(t, row["id"], "left_the_call")
        elif event.event == "room_finished":
            await rules.end_call(t, row["id"], "room_closed")
    if close:
        hub.later(rooms.close(event.room.name))
    return {"ok": True}
