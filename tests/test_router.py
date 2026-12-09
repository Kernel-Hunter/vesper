"""Per-request routing: hard work goes to the strongest model, quick asks to a fast one."""

import pytest

from vesper import fallback, router
from vesper import providers as prov


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setattr(prov, "keys", lambda p: [] if p.id == "anthropic" else ["k"])


def test_difficulty():
    assert router.difficulty("hi") == "light"
    assert router.difficulty("what does this flag do?") == "light"
    assert router.difficulty("refactor the auth module and add tests for it") == "heavy"
    assert router.difficulty("there is a traceback when I run it:\n```\nKeyError\n```") == "heavy"
    assert router.difficulty("x" * 900) == "heavy"
    assert router.difficulty("change the button colour to blue in the header component") == "normal"


CHAIN = [
    {"provider": "openrouter", "model": "meta-llama/llama-3.3-70b-instruct:free", "label": "OpenRouter", "why": "your model"},
    {"provider": "google", "model": "gemini-4-hydrogen", "label": "Google", "why": "paid"},
    {"provider": "google", "model": "gemini-3.5-flash-lite", "label": "Google", "free": True, "why": "free"},
]


def test_heavy_goes_to_the_strongest_usable_model():
    sw = fallback.Switcher(CHAIN, routing=True)
    best, level = router.pick("debug this crash in the parser", sw)
    assert level == "heavy" and best["model"] == "gemini-4-hydrogen"
    sw.mark("google", "gemini-4-hydrogen", "rate")  # waiting out a limit: skipped
    assert router.pick("debug this crash in the parser", sw)[0]["model"] != "gemini-4-hydrogen"


def test_light_uses_the_small_model_then_a_fast_free_one():
    sw = fallback.Switcher(CHAIN, routing=True)
    assert router.pick("hi", sw, small={"provider": "groq", "model": "llama-3.1-8b-instant"})[0]["model"] == "llama-3.1-8b-instant"
    assert router.pick("hi", sw)[0]["model"] == "gemini-3.5-flash-lite"


def test_normal_keeps_your_model_and_local_models_stay():
    sw = fallback.Switcher(CHAIN, routing=True)
    assert router.pick("change the button colour to blue in the header component", sw) == (None, "normal")
    local = [{"provider": "ollama", "model": "qwen3:8b", "label": "Ollama"}] + CHAIN[1:]
    assert router.pick("refactor everything", fallback.Switcher(local, routing=True))[0]["model"] == "qwen3:8b"


def test_models_without_a_key_are_never_picked():
    chain = CHAIN[:1] + [{"provider": "anthropic", "model": "claude-opus-5-5", "label": "Anthropic"}]
    sw = fallback.Switcher(chain, routing=True)
    assert router.pick("refactor the parser", sw)[0] == CHAIN[0]
    assert router.pick("hi", sw, small={"provider": "anthropic", "model": "claude-haiku-5-5"})[0] == CHAIN[0]
