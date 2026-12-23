"""The review pane: every file a chat changed, compared with what it held before, one file at a time."""

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from vesper.coder import Session
from vesper.store import Store
from vesper.workspace import Workspace


class ToolFake(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def call(name, call_id, **args):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": call_id}])


def test_changes_lists_each_file_once_against_its_first_copy_and_reverts_one(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "app.py").write_text("a = 1\nb = 2\n")
    (proj / "logo.bin").write_bytes(b"\x00\x01")
    store = Store(tmp_path / "db" / "v.db")
    s = Session(ToolFake(disable_streaming=True, messages=iter([
        call("edit_file", "e1", path="app.py", old_string="a = 1", new_string="a = 10"),
        call("write_file", "w1", path="new.txt", content="hello\n"),
        AIMessage("first turn"),
        call("edit_file", "e2", path="app.py", old_string="b = 2", new_string="b = 20\nc = 3"),
        AIMessage("second turn"),
    ])), Workspace(proj, mode="yolo"), store)
    list(s.ask("one"))
    list(s.ask("two"))
    (proj / "logo.bin").write_bytes(b"\x00\x02")  # not changed by the chat: not listed
    files = {f["path"].replace("\\", "/").split("/")[-1]: f for f in s.changes()}
    assert set(files) == {"app.py", "new.txt"}
    app = files["app.py"]
    assert app["status"] == "modified" and (app["add"], app["del"]) == (3, 2)  # both turns, against the first copy
    assert "-a = 1" in app["diff"] and "+c = 3" in app["diff"]
    assert files["new.txt"]["status"] == "added" and files["new.txt"]["add"] == 1
    assert s.revert_file(app["path"]) is True
    assert (proj / "app.py").read_text() == "a = 1\nb = 2\n"
    assert s.revert_file(files["new.txt"]["path"]) is True and not (proj / "new.txt").exists()
    assert s.changes() == [] and s.revert_file(app["path"]) is False
    assert s._undone  # the model hears about it with the next message
    store.close()


def test_changes_api_and_revert(client, tmp_path):
    r = client.get("/api/chats/c9/changes")
    assert r.status_code == 200 and r.json() == {"files": []}
    assert client.get("/api/chats/bad id/changes").status_code in (400, 404)
    assert client.post("/api/chats/c9/changes/revert", json={}).status_code == 400
    r = client.post("/api/chats/c9/changes/revert", json={"path": str(tmp_path / "nope.txt")})
    assert r.status_code in (404, 409)


# ---------------------------------------------------------------- one block of a change
def chat(tmp_path, before: bytes, after: bytes, name="app.py"):
    """A chat that changed one file from `before` to `after`."""
    proj = tmp_path / "proj"
    proj.mkdir()
    path = proj.resolve() / name
    if before is not None:
        path.write_bytes(before)
    store = Store(tmp_path / "db" / "v.db")
    s = Session(ToolFake(messages=iter([])), Workspace(proj, mode="yolo"), store, session_id=store.create_session(proj))
    s._saved, s._turn_id = True, 100
    s._on_change(path, before)
    path.write_bytes(after)
    return s, path


def blocks(s) -> list[str]:
    diff = s.changes()[0]["diff"]
    return ["@@" + part.rstrip("\n") for part in ("\n" + diff).split("\n@@")[1:]]


LINES = [f"line {i}" for i in range(30)]


@pytest.mark.parametrize("end", ["\n", "\r\n"])
def test_reverting_one_block_leaves_the_others(tmp_path, end):
    old = end.join(LINES) + end
    new = old.replace("line 3" + end, "line three" + end + "extra" + end).replace(f"line 15{end}", "").replace("line 28", "line 28!")
    s, path = chat(tmp_path, old.encode(), new.encode())
    three, fifteen, last = blocks(s)
    s.revert_block(str(path), fifteen)
    assert path.read_bytes() == new.replace(f"line 14{end}", f"line 14{end}line 15{end}").encode()
    s.revert_block(str(path), blocks(s)[0])
    assert path.read_bytes() == old.replace("line 28", "line 28!").encode() and "line 28" in s.changes()[0]["diff"]
    assert "app.py" in s._undone[0] and "line" in s._undone[0]
    s.revert_block(str(path), blocks(s)[0])  # the last one: the file is as it was, and no longer listed
    assert path.read_bytes() == old.encode() and s.changes() == [] and s.undo() == []


@pytest.mark.parametrize(("before", "after"), [
    (b"a", b"a\nb\n"), (b"a\n", b"a"), (b"", b"a\n"), (b"a\nb", b""), (b"\xef\xbb\xbfa\n", b"\xef\xbb\xbfb\n"), (None, b"new\n"), (None, b""),
    (b"-- a comment\nx\n", b"x\n"), (b"x\n", b"++ y\nx\n"), (b"a\x0cb\n", b"a\x0cc\n"), ("é\u2028b\n".encode(), "é\u2028c\n".encode())])
def test_reverting_the_only_block_gives_back_the_same_bytes(tmp_path, before, after):
    s, path = chat(tmp_path, before, after)
    shown = blocks(s)
    s.revert_block(str(path), shown[0]) if shown else s.revert_file(str(path))
    assert (path.read_bytes() if path.exists() else None) == before and s.changes() == []


def test_a_block_that_is_not_there_any_more_is_refused(tmp_path):
    old = "\n".join(LINES) + "\n"
    s, path = chat(tmp_path, old.encode(), old.replace("line 3\n", "x\n").encode())
    shown = blocks(s)[0]
    path.write_text(old.replace("line 3\n", "y\n"))
    with pytest.raises(ValueError, match="changed"):
        s.revert_block(str(path), shown)
    with pytest.raises(ValueError):
        s.revert_block(str(path.with_name("other.py")), shown)
    assert "y\n" in path.read_text()


def test_a_deleted_file_comes_back_by_its_block(tmp_path):
    s, path = chat(tmp_path, b"a\nb\n", b"")
    path.unlink()
    s.revert_block(str(path), blocks(s)[0])
    assert path.read_bytes() == b"a\nb\n" and s.changes() == []


def test_undo_still_works_after_a_block_of_a_commands_change_was_reverted(tmp_path):
    from vesper import shellwatch

    old = ("\n".join(LINES) + "\n").encode()
    new = old.replace(b"line 3\n", b"x\n").replace(b"line 20\n", b"y\n")
    s, path = chat(tmp_path, old, new)
    s._by_command[(100, str(path))] = (shellwatch.mark(new), 0)
    s.store.mark_command(s.id, 100, path, shellwatch.mark(new))
    s.revert_block(str(path), blocks(s)[0])
    assert path.read_bytes() == old.replace(b"line 20\n", b"y\n")
    assert s.undo() == [str(path)] and path.read_bytes() == old and s.undo_note == ""


def test_undoing_a_later_message_does_not_bring_a_reverted_block_back(tmp_path):
    old = "\n".join(LINES) + "\n"
    one = old.replace("line 20\n", "y\n")
    two = one.replace("line 3\n", "x\nx2\n")  # the first block is at another line number now
    s, path = chat(tmp_path, old.encode(), one.encode())
    s._turn_id = 200
    s._on_change(path, one.encode())
    path.write_text(two)
    s.revert_block(str(path), blocks(s)[1])
    assert path.read_text() == two.replace("y\n", "line 20\n") and "undone" in s.undo_note
    s.undo()
    assert path.read_text() == old


def test_a_check_round_alone_does_not_mark_its_message(tmp_path):
    from langchain_core.messages import HumanMessage

    s, path = chat(tmp_path, b"a\n", b"b\n")
    s.history = [HumanMessage("do it", id="vesper-turn-100"), AIMessage("done")]
    s._turn_id = 150  # the check handed a failure back, and the agent edited again
    s._on_change(path, b"b\n")
    path.write_bytes(b"c\n")
    s.undo()
    assert path.read_bytes() == b"b\n" and s.undone() == []
    s.undo()
    assert path.read_bytes() == b"a\n" and s.undone() == ["vesper-turn-100"]
    s.history = s.history[:0] + [HumanMessage("again", id="vesper-turn-300")]  # asked again: the old turn is gone
    assert s.undone() == []


def test_the_diff_counts_lines_that_look_like_headers(tmp_path):
    s, _ = chat(tmp_path, b"-- old comment\nx\n", b"++ y\nx\n")
    item = s.changes()[0]
    assert (item["add"], item["del"]) == (1, 1)


# ---------------------------------------------------------------- what was undone stays marked
def test_undone_answers_are_known_after_a_restart(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    store = Store(tmp_path / "db" / "v.db")
    s = Session(ToolFake(disable_streaming=True, messages=iter([
        call("write_file", "w1", path="a.txt", content="1"), AIMessage("one"),
        call("write_file", "w2", path="b.txt", content="2"), AIMessage("two"),
        call("write_file", "w3", path="c.txt", content="3"), AIMessage("three"),
        call("write_file", "w4", path="d.txt", content="4"), call("write_file", "w5", path="e.txt", content="5"), AIMessage("four"),
    ])), Workspace(proj, mode="yolo"), store)
    for text in ("one", "two", "three", "four"):
        list(s.ask(text))
    one, two, three, four = [m.id for m in s.history if type(m).__name__ == "HumanMessage"]
    d, e = str(proj.resolve() / "d.txt"), str(proj.resolve() / "e.txt")
    s.revert_file(d)
    assert s.undone() == []  # one of its two files is still changed
    s.revert_file(e)
    assert s.undone() == [four]
    s.undo()
    assert s.undone() == [three, four]
    s.restore_checkpoint(one)
    again = Session(ToolFake(messages=iter([])), Workspace(proj), store, session_id=s.id)
    assert again.undone() == [one, two, three, four]
    from vesper.coder import mark_undone, transcript

    turns = mark_undone(transcript(again.history), again.undone()[1:])
    assert [t.get("undone", False) for t in turns if t["role"] == "assistant"] == [False, True, True, True]
    store.close()


def test_a_block_and_the_marks_through_the_api(server, make_client, tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    proj.mkdir()
    old = "\n".join(LINES) + "\n"
    (proj / "a.txt").write_text(old)
    engine = server.Engine()
    engine.update({"workspace": str(proj), "agent_mode": "yolo"})
    llm = ToolFake(disable_streaming=True, messages=iter([
        call("edit_file", "1", path="a.txt", old_string="line 3\n", new_string="x\n"),
        call("edit_file", "2", path="a.txt", old_string="line 20\n", new_string="y\n"), AIMessage("done")]))
    monkeypatch.setattr(engine, "llm", lambda: llm)
    list(engine.stream_answer("change it", "chat-1", []))
    client = make_client(engine=engine)
    path = str((proj / "a.txt").resolve())
    diff = client.get("/api/chats/chat-1/changes").json()["files"][0]["diff"]
    first = "@@" + diff.split("\n@@")[1]
    url = "/api/chats/chat-1/changes/revert"
    assert client.post(url, json={"path": path, "block": 3}).status_code == 400
    assert client.post(url, json={"path": path, "block": first}).json()["undone"] == []
    assert (proj / "a.txt").read_text() == old.replace("line 20\n", "y\n")
    assert client.post(url, json={"path": path, "block": first}).status_code == 409
    undone = client.post("/api/chats/chat-1/undo", json={}).json()["undone"]
    assert len(undone) == 1 and undone[0].startswith("vesper-turn-") and (proj / "a.txt").read_text() == old
    sid = client.get("/api/sessions").json()["sessions"][0]["id"]
    turns = client.get(f"/api/sessions/{sid}").json()["turns"]
    assert [t.get("undone") for t in turns] == [None, True]
