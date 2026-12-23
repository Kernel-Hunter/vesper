"""A hosted model that takes the request and never answers: another one takes over. Offline."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from langchain_core.messages import AIMessage
from test_fallback import ToolFake

from vesper import fallback, providers as prov, subagents
from vesper.coder import Session
from vesper.workspace import Workspace


@pytest.fixture
def quiet():
    """A server that accepts a request and says nothing."""
    calls, done = [], threading.Event()

    class Quiet(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["content-length"]))
            calls.append(self.path)
            done.wait(20)

        def log_message(self, *a):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1", calls
    done.set()
    server.shutdown()
    server.server_close()


def test_the_next_model_takes_over_after_one_silent_try(tmp_path, monkeypatch, quiet):
    url, calls = quiet
    monkeypatch.setattr(prov, "SILENCE_S", 0.5)
    monkeypatch.setattr(prov, "_base_url", lambda p: url)
    monkeypatch.setenv("NVIDIA_API_KEY", "not-a-key")
    s = Session(prov.get_llm("nvidia", "m"), Workspace(tmp_path, mode="yolo"), None, provider="nvidia", model="m")
    backup = ToolFake(messages=iter([AIMessage("From the other one.")]))
    monkeypatch.setattr(prov, "get_llm", lambda *a, **k: backup)
    s.switcher = fallback.Switcher([{"provider": p, "model": m, "label": p} for p, m in (("nvidia", "m"), ("groq", "g"))])
    notes = [d for k, d in s.ask("hi") if k == "notice"]
    assert s.history[-1].content == "From the other one." and len(calls) == 1  # asked once, not three times
    assert len(notes) == 1 and "nvidia/m did not answer, so Vesper switched to groq g" in notes[0]["text"] and notes[0]["about"] == "model"


def test_without_another_model_the_same_one_is_asked_again(tmp_path, monkeypatch, quiet):
    url, calls = quiet
    monkeypatch.setattr(prov, "SILENCE_S", 0.3)
    monkeypatch.setattr(prov, "_base_url", lambda p: url)
    monkeypatch.setattr(fallback, "WAITS", (0, 0))
    monkeypatch.setenv("NVIDIA_API_KEY", "not-a-key")
    s = Session(prov.get_llm("nvidia", "m"), Workspace(tmp_path, mode="yolo"), None, provider="nvidia", model="m")
    s.switcher = fallback.Switcher([{"provider": "nvidia", "model": "m", "label": "n"}])
    notes = []
    with pytest.raises(Exception, match="(?i)timed? ?out"):
        for kind, data in s.ask("hi"):
            if kind == "notice":
                notes.append(data["text"])
    assert len(calls) == 3 and len(notes) == 2 and all("The model did not answer. Trying again" in n for n in notes)


def test_after_stop_no_other_model_is_asked(tmp_path, monkeypatch, quiet):
    url, calls = quiet
    monkeypatch.setattr(prov, "SILENCE_S", 0.6)
    monkeypatch.setattr(prov, "_base_url", lambda p: url)
    monkeypatch.setenv("NVIDIA_API_KEY", "not-a-key")
    s = Session(prov.get_llm("nvidia", "m"), Workspace(tmp_path, mode="yolo"), None, provider="nvidia", model="m")
    asked = []
    monkeypatch.setattr(prov, "get_llm", lambda *a, **k: asked.append(a) or ToolFake(messages=iter([AIMessage("x")])))
    s.switcher = fallback.Switcher([{"provider": p, "model": m, "label": p} for p, m in (("nvidia", "m"), ("groq", "g"))])
    threading.Timer(0.2, s.workspace.cancel).start()
    kinds = [k for k, _ in s.ask("hi")]
    assert not asked and len(calls) == 1 and "notice" not in kinds and (s.provider, s.model) == ("nvidia", "m")


@pytest.fixture
def slow_words():
    """Refuses the first request with a rate limit, then streams a word every 0.2 s."""
    bodies = []

    class Slow(BaseHTTPRequestHandler):
        def do_POST(self):
            bodies.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            if len(bodies) == 1:
                self.send_response(429)
                self.end_headers()
                self.wfile.write(b'{"error": {"message": "Rate limit reached"}}')
                return
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            for word in ("one ", "two ", "three ", "four ", "five"):
                time.sleep(0.2)
                piece = {"id": "x", "object": "chat.completion.chunk", "created": 1, "model": "m",
                         "choices": [{"index": 0, "delta": {"role": "assistant", "content": word}, "finish_reason": None}]}
                self.wfile.write(f"data: {json.dumps(piece)}\n\n".encode())
                self.wfile.flush()
            if bodies[-1].get("stream_options", {}).get("include_usage"):
                counts = {"id": "x", "object": "chat.completion.chunk", "created": 1, "model": "m", "choices": [],
                          "usage": {"prompt_tokens": 700, "completion_tokens": 5, "total_tokens": 705}}
                self.wfile.write(f"data: {json.dumps(counts)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

        def log_message(self, *a):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1", bodies
    server.shutdown()
    server.server_close()


def test_a_helper_may_take_longer_than_the_silence_and_waits_out_a_rate_limit(tmp_path, monkeypatch, slow_words):
    url, bodies = slow_words
    monkeypatch.setattr(prov, "SILENCE_S", 0.7)  # the whole answer takes 1 s
    monkeypatch.setattr(prov, "_base_url", lambda p: url)
    monkeypatch.setattr(fallback, "WAITS", (0, 0))
    monkeypatch.setenv("NVIDIA_API_KEY", "not-a-key")
    s = Session(prov.get_llm("nvidia", "m"), Workspace(tmp_path, mode="yolo"), None, provider="nvidia", model="m")
    assert "one two three four five" in subagents.run(s, "count", 1)
    assert len(bodies) == 2 and bodies[-1]["stream"] is True
    assert s._helper_tokens["input"] == 700  # the provider's own count, also when streamed


def test_a_provider_that_refuses_to_count_is_asked_without(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "not-a-key")
    llm = prov.get_llm("nvidia", "m")
    said = Exception("422: [{'type': 'extra_forbidden', 'loc': ['body', 'stream_options'], 'msg': 'Extra inputs are not permitted'}]")
    assert llm.stream_usage is True and prov.adapt(llm, said).stream_usage is None


def test_stop_cuts_the_answer_the_model_is_writing(tmp_path, monkeypatch, caplog):
    """The provider sees the connection close; nothing goes on writing, and being paid for, unseen."""
    sent, gone = [], threading.Event()

    class Endless(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["content-length"]))
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            try:
                for i in range(400):
                    piece = {"id": "x", "object": "chat.completion.chunk", "created": 1, "model": "m",
                             "choices": [{"index": 0, "delta": {"role": "assistant", "content": f"w{i} "}, "finish_reason": None}]}
                    self.wfile.write(f"data: {json.dumps(piece)}\n\n".encode())
                    self.wfile.flush()
                    sent.append(i)
                    time.sleep(0.02)
            except OSError:
                gone.set()

        def log_message(self, *a):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Endless)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(prov, "_base_url", lambda p: f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("NVIDIA_API_KEY", "not-a-key")
    s = Session(prov.get_llm("nvidia", "m"), Workspace(tmp_path, mode="yolo"), None, provider="nvidia", model="m")
    try:
        began, events = time.monotonic(), []
        for kind, data in s.ask("count"):
            events.append(kind)
            if kind == "token" and "w5" in data["text"]:
                s.workspace.cancel()
        assert time.monotonic() - began < 5 and events[-1] == "done" and "title" not in events
        assert gone.wait(5) and len(sent) < 300
        assert s.history[-1].content.startswith("w0 w1") and s.history[-1].content.endswith("[stopped]")
        s.workspace.stopped = False
        helper = threading.Timer(0.3, s.workspace.cancel)
        helper.start()
        began = time.monotonic()
        assert subagents.run(s, "count", 1) == "Error: the user stopped this request."
        assert time.monotonic() - began < 5
        assert not caplog.records  # and no line of the library's about it in the terminal
    finally:
        server.shutdown()
        server.server_close()


def test_what_counts_as_silence():
    def caused(name, cause):
        exc = type(name, (Exception,), {})("Request timed out.")
        exc.__cause__ = cause
        return exc
    assert fallback.silent(caused("APITimeoutError", httpx.ReadTimeout("x"))) and fallback.silent(httpx.ReadTimeout("x"))
    assert not fallback.silent(caused("APITimeoutError", httpx.ConnectTimeout("x"))) and not fallback.silent(ConnectionError("x"))


def test_how_long_each_kind_of_model_may_be_quiet(monkeypatch):
    for name in ("NVIDIA_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "not-a-key")
    assert prov.get_llm("nvidia", "m").request_timeout[1] == prov.SILENCE_S and prov.get_llm("nvidia", "m", thinking="high").request_timeout[1] == 300
    assert prov.get_llm("openai", "m").request_timeout[1] == 300 and prov.get_llm("lmstudio", "m").request_timeout is None
    assert prov.get_llm("anthropic", "claude-x").default_request_timeout == 300
