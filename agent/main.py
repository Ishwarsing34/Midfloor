"""Joins a call's room and runs Asha in it. Each call has its own process.

Start it with:  python -m livekit.agents start main.py
"""
import asyncio
import importlib
import json
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
import models  # noqa: E402

needed = [models.PROVIDERS[models.project_provider()][0], "DEEPGRAM_API_KEY", "AGENT_SERVICE_TOKEN"]
if models.voice_provider() == "sarvam":
    needed.append("SARVAM_API_KEY")
if missing := [name for name in needed if not os.environ.get(name)]:
    raise SystemExit(f"Fill in {', '.join(missing)} in .env, then start the agent again.")

from livekit import rtc  # noqa: E402
from livekit.agents import AgentServer, AgentSession, CloseReason, JobContext, JobExecutorType, llm, room_io  # noqa: E402

import prompts  # noqa: E402
from asha import Asha  # noqa: E402
from backend import Backend, Refused  # noqa: E402

log = logging.getLogger("asha")
HEARTBEAT_SECONDS = 2
SILENCE_SECONDS = 9

# A process per call: when the Crash Asha button kills one, other calls carry on.
# One spare process stays warm so the next call is answered quickly.
# By default a worker refuses calls while the machine's CPU is above 70%. An emergency line must
# not do that, so load means "calls in progress". The backend sets the real limit on calls.
MAX_CALLS = int(os.environ.get("MAX_CONCURRENT_CALLS", "4"))
server = AgentServer(
    job_executor_type=JobExecutorType.PROCESS, num_idle_processes=1, initialize_process_timeout=180,
    load_fnc=lambda worker: len(worker.active_jobs) / (MAX_CALLS + 1), load_threshold=0.99,
)


def prewarm(_process) -> None:
    """Load the slow libraries before a call. Loading them during one froze Asha for ten seconds,
    long enough for the backend to think she had died."""
    rtc.AudioResampler(48000, 24000)
    for name in ("google.genai.types", "openai", "jiter", "anyio._backends._asyncio"):
        importlib.import_module(name)
    models.call_llm({})
    if sys.platform == "win32":  # on a busy home computer, Asha's voice must not wait for other programs
        import psutil

        psutil.Process().nice(psutil.ABOVE_NORMAL_PRIORITY_CLASS)


server.setup_fnc = prewarm


class CallRunner:
    def __init__(self, ctx: JobContext, backend: Backend, setup: dict) -> None:
        self.ctx, self.backend, self.setup = ctx, backend, setup
        self.asha = Asha(backend, setup)
        self.brain = models.call_llm(setup)
        self.voice = models.make_tts()
        self.asha.on_language = lambda language: models.speak(self.voice, language)
        self.session = AgentSession(
            stt=models.make_stt(setup["buildings"]), llm=self.brain, tts=self.voice,
            vad=None,  # Flux also hears when speech starts, so a second detector would only cost processor time
            # Deepgram Flux decides when the caller has finished, so no extra waiting on top.
            turn_handling={"turn_detection": "stt", "endpointing": {"min_delay": 0.0, "max_delay": 3.0}},
            max_tool_steps=4, user_away_timeout=None,
        )
        self.user_delay: dict[str, float] = {}
        self.silence: asyncio.Task | None = None
        self.silences = 0
        self.announced: set[str] = set()
        self.brain_down = False
        self.tasks: list[asyncio.Task] = []

    async def start(self) -> None:
        s = self.session
        s.on("user_input_transcribed", self.on_heard)
        s.on("conversation_item_added", self.on_item)
        s.on("agent_state_changed", self.on_agent_state)
        s.on("user_state_changed", self.on_user_state)
        s.on("error", self.on_error)
        s.on("close", self.on_close)
        if isinstance(self.brain, llm.FallbackAdapter):
            self.brain.on("llm_availability_changed", self.on_llm_changed)
        self.ctx.room.on("participant_connected", self.on_person_joined)
        self.ctx.room.on("participant_disconnected", self.on_person_left)

        self.tasks = [
            asyncio.create_task(self.heartbeat()),
            asyncio.create_task(self.asha.send_records()),
            asyncio.create_task(self.time_warning()),
        ]
        await s.start(
            self.asha, room=self.ctx.room, record=False,
            room_options=room_io.RoomOptions(participant_identity=self.setup["caller"], text_input=False, delete_room_on_close=False),
        )
        s.say(prompts.GREETING)
        for person in self.ctx.room.remote_participants.values():
            self.on_person_joined(person)

    async def stop(self) -> None:
        await self.asha.flush()
        for task in [*self.tasks, self.silence]:
            if task:
                task.cancel()
        await self.backend.aclose()

    # --- Keeping in touch with the backend ---

    async def heartbeat(self) -> None:
        while True:
            try:
                view = await self.backend.post("heartbeat", tries=1)
            except (ConnectionError, Refused):
                await asyncio.sleep(HEARTBEAT_SECONDS)
                continue
            if view["stop"]:
                log.error("Crash Asha was pressed: this process stops now, with no goodbye")
                os._exit(1)
            if not view["live"]:
                # Normally the room is closed for us. If that request got lost, leave anyway.
                self.ctx.shutdown("the call is over")
                return
            await self.asha.follow(view)
            self.announce(view)
            await asyncio.sleep(HEARTBEAT_SECONDS)

    def announce(self, view: dict) -> None:
        """Tell the caller once when the alert is accepted, or when nobody answers."""
        state = view["alert_state"]
        if state == "alerting":
            self.announced.clear()
        elif state in ("accepted", "unanswered") and state not in self.announced:
            self.announced.add(state)
            if not (self.asha.quiet or self.asha.leaving):
                self.session.say(self.asha.line(state, name=view["staff_name"] or "Staff"))

    async def time_warning(self) -> None:
        await asyncio.sleep(max(self.setup["limit_seconds"] - 35, 0))
        if not (self.asha.quiet or self.asha.leaving):
            self.session.say(self.asha.line("time_warning"))

    # --- What was said, and how fast ---

    def on_heard(self, ev) -> None:
        if ev.is_final and ev.transcript.strip():
            self.asha.hear(ev.transcript)
            self.asha.remember("Caller", ev.transcript[:1000])
            self.asha.record("turns", {"item_id": f"c{ev.created_at:.3f}", "role": "caller", "text": ev.transcript[:4000], "at": ev.created_at})

    def on_item(self, ev) -> None:
        item = ev.item
        if item.type != "message":
            return
        if item.role == "user":
            self.user_delay = dict(item.metrics)
            return
        if item.role != "assistant" or not (text := item.text_content):
            return
        self.asha.remember("Asha", text[:1000])
        self.asha.record("turns", {"item_id": item.id, "role": "asha", "text": text[:4000], "at": item.metrics.get("started_speaking_at") or item.created_at})
        if item.interrupted and not self.asha.quiet:
            self.asha.record("note", {"type": "caller_interrupted"})
        m = item.metrics
        if total := m.get("e2e_latency"):
            parts = {
                "total": total, "listening": self.user_delay.get("end_of_turn_delay"),
                "thinking": m.get("llm_node_ttft"), "speaking": m.get("tts_node_ttfb"),
            }
            self.asha.record("note", {"type": "reply_delay", "details": {k: round(v, 3) for k, v in parts.items() if v is not None}})

    # --- Silence ---

    def on_agent_state(self, ev) -> None:
        self.stop_silence()
        if ev.new_state == "listening" and not (self.asha.quiet or self.asha.leaving):
            self.silence = asyncio.create_task(self.wait_for_answer())

    def on_user_state(self, ev) -> None:
        if ev.new_state == "speaking":
            self.silences = 0
            self.stop_silence()

    def stop_silence(self) -> None:
        if self.silence:
            self.silence.cancel()
            self.silence = None

    async def wait_for_answer(self) -> None:
        await asyncio.sleep(SILENCE_SECONDS)
        try:
            await self.break_silence()
        except RuntimeError:
            log.info("the call ended while Asha was about to speak")

    async def break_silence(self) -> None:
        self.silence = None  # past this point, speaking must not cancel us
        self.silences += 1
        if self.asha.step == "safety":
            result = await self.asha.act("unclear")
            alerted = result["status"] in ("staff_alerted", "backend_down")
            self.session.say(self.asha.line("silent_alert" if result["status"] == "staff_alerted" else "brain_down" if alerted else "ask_again"))
        elif self.silences <= 2:
            self.session.say(self.asha.line("still_there"))

    # --- Handing over to a person ---

    def on_person_joined(self, person: rtc.RemoteParticipant) -> None:
        if person.identity.startswith("staff-") and not self.asha.quiet:
            self.asha.quiet = True
            self.stop_silence()
            self.asha.note_soon()  # the last answer may not be saved yet
            self.asha.later(self.hand_over(person.name))

    async def hand_over(self, name: str) -> None:
        self.asha.record("note", {"type": "asha_quiet"})
        await self.session.interrupt(force=True)
        await self.session.say(self.asha.line("staff_joined", name=name), allow_interruptions=False)
        if self.asha.quiet:
            self.session.output.set_audio_enabled(False)

    def on_person_left(self, person: rtc.RemoteParticipant) -> None:
        if person.identity == self.setup["caller"]:
            self.asha.later(self.report_caller_left())
            return
        if not person.identity.startswith("staff-"):
            return
        if any(p.identity.startswith("staff-") for p in self.ctx.room.remote_participants.values() if p.identity != person.identity):
            return
        if self.setup["caller"] not in self.ctx.room.remote_participants:
            return
        self.asha.quiet = False
        self.session.output.set_audio_enabled(True)
        self.asha.record("note", {"type": "asha_back"})
        self.asha.later(self.asha.catch_up())
        self.session.say(self.asha.line("staff_left"))

    async def report_caller_left(self) -> None:
        """Without this, a closed page would keep a line busy whenever LiveKit's webhook is not set up."""
        await self.asha.flush()  # the last words may be about someone trapped
        try:
            await self.backend.post("hangup", {"caller_left": True}, tries=5)
        except (ConnectionError, Refused) as e:
            log.error("could not report that the caller left: %s", e)

    # --- Failures ---

    def on_llm_changed(self, ev) -> None:
        chain = getattr(self.brain, "_llm_instances", [None])
        if not ev.available and ev.llm is not chain[-1]:
            theirs = self.setup.get("key") and ev.llm is chain[0]
            self.asha.record("note", {"type": "visitor_key_failed" if theirs else "backup_model"})

    def on_close(self, ev) -> None:
        """Hearing or speech failed for good. Leave, so the backend alerts a person. If this process
        stayed, its heartbeat would keep saying that all is well while the caller heard nothing."""
        if ev.reason == CloseReason.ERROR:
            log.error("the voice session stopped: %s", ev.error)
            self.tasks[0].cancel()  # the heartbeat
            self.ctx.shutdown("the voice session failed")

    def on_error(self, ev) -> None:
        if getattr(ev.error, "type", "") != "llm_error" or ev.error.recoverable or self.brain_down:
            return
        # With no working model, a fixed line and a human are the only safe answer.
        self.brain_down = True
        if self.asha.step in ("safety", "emergency"):
            self.asha.later(self.asha.act("trapped", {"source": "llm_failed"}))
        self.session.say(self.asha.line("brain_down"))


@server.rtc_session(agent_name="asha")
async def entrypoint(ctx: JobContext) -> None:
    job = json.loads(ctx.job.metadata)
    if job.get("wake"):  # sent when a visitor opens the page, so that this program is already running when they call
        ctx.shutdown("awake")
        return
    call_id = job["call_id"]
    backend = Backend(os.environ.get("BACKEND_URL", "http://127.0.0.1:8010"), os.environ["AGENT_SERVICE_TOKEN"], call_id)
    await ctx.connect()
    try:
        setup = await backend.post("ready", {"job": ctx.job.id}, tries=5, wait=15)
    except (Refused, ConnectionError) as e:
        log.warning("not needed or not able to start: %s", e)
        await backend.aclose()
        ctx.shutdown("no call to serve")
        return
    runner = CallRunner(ctx, backend, setup)
    ctx.add_shutdown_callback(runner.stop)
    await runner.start()

