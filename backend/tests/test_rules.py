import asyncio
from uuid import UUID

import asyncpg
import pytest

from app import main, rules, timers
from app.config import settings
from app.db import db, session_tx


async def test_trapped_report_saves_incident_alert_event_and_timer(demo):
    call = await demo.call()
    result = await demo.agent(call, "trapped", people=2)
    assert result["step"] == "emergency" and result["status"] == "staff_alerted"
    s = await demo.state()
    assert s["incidents"][0]["kind"] == "trapped" and s["incidents"][0]["people"] == 2
    assert [a["status"] for a in s["alerts"]] == ["open"]
    assert "staff_alerted" in await demo.events()
    assert await db.pool.fetchval("SELECT count(*) FROM scheduled_jobs WHERE type='escalate' AND status='pending'") == 1
    await demo.agent(call, "trapped", people=2)  # repeating it changes nothing
    s = await demo.state()
    assert len(s["incidents"]) == 1 and len(s["alerts"]) == 1


async def test_twenty_reports_at_once_make_one_incident(demo):
    calls = [await demo.extra_call() for _ in range(20)]

    async def report(call):
        await demo.agent(call, "trapped")
        return await demo.agent(call, "location", building="Lotus Tower", lift="1")

    assert all(r["status"] == "ok" for r in await asyncio.gather(*map(report, calls)))
    s = await demo.state()
    assert len(s["incidents"]) == 1
    assert {c["incident_id"] for c in s["calls"]} == {s["incidents"][0]["id"]}
    assert sum(a["status"] == "open" for a in s["alerts"]) == 1
    assert sum(o["status"] == "open" for o in s["offers"]) == 1


async def test_database_itself_refuses_a_second_incident(demo):
    sql = "INSERT INTO incidents (id, session_id, lift_id, kind, priority) VALUES (gen_random_uuid(), $1, 1, 'fault', 3)"
    await db.pool.execute(sql, demo.session["id"])
    with pytest.raises(asyncpg.UniqueViolationError):
        await db.pool.execute(sql, demo.session["id"])


async def test_escalates_through_everyone_then_stops(demo):
    call = await demo.call()
    await demo.agent(call, "trapped")
    for _ in range(6):
        assert await demo.fire("escalate") == 1
    s = await demo.state()
    assert [a["name"].split()[0] for a in s["alerts"]] == ["Meera", "Imran", "Kavita"] * 2
    assert s["incidents"][0]["alert_state"] == "unanswered"
    assert await demo.fire("escalate") == 0
    late = await demo.post(f"/alerts/{s['alerts'][0]['id']}/accept", staff=True)  # late help still counts
    assert late["accepted"]


async def test_alert_escalates_after_a_restart(demo, monkeypatch):
    monkeypatch.setattr(settings, "alert_seconds", 0.3)
    call = await demo.call()
    await demo.agent(call, "trapped")
    # Drop every in-memory object, as a restart does. The timer comes due while nothing is running.
    await db.close()
    await asyncio.sleep(0.5)
    async with main.lifespan(main.app):
        await asyncio.sleep(0.5)
        s = await demo.state()
        assert len(s["alerts"]) >= 2 and s["alerts"][0]["status"] == "overdue"
    await db.open()


async def test_two_staff_accept_together(demo):
    call = await demo.call()
    await demo.agent(call, "trapped")
    await demo.fire("escalate")
    alerts = (await demo.state())["alerts"]
    results = await asyncio.gather(*(demo.post(f"/alerts/{a['id']}/accept", staff=True) for a in alerts))
    assert sorted(r["accepted"] for r in results) == [False, True]
    assert results[0]["by"] == results[1]["by"]
    assert await demo.fire("escalate") == 0


async def test_accepting_without_joining_puts_the_alert_back(demo):
    call = await demo.call()
    await demo.agent(call, "trapped")
    first = (await demo.state())["alerts"][0]
    assert (await demo.post(f"/calls/{call}/staff-token", staff=True, ok=False)).status_code == 409
    await demo.post(f"/alerts/{first['id']}/accept", staff=True)
    assert (await demo.post(f"/calls/{call}/staff-token", staff=True))["token"]
    await demo.fire("join_check")
    assert [a["status"] for a in (await demo.state())["alerts"]] == ["lapsed", "open"]


async def test_joining_keeps_the_alert_accepted(demo):
    call = await demo.call()
    await demo.agent(call, "trapped")
    await demo.post(f"/alerts/{(await demo.state())['alerts'][0]['id']}/accept", staff=True)
    await demo.post(f"/calls/{call}/staff-joined", staff=True)
    assert await demo.fire("join_check") == 0
    assert "staff_joined" in await demo.events()


async def test_transcript_check_raises_alert_when_the_llm_says_nothing(demo):
    call = await demo.call()
    await demo.says(call, "दो लोग अंदर हैं")
    assert (await demo.state())["alerts"] == []
    await demo.fire("safety_check")
    s = await demo.state()
    assert len(s["alerts"]) == 1
    assert next(e for e in s["events"] if e["type"] == "trapped_reported")["details"]["source"] == "transcript_check"


async def test_llm_cannot_talk_the_backend_out_of_an_emergency(demo):
    call = await demo.call()
    await demo.says(call, "do log andar hain")
    assert (await demo.agent(call, "clear"))["status"] == "ask_again"
    assert (await demo.agent(call, "clear"))["status"] == "ask_again"  # no new answer from the caller yet
    await demo.says(call, "haan do log andar hain")
    assert (await demo.state())["calls"][0]["safety"] == "trapped"
    assert (await demo.agent(call, "clear"))["status"] == "staff_decides"
    assert (await demo.state())["alerts"][0]["status"] == "open"


async def test_a_false_alarm_can_be_corrected_once_asked_again(demo):
    call = await demo.call()
    await demo.says(call, "log andar hain building mein")
    assert (await demo.agent(call, "clear"))["status"] == "ask_again"
    await demo.says(call, "nahi, lift mein koi nahi hai")
    assert (await demo.agent(call, "clear"))["status"] == "ok"
    assert await demo.fire("safety_check") == 0


async def test_changing_the_subject_is_not_a_no(demo):
    call = await demo.call()
    await demo.says(call, "do log andar hain")
    assert (await demo.agent(call, "clear"))["status"] == "ask_again"
    await demo.says(call, "Lotus Tower")
    assert (await demo.agent(call, "clear"))["status"] == "staff_alerted"
    assert (await demo.state())["alerts"][0]["status"] == "open"


async def test_a_sentence_cut_in_two_is_still_heard(demo):
    call = await demo.call()
    await demo.says(call, "andar meri")
    await demo.says(call, "behen hai, woh ro rahi hai")
    assert await demo.fire("safety_check") == 1
    assert (await demo.state())["calls"][0]["safety"] == "trapped"


async def test_unclear_twice_or_silence_alerts_staff(demo):
    call = await demo.call()
    assert (await demo.agent(call, "unclear"))["status"] == "ask_again"
    assert (await demo.agent(call, "unclear"))["status"] == "staff_alerted"
    await demo.post(f"/calls/{call}/end")
    quiet = await demo.call()
    await demo.fire("safety_deadline")
    assert next(c for c in (await demo.state())["calls"] if c["id"] == quiet)["safety"] == "trapped"


async def test_an_answer_the_ai_forgot_to_record_is_recorded_by_code(demo):
    call = await demo.call()
    await demo.agent(call, "turns", item_id="1", role="caller", text="कोई अंदर नहीं है, लिफ्ट खाली है")
    assert (await demo.agent(call, "unrecorded"))["step"] == "fault"
    await demo.post(f"/calls/{call}/end")
    noisy = await demo.call()
    for n, said in enumerate(["kya hello awaaz sunai", "hmm haan woh traffic matlab"]):
        await demo.agent(noisy, "turns", item_id=str(n), role="caller", text=said)
        done = await demo.agent(noisy, "unrecorded")
    assert done["status"] == "staff_alerted"


async def test_a_slow_start_is_not_taken_for_a_crash(demo):
    call = await demo.call()
    await db.pool.execute("UPDATE calls SET agent_seen_at = agent_seen_at - interval '15 seconds' WHERE id = $1", call)
    await demo.fire("agent_watch")
    assert (await demo.state())["calls"][0]["agent_state"] == "live"


async def test_the_same_asha_can_ask_twice_but_a_second_one_is_refused(demo):
    call = await demo.call(ready=False)
    first = await demo.agent(call, "ready", job="A")
    assert (await demo.agent(call, "ready", job="A"))["caller"] == first["caller"]
    with pytest.raises(AssertionError):
        await demo.agent(call, "ready", job="B")
    assert [e["type"] for e in (await demo.state())["events"]].count("agent_joined") == 1


async def test_normal_path_books_a_technician(demo):
    call = await demo.call()
    assert (await demo.agent(call, "fault", description="door noise"))["status"] == "ask_safety_first"
    await demo.says(call, "nahi, andar koi nahi hai. Sunrise Heights se bol raha hoon")
    assert (await demo.agent(call, "clear"))["step"] == "fault"
    await demo.agent(call, "fault", description="door does not close")
    assert (await demo.agent(call, "book"))["status"] == "need_location"
    assert (await demo.agent(call, "location", building="sunrise"))["status"] == "which_building"
    assert (await demo.agent(call, "location", building="sunrise heights"))["status"] == "which_lift"
    done = await demo.agent(call, "location", building="sunrise heights", lift="B")
    assert (done["status"], done["step"]) == ("ok", "confirm")
    booked = await demo.agent(call, "book")
    assert (booked["technician"], booked["step"]) == ("Anita Kamble", "close")  # general skill, same area
    s = await demo.state()
    assert s["alerts"] == []
    await demo.post(f"/offers/{s['offers'][0]['id']}/decline", staff=True)
    assert [o["status"] for o in (await demo.state())["offers"]] == ["declined", "open"]
    await demo.fire("offer_expiry")
    offers = (await demo.state())["offers"]
    assert [o["status"] for o in offers] == ["declined", "expired", "open"] and len({o["name"] for o in offers}) == 3
    await demo.post(f"/calls/{call}/end")
    assert "door does not close" in (await demo.state())["calls"][0]["summary"]


async def test_trapped_report_upgrades_an_existing_fault_on_the_same_lift(demo):
    one = await demo.call()
    await demo.says(one, "nobody is inside, I am at Lotus Tower")
    await demo.agent(one, "clear")
    await demo.agent(one, "fault", description="noise")
    await demo.agent(one, "location", building="Lotus Tower", lift="2")
    two = await demo.extra_call()
    await demo.agent(two, "trapped", people=1)
    alert = (await demo.state())["alerts"][0]
    assert (await demo.agent(two, "location", building="Lotus Tower", lift="2"))["already_reported"]
    s = await demo.state()
    assert len(s["incidents"]) == 1
    assert (s["incidents"][0]["kind"], s["incidents"][0]["fault"]) == ("trapped", "noise")
    assert s["alerts"][0]["id"] == alert["id"] and s["alerts"][0]["status"] == "open"
    assert await demo.fire("escalate") == 1  # the timer survived the merge
    assert len((await demo.state())["alerts"]) == 2


async def test_correcting_the_lift_does_not_move_the_other_caller(demo):
    one, two = await demo.call(), await demo.extra_call()
    for call in (one, two):
        await demo.agent(call, "trapped")
        await demo.agent(call, "location", building="Lotus Tower", lift="1")
    await demo.agent(two, "location", building="Lotus Tower", lift="2")
    s = await demo.state()
    assert {i["lift"] for i in s["incidents"]} == {"1", "2"}
    assert len({c["incident_id"] for c in s["calls"]}) == 2
    for incident in s["incidents"]:
        assert any(a["incident_id"] == incident["id"] and a["status"] == "open" for a in s["alerts"])


async def test_a_resolved_lift_can_be_reported_again(demo):
    call = await demo.call()
    await demo.agent(call, "trapped")
    await demo.agent(call, "location", building="Shanti Niwas")
    await demo.post(f"/incidents/{(await demo.state())['incidents'][0]['id']}/resolve", staff=True)
    assert await demo.fire("escalate") == 0
    await demo.post(f"/calls/{call}/end")
    again = await demo.call()
    await demo.agent(again, "trapped")
    await demo.agent(again, "location", building="Shanti Niwas")
    assert sorted(i["state"] for i in (await demo.state())["incidents"]) == ["active", "resolved"]


async def test_break_button_loses_the_agent_but_not_the_alert(demo):
    call = await demo.call()
    await demo.agent(call, "trapped")
    await demo.post(f"/calls/{call}/break")
    assert (await demo.agent(call, "heartbeat"))["stop"] is True
    assert (await demo.state())["calls"][0]["agent_state"] == "live"  # nobody has noticed yet
    await db.pool.execute("UPDATE calls SET agent_seen_at = now() - interval '9 seconds' WHERE id = $1", call)
    await demo.fire("agent_watch")
    s = await demo.state()
    assert s["calls"][0]["agent_state"] == "lost" and s["alerts"][0]["status"] == "open"
    assert await demo.fire("escalate") == 1


async def test_a_caller_left_alone_gets_someone_new(demo):
    call = await demo.call()
    await demo.says(call, "do log andar hain")
    await demo.agent(call, "trapped")
    await demo.post(f"/alerts/{(await demo.state())['alerts'][0]['id']}/accept", staff=True)
    await demo.post(f"/calls/{call}/staff-joined", staff=True)
    await demo.agent(call, "note", type="asha_quiet")
    await demo.agent(call, "note", type="asha_back")  # staff left, Asha is back
    await db.pool.execute("UPDATE calls SET agent_seen_at = now() - interval '9 seconds' WHERE id = $1", call)
    await demo.fire("agent_watch")
    s = await demo.state()
    assert [a["status"] for a in s["alerts"]] == ["lapsed", "open"]
    assert "caller_alone" in await demo.events()


async def test_losing_asha_while_staff_talk_alerts_only_when_staff_leave(demo):
    call = await demo.call()
    await demo.agent(call, "trapped")
    await demo.post(f"/alerts/{(await demo.state())['alerts'][0]['id']}/accept", staff=True)
    await demo.post(f"/calls/{call}/staff-joined", staff=True)
    await demo.agent(call, "note", type="asha_quiet")
    await db.pool.execute("UPDATE calls SET agent_seen_at = now() - interval '9 seconds' WHERE id = $1", call)
    await demo.fire("agent_watch")
    assert len((await demo.state())["alerts"]) == 1
    async with session_tx(UUID(demo.session["id"])) as t:
        await rules.caller_alone(t, UUID(call))  # what the "staff left" webhook runs
    assert [a["status"] for a in (await demo.state())["alerts"]] == ["lapsed", "open"]


async def test_an_interrupted_sentence_keeps_its_place(demo):
    call = await demo.call()
    await demo.agent(call, "turns", item_id="c", role="caller", text="suno", at=1000.0)
    await demo.agent(call, "turns", item_id="a", role="asha", text="namaste", at=999.0)
    assert [x["text"] for x in (await demo.state())["turns"]] == ["namaste", "suno"]


async def test_losing_the_agent_before_the_safety_question_alerts_staff(demo):
    call = await demo.call()
    await db.pool.execute("UPDATE calls SET agent_seen_at = now() - interval '9 seconds' WHERE id = $1", call)
    await demo.fire("agent_watch")
    assert len((await demo.state())["alerts"]) == 1


async def test_a_healthy_agent_is_left_alone(demo):
    call = await demo.call()
    await demo.fire("agent_watch")
    assert (await demo.state())["calls"][0]["agent_state"] == "live"
    assert await db.pool.fetchval("SELECT count(*) FROM scheduled_jobs WHERE type='agent_watch' AND status='pending'") == 1


async def test_agent_that_never_joins(demo):
    await demo.call(ready=False)
    await demo.fire("agent_watch")
    s = await demo.state()
    assert s["calls"][0]["agent_state"] == "lost" and len(s["alerts"]) == 1


async def test_hanging_up_mid_emergency(demo):
    call = await demo.call()
    await demo.says(call, "main lift ke andar hoon")
    await demo.post(f"/calls/{call}/end")
    s = await demo.state()
    assert s["calls"][0]["state"] == "ended" and len(s["alerts"]) == 1
    assert s["calls"][0]["summary"].startswith("Someone reported trapped")


async def test_time_limit_ends_the_call(demo):
    await demo.call()
    await demo.fire("call_limit")
    assert (await demo.state())["calls"][0]["end_reason"] == "time_limit"


async def test_a_failing_timer_is_retried(demo, monkeypatch):
    call = await demo.call()
    await demo.agent(call, "trapped")
    real, tries = timers.HANDLERS["escalate"], []

    async def flaky(t, ref):
        tries.append(ref)
        if len(tries) == 1:
            raise RuntimeError("boom")
        await real(t, ref)

    monkeypatch.setitem(timers.HANDLERS, "escalate", flaky)
    due = "UPDATE scheduled_jobs SET due_at = now() - interval '1 second' WHERE type = 'escalate' AND status = 'pending'"
    await db.pool.execute(due)
    await timers._run_due()
    assert len((await demo.state())["alerts"]) == 1
    await db.pool.execute(due)
    await timers._run_due()
    assert len((await demo.state())["alerts"]) == 2


async def test_events_are_never_changed(demo):
    await demo.call()
    with pytest.raises(asyncpg.RaiseError):
        await db.pool.execute("UPDATE incident_events SET type = 'x'")


async def test_a_solved_emergency_ends_the_call_but_staff_keep_the_alert(demo):
    call = await demo.call()
    await demo.agent(call, "trapped", people=1)
    await demo.agent(call, "turns", item_id="1", role="caller", text="my problem is resolved")
    assert (await demo.agent(call, "finish", solved=True))["status"] == "goodbye"
    await demo.agent(call, "hangup", solved=True)
    s = await demo.state()
    assert s["calls"][0]["state"] == "ended" and s["calls"][0]["end_reason"] == "solved"
    assert s["incidents"][0]["state"] == "active" and s["alerts"][0]["status"] == "open"
    assert "caller_says_solved" in await demo.events()


async def test_the_ai_alone_cannot_end_an_emergency_call(demo):
    call = await demo.call()
    await demo.agent(call, "trapped", people=1)
    await demo.agent(call, "turns", item_id="1", role="caller", text="ok thank you")
    assert (await demo.agent(call, "finish"))["status"] == "ask_if_out"
    await demo.agent(call, "turns", item_id="2", role="caller", text="no")
    assert (await demo.agent(call, "finish"))["status"] == "ask_if_out"
    await demo.agent(call, "turns", item_id="3", role="caller", text="yes everyone is fine")
    assert (await demo.agent(call, "finish"))["status"] == "goodbye"
    assert "caller_says_solved" not in await demo.events()


async def test_solved_before_the_safety_answer_is_checked_first(demo):
    call = await demo.call()
    assert (await demo.agent(call, "finish", solved=True))["status"] == "ask_if_clear"
    await demo.agent(call, "turns", item_id="a1", role="asha", text="Just to be sure, nobody is inside the lift now and nobody is hurt, is that right?")
    await demo.says(call, "Yes, that's right")
    await demo.agent(call, "clear")
    assert (await demo.agent(call, "finish", solved=True))["status"] == "goodbye"


async def test_asha_is_asked_for_again_until_she_comes(demo, monkeypatch):
    asked = []

    async def again(room, call_id):
        asked.append(call_id)

    monkeypatch.setattr("app.timers.rooms.call_agent_again", again)
    call = await demo.call(ready=False)
    await demo.fire("agent_missing")
    await demo.fire("agent_missing")
    await asyncio.sleep(0.05)
    assert len(asked) == 2
    await demo.agent(call, "ready")
    await demo.fire("agent_missing")
    await asyncio.sleep(0.05)
    assert len(asked) == 2


async def test_a_second_request_is_sent_only_when_no_agent_took_the_first(monkeypatch):
    from types import SimpleNamespace as N
    from app.rooms import Rooms
    rooms, made, jobs = Rooms(), [], []

    async def list_dispatch(room):
        return [N(state=N(jobs=jobs))]

    async def create_dispatch(request):
        made.append(request.room)

    rooms._api = N(agent_dispatch=N(list_dispatch=list_dispatch, create_dispatch=create_dispatch))
    await rooms.call_agent_again("r", "c")
    jobs.append("job")
    await rooms.call_agent_again("r", "c")
    assert made == ["r"]


async def _agent_leaves(demo, monkeypatch, call, identity):
    from types import SimpleNamespace as N
    event = N(event="participant_left", room=N(name=f"call-{call}"), participant=N(identity=identity))
    monkeypatch.setattr("app.main.rooms.read_webhook", lambda body, auth: event)
    assert (await demo.http.post("/webhooks/livekit", content="{}")).status_code == 200


async def test_a_spare_agent_leaving_does_not_stop_the_one_on_the_call(demo, monkeypatch):
    call = await demo.call(ready=False)
    await demo.agent(call, "ready", job="AJ_first")
    await _agent_leaves(demo, monkeypatch, call, "agent-AJ_spare")
    assert not (await demo.agent(call, "heartbeat"))["stop"]
    await _agent_leaves(demo, monkeypatch, call, "agent-AJ_first")
    assert (await demo.agent(call, "heartbeat"))["stop"]


async def test_after_the_backend_was_away_a_healthy_asha_is_not_taken_for_dead(demo):
    from app import timers
    from app.db import db
    call = await demo.call()
    await db.pool.execute("UPDATE calls SET agent_seen_at = now() - interval '1 minute'")
    await timers.trust_agents_again()
    await demo.fire("agent_watch")
    assert not (await demo.agent(call, "heartbeat"))["stop"]


async def test_asha_can_report_that_the_caller_left(demo):
    call = await demo.call()
    await demo.says(call, "do log andar phanse hain")
    await demo.agent(call, "hangup", caller_left=True)
    from app.db import db
    row = await db.pool.fetchrow("SELECT state, end_reason, safety FROM calls WHERE id = $1::uuid", str(call))
    assert tuple(row) == ("ended", "caller_left", "trapped")


async def test_the_ai_alone_cannot_call_a_lift_empty(demo):
    call = await demo.call()
    await demo.says(call, "hmm haan woh traffic matlab")
    assert (await demo.agent(call, "clear"))["status"] == "ask_again"
    await demo.says(call, "hello hello haan sun rahe ho")
    assert (await demo.agent(call, "clear"))["status"] == "staff_alerted"


async def _staff_on_call(demo):
    call = await demo.call()
    await demo.agent(call, "trapped", people=2)
    alert = (await demo.state())["alerts"][0]["id"]
    await demo.post(f"/alerts/{alert}/accept", staff=True)
    await demo.post(f"/calls/{call}/staff-joined", staff=True)
    return call


async def test_notes_fill_in_the_incident_without_a_new_alert(demo):
    call = await _staff_on_call(demo)
    await demo.agent(call, "notes", building="Lotus Tower", lift="1", people=3, injured="hand")
    s = await demo.state()
    i = s["incidents"][0]
    assert (i["building"], i["lift"], i["people"], i["injured"]) == ("Lotus Tower", "1", 3, "hand")
    assert len(s["alerts"]) == 1 and len(s["incidents"]) == 1


async def test_notes_never_reopen_an_incident_that_staff_closed(demo):
    call = await _staff_on_call(demo)
    await demo.post(f"/incidents/{(await demo.state())['incidents'][0]['id']}/resolve", staff=True)
    await demo.agent(call, "notes", building="Lotus Tower", lift="1", people=1)
    s = await demo.state()
    assert len(s["incidents"]) == 1 and s["incidents"][0]["building"] is None and len(s["alerts"]) == 1


async def test_an_unsure_building_is_asked_about_and_shown_to_staff(demo):
    call = await demo.call()
    await demo.agent(call, "trapped")
    r = await demo.agent(call, "location", building="Lotus star", lift="1")
    assert r["status"] == "confirm_building" and r["building"] == "Lotus Tower"
    i = (await demo.state())["incidents"][0]
    assert i["building"] is None and i["maybe_place"] == "Probably Lotus Tower, lift 1. Check with the caller."
    assert (await demo.agent(call, "location", building="Lotus Tower", lift="1"))["status"] == "ok"
    assert (await demo.state())["incidents"][0]["building"] == "Lotus Tower"


async def test_staff_see_the_building_before_the_lift_is_known(demo):
    call = await demo.call()
    await demo.agent(call, "trapped")
    assert (await demo.agent(call, "location", building="Lotus Tower"))["status"] == "which_lift"
    assert (await demo.state())["incidents"][0]["maybe_place"] == "Lotus Tower, Powai. Lift not known yet."


async def test_asha_is_woken_once_per_few_minutes(monkeypatch):
    from types import SimpleNamespace

    from app.rooms import Rooms
    asked = []

    async def note(request):
        asked.append(type(request).__name__)

    r = Rooms()
    r._api = SimpleNamespace(room=SimpleNamespace(create_room=note), agent_dispatch=SimpleNamespace(create_dispatch=note))
    monkeypatch.setattr(settings, "livekit_url", "ws://127.0.0.1:7880")
    await r.wake_agent()
    assert not asked  # a local agent never sleeps
    monkeypatch.setattr(settings, "livekit_url", "wss://example.livekit.cloud")
    await r.wake_agent()
    await r.wake_agent()
    assert asked == ["CreateRoomRequest", "CreateAgentDispatchRequest"]


async def test_a_building_nobody_mentioned_is_not_saved(demo):
    call = await demo.call()
    await demo.says(call, "do log andar hain, lift ka darwaza band hai")
    await demo.agent(call, "trapped")
    assert (await demo.agent(call, "location", building="Sunrise Heights", lift="A"))["status"] == "not_mentioned"
    assert (await demo.state())["incidents"][0]["building"] is None
    await demo.says(call, "सनराइज हाइट्स, lift A")
    assert (await demo.agent(call, "location", building="Sunrise Heights", lift="A"))["status"] == "ok"


async def test_the_model_cannot_tidy_a_misheard_building(demo):
    """The caller said "Lotus star" and the AI model reported "Lotus Tower" as if it were certain."""
    call = await demo.call()
    await demo.says(call, "haan, do log andar hain")
    await demo.agent(call, "trapped")
    await demo.says(call, "Lotus star lift number one.")
    for _ in range(2):  # trying again without a new answer changes nothing
        assert (await demo.agent(call, "location", building="Lotus Tower", lift="1"))["status"] == "confirm_building"
    i = (await demo.state())["incidents"][0]
    assert i["building"] is None and i["maybe_place"] == "Probably Lotus Tower, lift 1. Check with the caller."
    await demo.says(call, "haan, wahi")
    assert (await demo.agent(call, "location", building="Lotus Tower", lift="1"))["status"] == "ok"
    assert (await demo.state())["incidents"][0]["building"] == "Lotus Tower"
