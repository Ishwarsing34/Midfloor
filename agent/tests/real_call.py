"""A real call with the real speech and AI services. The caller's lines are spoken by a Deepgram voice.

Needs the backend and `python -m livekit.agents start main.py` running. Uses a little credit.

    python tests/real_call.py            someone is trapped
    python tests/real_call.py fault      nobody is trapped, and a technician is booked
    python tests/real_call.py handover   staff join before the location is known, and Asha silently saves it
    python tests/real_call.py english    in English, and Asha hangs up once the caller says it is solved
"""
import asyncio
import os
import sys
import time
from pathlib import Path

import aiohttp
import numpy as np
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding="utf-8")
import models  # noqa: E402, F401  (applies the network setting)
from livekit import rtc  # noqa: E402
from livekit.plugins import deepgram  # noqa: E402

API = os.environ.get("BACKEND_URL", "http://127.0.0.1:8010")
LINES = {
    "trapped": ["हाँ, लिफ्ट बंद हो गई है, दो लोग अंदर हैं", "Lotus Tower, lift number one", "दोनों ठीक हैं, किसी को चोट नहीं लगी"],
    "handover": ["हाँ, लिफ्ट बंद हो गई है, दो लोग अंदर हैं", "Lotus Tower, lift number one", "एक आदमी के हाथ में चोट लगी है"],
    "english": ["Yes, one man is stuck inside the lift", "We are in Lotus Tower, lift number one", "He is fine, nobody is hurt", "Thank you, my problem is resolved now"],
    "fault": ["नहीं, अंदर कोई नहीं है. लिफ्ट का दरवाज़ा बंद नहीं हो रहा", "Shanti Niwas, lift number one", "हाँ, सही है", "हाँ, बिल्कुल सही है"],
}
RATE, STEP = 24000, 240  # 10 ms
began = time.monotonic()


def show(text):
    print(f"{time.monotonic() - began:5.1f}s  {text}", flush=True)


class Caller:
    def __init__(self) -> None:
        self.room, self.source = rtc.Room(), rtc.AudioSource(RATE, 1, queue_size_ms=100)
        self.pending, self.loud_at, self.first_sound = bytearray(), 0.0, None
        self.pauses: list[float] = []  # silences inside her speech, which a listener hears as lag
        self.done = asyncio.Event()
        self.tasks: list[asyncio.Task] = []

    async def join(self, url, token) -> None:
        def on_track(track, *_):
            if track.kind == rtc.TrackKind.KIND_AUDIO:
                self.tasks.append(asyncio.create_task(self.listen(track)))

        self.room.on("track_subscribed", on_track)
        await self.room.connect(url, token)
        mic = rtc.LocalAudioTrack.create_audio_track("mic", self.source)
        await self.room.local_participant.publish_track(mic, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
        self.tasks.append(asyncio.create_task(self.talk()))

    async def talk(self) -> None:
        """An open microphone: the current line, or silence."""
        while True:
            piece = bytes(self.pending[:STEP * 2]).ljust(STEP * 2, b"\0")
            if self.pending:
                del self.pending[:STEP * 2]
                if not self.pending:
                    self.done.set()
            await self.source.capture_frame(rtc.AudioFrame(piece, RATE, 1, STEP))

    async def listen(self, track) -> None:
        async for event in rtc.AudioStream(track):
            if np.abs(np.frombuffer(event.frame.data, np.int16)).max() > 500:
                now = time.monotonic()
                if self.first_sound and 0.4 < now - self.loud_at < 1.3:
                    self.pauses.append(round(now - self.loud_at, 2))
                self.loud_at = now
                self.first_sound = self.first_sound or self.loud_at

    async def wait_for_quiet(self, seconds=2.5) -> None:
        """Until Asha has spoken and then stopped. She may think for a moment after a quick "okay"."""
        end = time.monotonic() + 30
        while time.monotonic() < end and not (self.first_sound and time.monotonic() - self.loud_at > seconds):
            await asyncio.sleep(0.05)

    async def say(self, sound: bytes) -> float | None:
        self.done.clear()
        self.pending.extend(sound)
        await self.done.wait()
        ended, self.first_sound = time.monotonic(), None
        await self.wait_for_quiet()
        return self.first_sound - ended if self.first_sound else None


async def main(kind) -> int:
    async with aiohttp.ClientSession() as http:
        voice = deepgram.TTSv2(model=os.environ.get("DEEPGRAM_VOICE", "flux-divya-hi"), sample_rate=RATE, http_session=http)
        sounds = []
        for line in LINES[kind]:
            sounds.append(b"".join([bytes(p.frame.data) async for p in voice.synthesize(line)]))

        async def call(method, path, token=None):
            async with http.request(method, API + path, json={}, headers={"Authorization": f"Bearer {token}"} if token else {}) as r:
                assert r.status == 200, (path, r.status, await r.text())
                return await r.json()

        session = await call("POST", "/sessions")
        me, staff_key, staff = session["token"], session["staff_token"], rtc.Room()
        show("calling")
        called = time.monotonic()
        ticket = await call("POST", "/calls", me)
        caller = Caller()
        await caller.join(ticket["url"], ticket["token"])
        await caller.wait_for_quiet()
        show(f"Asha finished her greeting, which began {caller.first_sound - called:.1f} s after the call" if caller.first_sound else "FAIL  Asha never spoke")
        delays = []
        for line, sound in zip(LINES[kind], sounds):
            if kind == "handover" and delays:
                if len(delays) == 1:
                    [alert] = (await call("GET", "/state", me))["alerts"]
                    await call("POST", f"/alerts/{alert['id']}/accept", staff_key)
                    seat = await call("POST", f"/calls/{ticket['call_id']}/staff-token", staff_key)
                    await staff.connect(seat["url"], seat["token"], rtc.RoomOptions(auto_subscribe=False))
                    await call("POST", f"/calls/{ticket['call_id']}/staff-joined", staff_key)
                    show("staff joined")
                    await asyncio.sleep(8)  # Asha hands over
                caller.done.clear()
                caller.pending.extend(sound)
                await caller.done.wait()
                show(f"said to staff: {line}")
                await asyncio.sleep(4)
                delays.append(1.0)
                continue
            delay = await caller.say(sound)
            show(f"said: {line}   reply after {delay:.1f} s" if delay else f"said: {line}   FAIL  no reply")
            delays.append(delay)
        for _ in range(12 if kind == "english" else 5 if kind == "handover" else 2):
            await asyncio.sleep(1)
            state = await call("GET", "/state", me)
            if state["calls"][0]["state"] == "ended":
                show("Asha hung up")
                break
        show(f"pauses inside her speech: {caller.pauses}")
        await call("POST", f"/calls/{ticket['call_id']}/end", me)
        await caller.room.disconnect()
        await staff.disconnect()
        for t in caller.tasks:
            t.cancel()

    print()
    for t in state["turns"]:
        print(f"  {t['role']:7} {t['text']}")
    print()
    for e in state["events"]:
        print("  ", e["type"], {k: v for k, v in e["details"].items() if v is not None})
    now, incident = state["calls"][0], next(iter(state["incidents"]), {})
    want = {"trapped": ("trapped", "Lotus Tower"), "english": ("trapped", "Lotus Tower"), "handover": ("trapped", "Lotus Tower"), "fault": ("clear", "Shanti Niwas")}[kind]
    good = all(delays) and (now["safety"], incident.get("building")) == want and bool(state["offers"] if kind == "fault" else state["alerts"])
    if kind == "handover":
        good = good and bool(incident["injured"])
    if kind == "english":
        replies = "".join(t["text"] for t in state["turns"][1:] if t["role"] == "asha")
        good = good and now["end_reason"] == "solved" and not any("\u0900" <= c <= "\u097f" for c in replies)
    print("\nPASS" if good else "\nFAIL")
    return 0 if good else 1


sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "trapped")))
