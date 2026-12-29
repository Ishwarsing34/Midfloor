import pytest

import models


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    monkeypatch.delenv("GEMINI_BACKUP_MODEL", raising=False)
    for key, model, _ in models.PROVIDERS.values():
        monkeypatch.delenv(key, raising=False)
        monkeypatch.delenv(model, raising=False)
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.setenv("LLM_BACKUP", "groq")


def names(monkeypatch, setup=None):
    made = []
    monkeypatch.setattr(models, "make_llm", lambda provider, model, key: made.append((provider, model)) or provider)
    monkeypatch.setattr(models.llm, "FallbackAdapter", lambda chain, **_: chain)
    chain = models.call_llm(setup or {})
    return chain, made


def test_gemini_is_the_default_with_a_second_model_behind_it(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "k")
    assert names(monkeypatch) == (["google", "google"], [("google", "gemini-3.1-flash-lite"), ("google", "gemini-3.5-flash-lite")])


def test_groq_stands_behind_gemini_when_it_has_a_key(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "k")
    monkeypatch.setenv("GROQ_API_KEY", "k")
    assert names(monkeypatch)[0] == ["google", "groq", "groq", "google"]


def test_a_paid_key_is_never_used_unless_chosen(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "k")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert names(monkeypatch)[0] == ["google", "google"]
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    assert names(monkeypatch)[0] == "anthropic"


def test_visitor_model_goes_first(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "k")
    assert names(monkeypatch, {"key": "v", "provider": "openai", "model": "m"})[0] == ["openai", "google", "google"]


@pytest.mark.parametrize("provider", models.PROVIDERS)
def test_every_provider_can_be_built(provider):
    assert models.make_llm(provider, models.PROVIDERS[provider][2], "not-a-real-key")
