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
    from langchain_core.messages import HumanMessage, ToolMessage

    s, path = chat(tmp_path, b"a\n", b"b\n")
    s.history = [HumanMessage("do it", id="vesper-turn-100"), ToolMessage("Edited", tool_call_id="1", name="edit_file")]
    s._turn_id = 150  # the check handed a failure back, and the agent edited again
    s._on_change(path, b"b\n")
    path.write_bytes(b"c\n")
    s.undo()
    assert path.read_bytes() == b"b\n" and s.undone() == {}
    s.undo()
    assert path.read_bytes() == b"a\n" and s.undone() == {"vesper-turn-100": True}
    s.history = s.history[:0] + [HumanMessage("again", id="vesper-turn-300")]  # asked again: the old turn is gone
    assert s.undone() == {}


def turn(s, path, number: int, after: bytes, command: bool = False) -> None:
    """One more message of the chat changes the file."""
    from vesper import shellwatch

    s._turn_id = number
    s._on_change(path, path.read_bytes())
    path.write_bytes(after)
    if command:
        s._by_command[(number, str(path))] = (shellwatch.mark(after), 0)
        s.store.mark_command(s.id, number, path, shellwatch.mark(after), 0)


def edited(old: bytes, **lines: str) -> bytes:
    for name, value in lines.items():
        old = old.replace(f"line {name[1:]}\n".encode(), f"{value}\n".encode())
    return old


def block_with(s, text: str) -> str:
    return next(b for b in blocks(s) if text in b)


OLD = ("\n".join(LINES) + "\n").encode()


@pytest.mark.parametrize(("before", "after", "back"), [(b"a\nb\nc\n", b"a\nb", b"a\nb\nc\n"), (b"a\nb", b"a\nb\nc\n", b"a\nb"),
                                                       (OLD[:-1], OLD + b"more\n", OLD[:-1])])
def test_lines_are_never_joined(tmp_path, before, after, back):
    s, path = chat(tmp_path, before, after)
    s.revert_block(str(path), blocks(s)[0])
    assert path.read_bytes() == back


def test_a_block_at_the_end_next_to_another_change(tmp_path):
    s, path = chat(tmp_path, OLD, edited(OLD, l3="x").removesuffix(b"\nline 29\n"))
    s.revert_block(str(path), block_with(s, "line 29"))
    assert path.read_bytes() == edited(OLD, l3="x")


def test_the_file_is_the_same_bytes_after_the_last_block_even_when_line_endings_changed(tmp_path):
    old = OLD.replace(b"\n", b"\r\n")
    s, path = chat(tmp_path, old, edited(OLD, l3="x", l20="y")[:-1])
    s.revert_block(str(path), block_with(s, "+x"))
    assert path.read_bytes() == edited(OLD, l20="y")[:-1]  # the line comes back with the ending the file has now
    s.revert_block(str(path), block_with(s, "+y"))
    assert path.read_bytes() == old and s.changes() == []


def test_the_same_change_in_two_places_is_told_apart(tmp_path):
    region = b"p\nq\nr\nsame\ns\nt\nu\n"
    changed = region.replace(b"same", b"SAME")
    s, path = chat(tmp_path, region + OLD + region, region + OLD + changed)
    turn(s, path, 200, changed + OLD + changed)
    s.revert_block(str(path), blocks(s)[0])
    assert path.read_bytes() == region + OLD + changed
    s.undo()
    assert path.read_bytes() == region + OLD + changed  # the first message's change is still there


@pytest.mark.parametrize("second", [{"l12": "twelve"}, {}])
def test_a_block_made_by_two_messages_stays_reverted(tmp_path, second):
    one = edited(OLD, l10="ten")
    s, path = chat(tmp_path, OLD, one)
    turn(s, path, 200, edited(one, **second) if second else one.replace(b"ten\n", b"TEN\n"))
    turn(s, path, 300, edited(path.read_bytes(), l25="z"))
    s.revert_block(str(path), blocks(s)[0])
    assert path.read_bytes() == edited(OLD, l25="z")
    s.undo()
    assert path.read_bytes() == OLD
    s.undo()
    assert path.read_bytes() == OLD


def test_a_change_that_reaches_past_the_block_is_named(tmp_path):
    s, path = chat(tmp_path, OLD, edited(OLD, l10="ten", l11="eleven"))
    turn(s, path, 200, edited(OLD, l10="ten"))
    s.revert_block(str(path), blocks(s)[0])
    assert path.read_bytes() == OLD and s.changes() == []
    (tmp_path / "2").mkdir()
    s2, path2 = chat(tmp_path / "2", OLD, edited(OLD, l10="ten", l11="eleven", l25="z"))
    turn(s2, path2, 200, edited(OLD, l10="ten", l25="z"))
    s2.revert_block(str(path2), blocks(s2)[0])
    assert "Undoing a later message" in s2.undo_note


def test_a_commands_change_stays_undoable_after_a_later_edit_and_a_revert(tmp_path):
    from vesper import shellwatch

    one = edited(OLD, l3="x", l20="y")
    s, path = chat(tmp_path, OLD, one)
    s._by_command[(100, str(path))] = (shellwatch.mark(one), 0)
    s.store.mark_command(s.id, 100, path, shellwatch.mark(one), 0)
    turn(s, path, 200, edited(one, l28="q"))
    s.revert_block(str(path), block_with(s, "+x"))
    s.undo()
    assert path.read_bytes() == edited(OLD, l20="y")
    assert s.undo() == [str(path)] and path.read_bytes() == OLD and "Left alone" not in s.undo_note


def test_an_answer_whose_files_were_left_alone_is_not_called_undone(tmp_path):
    from langchain_core.messages import HumanMessage, ToolMessage

    from vesper import shellwatch

    s, path = chat(tmp_path, b"a\n", b"b\n")
    s.history = [HumanMessage("run it", id="vesper-turn-100"),
                 ToolMessage("exit code 0 [changed: app.py]\n", tool_call_id="1", name="run_command")]
    s.store.mark_command(s.id, 100, path, shellwatch.mark(b"b\n"), 0)
    path.write_bytes(b"mine\n")
    assert s.undo() == [] and "Left alone" in s.undo_note and s.undone() == {"vesper-turn-100": False}


def test_a_file_left_alone_that_goes_back_later_counts_as_undone(tmp_path):
    from langchain_core.messages import HumanMessage, ToolMessage

    s, path = chat(tmp_path, b"a\n", b"b\n")
    s.history = [HumanMessage("do it", id="vesper-turn-100"), ToolMessage("Edited", tool_call_id="1", name="edit_file")]
    turn(s, path, 150, b"c\n", command=True)  # in a check round
    path.write_bytes(b"mine\n")
    assert s.undo() == [] and s.undone() == {}
    assert s.undo() == [str(path)] and path.read_bytes() == b"a\n" and s.undone() == {"vesper-turn-100": True}
    s.history[1].status = "error"  # an edit that failed changed nothing
    s.store._db.execute("DELETE FROM events")
    turn(s, path, 200, b"d\n")
    s.undo()
    assert s.undone() == {}


def test_a_reverted_block_leaves_an_earlier_change_of_line_endings(tmp_path):
    crlf = OLD.replace(b"\n", b"\r\n")
    s, path = chat(tmp_path, crlf, OLD)
    turn(s, path, 200, edited(OLD, l3="x", l20="y"))
    s.revert_block(str(path), block_with(s, "+x"))
    s.undo()
    assert path.read_bytes() == OLD
    s.undo()
    assert path.read_bytes() == crlf


def test_a_change_that_touches_the_block_is_named(tmp_path):
    s, path = chat(tmp_path, OLD, edited(OLD, l10="X\nT"))
    turn(s, path, 200, edited(OLD, l10="line 10\nX", l25="z"))
    s.revert_block(str(path), block_with(s, "+X"))
    assert path.read_bytes() == edited(OLD, l25="z") and "Undoing a later message" in s.undo_note


def test_a_rewound_messages_files_do_not_mark_the_message_before(tmp_path):
    from langchain_core.messages import HumanMessage

    s, path = chat(tmp_path, b"a\n", b"b\n")
    s.history = [HumanMessage("a question", id="vesper-turn-50"), AIMessage("an answer")]
    s.undo()
    assert path.read_bytes() == b"a\n" and s.undone() == {}


def test_any_mix_of_edits_block_reverts_and_undo_ends_at_the_start(tmp_path):
    """Whatever the order: only lines of the versions that existed, every other block untouched, and undo ends at the original."""
    import random

    for seed in range(60):
        rnd = random.Random(seed)
        old = "".join(f"{rnd.choice('abcd')}\n" for _ in range(rnd.randint(1, 40)))
        old = old[:-1] if rnd.random() < .3 else old
        (tmp_path / str(seed)).mkdir()

        def edit(text, rnd=rnd):
            lines = text.splitlines()
            for _ in range(rnd.randint(1, 3)):
                i = rnd.randint(0, len(lines))
                lines[i:i + rnd.randint(0, 2)] = [rnd.choice("abcdXYZ") for _ in range(rnd.randint(0, 2))]
            return ("\n".join(lines) + ("\n" if lines and rnd.random() < .7 else ""))

        s, path = chat(tmp_path / str(seed), old.encode(), edit(old).encode())
        for number in range(2, 5):
            turn(s, path, number * 100, edit(path.read_text()).encode(), command=rnd.random() < .5)
        for _ in range(rnd.randint(1, 3)):
            if not s.changes() or not (shown := blocks(s)):
                break
            chosen, lines = rnd.choice(shown), path.read_text().splitlines()
            head, *body = chosen.split("\n")
            start, _, count = head.split("+")[1].split(" ")[0].partition(",")  # the block, turned back by hand
            at, count = int(start) - (count != "0"), int(count or 1)
            assert lines[at:at + count] == [b[1:] for b in body if b[0] != "-"], seed
            lines[at:at + count] = [b[1:] for b in body if b[0] != "+"]
            s.revert_block(str(path), chosen)
            assert (path.read_text() if path.exists() else "").splitlines() == lines, seed
        while s._checkpoint_rows():
            s.undo()
            assert "Left alone" not in s.undo_note, seed
        assert path.read_bytes() == old.encode(), seed
        s.store.close()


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
    assert s.undone() == {}  # one of its two files is still changed
    s.revert_file(e)
    assert s.undone() == {four: True}
    s.undo()
    assert s.undone() == {three: True, four: True}
    s.restore_checkpoint(one)
    again = Session(ToolFake(messages=iter([])), Workspace(proj), store, session_id=s.id)
    assert again.undone() == dict.fromkeys([one, two, three, four], True)
    from vesper.coder import mark_undone, transcript

    turns = mark_undone(transcript(again.history), {two: True, three: False, four: True})
    assert [t.get("undone", False) for t in turns if t["role"] == "assistant"] == [False, True, "partly", True]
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
    assert client.post(url, json={"path": path, "block": first}).json()["undone"] == {}
    assert (proj / "a.txt").read_text() == old.replace("line 20\n", "y\n")
    assert client.post(url, json={"path": path, "block": first}).status_code == 409
    undone = client.post("/api/chats/chat-1/undo", json={}).json()["undone"]
    assert list(undone.values()) == [True] and next(iter(undone)).startswith("vesper-turn-") and (proj / "a.txt").read_text() == old
    sid = client.get("/api/sessions").json()["sessions"][0]["id"]
    turns = client.get(f"/api/sessions/{sid}").json()["turns"]
    assert [t.get("undone") for t in turns] == [None, True]
