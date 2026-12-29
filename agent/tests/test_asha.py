import asyncio

import pytest
from fakes import ScriptedLLM, call, say
from livekit.agents import AgentSession

import prompts
from asha import Asha
from backend import Refused

BUILDINGS = [{"name": "Lotus Tower", "lifts": ["1", "2"]}]


class StubBackend:
    def __init__(self, replies=None, step="safety"):
        self.replies, self.step, self.sent = replies or {}, step, []

    async def post(self, action, body=None, *, tries=3):
        self.sent.append((action, body))
        reply = self.replies.get(action, {"status": "ok"})
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, list):
            reply = reply.pop(0)
            if isinstance(reply, Exception):
                raise reply
        self.step = reply.get("step", self.step)
        return {"status": "ok", "step": self.step, "alert_state": "none", "staff_name": None, **reply}


async def run(asha, script, *lines):
    results = []
    async with AgentSession(llm=ScriptedLLM(script)) as session:
        await session.start(asha)
        for line in lines:
            results.append(await session.run(user_input=line))
    return results


async def test_trapped_report_moves_to_emergency():
    backend = StubBackend({"trapped": {"status": "staff_alerted", "step": "emergency"}})
    asha = Asha(backend, {"buildings": BUILDINGS, "step": "safety"})
    script = [say("घबराइए मत.") + call("report_trapped", people=2), say("Building कौन सी है?")]
    [result] = await run(asha, script, "do log andar hain")
    assert ("trapped", {"people": 2, "injured": None}) in backend.sent
    result.expect.contains_function_call(name="report_trapped", arguments={"people": 2})
    assert asha.step == "emergency"
    assert prompts.STEPS["emergency"] in asha.instructions and prompts.STEPS["safety"] not in asha.instructions


async def test_tool_result_tells_the_model_what_to_do_next():
    asha = Asha(StubBackend({"clear": {"status": "ask_again"}}), {"buildings": BUILDINGS, "step": "safety"})
    result = await asha.act("clear")
    assert result["status"] == "ask_again" and prompts.NEXT["ask_again"] in result["next"]


async def test_a_trapped_report_is_retried_until_it_is_saved(monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr("asha.asyncio.sleep", lambda _: real_sleep(0))
    backend = StubBackend({"trapped": [ConnectionError(), ConnectionError(), ConnectionError(), {"status": "staff_alerted", "step": "emergency"}]})
    asha = Asha(backend, {"buildings": BUILDINGS, "step": "safety"})
    assert (await asha.act("trapped", {"people": 1}))["status"] == "backend_down"
    for _ in range(50):
        await real_sleep(0.01)
        if asha.step == "emergency":
            break
    assert asha.step == "emergency" and len(backend.sent) == 4


async def test_sentences_arrive_before_the_tool_call_that_follows_them():
    backend = StubBackend()
    asha = Asha(backend, {"buildings": BUILDINGS, "step": "safety"})
    sender = asyncio.create_task(asha.send_records())
    asha.record("turns", {"item_id": "1", "role": "caller", "text": "do log andar hain"})
    await asha.act("clear")
    sender.cancel()
    assert [a for a, _ in backend.sent] == ["turns", "clear"]


async def test_quiet_while_staff_are_talking():
    from livekit.agents import StopResponse
    asha = Asha(StubBackend(), {"buildings": BUILDINGS, "step": "emergency"})
    await asha.on_user_turn_completed(None, None)
    asha.quiet = True
    with pytest.raises(StopResponse):
        await asha.on_user_turn_completed(None, None)


async def test_a_lost_record_does_not_stop_the_next_one():
    backend = StubBackend({"note": Refused()})
    asha = Asha(backend, {"buildings": BUILDINGS, "step": "safety"})
    sender = asyncio.create_task(asha.send_records())
    asha.record("note", {})
    asha.record("turns", {})
    await asha.flush()
    sender.cancel()
    assert [a for a, _ in backend.sent] == ["note", "turns"]


def test_every_backend_status_and_step_has_words():
    assert set(prompts.STEPS) == {"safety", "emergency", "fault", "confirm", "close"}
    text = prompts.instructions("safety", BUILDINGS)
    assert "Lotus Tower: lift 1, 2" in text and "{" not in text


async def test_backend_is_told_when_the_model_records_no_safety_answer():
    backend = StubBackend({"unclear": {"status": "ask_again"}})
    asha = Asha(backend, {"buildings": BUILDINGS, "step": "safety"})
    script = [say("क्या अंदर कोई है?"), call("report_unclear"), say("फिर से बताइए?")]
    await run(asha, script, "hello", "hmm")
    await asyncio.sleep(0.05)
    assert [a for a, _ in backend.sent] == ["unrecorded", "unclear"]


async def hear(asha, text) -> bool:
    """What happens when a spoken sentence ends. True if the model is not asked for a reply."""
    from livekit.agents import StopResponse
    from livekit.agents.llm import ChatMessage
    try:
        await asha.on_user_turn_completed(None, ChatMessage(role="user", content=[text]))
    except StopResponse:
        return True
    return False


async def until(done):
    for _ in range(100):
        if done():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("it never happened")


async def test_my_problem_is_resolved_ends_the_call_without_the_model():
    backend = StubBackend({"finish": {"status": "goodbye"}}, step="emergency")
    asha = Asha(backend, {"buildings": BUILDINGS, "step": "emergency"})
    async with AgentSession(llm=ScriptedLLM([])) as session:
        await session.start(asha)
        assert await hear(asha, "My problem is resolved, thank you")
        await until(lambda: len(backend.sent) == 2)
        said = [m.text_content for m in session.history.items if m.type == "message"]
    assert backend.sent == [("finish", {"solved": True}), ("hangup", {"solved": True})]
    assert said == [prompts.LINES["goodbye_solved"]["en"]]


async def test_after_solved_a_clear_answer_ends_the_call():
    backend = StubBackend({"finish": [{"status": "ask_if_clear"}, {"status": "goodbye"}], "clear": {"step": "fault"}})
    asha = Asha(backend, {"buildings": BUILDINGS, "step": "safety"})
    async with AgentSession(llm=ScriptedLLM([call("confirm_nobody_inside")])) as session:
        await session.start(asha)
        assert await hear(asha, "समस्या हल हो गई")
        await session.run(user_input="हाँ, कोई नहीं है")
        await until(lambda: backend.sent[-1][0] == "hangup")
    assert [a for a, _ in backend.sent] == ["finish", "clear", "finish", "hangup"]


async def test_an_ordinary_sentence_goes_to_the_model():
    asha = Asha(StubBackend(), {"buildings": BUILDINGS, "step": "fault"})
    assert not await hear(asha, "The door is stuck")
    assert asha.language == "en"


async def test_replies_are_feminine_and_the_model_is_told_the_language():
    seen = []

    class Watching(ScriptedLLM):
        def chat(self, *, chat_ctx, **kw):
            seen.append([m.text_content for m in chat_ctx.items if m.type == "message" and m.role == "system"][-1])
            return super().chat(chat_ctx=chat_ctx, **kw)

    asha = Asha(StubBackend(step="fault"), {"buildings": BUILDINGS, "step": "fault"})
    async with AgentSession(llm=Watching([say("मैं देख रहा हूँ."), say("Which building?")])) as session:
        await session.start(asha)
        await session.run(user_input="लिफ्ट बंद है")
        await session.run(user_input="I don't know what is wrong with it")
        said = [m.text_content for m in session.history.items if m.type == "message" and m.role == "assistant"]
    assert said == ["मैं देख रही हूँ.", "Which building?"]
    assert seen == [prompts.SPEAK["hi"], prompts.SPEAK["en"]]


async def test_a_silent_save_starts_with_a_quick_word():
    backend = StubBackend({"trapped": {"status": "staff_alerted", "step": "emergency"}})
    asha = Asha(backend, {"buildings": BUILDINGS, "step": "safety"})
    script = [call("report_trapped"), say("Which building?"), call("set_location", building="Lotus Tower"), say("Is anyone hurt?")]
    results = await run(asha, script, "someone is stuck inside", "it is Lotus Tower")
    said = [[e.item.text_content for e in r.events if e.type == "message" and e.item.role == "assistant"] for r in results]
    assert [s[0].strip() for s in said] == [prompts.LINES["calm_first"]["en"], prompts.LINES["okay"]["en"]]
    assert [s[1] for s in said] == ["Which building?", "Is anyone hurt?"]


async def test_when_the_model_wants_to_end_an_emergency_the_caller_is_asked_first():
    backend = StubBackend({"finish": [{"status": "ask_if_out"}, {"status": "goodbye"}]}, step="emergency")
    asha = Asha(backend, {"buildings": BUILDINGS, "step": "emergency"})
    script = [call("end_call"), call("end_call")]
    async with AgentSession(llm=ScriptedLLM(script)) as session:
        await session.start(asha)
        await session.run(user_input="ok thank you for the help")
        await until(lambda: any(m.type == "message" and m.text_content == prompts.LINES["nobody_left_inside"]["en"] for m in session.history.items))
        assert not asha.leaving
        await session.run(user_input="yes everyone is out")
        await until(lambda: backend.sent[-1][0] == "hangup")


async def test_a_made_up_promise_never_reaches_the_caller():
    asha = Asha(StubBackend(), {"buildings": [], "step": "emergency", "alert_state": "alerting"})
    [result] = await run(asha, [say("Please stay calm, help is on the way.")], "He is fine, nobody is hurt")
    text = " ".join(e.item.text_content or "" for e in result.events if e.type == "message" and e.item.role == "assistant")
    assert "on the way" not in text and "waiting for them to answer" in text


async def test_when_the_voice_fails_for_good_the_process_leaves():
    from types import SimpleNamespace as N
    from livekit.agents import CloseReason
    from main import CallRunner
    left, beat = [], asyncio.create_task(asyncio.sleep(60))
    runner = N(tasks=[beat], ctx=N(shutdown=left.append))
    CallRunner.on_close(runner, N(reason=CloseReason.PARTICIPANT_DISCONNECTED, error=None))
    assert not left
    CallRunner.on_close(runner, N(reason=CloseReason.ERROR, error="no voice"))
    await asyncio.sleep(0)
    assert left and beat.cancelled()


async def test_the_backend_is_told_when_the_caller_leaves():
    from types import SimpleNamespace as N
    from main import CallRunner
    runner = CallRunner.__new__(CallRunner)
    runner.backend, runner.setup = StubBackend(), {"caller": "caller-1"}
    runner.asha = Asha(runner.backend, {"buildings": [], "step": "safety"})
    runner.on_person_left(N(identity="caller-1"))
    await asyncio.gather(*runner.asha._background)
    assert ("hangup", {"caller_left": True}) in runner.backend.sent


async def _quiet(monkeypatch, script, *said, backend=None):
    monkeypatch.setattr("asha.NOTE_WAIT_SECONDS", 0.05)
    backend = backend or StubBackend(step="emergency")
    asha = Asha(backend, {"buildings": BUILDINGS, "step": "emergency"})
    async with AgentSession(llm=ScriptedLLM(script)) as session:
        await session.start(asha)
        asha.quiet = True
        for text in said:
            asha.remember("Caller", text)
        await asyncio.sleep(0.4)
        await asha.catch_up()
        heard = [m.text_content for m in asha.chat_ctx.items if m.type == "message" and m.role == "user"]
    return asha, backend, heard


async def test_details_are_saved_while_staff_talk(monkeypatch):
    script = [call("save_notes", building="Lotus star", lift="1", people=None)]
    _, backend, heard = await _quiet(monkeypatch, script, "Lotus star", "lift number one")
    assert backend.sent == [("notes", {"building": "Lotus star", "lift": "1"})]  # one note for both sentences
    assert heard == ["Lotus star lift number one"]  # and she knows it when she is back


async def test_a_failed_note_does_not_disturb_the_call(monkeypatch):
    backend = StubBackend({"notes": ConnectionError()}, step="emergency")
    asha, backend, _ = await _quiet(monkeypatch, [call("save_notes", people=2)], "do log", backend=backend)
    assert backend.sent == [("notes", {"people": 2})]
