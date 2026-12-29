import os

import httpx
import pytest

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://midfloor:midfloor@127.0.0.1:5442/midfloor_test"
)
os.environ["LIVEKIT_URL"] = "ws://127.0.0.1:1"  # tests must never reach a real room server
os.environ.setdefault("LIVEKIT_API_KEY", "devkey")
os.environ.setdefault("LIVEKIT_API_SECRET", "devsecret-devsecret-devsecret-0000")
os.environ.setdefault("SESSION_SECRET", "test-secret")
os.environ.setdefault("AGENT_SERVICE_TOKEN", "test-agent")
os.environ.setdefault("KEY_ENCRYPTION_KEY", "MDEyMzQ1Njc4OTAxMjM0NTY3ODkwMTIzNDU2Nzg5MDE=")

from app import main, timers  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import db  # noqa: E402
from app.rooms import rooms  # noqa: E402


class Demo:
    """One visitor, driving the API the way the pages and the agent do."""

    def __init__(self, http: httpx.AsyncClient, session: dict):
        self.http, self.session = http, session
        self.visitor = {"Authorization": f"Bearer {session['token']}"}
        self.staff = {"Authorization": f"Bearer {session['staff_token']}"}

    async def post(self, path, json=None, staff=False, ok=True):
        r = await self.http.post(path, json=json, headers=self.staff if staff else self.visitor)
        if ok:
            assert r.status_code == 200, r.text
            return r.json()
        return r

    async def agent(self, call_id, action, **body):
        r = await self.http.post(
            f"/calls/{call_id}/{action}", json=body, headers={"Authorization": f"Bearer {settings.agent_service_token}"}
        )
        assert r.status_code == 200, r.text
        return r.json()

    async def call(self, ready=True, **body):
        call_id = (await self.post("/calls", body))["call_id"]
        if ready:
            await self.agent(call_id, "ready")
        return call_id

    async def extra_call(self):
        """A second caller in the same session, which the public API does not allow."""
        import uuid
        call_id = str(uuid.uuid4())
        await db.pool.execute(
            "INSERT INTO calls (id, session_id, room, provider, model, agent_state, agent_seen_at) VALUES ($1,$2,$3,'anthropic','m','live',now())",
            call_id, self.session["id"], call_id)
        return call_id

    async def says(self, call_id, text):
        self.n = getattr(self, "n", 0) + 1
        return await self.agent(call_id, "turns", item_id=f"i{self.n}", role="caller", text=text)

    async def state(self):
        return (await self.http.get("/state", headers=self.visitor)).json()

    async def events(self):
        return [e["type"] for e in (await self.state())["events"]]

    async def fire(self, type_, ref_id=None):
        """Make a saved timer due and run it through the real timer code."""
        jobs = await db.pool.fetch(
            """UPDATE scheduled_jobs SET due_at = clock_timestamp() - interval '1 second'
               WHERE session_id = $1 AND type = $2 AND status = 'pending' AND ($3::uuid IS NULL OR ref_id = $3) RETURNING id, session_id""",
            self.session["id"], type_, ref_id)
        for job in jobs:
            await timers.run_job(job["id"], job["session_id"])
        return len(jobs)


@pytest.fixture(scope="session")
async def http():
    await db.open()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(main.app), base_url="http://test") as client:
        yield client
    await db.close()


@pytest.fixture
async def demo(http, monkeypatch):
    async def nothing(*_):
        return None

    for name in ("open", "close", "remove_agent", "wake_agent"):
        monkeypatch.setattr(rooms, name, nothing)
    await db.pool.execute("TRUNCATE demo_sessions, daily_usage CASCADE")
    return Demo(http, (await http.post("/sessions")).json())
