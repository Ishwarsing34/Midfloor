"""Make one tiny request with a visitor's key. Provider messages are never passed on,
because some of them repeat part of the key.

The provider SDKs load on first use: together they add many seconds to a cold start."""
import asyncio
import logging

from .config import settings

log = logging.getLogger("midfloor.keys")

MESSAGES = {
    "ok": "The key works.",
    "invalid": "The provider rejected this key. Check that you copied all of it.",
    "no_credit": "The key is valid, but it has no credit left or has hit its limit.",
    "no_access": "The key is valid, but it cannot use this model.",
    "unreachable": "The provider did not answer. Try again in a moment.",
}


async def _anthropic(key: str, model: str) -> None:
    import anthropic

    async with anthropic.AsyncAnthropic(api_key=key, max_retries=0) as client:
        await client.messages.create(model=model, max_tokens=16, messages=[{"role": "user", "content": "Say ok"}])


async def _openai(key: str, model: str, url: str | None = None) -> None:
    import openai

    async with openai.AsyncOpenAI(api_key=key, base_url=url, max_retries=0) as client:
        await client.chat.completions.create(model=model, max_completion_tokens=16, messages=[{"role": "user", "content": "Say ok"}])


async def _groq(key: str, model: str) -> None:
    await _openai(key, model, "https://api.groq.com/openai/v1")


async def _google(key: str, model: str) -> None:
    from google import genai

    client = genai.Client(api_key=key)
    await client.aio.models.generate_content(model=model, contents="Say ok")


def _from_status(status: int | None, text: str) -> str:
    if status == 401 or "api key not valid" in text or "api_key_invalid" in text:
        return "invalid"
    if status in (402, 429) or "credit balance" in text or "quota" in text:
        return "no_credit"
    if status in (403, 404):
        return "no_access"
    # A 400 about a cut-off reply still proves that the key and the model work.
    if status == 400 and "max_tokens" in text:
        return "ok"
    return "unreachable"


async def check_key(provider: str, key: str) -> str:
    call = {"anthropic": _anthropic, "openai": _openai, "google": _google, "groq": _groq}[provider]
    status = None
    try:
        await asyncio.wait_for(call(key, settings.model_for(provider)), 30)
        result = "ok"
    except (UnicodeError, ValueError):  # characters that a request header cannot hold
        result = "invalid"
    except Exception as e:
        # Anthropic and OpenAI name it status_code, Google names it code. Connection errors have neither.
        status = getattr(e, "status_code", None) or getattr(e, "code", None)
        status = status if isinstance(status, int) else None
        result = _from_status(status, str(e).lower()) if status else "unreachable"
    log.info("key check for %s: %s (status %s)", provider, result, status)
    return result
