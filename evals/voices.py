"""Compares Deepgram and Sarvam on the same 10 Hinglish sentences.

Use the agent's Python, with DEEPGRAM_API_KEY and SARVAM_API_KEY in .env:

    cd agent
    uv run python ../evals/voices.py speak      saves each voice to evals/voices/, to listen to
    uv run python ../evals/voices.py listen     transcribes your recordings in evals/recordings/

To record: read each sentence below aloud and save 01.wav to 10.wav (16-bit).
Add phone noise or a crowd if you can, since that is what a real call sounds like.
"""
import asyncio
import os
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "backend")]

import aiohttp  # noqa: E402
from dotenv import load_dotenv  # noqa: E402
from livekit import rtc  # noqa: E402
from livekit.agents import stt  # noqa: E402
from livekit.plugins import deepgram, sarvam  # noqa: E402

from app.safety import scan  # noqa: E402

load_dotenv(ROOT / ".env")
sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to one that cannot print Hindi
sys.stderr.reconfigure(encoding="utf-8")
SENTENCES = [
    "Lift band ho gayi hai, do log andar hain", "मेरी माँ लिफ्ट के अंदर फंसी हुई हैं", "Andar koi nahi hai, bas darwaza nahi khul raha",
    "Shanti Niwas, Dadar, lift number one", "Sunrise Heights nahi, Sunrise Residency", "Third aur fourth floor ke beech mein ruki hai",
    "Ek bachcha andar hai, please jaldi kijiye", "नहीं नहीं, सब लोग बाहर आ गए हैं", "Lift se ajeeb si awaaz aa rahi hai", "Orchid Business Centre ki service lift",
]
NAMES = ["Shanti Niwas", "Sunrise Heights", "Sunrise Residency", "Orchid Business Centre"]


async def speak(http) -> None:
    voices = {
        "deepgram": deepgram.TTSv2(model=os.environ.get("DEEPGRAM_VOICE", "flux-divya-hi"), http_session=http),
        "sarvam": sarvam.TTS(target_language_code="hi-IN", model="bulbul:v3", speaker=os.environ.get("SARVAM_VOICE", "ritu"), http_session=http),
    }
    folder = ROOT / "evals/voices"
    folder.mkdir(exist_ok=True)
    for n, text in enumerate(SENTENCES, 1):
        for name, voice in voices.items():
            began, first, frames = time.monotonic(), None, []
            async for part in voice.synthesize(text):
                first = first or time.monotonic() - began
                frames.append(part.frame)
            (folder / f"{n:02}-{name}.wav").write_bytes(rtc.combine_audio_frames(frames).to_wav_bytes())
            print(f"{n:02}  {name:9} first sound {first:.2f} s", flush=True)
    print(f"\nListen to them in {folder}")


def frames(path: Path) -> list[rtc.AudioFrame]:
    """The recording as 16 kHz mono in 20 ms pieces, with a second of silence so the end is noticed."""
    with wave.open(str(path)) as w:
        if w.getsampwidth() != 2:
            sys.exit(f"{path.name} must be 16-bit")
        rate, channels, data = w.getframerate(), w.getnchannels(), w.readframes(w.getnframes())
    left = b"".join(data[i:i + 2] for i in range(0, len(data), 2 * channels))
    if rate != 16000:
        fit = rtc.AudioResampler(rate, 16000)
        left = b"".join(bytes(f.data) for f in [*fit.push(rtc.AudioFrame(left, rate, 1, len(left) // 2)), *fit.flush()])
    left += bytes(32000)
    return [rtc.AudioFrame(left[i:i + 640], 16000, 1, 320) for i in range(0, len(left) - 639, 640)]


async def stream(engine, sound) -> str:
    """Sends the recording at speaking speed, as a call does."""
    heard = []
    async with engine.stream() as live:
        async def send():
            for f in sound:
                live.push_frame(f)
                await asyncio.sleep(0.02)
            live.end_input()

        sending = asyncio.create_task(send())
        async for event in live:
            if event.type == stt.SpeechEventType.FINAL_TRANSCRIPT and event.alternatives:
                heard.append(event.alternatives[0].text)
        await sending
    return " ".join(heard)


async def listen(http) -> None:
    ears = {
        "deepgram": deepgram.STTv2(model="flux-general-multi", language_hint=["hi", "en"], audio_chunk_duration_ms=80, keyterm=NAMES, http_session=http),
        "sarvam": sarvam.STT(language="hi-IN", keyterms=NAMES, http_session=http),
    }
    found = [(n, text, p) for n, text in enumerate(SENTENCES, 1) if (p := ROOT / f"evals/recordings/{n:02}.wav").exists()]
    if not found:
        sys.exit("No recordings yet. Read these aloud and save them as evals/recordings/01.wav to 10.wav:\n\n"
                 + "\n".join(f"{n:02}  {t}" for n, t in enumerate(SENTENCES, 1)))
    for n, text, path in found:
        sound = frames(path)
        heard = await asyncio.gather(stream(ears["deepgram"], sound), ears["sarvam"].recognize(sound), return_exceptions=True)
        print(f"\n{n:02}  said      {text}   [{scan(text)}]")
        for name, h in zip(ears, heard):
            if isinstance(h, Exception):
                print(f"    {name:9} failed: {str(h)[:150]}")
                continue
            words = h if isinstance(h, str) else h.alternatives[0].text
            print(f"    {name:9} {words}   [{scan(words)}]", flush=True)
    print("\nThe last column is what the backend's transcript check makes of it. It should match the first line.")


async def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in ("speak", "listen"):
        sys.exit(__doc__)
    missing = [k for k in ("DEEPGRAM_API_KEY", "SARVAM_API_KEY") if not os.environ.get(k)]
    if missing:
        sys.exit(f"Set {' and '.join(missing)} in .env first.")
    async with aiohttp.ClientSession() as http:
        await (speak if sys.argv[1] == "speak" else listen)(http)


asyncio.run(main())
