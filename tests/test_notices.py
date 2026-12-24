"""What the desktop app tells the user about: chats that wait for an answer, and answers that ended."""

import json
import threading
import time

import pytest
from langchain_core.messages import AIMessage
from test_reopen import Scripted, engine, idle, until, writes  # noqa: F401 - `engine` is the fixture


def ask(name: str, args: dict) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": f"c-{name}"}])


@pytest.fixture(autouse=True)
def soon(server, monkeypatch):
    monkeypatch.setattr(server, "NOTICE_WAIT_S", 0.3, raising=False)


class Listener:
    """Reads the notices the way the desktop app does, in its own thread."""

    def __init__(self, engine):  # noqa: F811
        self.seen, self.news, self.stream = [], threading.Condition(), engine.notices()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for item in self.stream:
            with self.news:
                self.seen.append(item)
                self.news.notify_all()

    def until(self, check, seconds=5):
        with self.news:
            assert self.news.wait_for(lambda: any(check(*i) for i in self.seen), seconds), [i for i in self.seen if i[0] != "ping"]
            return next(d for e, d in reversed(self.seen) if check(e, d))

    def finished(self):
        return [d for e, d in self.seen if e == "finished"]


def test_a_chat_that_waits_is_told_and_taken_back(engine, server, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server, "PING_S", 60)  # each change must wake the listener by itself
    engine.script(writes("n.txt"), AIMessage("**Written** as `n.txt`.\nMore."))
    listener = Listener(engine)
    assert listener.until(lambda e, d: e == "waiting")["chats"] == []  # the state now, at once
    stream, seen = engine.stream_answer("write it\nplease", "window-1"), []
    asked = until(stream, "approval", seen)
    session = next(d["id"] for e, d in seen if e == "session")
    chat = listener.until(lambda e, d: e == "waiting" and d["chats"])["chats"]
    assert chat == [{"ids": [asked["id"]], "session": session, "title": "write it please", "text": "Needs your OK to change n.txt"}]
    assert Listener(engine).until(lambda e, d: e == "waiting")["chats"] == chat  # a late reader gets it too
    count = len(listener.seen)
    engine.answer_approval(asked["id"], "yes")
    list(stream)
    assert idle(engine)
    done = listener.until(lambda e, d: e == "finished")
    assert [d["chats"] for e, d in listener.seen[count:] if e == "waiting"] == [[]]
    assert (done["session"], done["ok"], done["text"]) == (session, True, "Written as n.txt. More.")


def test_two_windows_on_one_chat_are_one_chat(engine):  # noqa: F811
    engine.script(writes("n.txt"), AIMessage("ok"))
    first, seen = engine.stream_answer("write it", "window-1"), []
    until(first, "approval", seen)
    second = engine.follow_answer("window-2", next(d["id"] for e, d in seen if e == "session"))
    until(second, "approval", [])
    assert len(engine.waiting()) == 1
    engine.stop_chat("window-2")
    assert engine.waiting() == []  # at once, although the model call may still return


def test_a_stopped_answer_is_no_news(engine):  # noqa: F811
    engine.script(writes("n.txt"), AIMessage("Second."))
    listener = Listener(engine)
    stream, seen = engine.stream_answer("write it", "c1"), []
    until(stream, "approval", seen)
    listener.until(lambda e, d: e == "waiting" and d["chats"])
    count = len(listener.seen)
    engine.stop_chat("c1")
    list(stream)
    assert idle(engine)
    time.sleep(0.5)  # longer than an answer needs to become news
    assert listener.finished() == []
    list(engine.stream_answer("again", "c1"))
    listener.until(lambda e, d: e == "finished")
    assert [d["text"] for d in listener.finished()] == ["Second."]
    assert ("waiting", {"chats": []}) in listener.seen[count:]


def test_an_answer_with_the_next_message_right_behind_it_is_no_news(engine):  # noqa: F811
    engine.script(AIMessage("First."), AIMessage("Second."))
    listener = Listener(engine)
    listener.until(lambda e, d: e == "waiting")
    list(engine.stream_answer("one", "c1"))
    assert idle(engine)
    list(engine.stream_answer("two", "c1"))  # what the user had queued
    listener.until(lambda e, d: e == "finished")
    assert [d["text"] for d in listener.finished()] == ["Second."]


def test_an_answer_that_fails_says_so(engine):  # noqa: F811
    engine.script()  # a model with nothing to say fails
    listener = Listener(engine)
    message = next(d["message"] for e, d in engine.stream_answer("hello", "c1") if e == "error")
    done = listener.until(lambda e, d: e == "finished")
    assert done["ok"] is False and done["title"] == "hello" and done["text"] == " ".join(message.split())[:160]


def test_a_model_that_does_not_start_says_so(engine, monkeypatch):  # noqa: F811
    def broken():
        raise RuntimeError("no such model")

    monkeypatch.setattr(engine, "llm", broken)
    listener = Listener(engine)
    listener.until(lambda e, d: e == "waiting")
    list(engine.stream_answer("hello", "c1", session_id="ab12"))
    done = listener.until(lambda e, d: e == "finished")
    assert (done["session"], done["title"], done["ok"]) == ("ab12", "hello", False) and "no such model" in done["text"]


def test_the_stream_ends_when_the_app_quits(engine):  # noqa: F811
    stream = engine.notices()
    next(stream)
    engine.shutdown()
    assert [e for e, _ in stream if e != "ping"] == []


@pytest.mark.parametrize("action,text", [
    ({"kind": "question", "question": "Which\n one?"}, "Asks: Which one?"),
    ({"kind": "run", "command": "npm test"}, "Needs your OK to run npm test"),
    ({"kind": "edit", "path": "a.py"}, "Needs your OK to change a.py"),
    ({"kind": "web", "url": "https://x.y/z"}, "Needs your OK to open https://x.y/z"),
    ({"kind": "mcp", "server": "gh", "mcp_tool": "merge"}, "Needs your OK to use merge of gh"),
    ({"kind": "something new"}, "Needs your OK to go on"),
    ({"kind": "run", "command": "x" * 500}, "Needs your OK to run " + "x" * 138 + "…"),
])
def test_the_text_says_what_it_waits_for(server, action, text):
    assert server.notice_text(action) == text


def test_the_route_needs_the_key_and_streams(engine, make_client):  # noqa: F811
    client = make_client(engine=engine)
    assert make_client(engine=engine).get("/api/notices", headers={"X-Token": "wrong"}).status_code in (401, 403)
    engine.notices = lambda: iter([("waiting", {"chats": []}), ("ping", {})])
    body = client.get("/api/notices").text
    assert body == 'event: waiting\ndata: {"chats": []}\n\n: ping\n\n' and json.loads(body.split("data: ")[1].split("\n")[0])
