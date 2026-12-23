"""Automatic switching: a model that runs out of credits hands the turn to the next one."""

import time

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from vesper import fallback
from vesper import providers as prov
from vesper.coder import Session
from vesper.store import Store
from vesper.workspace import Workspace


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status_code = status


class ToolFake(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


class OutOfCredits(ToolFake):
    def _generate(self, *args, **kwargs):
        raise ApiError(402, "Insufficient credits. Add more using https://openrouter.ai/credits")

    def _stream(self, *args, **kwargs):
        raise ApiError(402, "Insufficient credits. Add more using https://openrouter.ai/credits")


def test_classify_knows_credit_rate_key_and_missing_model_errors():
    assert fallback.classify(ApiError(402, "Insufficient credits")) == "credits"
    assert fallback.classify(ApiError(429, "You exceeded your current quota (insufficient_quota)")) == "credits"
    assert fallback.classify(ApiError(400, "Your credit balance is too low to access the Anthropic API")) == "credits"
    assert fallback.classify(ApiError(403, "Budget limit exceeded")) == "credits"
    assert fallback.classify(Exception("Make a single top-up of $5 or more (billing_error)")) == "credits"
    assert fallback.classify(ApiError(429, "Rate limit reached for model llama-3.3-70b (rate_limit_exceeded)")) == "rate"
    groq = ("Rate limit reached for model `qwen/qwen3.8-27b` on tokens per minute. Please try again in 7.5s. "
            "Need more tokens? Upgrade to Dev Tier today at https://console.groq.com/settings/billing")
    assert fallback.classify(ApiError(429, groq)) == "rate"  # a few seconds, not hours
    assert fallback.classify(ApiError(429, "RESOURCE_EXHAUSTED")) == "rate"
    assert fallback.classify(ApiError(401, "Incorrect API key provided")) == "auth"
    assert fallback.classify(ApiError(404, "The model `x` does not exist")) == "gone"
    assert fallback.classify(ApiError(400, "maximum context length is 8192 tokens")) is None
    assert fallback.classify(ApiError(400, "messages: field required")) is None
    assert fallback.classify(ConnectionError("network down")) is None


def test_switcher_skips_failed_models_until_their_wait_ends(monkeypatch):
    chain = [{"provider": "a", "model": "1"}, {"provider": "b", "model": "2"}, {"provider": "c", "model": "3"}]
    sw = fallback.Switcher(lambda: chain)
    assert sw.preferred() is None  # nothing failed: stay on the current model
    sw.mark("a", "1", "credits")
    assert sw.next_after("a", "1")["model"] == "2"
    sw.mark("b", "2", "rate")
    assert sw.next_after("b", "2")["model"] == "3"
    assert sw.preferred()["model"] == "3"
    now = time.time()
    monkeypatch.setattr(fallback.time, "time", lambda: now + fallback.RATE_COOLDOWN_S + 1)
    assert sw.preferred()["model"] == "2"  # the rate limit is over, the credits are not
    monkeypatch.setattr(fallback.time, "time", lambda: now + fallback.CREDIT_COOLDOWN_S + 1)
    assert sw.preferred()["model"] == "1"


def test_ranking_puts_stronger_families_first():
    ids = ["meta-llama/llama-3.3-70b-instruct:free", "moonshotai/kimi-k2:free", "openai/gpt-oss-120b:free",
           "google/gemma-3-27b-it:free", "gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]
    ranked = sorted(ids, key=fallback.rank)
    assert ranked == ["gemini-4-hydrogen", "gemini-3.8-flash", "moonshotai/kimi-k2:free", "openai/gpt-oss-120b:free",
                      "gemini-3.5-flash-lite", "meta-llama/llama-3.3-70b-instruct:free", "google/gemma-3-27b-it:free"]


def test_a_turn_switches_models_and_keeps_going(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    proj.mkdir()
    store = Store(tmp_path / "db" / "v.db")
    s = Session(OutOfCredits(messages=iter([])), Workspace(proj, mode="yolo"), store, provider="openrouter", model="paid-model")
    backup = ToolFake(disable_streaming=True, messages=iter([AIMessage("Finished on the free model.")]))
    monkeypatch.setattr(prov, "get_llm", lambda provider=None, model=None, **kw: backup)
    s.switcher = fallback.Switcher([{"provider": "openrouter", "model": "paid-model", "label": "OpenRouter"},
                                    {"provider": "groq", "model": "free-model", "label": "Groq"}])
    events = list(s.ask("fix the bug"))
    texts = [d.get("text", "") for k, d in events if k == "notice"]
    assert any("switched to Groq free-model" in t for t in texts)
    assert ("model", {"provider": "groq", "model": "free-model", "why": "limit"}) in events
    assert any(k == "done" for k, _ in events) and not any(k == "error" for k, _ in events)
    assert (s.provider, s.model) == ("groq", "free-model")
    assert store.get_session(s.id)["model"] == "free-model"
    assert "Finished on the free model." in [m.content for m in store.load_messages(s.id)][-1]
    store.close()


def test_without_switching_the_error_still_stops_the_turn(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    store = Store(tmp_path / "db" / "v.db")
    s = Session(OutOfCredits(messages=iter([])), Workspace(proj, mode="yolo"), store, provider="openrouter", model="m")
    try:
        list(s.ask("fix it"))
        raised = False
    except ApiError:
        raised = True
    assert raised
    store.close()


def test_fallback_api_saves_the_setting_and_a_custom_order(client):
    r = client.get("/api/fallback")
    # On by default: work should not stop on a limit unless the user turned switching off.
    assert r.status_code == 200 and r.json()["enabled"] is True and r.json()["chain"] is None
    assert client.post("/api/fallback", json={"enabled": False}).json()["enabled"] is False
    assert client.post("/api/fallback", json={"enabled": True}).json()["enabled"] is True
    order = [{"provider": "groq", "model": "llama-3.3-70b-versatile"}, {"provider": "ollama", "model": "llama3.2"}]
    assert client.post("/api/fallback", json={"chain": order}).json()["chain"] == order
    assert client.post("/api/fallback", json={"chain": [{"provider": "nope", "model": "x"}]}).status_code == 400
    assert client.post("/api/fallback", json={"chain": None}).json()["chain"] is None
    assert client.get("/api/fallback").json()["enabled"] is True


class CannotChat(ToolFake):
    def _generate(self, *args, **kwargs):
        raise ApiError(400, "Error code: 400")

    def _stream(self, *args, **kwargs):
        raise ApiError(400, "Error code: 400")


def test_a_stand_in_that_fails_for_any_reason_hands_on_to_the_next(tmp_path, monkeypatch):
    """The real case: a rate limit moved the turn to a voice-only model, which refused with a 400."""
    proj = tmp_path / "proj"
    proj.mkdir()
    store = Store(tmp_path / "db" / "v.db")
    s = Session(OutOfCredits(messages=iter([])), Workspace(proj, mode="yolo"), store, provider="openrouter", model="paid")
    done = ToolFake(disable_streaming=True, messages=iter([AIMessage("Done on the third model.")]))
    models = {"broken": CannotChat(messages=iter([])), "good": done}
    monkeypatch.setattr(prov, "get_llm", lambda provider=None, model=None, **kw: models[model])
    s.switcher = fallback.Switcher([{"provider": "openrouter", "model": "paid", "label": "OpenRouter"},
                                    {"provider": "google", "model": "broken", "label": "Google"},
                                    {"provider": "groq", "model": "good", "label": "Groq"}])
    events = list(s.ask("fix the bug"))
    assert (s.provider, s.model) == ("groq", "good") and not any(k == "error" for k, _ in events)
    store.close()


def test_models_that_cannot_chat_stay_out_of_the_order(monkeypatch):
    for model in ("gemini-3.8-live", "lyria-3-pro-preview", "gemini-3.5-live-translate-preview", "gemini-3-pro-image"):
        assert fallback._skip(model)
    assert not fallback._skip("gemini-3-flash-preview")
    monkeypatch.setattr(fallback, "settings", lambda: {"enabled": True, "chain": [
        {"provider": "google", "model": "gemini-3.8-live"}, {"provider": "google", "model": "gemini-2.5-flash"}]})
    # The chosen model ("x") leads even when the saved order predates it; "live" stays out.
    assert [c["model"] for c in fallback.chain_for("google", "x")] == ["x", "gemini-2.5-flash"]
    assert [c["model"] for c in fallback.chain_for("google", "gemini-3.8-live")] == ["gemini-2.5-flash"]


def test_gemini_flash_counts_as_free_and_pro_does_not():
    models = [{"id": i, "free": False} for i in ("gemini-2.5-flash", "gemini-3-flash-preview", "gemini-flash-latest",
                                                 "gemma-4-31b-it", "gemini-3.1-pro-preview", "gemini-4-neon")]
    prov._mark_free_tier(prov.PROVIDERS["google"], models)
    assert [m["id"] for m in models if m["free"]] == ["gemini-2.5-flash", "gemini-3-flash-preview",
                                                     "gemini-flash-latest", "gemma-4-31b-it"]


def test_a_dropped_connection_does_not_walk_the_whole_order():
    assert fallback.offline(ConnectionError("Connection error.")) and fallback.offline(TimeoutError("timed out"))
    assert not fallback.offline(ApiError(400, "Error code: 400"))
    sw = fallback.Switcher([{"provider": "a", "model": "x"}])
    sw.mark("a", "x", "broken")
    assert sw.failed[("a", "x")] - time.time() <= fallback.RATE_COOLDOWN_S


class MidStream(Exception):
    """openai's APIError raised inside a stream: code is a string, the reason is in the body."""

    def __init__(self, code: str, body):
        super().__init__("Provider returned error")
        self.code, self.body = code, body


def test_classify_reads_string_codes_and_the_body():
    assert fallback.classify(MidStream("429", {"message": "Rate limit exceeded: try again later"})) == "rate"
    gemini = ApiError(400, "Error code: 400")
    gemini.body = [{"error": {"message": "Quota exceeded for metric generate_content_free_tier_requests"}}]
    assert fallback.classify(gemini) == "credits"


def test_a_dead_key_skips_every_model_on_it():
    chain = [{"provider": "openrouter", "model": m} for m in ("a:free", "b:free", "c:free")] + [
        {"provider": "groq", "model": "d"}]
    sw = fallback.Switcher(chain)
    sw.mark("openrouter", "a:free", "credits")  # free-models-per-day is per key
    assert sw.next_after("openrouter", "a:free")["provider"] == "groq"
    sw2 = fallback.Switcher(chain)
    sw2.mark("openrouter", "a:free", "rate")  # a rate limit is per model: the next one may work
    assert sw2.next_after("openrouter", "a:free")["model"] == "b:free"


class ServerDown(ToolFake):
    def _generate(self, *args, **kwargs):
        raise ConnectionError("Connection error.")

    def _stream(self, *args, **kwargs):
        raise ConnectionError("Connection error.")


def test_a_local_model_whose_server_is_down_hands_on(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    proj.mkdir()
    store = Store(tmp_path / "db" / "v.db")
    s = Session(ServerDown(messages=iter([])), Workspace(proj, mode="yolo"), store, provider="colibri", model="huihui-35b")
    done = ToolFake(disable_streaming=True, messages=iter([AIMessage("Done on the hosted model.")]))
    monkeypatch.setattr(prov, "get_llm", lambda provider=None, model=None, **kw: done)
    s.switcher = fallback.Switcher([{"provider": "colibri", "model": "huihui-35b", "label": "Colibri"},
                                    {"provider": "groq", "model": "good", "label": "Groq"}])
    events = list(s.ask("fix the bug"))
    assert (s.provider, s.model) == ("groq", "good") and not any(k == "error" for k, _ in events)
    store.close()


def test_a_hosted_model_offline_does_not_walk_the_order(tmp_path, monkeypatch):
    monkeypatch.setattr(fallback, "WAITS", (0.01,))
    proj = tmp_path / "proj"
    proj.mkdir()
    store = Store(tmp_path / "db" / "v.db")
    s = Session(ServerDown(messages=iter([])), Workspace(proj, mode="yolo"), store, provider="groq", model="m")
    s.switcher = fallback.Switcher([{"provider": "groq", "model": "m", "label": "Groq"},
                                    {"provider": "openrouter", "model": "n", "label": "OpenRouter"}])
    try:  # no network: every hosted model would fail alike, so the error stops the turn
        list(s.ask("fix the bug"))
        raised = False
    except ConnectionError:
        raised = True
    assert raised and (s.provider, s.model) == ("groq", "m")
    store.close()


def test_switching_is_on_unless_turned_off(monkeypatch):
    monkeypatch.setattr(fallback.onboarding, "load_config", lambda: {})
    assert fallback.settings()["enabled"] is True
    monkeypatch.setattr(fallback.onboarding, "load_config", lambda: {"fallback": {"enabled": False}})
    assert fallback.settings()["enabled"] is False


def test_several_keys_rotate_before_the_model_changes(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    monkeypatch.setenv("GROQ_API_KEY_2", "k2")
    monkeypatch.setattr(prov, "refresh_keys", lambda: None)
    assert prov.keys(prov.PROVIDERS["groq"]) == ["k1", "k2"]
    proj = tmp_path / "proj"
    proj.mkdir()
    store = Store(tmp_path / "db" / "v.db")
    s = Session(OutOfCredits(messages=iter([])), Workspace(proj, mode="yolo"), store, provider="groq", model="m")
    done = ToolFake(disable_streaming=True, messages=iter([AIMessage("Done on key 2.")]))
    used = []
    monkeypatch.setattr(prov, "get_llm", lambda provider=None, model=None, key_index=0, **kw: used.append(key_index) or done)
    s.switcher = fallback.Switcher([{"provider": "groq", "model": "m", "label": "Groq"},
                                    {"provider": "openrouter", "model": "other", "label": "OpenRouter"}])
    events = list(s.ask("fix the bug"))
    texts = [d.get("text", "") for k, d in events if k == "notice"]
    assert (s.provider, s.model, s.key_index) == ("groq", "m", 1) and used == [1]
    assert any("moved to key 2" in t for t in texts) and not any(k == "error" for k, _ in events)
    store.close()


def test_switching_off_keeps_the_error(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    store = Store(tmp_path / "db" / "v.db")
    s = Session(OutOfCredits(messages=iter([])), Workspace(proj, mode="yolo"), store, provider="openrouter", model="m")
    s.switcher = fallback.Switcher([{"provider": "openrouter", "model": "m"}, {"provider": "groq", "model": "n"}],
                                   switching=False, routing=True)
    try:
        list(s.ask("fix it"))
        raised = False
    except ApiError:
        raised = True
    assert raised
    store.close()


class OpenAIAPIError(Exception):
    """What a stream error looks like when the provider sends no usable status field."""


def test_a_status_that_only_appears_in_the_message_still_switches():
    assert fallback.classify(OpenAIAPIError("Error code: 503")) == "rate"
    assert fallback.classify(OpenAIAPIError("Error code: 429 - {'error': 'Too many requests'}")) == "rate"
    assert fallback.classify(OpenAIAPIError("Error code: 402")) == "credits"
    assert fallback.classify(OpenAIAPIError("Error code: 401")) == "auth"
    assert fallback.classify(OpenAIAPIError("Error code: 400 - messages: field required")) is None


def test_one_shot_mode_gets_the_fallback_order(tmp_path, monkeypatch):
    """`vesper "question"`, scheduled recipes and CI run through print_mode: a limit must not stop them."""
    from vesper import tui

    monkeypatch.setenv("VESPER_FAKE_LLM", "1")
    seen = []
    real_ask = Session.ask

    def spy(self, *a, **kw):
        seen.append(self.switcher)
        return real_ask(self, *a, **kw)

    monkeypatch.setattr(Session, "ask", spy)
    proj = tmp_path / "proj"
    proj.mkdir()
    tui.print_mode(proj, "say hi", {"provider": "groq", "model": "m"}, "yolo")
    assert seen and isinstance(seen[0], fallback.Switcher)


# ---------------------------------------------------------------- dropped connections
class Drops(ToolFake):
    """Fails `fails` times, in the middle of an answer, then answers."""
    fails: int = 1
    error: object = None

    def _stream(self, *args, **kwargs):
        from langchain_core.messages import AIMessageChunk
        from langchain_core.outputs import ChatGenerationChunk
        if self.fails > 0:
            self.fails -= 1
            yield ChatGenerationChunk(message=AIMessageChunk("Half an ans"))
            raise self.error or ConnectionError("peer closed connection without sending complete message body")
        yield ChatGenerationChunk(message=AIMessageChunk("The whole answer."))


def _turn(tmp_path, llm, provider="groq", **kw):
    (tmp_path / "p").mkdir(exist_ok=True)
    return Session(llm, Workspace(tmp_path / "p", mode="yolo"), None, provider=provider, model="m"), kw


def test_only_failures_that_pass_by_themselves_are_tried_again():
    again = [ConnectionError("Connection error."), TimeoutError("timed out"), ApiError(500, "x"), ApiError(502, "x"), ApiError(504, "x"),
             ApiError(529, "overloaded"), ApiError(503, "x"), RuntimeError("peer closed connection without sending complete message body"),
             RuntimeError("incomplete chunked read"), OSError("[Errno 54] Connection reset by peer")]
    never = [ApiError(400, "bad"), ApiError(401, "invalid api key"), ApiError(429, "rate limit"), ApiError(402, "credits"), ValueError("connection_id is required"),
             RuntimeError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"), ApiError(413, "prompt is too long"), KeyError("network")]
    assert all(map(fallback.passing, again)), [e for e in again if not fallback.passing(e)]
    assert not any(map(fallback.passing, never)), [e for e in never if fallback.passing(e)]


def test_a_dropped_answer_is_asked_for_again_and_the_user_is_told_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(fallback, "WAITS", (0.4, 0.01))
    s, _ = _turn(tmp_path, Drops(messages=iter([]), fails=2))
    told = began = None
    for kind, data in s.ask("go"):
        if kind == "notice" and told is None:
            told, began = data["text"], time.monotonic()
        last = time.monotonic()
    assert "connection" in told.lower() and last - began > 0.25  # said before the wait, not after it
    assert s.history[-1].content == "The whole answer."


def test_it_gives_up_after_the_last_wait(tmp_path, monkeypatch):
    monkeypatch.setattr(fallback, "WAITS", (0.01, 0.01))
    llm = Drops(messages=iter([]), fails=99)
    s, _ = _turn(tmp_path, llm)
    with pytest.raises(ConnectionError):
        list(s.ask("go"))
    assert llm.fails == 96


def test_stop_ends_the_wait_and_a_time_limit_is_told(tmp_path, monkeypatch):
    from vesper.coder import Limits
    monkeypatch.setattr(fallback, "WAITS", (30,))
    s, _ = _turn(tmp_path, Drops(messages=iter([]), fails=99))
    began = time.monotonic()
    for kind, _ in s.ask("go"):
        if kind == "notice":
            s.workspace.cancel()
    s.limits = Limits(None, 0.3, None)
    notes = [d for k, d in s.ask("go") if k == "notice"]
    assert time.monotonic() - began < 8 and notes[-1].get("limit") and "time limit" in notes[-1]["text"]


def test_text_of_a_dropped_try_is_taken_back(tmp_path, monkeypatch):
    monkeypatch.setattr(fallback, "WAITS", (0.01, 0.01, 0.01))
    s, _ = _turn(tmp_path, Drops(messages=iter([]), fails=2))
    text = ""
    for kind, data in s.ask("go"):
        text = text + data["text"] if kind == "token" else text.removesuffix(data["text"]) if kind == "retract" else text
    assert text == "The whole answer."
    s, _ = _turn(tmp_path, Drops(messages=iter([]), fails=99))
    with pytest.raises(ConnectionError):
        list(s.ask("go"))
    assert str(s.history).count("Half an ans") == 1


def test_the_half_answer_comes_back_when_no_later_try_gets_further(tmp_path, monkeypatch):
    class Once(Drops):
        def _stream(self, *args, **kwargs):
            if self.fails == 99:
                yield from super()._stream(*args, **kwargs)
            raise ConnectionError("Connection error.")

    monkeypatch.setattr(fallback, "WAITS", (0.01, 0.01))
    s, _ = _turn(tmp_path, Once(messages=iter([]), fails=99))
    text = ""
    with pytest.raises(ConnectionError):
        for kind, data in s.ask("go"):
            text = text + data["text"] if kind == "token" else text.removesuffix(data["text"]) if kind == "retract" else text
    assert text == "Half an ans" and "Half an ans" in s.history[-1].content


def test_a_local_server_is_not_waited_for(tmp_path):
    llm = Drops(messages=iter([]), fails=99, error=ConnectionError("Connection refused"))
    s, _ = _turn(tmp_path, llm, provider="ollama")
    with pytest.raises(ConnectionError):
        list(s.ask("go"))
    assert llm.fails == 98


def test_an_overloaded_model_is_tried_again_and_said_once(tmp_path, monkeypatch):
    monkeypatch.setattr(fallback, "WAITS", (0.01, 0.01, 0.01))
    s, _ = _turn(tmp_path, Drops(messages=iter([]), fails=3, error=ApiError(503, "overloaded")))
    s.switcher = fallback.Switcher([{"provider": "groq", "model": "m", "label": "Groq"}])
    notes = [d["text"] for k, d in s.ask("go") if k == "notice"]
    assert s.history[-1].content == "The whole answer." and sum("no other model" in n for n in notes) <= 1
