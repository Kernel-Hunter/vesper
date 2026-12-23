"""Waiting for a limit to reset when no model can take over. Offline."""
import time
from email.utils import formatdate
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage
from test_fallback import ToolFake

from vesper import fallback
from vesper.coder import Limits, Session
from vesper.workspace import Workspace


class Limited(Exception):
    status_code = 429

    def __init__(self, text="Rate limit reached", headers=None, body=None):
        super().__init__(text)
        self.response, self.body = SimpleNamespace(headers=headers or {}, status_code=429), body


@pytest.mark.parametrize("text,seconds", [
    ("Rate limit reached for model `x` on tokens per minute (TPM). Please try again in 7.66s.", 7.66),
    ("on tokens per day (TPD): Limit 100000. Please try again in 1h2m59.5s. Need more tokens?", 3779.5),
    ("Please retry in 36.2s.", 36.2), ("{'retryDelay': '36s'}", 36), ("try again in 340ms", 0.34), ("Try again in 5 minutes", 300),
    ("Usage limit reached. Resets in 2 hours and 5 minutes", 7500), ("try again in 1 day", 86400),
    ("limit: 0, model: gemini-3-pro. Please retry in 36s", None), ("GenerateRequestsPerDay exceeded, retry in 36s", None),
    ("Too many requests, try again later", None), ("try again in a moment", None), ("in 5 minutes", None),
])
def test_the_wait_is_read_from_the_error(text, seconds):
    assert fallback.resets_in(Limited(text)) == (pytest.approx(seconds) if seconds else None)


def test_the_wait_is_read_from_headers():
    assert fallback.resets_in(Limited(headers={"retry-after": "30"})) == 30
    assert fallback.resets_in(Limited(headers={"retry-after": "30", "retry-after-ms": "1500"})) == 1.5
    assert 100 < fallback.resets_in(Limited(headers={"retry-after": formatdate(time.time() + 120, usegmt=True)})) < 121
    for bad in ("soon", "", "-5", "1.2.3"):
        assert fallback.resets_in(Limited(headers={"retry-after": bad})) is None
    at = int(time.time() + 300)
    body = {"error": {"metadata": {"headers": {"X-RateLimit-Reset": f"{at}000"}}}}
    assert 290 < fallback.resets_in(Limited(body=body)) <= 300
    assert fallback.resets_in(ValueError("x")) is None


def test_how_long_in_words():
    assert [fallback.in_words(s) for s in (0.2, 40, 100, 720, 7500, 7200)] == ["1 second", "40 seconds", "2 minutes", "12 minutes", "2 h 5 min", "2 h"]


class Model(ToolFake):
    fails: int = 1
    text: str = "Please try again in 5m0s."

    def _generate(self, *a, **k):
        self._fail()
        return super()._generate(*a, **k)

    def _stream(self, *a, **k):
        self._fail()
        yield from super()._stream(*a, **k)

    def _fail(self):
        if self.fails:
            self.fails -= 1
            raise Limited("Rate limit reached. " + self.text)


@pytest.fixture
def waits(monkeypatch):
    seen = []
    monkeypatch.setattr(fallback, "pause", lambda seconds, stopped: seen.append(seconds) or not stopped())
    return seen


def turn(tmp_path, llm, chain=None, **limits):
    s = Session(llm, Workspace(tmp_path, mode="yolo"), None, provider="groq", model="m")
    if chain is not None:
        s.switcher = fallback.Switcher([{"provider": p, "model": m, "label": p} for p, m in chain])
    if limits:
        s.limits = Limits(**limits)
    return s


def answer():
    return iter([AIMessage("The answer.")])


@pytest.mark.parametrize("chain", [None, [("groq", "m")]])
def test_the_turn_goes_on_after_the_limit(tmp_path, waits, chain):
    s = turn(tmp_path, Model(messages=answer(), fails=2), chain)
    s._use_model = lambda entry, key_index=None: pytest.fail("same model: nothing to switch")
    notes = [d["text"] for k, d in s.ask("go") if k == "notice"]
    assert s.history[-1].content == "The answer." and len(notes) == 2 and "5 min" in notes[0] or "6 min" in notes[0]
    assert len(waits) == 2 and 300 < waits[0] < waits[1] < 310 and "no other model" not in str(notes)


def test_another_model_comes_first_and_the_soonest_reset_is_waited_for(tmp_path, waits):
    models = {"a": Model(messages=answer(), fails=1, text="Please try again in 60s."), "b": Model(messages=answer(), fails=9, text="try again in 2h")}
    s = turn(tmp_path, Model(messages=answer(), fails=9, text="try again in 1h"), [("groq", "m"), ("google", "a"), ("openrouter", "b")])

    def use(entry, key_index=None):
        s._llm, s._agent, s.provider, s.model = models[entry["model"]], None, entry["provider"], entry["model"]
        return True
    s._use_model = use
    events = list(s.ask("go"))
    assert s.history[-1].content == "The answer." and s.model == "a" and len(waits) == 1 and 60 < waits[0] < 65
    assert [d["model"] for k, d in events if k == "model"] == ["a", "b", "a"]


@pytest.mark.parametrize("setup", ["unknown", "too long", "time limit", "bad key"])
def test_it_does_not_wait_without_reason(tmp_path, waits, setup):
    text = {"unknown": "Slow down.", "bad key": "invalid api key, try again in 5s"}.get(setup, "try again in 1h")
    s = turn(tmp_path, Model(messages=answer(), fails=9, text=text), [("groq", "m")], **({"seconds": 60} if setup == "time limit" else {}))
    s.max_wait_s = 600 if setup == "too long" else s.max_wait_s
    if setup == "bad key":
        Limited.status_code = 401
    try:
        with pytest.raises(Limited):
            list(s.ask("go"))
    finally:
        Limited.status_code = 429
    assert not waits


@pytest.mark.parametrize("text", ["maximum context length is 8192 tokens", "Connection error."])
def test_another_error_is_not_answered_with_an_old_limit(tmp_path, waits, text):
    class Broken(ToolFake):
        def _generate(self, *a, **k):
            raise ConnectionError(text)

        def _stream(self, *a, **k):
            raise ConnectionError(text)
            yield
    s = turn(tmp_path, Broken(messages=answer()), [("groq", "m")])
    s.switcher.mark("google", "a", "rate", 3600)
    s.retry_waits = ()
    assert s._switch_after(ConnectionError(text)) is False and not waits


def test_all_waits_of_a_turn_together_have_an_end(tmp_path, waits):
    s = turn(tmp_path, Model(messages=answer(), fails=99, text="try again in 2h"))
    with pytest.raises(Limited):
        list(s.ask("go"))
    assert len(waits) == 2 and sum(waits) < s.max_wait_s


def test_stop_ends_the_wait_at_once(tmp_path):
    s = turn(tmp_path, Model(messages=answer(), fails=9))
    began, told = time.monotonic(), []
    for kind, data in s.ask("go"):
        if kind == "notice":
            told.append(data["text"])
            s.workspace.cancel()
    assert told and time.monotonic() - began < 5
