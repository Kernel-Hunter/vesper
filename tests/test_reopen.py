"""An answer belongs to the engine: a window that goes away does not end it, and a new one shows it again."""

import threading
import time

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage


class Scripted(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def writes(name: str) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": "write_file", "args": {"path": name, "content": "n\n"}, "id": f"w-{name}"}])


@pytest.fixture
def engine(server, tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    proj.mkdir()
    e = server.Engine()
    e.update({"workspace": str(proj), "agent_mode": "ask"})
    e.proj = proj
    e.script = lambda *messages: monkeypatch.setattr(
        e, "llm", lambda llm=Scripted(messages=iter(messages), disable_streaming=True): llm)
    e.script(AIMessage("Hello."))
    monkeypatch.setattr(server, "PING_S", 0.05)
    yield e
    e.shutdown()  # a test that failed halfway may leave a question open


def until(stream, name: str, seen: list) -> dict:
    for event, data in stream:
        seen.append((event, data))
        if event == name:
            return data
    raise AssertionError(f"no {name} in {[e for e, _ in seen]}")


def idle(engine, seconds: float = 5) -> bool:
    end = time.monotonic() + seconds
    while engine.busy_count() and time.monotonic() < end:
        time.sleep(0.02)
    return not engine.busy_count()


def names(seen: list) -> list[str]:
    return [e for e, _ in seen if e != "ping"]


def test_a_new_window_shows_the_running_answer_and_its_question(engine):
    engine.script(writes("n.txt"), AIMessage("Written."))
    first, seen = engine.stream_answer("write it", "window-1"), []
    asked = until(first, "approval", seen)
    session = next(d["id"] for e, d in seen if e == "session")
    first.close()  # the window goes away
    time.sleep(0.2)
    assert engine.busy_count() == 1
    assert next(r for r in engine.saved_sessions() if r["id"] == session)["asks"] is True

    again, shown = engine.follow_answer("window-2", session), []
    running = until(again, "running", shown)
    assert running["question"] == "write it" and running["turn"]
    # The saved conversation already holds this message: the window must know it is the same one, and still running.
    saved = engine.saved_session(session)
    assert running["turn"] in [t.get("turn") for t in saved["turns"]] and saved["working"] is True
    assert until(again, "approval", shown)["id"] == asked["id"]
    until(again, "live", shown)
    assert engine.answer_approval(asked["id"], "yes")
    shown += list(again)
    assert shown[-1] == ("done", {}) and "tool_end" in names(shown)
    assert "".join(d["text"] for e, d in shown if e == "token") == "Written."
    assert (engine.proj / "n.txt").exists() and idle(engine)
    assert engine.saved_session(session)["working"] is False
    assert next(r for r in engine.saved_sessions() if r["id"] == session)["asks"] is False


def test_two_windows_see_the_same_answer(engine):
    engine.script(writes("n.txt"), AIMessage("Written."))
    first, seen = engine.stream_answer("write it", "window-1"), []
    asked = until(first, "approval", seen)
    session = next(d["id"] for e, d in seen if e == "session")
    second, shown = engine.follow_answer("window-2", session), []
    until(second, "live", shown)
    rest: list = []
    reader = threading.Thread(target=lambda: rest.extend(second), daemon=True)
    reader.start()
    engine.answer_approval(asked["id"], "no")
    seen += list(first)
    reader.join(5)
    for events in (seen, shown + rest):  # both learn what was answered, whoever answered it
        assert next(d for e, d in events if e == "approval_done") == {"id": asked["id"], "answer": "no"}
        assert names(events)[-1] == "done"
    assert not (engine.proj / "n.txt").exists()


def test_a_new_window_can_stop_the_answer(engine):
    engine.script(writes("n.txt"), AIMessage("never"))
    first, seen = engine.stream_answer("write it", "window-1"), []
    until(first, "approval", seen)
    session = next(d["id"] for e, d in seen if e == "session")
    first.close()
    again, shown = engine.follow_answer("window-2", session), []
    until(again, "live", shown)
    assert engine.stop_chat("window-2")
    shown += list(again)
    assert "stopped" in names(shown) and names(shown)[-1] == "done" and idle(engine)
    assert not any("never" in d.get("text", "") for e, d in shown if e == "token")


def test_nothing_to_follow(engine):
    assert list(engine.follow_answer("window-1", None)) == [("done", {})]
    seen = list(engine.stream_answer("hi", "window-1"))
    session = next(d["id"] for e, d in seen if e == "session")
    assert list(engine.follow_answer("window-2", session)) == [("done", {})]
    assert not engine.stop_chat("window-1")


def test_a_silent_answer_still_says_something(engine):
    """Only then does the web server notice that a window is gone, and gives its thread back."""
    engine.script(writes("n.txt"), AIMessage("Written."))
    stream, seen = engine.stream_answer("write it", "window-1"), []
    until(stream, "approval", seen)
    until(stream, "ping", seen)
    engine.stop_chat("window-1")
    list(stream)


def test_a_question_waits_for_the_user_to_come_back(server):
    assert server.APPROVAL_TIMEOUT_S >= 12 * 3600


def test_the_next_message_is_not_stopped_by_the_end_of_the_last_one(engine):
    engine.update({"agent_mode": "yolo"})
    for i in range(12):
        engine.script(writes(f"f{i}.txt"), AIMessage("ok"))
        engine._sessions.clear()
        assert ("token", {"text": "ok"}) in list(engine.stream_answer("go", f"c{i}"))
        assert (engine.proj / f"f{i}.txt").exists()


def test_a_long_command_does_not_fill_the_memory(server):
    turn = server.Turn("q")
    for i in range(server.MAX_KEPT_OUTPUT * 3):
        turn.put(("output", {"line": f"line {i}"}))
    turn.put(("token", {"text": "a"}))
    turn.put(("token", {"text": "b"}))
    turn.finish()
    events = list(turn.read())
    assert len(events) <= server.MAX_KEPT_OUTPUT + 4
    assert ("output", {"line": f"line {server.MAX_KEPT_OUTPUT * 3 - 1}"}) in events
    assert [d["text"] for e, d in events if e == "token"] == ["ab"]


def test_stop_before_the_answer_began(engine, monkeypatch):
    """A local model that is still starting: Stop must not leave an answer that begins minutes later."""
    begun, go, llm = threading.Event(), threading.Event(), engine.llm()

    def slow():
        begun.set()
        go.wait(5)
        return llm

    monkeypatch.setattr(engine, "llm", slow)
    seen: list = []
    ask = threading.Thread(target=lambda: seen.extend(engine.stream_answer("hi", "window-1")), daemon=True)
    ask.start()
    assert begun.wait(5)
    engine.stop_chat("window-1")
    go.set()
    ask.join(5)
    assert names(seen) == ["stopped", "done"] and idle(engine)


def test_stop_while_the_attachments_load(engine, monkeypatch):
    begun, go, attach = threading.Event(), threading.Event(), engine._attach

    def slow(*args):
        begun.set()
        go.wait(5)
        return attach(*args)

    monkeypatch.setattr(engine, "_attach", slow)
    seen: list = []
    ask = threading.Thread(target=lambda: seen.extend(engine.stream_answer("read it", "window-1")), daemon=True)
    ask.start()
    assert begun.wait(5)
    assert engine.stop_chat("window-1")
    go.set()
    ask.join(5)
    assert "stopped" in names(seen) and names(seen)[-1] == "done" and "token" not in names(seen)
    assert idle(engine)
    assert ("token", {"text": "Hello."}) in list(engine.stream_answer("again", "window-1"))


@pytest.mark.parametrize("broken", ["_attach", "small_llm", "_set_switcher"])
def test_an_error_before_the_answer_does_not_block_the_chat(engine, monkeypatch, broken):
    def fail(*args, **kwargs):
        raise RuntimeError("no good")

    with monkeypatch.context() as patch:
        patch.setattr(engine, broken, fail)
        seen = list(engine.stream_answer("hi", "window-1"))
    assert names(seen)[-2:] == ["error", "done"] and idle(engine, 0.5)
    assert list(engine.follow_answer("window-1", None)) == [("done", {})]
    assert ("token", {"text": "Hello."}) in list(engine.stream_answer("again", "window-1"))


def held(engine, monkeypatch):
    """Attachments that load until `go`: (begun, go)."""
    begun, go, attach = threading.Event(), threading.Event(), engine._attach

    def slow(*args):
        begun.set()
        go.wait(5)
        return attach(*args)

    monkeypatch.setattr(engine, "_attach", slow)
    return begun, go


@pytest.mark.parametrize("retry", [True, False])
def test_stop_while_preparing_loses_no_message(engine, monkeypatch, retry):
    session = next(d["id"] for e, d in list(engine.stream_answer("Q1", "w")) if e == "session")
    with monkeypatch.context() as patch:
        begun, go = held(engine, patch)
        ask = threading.Thread(target=lambda: list(engine.stream_answer("Q1" if retry else "Q2", "w", retry=retry)), daemon=True)
        ask.start()
        assert begun.wait(5)
        engine.stop_chat("w")
        go.set()
        ask.join(5)
    assert idle(engine)
    turns = engine.saved_session(session)["turns"]
    text = [t.get("text") or t["parts"][0]["text"] for t in turns]
    assert text == (["Q1", "Hello."] if retry else ["Q1", "Hello.", "Q2", "[stopped]"])


def test_the_first_answer_to_a_question_counts(engine):
    engine.script(writes("n.txt"), AIMessage("Written."))
    stream, seen = engine.stream_answer("write it", "w"), []
    aid = until(stream, "approval", seen)["id"]
    assert engine.answer_approval(aid, "no") and not engine.answer_approval(aid, "yes")
    seen += list(stream)
    assert next(d for e, d in seen if e == "approval_done")["answer"] == "no" and not (engine.proj / "n.txt").exists()


def test_stop_in_the_moment_the_answer_begins(engine, monkeypatch):
    begun, go = threading.Event(), threading.Event()

    class Slow(dict):  # the answer starts between the two places Stop looks at
        def get(self, key, default=None):
            if threading.current_thread().name == "stopper":
                go.set()
                time.sleep(0.3)
            return super().get(key, default)

    engine._starting = Slow()
    engine.script(writes("n.txt"), AIMessage("never"))
    llm = engine.llm()
    monkeypatch.setattr(engine, "llm", lambda: (begun.set(), go.wait(5), llm)[-1])
    seen: list = []
    ask = threading.Thread(target=lambda: seen.extend(engine.stream_answer("hi", "w")), daemon=True)
    ask.start()
    assert begun.wait(5)
    stopper = threading.Thread(target=lambda: engine.stop_chat("w"), name="stopper")
    stopper.start()
    stopper.join(5)
    ask.join(5)
    assert "stopped" in names(seen) and idle(engine)


def test_a_finished_answer_is_unread_until_a_window_shows_it(engine):
    session = next(d["id"] for e, d in list(engine.stream_answer("hi", "w")) if e == "session")
    assert next(r for r in engine.saved_sessions() if r["id"] == session)["unread"]


def test_many_open_windows_leave_room_for_stop(server, engine):
    import http.client
    import json as js
    import socket

    import uvicorn

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    web = uvicorn.Server(uvicorn.Config(server.create_app("t", engine), log_level="error"))
    threading.Thread(target=lambda: web.run(sockets=[sock]), daemon=True).start()
    engine.script(writes("n.txt"), AIMessage("Written."))
    stream, seen = engine.stream_answer("write it", "w"), []
    until(stream, "approval", seen)
    session = next(d["id"] for e, d in seen if e == "session")
    server.PING_S = 30

    def request(path, body):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("POST", path, js.dumps(body), {"X-Token": "t", "Content-Type": "application/json"})
        return c, c.getresponse()

    windows = [request(f"/api/chats/f{i}/follow", {"session_id": session}) for i in range(45)]
    c, answer = request("/api/chats/w/stop", {})
    assert answer.status == 200 and js.loads(answer.read()) == {"stopped": True}
    for conn, _ in [*windows, (c, None)]:
        conn.close()
    web.should_exit = True


def test_looking_at_the_changes_of_a_new_chat_does_not_choose_its_folder(engine, tmp_path):
    """Review opened right after Send: the model still starts, so the chat has no session yet."""
    other = tmp_path / "other"
    other.mkdir()
    ready, model, asked = threading.Event(), Scripted(messages=iter([writes("n.txt"), AIMessage("ok")]), disable_streaming=True), threading.Event()
    engine.settings["agent_mode"] = "auto-edit"

    def slow():
        asked.set()
        assert ready.wait(5)
        return model

    engine.llm = slow
    seen = []
    worker = threading.Thread(target=lambda: seen.extend(engine.stream_answer(
        "write it", "c1", [{"role": "user", "text": "before"}], workspace=str(other))), daemon=True)
    worker.start()
    assert asked.wait(5)
    looked = []
    reader = threading.Thread(target=lambda: looked.extend([engine.chat_changes("c1"), engine.chat_checkpoints("c1")]), daemon=True)
    reader.start()
    reader.join(2)
    assert looked == [[], []]  # at once: it must not wait for the model, nor start one
    ready.set()
    worker.join(10)
    assert next(d["cwd"] for e, d in seen if e == "session") == str(other)
    assert (other / "n.txt").exists() and not (engine.proj / "n.txt").exists()
    assert "before" in [m.content for m in engine._sessions["c1"]["session"].history]


def test_the_changes_of_a_saved_chat_are_read_without_a_model(engine, server, tmp_path):
    engine.settings["agent_mode"] = "auto-edit"
    engine.script(writes("n.txt"), AIMessage("ok"))
    session = next(d["id"] for e, d in list(engine.stream_answer("write it", "c1")) if e == "session")
    again = server.Engine()  # Vesper was started again, with another folder and a model that cannot start
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    again.settings["workspace"] = str(elsewhere)
    again.llm = lambda: pytest.fail("reading must not start a model")
    try:
        assert [f["path"].endswith("n.txt") for f in again.chat_changes("w2", session)] == [True]
        assert len(again.chat_checkpoints("w2", session)) == 1
        assert not again._sessions
    finally:
        again.shutdown()
