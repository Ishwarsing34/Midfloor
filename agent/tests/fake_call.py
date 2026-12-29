"""Swaps the AI services for scripted ones inside each call's process."""
from livekit import rtc

import models
from fakes import ScriptedLLM, TimedSTT, ToneTTS, call, say

LINES = [(4, "do log andar hain"), (10, "Lotus Tower, lift number one")]


def think(chat_ctx):
    last = chat_ctx.items[-1]
    if last.type == "function_call_output":
        return say("ठीक है, मैंने save कर लिया.")
    heard = next((i.text_content for i in reversed(chat_ctx.items) if i.type == "message" and i.role == "user"), "") or ""
    if "Lotus" in heard:
        return call("set_location", building="Lotus Tower", lift="1")
    if "andar" in heard:
        return say("घबराइए मत.") + call("report_trapped", people=2)
    return say("जी?")


def prewarm(_process):
    """Each process starts by importing this module, so the swap happens here."""
    models.call_llm = lambda setup: ScriptedLLM(think)
    models.make_stt = lambda buildings: TimedSTT(LINES)
    models.make_tts = ToneTTS
    rtc.AudioResampler(48000, 24000)
