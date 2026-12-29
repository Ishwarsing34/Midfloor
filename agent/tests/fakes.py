"""Stand-ins for the paid AI services. Everything else in the tests is real."""
import asyncio
import json
import math
import struct

from livekit.agents import llm, stt, tts
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN
from livekit.agents.utils import shortuuid


def say(text):
    return [text]


def call(name, **arguments):
    return [llm.FunctionToolCall(name=name, arguments=json.dumps(arguments), call_id=shortuuid("call_"))]


class ScriptedLLM(llm.LLM):
    """Replies come from a list, one per request, or from a function that sees the conversation."""

    def __init__(self, script):
        super().__init__()
        self.script = script

    def chat(self, *, chat_ctx, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, **_):
        return _LLMStream(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)


class _LLMStream(llm.LLMStream):
    async def _run(self):
        script = self._llm.script
        for part in script(self._chat_ctx) if callable(script) else script.pop(0):
            delta = llm.ChoiceDelta(role="assistant", content=part) if isinstance(part, str) else llm.ChoiceDelta(role="assistant", tool_calls=[part])
            self._event_ch.send_nowait(llm.ChatChunk(id="fake", delta=delta))


class TimedSTT(stt.STT):
    """"Hears" fixed sentences at fixed times after real audio starts to arrive."""

    def __init__(self, lines):
        super().__init__(capabilities=stt.STTCapabilities(streaming=True, interim_results=False))
        self.lines = lines

    async def _recognize_impl(self, *_, **__):
        raise NotImplementedError

    def stream(self, *, language=NOT_GIVEN, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return _STTStream(stt=self, conn_options=conn_options)


class _STTStream(stt.RecognizeStream):
    async def _run(self):
        async def hear():
            waited = 0
            for at, text in self._stt.lines:
                await asyncio.sleep(at - waited)
                waited = at
                data = stt.SpeechData(language="hi", text=text, confidence=1)
                self._event_ch.send_nowait(stt.SpeechEvent(type=stt.SpeechEventType.START_OF_SPEECH))
                await asyncio.sleep(0.3)
                self._event_ch.send_nowait(stt.SpeechEvent(type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[data]))
                self._event_ch.send_nowait(stt.SpeechEvent(type=stt.SpeechEventType.END_OF_SPEECH, alternatives=[data]))

        task = None
        async for _ in self._input_ch:
            task = task or asyncio.create_task(hear())
        if task:
            task.cancel()


class ToneTTS(tts.TTS):
    """A quiet tone, about as long as the sentence would take to say."""

    def __init__(self):
        super().__init__(capabilities=tts.TTSCapabilities(streaming=False), sample_rate=24000, num_channels=1)

    def synthesize(self, text, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return _Tone(tts=self, input_text=text, conn_options=conn_options)


class _Tone(tts.ChunkedStream):
    async def _run(self, output_emitter):
        output_emitter.initialize(request_id="tone", sample_rate=24000, num_channels=1, mime_type="audio/pcm")
        samples = int(24000 * min(0.03 * len(self._input_text), 2))
        output_emitter.push(b"".join(struct.pack("<h", int(2000 * math.sin(i / 12))) for i in range(samples)))
        output_emitter.flush()
