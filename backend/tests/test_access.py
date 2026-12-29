import json
import logging

from app import main
from app.config import settings
from app.db import db

KEY = "sk-visitor-secret-key-123456"


async def use_key(demo, monkeypatch, result="ok"):
    async def fake(provider, key):
        assert key == KEY
        return result

    monkeypatch.setattr(main, "check_key", fake)
    return await demo.post("/keys/check", {"provider": "openai", "key": KEY})


async def test_visitors_cannot_reach_each_other(demo, http):
    call = await demo.call()
    await demo.agent(call, "trapped")
    s = await demo.state()
    other = (await http.post("/sessions")).json()
    headers = {"Authorization": f"Bearer {other['token']}"}
    for path in (f"/calls/{call}/end", f"/calls/{call}/break", f"/alerts/{s['alerts'][0]['id']}/accept",
                 f"/incidents/{s['incidents'][0]['id']}/resolve"):
        assert (await http.post(path, headers=headers)).status_code == 404
    assert (await http.get("/state", headers=headers)).json()["calls"] == []


async def test_bad_tokens_are_refused(demo, http):
    call = await demo.call()
    body, mac = demo.session["token"].split(".")
    for token in ("", "x", "x.y", body, f"{body}.{mac[:-2]}aa", "é.é"):
        r = await http.get("/state", headers={"Authorization": f"Bearer {token}".encode()})
        assert r.status_code == 401, token
    assert (await demo.post(f"/calls/{call}/trapped", {}, ok=False)).status_code == 401  # a visitor is not the agent
    assert (await demo.post("/calls", {}, staff=True, ok=False)).status_code == 403


async def test_limits(demo, monkeypatch):
    call = await demo.call()
    assert (await demo.post("/calls", {}, ok=False)).status_code == 409
    for _ in range(2):
        await demo.post(f"/calls/{call}/end")
        call = await demo.call()
    await demo.post(f"/calls/{call}/end")
    assert (await demo.post("/calls", {}, ok=False)).status_code == 402
    monkeypatch.setattr(settings, "free_calls_per_session", 99)
    monkeypatch.setattr(settings, "daily_call_cap", 3)
    assert (await demo.post("/calls", {}, ok=False)).status_code == 429


async def test_key_is_encrypted_used_once_and_deleted(demo, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    checked = await use_key(demo, monkeypatch)
    assert KEY not in json.dumps(checked)
    stored = await db.pool.fetchval("SELECT ciphertext FROM session_keys")
    assert KEY.encode() not in stored
    call = await demo.call(ready=False, key_id=checked["key_id"])
    ready = await demo.agent(call, "ready")
    assert ready["key"] == KEY and ready["provider"] == "openai"
    assert KEY not in json.dumps(await demo.state())
    await demo.post(f"/calls/{call}/end")
    assert await db.pool.fetchval("SELECT count(*) FROM session_keys") == 0
    assert (await demo.post("/calls", {"key_id": checked["key_id"]}, ok=False)).status_code == 410
    assert KEY not in caplog.text


async def test_unused_key_expires(demo, monkeypatch):
    await use_key(demo, monkeypatch)
    await demo.fire("key_expiry")
    assert await db.pool.fetchval("SELECT count(*) FROM session_keys") == 0


async def test_wrong_key_is_not_stored_and_never_echoed(demo, monkeypatch):
    assert (await use_key(demo, monkeypatch, "invalid"))["status"] == "invalid"
    assert await db.pool.fetchval("SELECT count(*) FROM session_keys") == 0
    r = await demo.post("/keys/check", {"provider": "nope", "key": KEY}, ok=False)
    assert r.status_code == 422 and KEY not in r.text


async def test_second_agent_is_turned_away(demo, http):
    call = await demo.call()
    r = await http.post(f"/calls/{call}/ready", headers={"Authorization": f"Bearer {settings.agent_service_token}"})
    assert r.status_code == 409


async def test_unsigned_webhook_is_refused(demo, http):
    assert (await http.post("/webhooks/livekit", content="{}")).status_code == 401


async def test_a_call_where_asha_failed_is_not_counted(demo, monkeypatch):
    monkeypatch.setattr(settings, "free_calls_per_session", 1)
    call = await demo.call(ready=False)
    await demo.fire("agent_watch")
    await demo.post(f"/calls/{call}/end")
    await demo.call()


async def test_health_checks_let_the_database_sleep(monkeypatch):
    monkeypatch.setattr(main.db, "pool", None)  # any query would now fail
    assert await main.health() == {"ok": True}
