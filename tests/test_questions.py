"""The agent asks the user a question: ask_user in the workspace, the terminal, the app, Telegram and editors. Offline."""
import threading
import time

import pytest
from langchain_core.messages import AIMessage

from test_acp import Editor, agent_with, call
from test_telegram import CHAT, ToolFake, bot, cfg_home, message, press, wait  # noqa: F401
from test_workspace import _folder_engine
from vesper import workspace as wsmod
from vesper.workspace import Workspace


def asking(tmp_path, answer, **kw):
    seen = []
    ws = Workspace(tmp_path, ask=lambda action: seen.append(action) or answer, **kw)
    return ws, seen


def test_the_answer_goes_back_to_the_agent(tmp_path):
    ws, seen = asking(tmp_path, "SQLite")
    out = ws.ask_user("Which database?", "- SQLite: one file\n2. Postgres\n\n* SQLite: one file")
    assert out == "The user answered: SQLite"
    assert seen == [{"kind": "question", "tool": "ask_user", "question": "Which database?",
                     "options": ["SQLite: one file", "Postgres"], "multiple": False, "step": ""}]


@pytest.mark.parametrize("options", ["SQLite | Postgres", '["SQLite", "Postgres"]', '[{"label": "SQLite"}, {"label": "Postgres"}]', "SQLite\nPostgres"])
def test_options_in_the_shapes_models_write_them(tmp_path, options):
    ws, seen = asking(tmp_path, "SQLite")
    ws.ask_user("Which?", options)
    assert seen[0]["options"] == ["SQLite", "Postgres"]


def test_a_question_works_in_plan_mode_and_waiting_is_not_the_tools_time(tmp_path):
    ws, _ = asking(tmp_path, "", mode="plan")
    ws.ask = lambda action: time.sleep(0.05) or "yes"
    assert "yes" in ws.ask_user("Go on?") and ws.waited > 0.02  # the clock of Windows is coarse


def test_with_nobody_there_or_no_answer_the_agent_decides(tmp_path):
    assert "Nobody is there" in Workspace(tmp_path).ask_user("Which?")
    for none in ("", None, "  "):
        ws, _ = asking(tmp_path, none)
        assert "did not answer" in ws.ask_user("Which?", "a\nb")
    with pytest.raises(wsmod.ToolError):
        asking(tmp_path, "x")[0].ask_user("  ")


def test_a_question_is_cut_to_what_fits_on_a_screen(tmp_path):
    ws, seen = asking(tmp_path, "a")
    ws.ask_user("q" * 5000, "\n".join(f"{i} {'x' * 500}" for i in range(20)))
    assert len(seen[0]["question"]) <= 1000 and len(seen[0]["options"]) == 8 and max(map(len, seen[0]["options"])) <= 200


@pytest.mark.parametrize("typed,multiple,want", [
    ("2", False, "Postgres"), (" 1 ", False, "SQLite"), ("1, 3", True, "SQLite, None"), ("1 3", True, "SQLite, None"), ("1,1", True, "SQLite"),
    ("9", False, "9"), ("0", False, "0"), ("1, 3", False, "1, 3"), ("use 2 tables", True, "use 2 tables"), ("", False, ""), ("postgres", False, "Postgres"),
])
def test_numbers_pick_options_and_anything_else_is_the_answer(typed, multiple, want):
    assert wsmod.pick(typed, ["SQLite", "Postgres", "None"], multiple) == want


@pytest.mark.parametrize("typed,want", [("2", "The user answered: Postgres"), ("a file", "The user answered: a file"), ("", "did not answer"), (None, "did not answer")])
def test_a_question_in_the_terminal(tmp_path, monkeypatch, capsys, typed, want):
    from vesper import providers as prov
    from vesper import tui

    monkeypatch.setattr(prov, "HOME", tmp_path / "home")
    monkeypatch.setenv("VESPER_FAKE_LLM", "1")

    def answer(*_):
        if typed is None:
            raise EOFError
        return typed

    monkeypatch.setattr("builtins.input", answer)
    ask = AIMessage(content="", tool_calls=[{"name": "ask_user", "id": "q1", "args": {"question": "Which [db]?", "options": "SQLite\nPostgres"}}])
    monkeypatch.setattr(tui, "make_llm", lambda cfg: ToolFake(disable_streaming=True, messages=iter([ask, AIMessage(content="Done.")])))
    app = tui.App(tmp_path, "ask", {}, None)
    app.build()
    app.run_turn("go", shown="go")
    shown = capsys.readouterr().out
    assert "Which [db]?" in shown and "Postgres" in shown and app._finished
    assert want in str(app.session.history)


def test_ctrl_c_at_a_question_stops_the_turn(tmp_path, monkeypatch, capsys):
    from vesper import providers as prov
    from vesper import tui

    monkeypatch.setattr(prov, "HOME", tmp_path / "home")
    monkeypatch.setenv("VESPER_FAKE_LLM", "1")

    def interrupted(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", interrupted)
    ask = AIMessage(content="", tool_calls=[{"name": "ask_user", "id": "q1", "args": {"question": "Which?"}}])
    write = AIMessage(content="", tool_calls=[{"name": "write_file", "id": "w1", "args": {"path": "a.txt", "content": "x"}}])
    monkeypatch.setattr(tui, "make_llm", lambda cfg: ToolFake(disable_streaming=True, messages=iter([ask, write, AIMessage(content="Done.")])))
    app = tui.App(tmp_path, "yolo", {}, None)
    app.build()
    app.run_turn("go", shown="go")
    app.wait_idle()
    assert "Stopped." in capsys.readouterr().out and not app._finished and not (tmp_path / "a.txt").exists()


def test_a_file_sent_during_a_telegram_question_is_not_its_answer(bot, monkeypatch):  # noqa: F811
    b, _, _, got, t, aid = _telegram(bot)
    note = message("x", caption="here is the log", document={"file_id": "f", "file_name": "a.log", "file_size": 3})
    del note["message"]["text"]
    monkeypatch.setattr(b, "receive_files", lambda msg: ([], []))
    b.handle(note)
    time.sleep(0.1)
    assert not got and b.approvals
    b.handle(press(f"qa:{aid}:0"))
    t.join(5)
    assert got == ["a"]


def test_a_question_in_the_app(server, tmp_path, monkeypatch):  # noqa: F811
    ask = AIMessage(content="", tool_calls=[{"name": "ask_user", "id": "q1", "args": {"question": "Which?", "options": "a\nb"}}])
    engine, _ = _folder_engine(server, tmp_path, monkeypatch, [ask, AIMessage(content="Done.")])
    out = ""
    for event, data in engine.stream_answer("go", "chat1", []):
        if event == "approval":
            assert data["kind"] == "question" and data["options"] == ["a", "b"] and engine.asks(data["id"])
            threading.Timer(0.05, engine.answer_approval, (data["id"], "neither, use c")).start()
        if event == "tool_end":
            out = data["output"]
    assert out == "The user answered: neither, use c" and not engine.asks("nope")


def test_leaving_the_app_is_no_answer(server, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server, "APPROVAL_TIMEOUT_S", 0.05)
    ask = AIMessage(content="", tool_calls=[{"name": "ask_user", "id": "q1", "args": {"question": "Which?"}}])
    engine, _ = _folder_engine(server, tmp_path, monkeypatch, [ask, AIMessage(content="Done.")])
    outs = [d["output"] for e, d in engine.stream_answer("go", "chat1", []) if e == "tool_end"]
    assert "did not answer" in outs[0]


def test_only_a_question_takes_free_text(client):  # noqa: F811
    assert client.post("/api/approve", json={"id": "x", "answer": "maybe"}).status_code == 400
    assert client.post("/api/approve", json={"id": "x", "answer": 5}).status_code == 400


def _telegram(bot, multiple=False):  # noqa: F811
    b, api = bot, bot.api
    chat = b.chat(CHAT)
    got = []
    action = {"kind": "question", "tool": "ask_user", "question": "Which <one>?", "options": ["a", "b"], "multiple": multiple}
    t = threading.Thread(target=lambda: got.append(b.question(chat, action)))
    t.start()
    assert wait(lambda: b.approvals)
    assert wait(lambda: next(iter(b.approvals.values())).get("message") is not None or api.keys())
    return b, api, chat, got, t, next(iter(b.approvals))


def test_a_question_in_telegram_by_button_or_by_text(bot):  # noqa: F811
    b, api, _, got, t, aid = _telegram(bot)
    b.handle(press(f"qa:{aid}:1"))
    t.join(5)
    assert got == ["b"] and "Which &lt;one&gt;?" in "".join(api.texts())
    b, api, _, got, t, aid = _telegram(bot)
    b.handle(message("something else"))
    t.join(5)
    assert got == ["something else"]
    b, api, _, got, t, aid = _telegram(bot)
    b.handle(press(f"ap:{aid}:yes"))  # an approval's button does not answer a question
    assert not got
    b.handle(press(f"qa:{aid}:skip"))
    t.join(5)
    assert got == [""]


def test_the_terminal_shows_a_question_asked_on_telegram(capsys):
    from vesper import ui

    follow = ui.FeedPrinter()
    follow.chat = CHAT
    out = [follow.render(e) if hasattr(follow, "render") else follow.lines(e) for e in (
        {"kind": "ask", "chat": CHAT, "action": {"kind": "question", "question": "Which?"}},
        {"kind": "answered", "chat": CHAT, "question": True, "answer": "b"})]
    shown = "".join(str(piece) for lines in out for piece in lines)
    assert "Which?" in shown and "b" in shown and "Declined" not in shown


def test_several_answers_in_telegram(bot):  # noqa: F811
    b, _, _, got, t, aid = _telegram(bot, multiple=True)
    for key in ("0", "1", "0", "0", "99", "x", "done"):
        b.handle(press(f"qa:{aid}:{key}"))
    t.join(5)
    assert got == ["a, b"]


@pytest.mark.parametrize("choice,want", [("1", "The user answered: b"), ("skip", "did not answer"), ("cancelled", "did not answer"), ("7", "did not answer")])
def test_a_question_in_an_editor(tmp_path, choice, want):
    ask = AIMessage(content="", tool_calls=[{"name": "ask_user", "id": "q1", "args": {"question": "Which?", "options": "a\nb"}}])
    ed = Editor(choice=choice)
    agent = agent_with(ed, ask, AIMessage(content="ok"))
    sid = call(agent, 1, "session/new", {"cwd": str(tmp_path), "mcpServers": []})["result"]["sessionId"]
    call(agent, 2, "session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": "go"}]})
    assert [o["name"] for o in ed.asked[0]["options"]] == ["a", "b", "Skip"] and ed.asked[0]["toolCall"]["title"] == "Which?"
    assert want in str(ed.updates("tool_call_update"))
