"""Asha: one agent whose instructions change with the step the backend reports."""
import asyncio
import json
import logging
from collections import deque

from livekit.agents import Agent, StopResponse, function_tool, llm

import prompts
import speech
from backend import Backend, Refused

log = logging.getLogger("asha")
NOTE_WAIT_SECONDS = 1.0


@function_tool
async def save_notes(building: str | None = None, lift: str | None = None, people: int | None = None, injured: str | None = None) -> None:
    """Save facts the caller gave.

    Args:
        building: Building name, if the caller said it.
        lift: Lift letter, number or "Service", if the caller said it.
        people: How many people are inside, if the caller said so.
        injured: Short English note on who is hurt and how, such as "one man, hand injured". Leave it out if nobody is hurt.
    """


def without_brackets(text: str, inside: int) -> tuple[str, int]:
    """The text outside brackets, and how many brackets are still open for the next piece."""
    kept = ""
    for letter in text:
        if letter in "([":
            inside += 1
        elif letter in ")]":
            inside = max(inside - 1, 0)
        elif not inside:
            kept += letter
    return kept, inside


class Asha(Agent):
    def __init__(self, backend: Backend, setup: dict) -> None:
        self.backend = backend
        self.buildings = setup["buildings"]
        self.step = setup["step"]
        self.alert = setup.get("alert_state", "none")
        self._answered: str | None = None  # the caller's latest sentence whose safety answer is recorded
        self._latest: str | None = None
        self._filled: str | None = None  # the caller's latest sentence that got a quick "okay"
        self.language: str | None = None  # what the caller speaks, once known
        self.on_language = lambda language: None
        self.solved = False  # the caller plainly said that the problem is over
        self.leaving = False  # true once Asha is saying goodbye
        self.quiet = False  # true while a staff member is talking to the caller
        self.said: deque[str] = deque(maxlen=12)  # the latest sentences of both, for the notes
        self.missed: list[str] = []  # what the caller said while Asha was quiet
        self._noting: asyncio.Task | None = None
        self._outbox: asyncio.Queue[tuple[str, dict]] = asyncio.Queue()
        self._background: set[asyncio.Task] = set()
        super().__init__(instructions=prompts.instructions(self.step, self.buildings))

    # --- Talking to the backend ---

    def later(self, work) -> None:
        task = asyncio.create_task(work)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    def record(self, action: str, body: dict) -> None:
        """Queue something for the backend without making the caller wait."""
        self._outbox.put_nowait((action, body))

    async def send_records(self) -> None:
        while True:
            action, body = await self._outbox.get()
            try:
                view = await self.backend.post(action, body, tries=5)
                if action == "turns":
                    await self.follow(view)
            except (ConnectionError, Refused) as e:
                log.error("lost a record: %s", e)
            finally:
                self._outbox.task_done()

    async def flush(self, seconds: float = 2) -> None:
        """Let queued sentences arrive first, so the backend can compare a tool call with them."""
        try:
            await asyncio.wait_for(self._outbox.join(), seconds)
        except TimeoutError:
            log.warning("transcript is behind")

    async def follow(self, view: dict) -> None:
        self.alert = view.get("alert_state", self.alert)
        if view["step"] != self.step:
            self.step = view["step"]
            await self.update_instructions(prompts.instructions(self.step, self.buildings))

    async def act(self, action: str, body: dict | None = None) -> dict:
        if action in ("trapped", "clear", "unclear"):
            self._answered = self._latest
        await self.flush()
        try:
            result = await self.backend.post(action, body)
        except (ConnectionError, Refused):
            if action == "trapped":
                self.later(self._keep_reporting(body))
            return {"status": "backend_down"}
        await self.follow(result)
        shown = {k: result[k] for k in ("status", "building", "lift", "options", "technician", "already_reported") if result.get(k)}
        shown["next"] = " ".join(filter(None, [prompts.NEXT.get(result["status"]), prompts.STEPS[self.step]]))
        return shown

    async def _keep_reporting(self, body: dict | None) -> None:
        """A trapped report is never given up while the call lasts."""
        while True:
            await asyncio.sleep(2)
            try:
                await self.follow(await self.backend.post("trapped", body))
                return
            except Refused:
                return
            except ConnectionError:
                continue

    # --- Notes while a staff member talks ---

    def remember(self, who: str, text: str) -> None:
        self.said.append(f"{who}: {text}")
        if who == "Caller" and self.quiet:
            self.missed.append(text)
            self.note_soon()

    def note_soon(self) -> None:
        """Wait for a short pause, so sentences that belong together are read together."""
        if self._noting:
            self._noting.cancel()
        self._noting = asyncio.create_task(self._take_notes())

    async def _take_notes(self) -> None:
        await asyncio.sleep(NOTE_WAIT_SECONDS)
        ctx = llm.ChatContext.empty()
        ctx.add_message(role="system", content=prompts.notes(self.buildings))
        ctx.add_message(role="user", content="\n".join(self.said))
        try:
            reply = await self.session.llm.chat(chat_ctx=ctx, tools=[save_notes]).collect()
            for call in reply.tool_calls:
                known = {k: v for k, v in json.loads(call.arguments or "{}").items() if v and k in ("building", "lift", "people", "injured")}
                if known:
                    await self.backend.post("notes", known)
        except Exception as e:  # a person is on the call, so a missed note must not disturb it
            log.warning("could not take a note: %s", type(e).__name__)

    async def catch_up(self) -> None:
        """Back on the line: put what the caller said meanwhile into the conversation, so she does not ask again."""
        if self.missed:
            ctx = self.chat_ctx.copy()
            ctx.add_message(role="user", content=" ".join(self.missed))
            self.missed = []
            await self.update_chat_ctx(ctx)

    # --- Language and goodbye ---

    def hear(self, text: str) -> None:
        """Follow the caller's language, sentence by sentence."""
        language = speech.language(text, self.language)
        if language != self.language:
            self.language = language
            self.on_language(language)

    def line(self, key: str, **words) -> str:
        return prompts.line(key, self.language, **words)

    def truth(self) -> str:
        """What may be said about help, from the backend's records and not the model's guess."""
        if self.step != "emergency":
            return ""
        return prompts.line({"alerting": "staff_told", "accepted": "staff_saw"}.get(self.alert, "stay_safe"), self.language or "hi")

    async def finish(self) -> dict:
        """Ask the backend whether the call may end. If so, say goodbye and hang up."""
        result = await self.act("finish", {"solved": self.solved})
        if result["status"] == "goodbye" and not self.leaving:
            self.leaving = True
            self.later(self.say_goodbye())
        return result

    async def say_goodbye(self) -> None:
        await self.session.say(self.line("goodbye_solved" if self.solved else "goodbye"), allow_interruptions=False)
        try:
            await self.flush()
            await self.backend.post("hangup", {"solved": self.solved}, tries=5)
        except (ConnectionError, Refused) as e:
            log.error("could not hang up: %s", e)

    # --- Turn control ---

    async def on_user_turn_completed(self, turn_ctx, new_message) -> None:
        if self.quiet or self.leaving:
            raise StopResponse()
        text = (new_message.text_content or "") if new_message else ""
        self.hear(text)
        if speech.solved(text):
            # Plain code, so it works at once and even when the model misses it.
            self.solved = True
            status = (await self.finish())["status"]
            if status == "ask_if_clear":
                self.session.say(self.line("nobody_left_inside"))
            if status in ("goodbye", "ask_if_clear"):
                raise StopResponse()

    def while_saving(self, tool: str) -> str | None:
        """Saving a detail and then replying takes the model two turns. This fills the first, once per answer."""
        if self._filled == self._latest or self.solved or tool not in ("report_trapped", "confirm_nobody_inside", "set_location", "report_fault"):
            return None
        self._filled = self._latest
        first_report = tool == "report_trapped" and self.step != "emergency"
        return prompts.line("calm_first" if first_report else "okay", self.language or "hi") + " "

    async def llm_node(self, chat_ctx, tools, model_settings):
        """Tells the model which language to use, then passes its reply on without bracketed notes
        such as "(waiting for a reply)", with Asha's own verbs in the feminine and without invented promises of help.

        If the model only talks during the safety step and records no answer, the backend records one.
        """
        said = next((m for m in reversed(chat_ctx.items) if m.type == "message" and m.role == "user"), None)
        self._latest = said.id if said else None
        if said:
            self.hear(said.text_content or "")
        chat_ctx = chat_ctx.copy()
        chat_ctx.add_message(role="system", content=prompts.SPEAK[self.language])
        inside, used_tool, spoke, words = 0, False, False, speech.Feminine()
        honest, said_any = speech.Honest(self.truth, technician_asked=self.step == "close"), False
        async for chunk in Agent.default.llm_node(self, chat_ctx, tools, model_settings):
            if getattr(chunk, "delta", None) and chunk.delta.content:
                kept, inside = without_brackets(chunk.delta.content, inside)
                chunk.delta.content = honest.add(words.add(kept)) or None
                said_any = said_any or bool((chunk.delta.content or "").strip())
                spoke = spoke or bool(kept.strip())
            tools_called = getattr(chunk, "delta", None) and chunk.delta.tool_calls
            if tools_called and not spoke and (first := self.while_saving(tools_called[0].name)):
                spoke = True
                yield first
            used_tool = used_tool or bool(tools_called)
            yield chunk
        last = honest.add(words.rest()) + honest.rest()
        if honest.removed:
            log.warning("removed a promise of help that the model made up")
            if not (last.strip() or said_any or used_tool):
                last = prompts.line("okay", self.language or "hi")
        if last:
            yield last
        if self.step == "safety" and self._latest and not used_tool and self._answered != self._latest:
            self._answered = self._latest
            self.later(self.act("unrecorded"))

    # --- Tools ---

    @function_tool
    async def report_trapped(self, people: int | None = None, injured: str | None = None) -> dict:
        """Someone is, or may be, trapped in the lift or hurt. Call it at once, and again when you learn more.

        Args:
            people: How many people are inside, if the caller said so.
            injured: Short English note about injuries or medical needs, if the caller mentioned any.
        """
        return await self.act("trapped", {"people": people, "injured": injured})

    @function_tool
    async def confirm_nobody_inside(self) -> dict:
        """The caller clearly said that nobody is inside the lift and nobody is hurt."""
        result = await self.act("clear")
        if self.solved and result["status"] == "ok":
            result = await self.finish()
            if self.leaving:
                raise StopResponse()
        return result

    @function_tool
    async def report_unclear(self) -> dict:
        """You asked whether anyone is inside and the answer did not make it clear."""
        return await self.act("unclear")

    @function_tool
    async def set_location(self, building: str, lift: str | None = None) -> dict:
        """Save which building and lift the call is about. Also use it for a corrected answer.

        Args:
            building: Building name in English letters, exactly as it sounded, even if it is not quite a name on the list.
            lift: Lift letter, number or "Service", if the caller said it.
        """
        return await self.act("location", {"building": building, "lift": lift})

    @function_tool
    async def report_fault(self, description: str) -> dict:
        """Save what is wrong with the lift.

        Args:
            description: Short English description of the fault.
        """
        return await self.act("fault", {"description": description})

    @function_tool
    async def book_technician(self) -> dict:
        """Send a technician, once the caller has agreed that the details you read back are right."""
        return await self.act("book")

    @function_tool
    async def end_call(self) -> dict:
        """Say goodbye and hang up. Use it when the caller says the problem is solved, needs nothing more, or says goodbye."""
        result = await self.finish()
        if result["status"] in ("ask_if_clear", "ask_if_out"):
            self.session.say(self.line("nobody_left_inside"))
        elif not self.leaving:
            return result
        raise StopResponse()
