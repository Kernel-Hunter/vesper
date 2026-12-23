"""Everyday commands of the terminal app: /copy, /diff, /context, /init, /fork, /btw, /sound,
/compact with a note, and the message box in an editor. Offline."""
import subprocess

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from vesper import clipboard, keybindings, prompts, tui
from vesper.store import Store


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_FAKE_LLM", "1")
    monkeypatch.setattr(tui, "save_config", lambda patch: None)
    folder = tmp_path / "proj"
    folder.mkdir()
    a = tui.App(folder, "yolo", {}, Store(tmp_path / "v.db"))
    a.build()
    return a


@pytest.fixture
def copied(monkeypatch):
    got = []
    monkeypatch.setattr(clipboard, "copy", lambda text: got.append(text) or True)
    return got


def test_copy_takes_the_last_answer_or_its_last_code_block(app, copied, capsys):
    app.command("/copy")
    assert copied == [] and "Nothing to copy" in capsys.readouterr().out
    app.session.history = [HumanMessage("q"), AIMessage("<think>hm</think>Do this:\n```python\nprint('é')\n```\nthen\n```sh\nls\n```\n")]
    app.command("/copy")
    assert copied[-1].startswith("Do this:") and "hm" not in copied[-1]
    app.command("/copy code")
    assert copied[-1] == "ls\n"
    app.command("/copy code 1")
    assert copied[-1] == "print('é')\n"
    app.command("/copy code 7")
    assert len(copied) == 3 and "2 code blocks" in capsys.readouterr().out


def test_the_clipboard_falls_back_to_the_terminal(monkeypatch, capsys):
    calls = []
    monkeypatch.delenv("SSH_TTY", raising=False)
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.setattr(clipboard, "_tools", lambda: [["copy-tool"]])
    monkeypatch.setattr(clipboard.shutil, "which", lambda name: None)
    assert clipboard.copy("hello", write=calls.append) and calls == ["\x1b]52;c;aGVsbG8=\x07"]
    monkeypatch.setattr(clipboard.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(clipboard.subprocess, "run",
                        lambda args, **kw: calls.append(kw["input"]) or subprocess.CompletedProcess(args, 0))
    assert clipboard.copy("né", write=calls.append) and calls[-1] == "né".encode()
    monkeypatch.setenv("SSH_TTY", "/dev/pts/1")  # the clipboard that counts is on the user's own computer
    assert clipboard.copy("hello", write=calls.append) and calls[-1].startswith("\x1b]52")


def test_diff_shows_what_this_conversation_changed(app, capsys):
    app.command("/diff")
    assert "No files changed" in capsys.readouterr().out
    app.run_turn("make notes")
    capsys.readouterr()
    app.command("/diff")
    out = capsys.readouterr().out
    assert "vesper-notes.md" in out and "+" in out
    app.command("/diff nothing-like-this")
    assert "No changed file" in capsys.readouterr().out


def test_context_says_what_fills_the_window(app, capsys):
    app.run_turn("make notes")
    capsys.readouterr()
    app.command("/context")
    out = capsys.readouterr().out
    for word in ("system prompt", "tools", "messages", "tool results", "free space", "kept for the answer"):
        assert word in out


def test_fork_continues_in_a_copy(app, capsys):
    app.command("/fork")
    assert "Nothing to fork" in capsys.readouterr().out
    app.run_turn("make notes")
    first, count = app.session.id, len(app.session.history)
    app.command("/fork")
    assert app.session.id != first and len(app.session.history) == count
    assert app.store.get_session(app.session.id)["source"] == "terminal"
    app.run_turn("again")
    assert len(app.store.load_messages(first)) == count


class Spy:
    def __init__(self, answer="Because."):
        self.answer, self.seen = answer, []

    def stream(self, messages, *a, **k):
        self.seen.append(messages)
        yield AIMessage(self.answer)


def test_btw_answers_without_joining_the_conversation(app, capsys):
    app.run_turn("make notes")
    before, saved = list(app.session.history), len(app.store.load_messages(app.session.id))
    app.session._llm = spy = Spy()
    capsys.readouterr()
    app.command("/btw why a notes file?")
    assert "Because." in capsys.readouterr().out
    sent = " ".join(str(m.content) for m in spy.seen[0])
    assert "why a notes file?" in sent and "make notes" in sent and isinstance(spy.seen[0][0], SystemMessage)
    assert app.session.history == before and len(app.store.load_messages(app.session.id)) == saved
    app.command("/btw")
    assert "/btw" in capsys.readouterr().out and len(spy.seen) == 1


def test_compact_passes_on_what_to_keep(app):
    app.session.history = [m for i in range(6) for m in (HumanMessage(f"q{i}"), AIMessage(f"a{i}"))]
    app.session.small_llm = None
    app.session._llm = spy = Spy("notes")
    app.command("/compact keep the port numbers")
    assert "keep the port numbers" in str(spy.seen[0][0].content)


def test_init_asks_for_an_agents_file(app, monkeypatch):
    asked = []
    monkeypatch.setattr(app, "run_turn", lambda text, **k: asked.append(text))
    app.command("/init")
    assert asked == [prompts.INIT_TASK] and "AGENTS.md" in asked[0]


def test_sound_rings_after_long_answers_and_questions_only_when_on(app, monkeypatch, capsys):
    rung = []
    monkeypatch.setattr(app, "bell", lambda: rung.append(1))
    app.ring(seconds=60)
    assert rung == []
    app.command("/sound on")  # plays once, so the user hears what it is
    assert rung == [1]
    rung.clear()
    app.ring(seconds=1)
    assert rung == []
    app.ring(seconds=60)
    app.ring()
    assert len(rung) == 2 and app.cfg["sound"] is True
    app.command("/sound off")
    app.ring()
    assert len(rung) == 2


def test_the_editor_has_a_key_and_every_new_command_is_in_help():
    assert keybindings.load()[0]["editor"] == [("c-g",)]
    listed = {name for _t, names in tui.HELP_GROUPS for name in names}
    for name in ("/copy", "/diff", "/context", "/init", "/fork", "/btw", "/sound"):
        assert name in tui.SLASH and name in listed


def test_context_sets_when_older_turns_are_summarized(app, capsys):
    from vesper.onboarding import load_config
    for typed, saved in (('200k', 200_000), ('1.5M', 1_500_000), ('64000', 64_000), ('auto', 0)):
        app.command(f'/context {typed}')
        assert load_config()['compact_at'] == saved, typed
    app.command('/context 50k')
    app.command('/context soon')
    app.command('/context 12')
    assert load_config()['compact_at'] == 50_000
    app.command('/context auto')  # the settings file outlives this test
    out = capsys.readouterr().out
    assert 'Older turns are summarized at 50K' in out and '/context 200k' in out
