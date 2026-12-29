"""Builds the listening, thinking and speaking parts from settings.

Optional providers load only when chosen, because every call starts a new process.
"""
import os
import socket

from livekit.agents import llm, tts
from livekit.plugins import deepgram

if os.environ.get("FORCE_IPV4", "").lower() == "true":
    # On a network with broken IPv6, new connections to the speech and AI services stall for seconds.
    _lookup = socket.getaddrinfo
    socket.getaddrinfo = lambda host, port, family=0, *a, **k: _lookup(host, port, family or socket.AF_INET, *a, **k)

# provider: (key setting, model setting, model used when that is empty)
PROVIDERS = {
    "google": ("GOOGLE_API_KEY", "GEMINI_MODEL", "gemini-3.1-flash-lite"),
    "groq": ("GROQ_API_KEY", "GROQ_MODEL", "openai/gpt-oss-120b"),
    "anthropic": ("ANTHROPIC_API_KEY", "CLAUDE_MODEL", "claude-haiku-5-5"),
    "openai": ("OPENAI_API_KEY", "OPENAI_MODEL", "gpt-5.4-mini"),
}


def project_provider() -> str:
    name = os.environ.get("LLM_PROVIDER") or "google"
    if name not in PROVIDERS:
        raise SystemExit(f"LLM_PROVIDER must be one of {', '.join(PROVIDERS)}.")
    return name


class Signatures(dict):
    """Gemini signs each tool call and refuses a history with unsigned ones, such as those made by the
    model that failed before it. This is Google's documented stand-in for a missing signature."""

    def __bool__(self) -> bool:
        return True

    def get(self, call_id, default=None):
        return super().get(call_id, b"skip_thought_signature_validator")


def make_llm(provider: str, model: str, key: str) -> llm.LLM:
    if provider == "anthropic":
        from livekit.plugins import anthropic

        # Low effort keeps the pause short. The limit also covers the model's thinking.
        return anthropic.LLM(model=model, api_key=key, effort="low", max_tokens=2048, caching="ephemeral")
    if provider == "google":
        from livekit.plugins import google

        made = google.LLM(model=model, api_key=key)
        made._thought_signatures = Signatures()
        return made
    if provider == "openai":
        from livekit.plugins import openai

        return openai.LLM(model=model, api_key=key)
    if provider == "groq":  # speaks OpenAI's format at its own address
        from livekit.plugins import openai

        return openai.LLM(model=model, api_key=key, base_url="https://api.groq.com/openai/v1", reasoning_effort="low", _strict_tool_schema=False)
    raise ValueError(provider)


def provider_llms(name: str) -> list[llm.LLM]:
    """A provider's model from settings. The free ones get a second model: each has its own limit."""
    if name not in PROVIDERS:
        return []
    key, setting, default = PROVIDERS[name]
    if not (secret := (os.environ.get(key) or "").strip()):
        return []
    chosen = [os.environ.get(setting) or default]
    if name == "google":
        chosen.append(os.environ.get("GEMINI_BACKUP_MODEL") or "gemini-3.5-flash-lite")
    elif name == "groq":
        chosen.append(os.environ.get("GROQ_BACKUP_MODEL") or "openai/gpt-oss-20b")
    return [make_llm(name, model, secret) for model in dict.fromkeys(chosen)]


def chain(models: list[llm.LLM]) -> llm.LLM:
    """Moves to the next model on an error, a used-up free plan, or 2 s without a first word."""
    if len(models) == 1:
        return models[0]
    return llm.FallbackAdapter(models, attempt_timeout=8, first_token_timeout=2, sticky=True)


def call_llm(setup: dict) -> llm.LLM:
    """The visitor's model first, if they brought a key, then the project's own, then its backup."""
    mine = project_provider()
    first, *others = provider_llms(mine)
    backup = os.environ.get("LLM_BACKUP") or ""
    # The backup goes ahead of Gemini's second model, because it answers faster.
    models = [first, *(provider_llms(backup) if backup != mine else []), *others]
    if setup.get("key"):
        models.insert(0, make_llm(setup["provider"], setup["model"], setup["key"]))
    return chain(models)


def make_stt(buildings: list[dict]) -> deepgram.STTv2:
    return deepgram.STTv2(
        model="flux-general-multi", language_hint=["hi", "en"], audio_chunk_duration_ms=80,
        eot_threshold=0.6, eot_timeout_ms=2000, keyterm=["lift", "लिफ्ट", "resolved", *(b["name"] for b in buildings)],
    )


def voice_provider() -> str:
    return os.environ.get("TTS_PROVIDER") or "sarvam"


def make_tts() -> tts.TTS:
    """Sarvam's Ritu speaks Hindi and English in one steady female voice. Deepgram steps in if Sarvam fails."""
    backup = deepgram.TTSv2(model=os.environ.get("DEEPGRAM_VOICE") or "flux-divya-hi")
    if voice_provider() == "deepgram":
        return backup
    from livekit.plugins import sarvam

    # The smallest buffer: she starts speaking after 30 letters instead of 50.
    ritu = sarvam.TTS(target_language_code="hi-IN", model="bulbul:v3", speaker=os.environ.get("SARVAM_VOICE") or "ritu", min_buffer_size=30)
    return tts.FallbackAdapter([ritu, backup], max_retry_per_tts=0)


def speak(voice: tts.TTS, language: str | None) -> None:
    """Use the accent of the caller's language from the next sentence on."""
    for one in getattr(voice, "_tts_instances", [voice]):
        if type(one).__module__.startswith("livekit.plugins.sarvam"):
            one.update_options(target_language_code="en-IN" if language == "en" else "hi-IN")
