"""/undo covers files that a command changed: seen by comparing the repository before and after it."""

import os
import subprocess
import sys
import time

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from vesper import shellwatch
from vesper.coder import Session
from vesper.store import Store
from vesper.workspace import ToolError, Workspace

pytestmark = pytest.mark.skipif(subprocess.run(["git", "--version"], capture_output=True).returncode != 0,
                                reason="git is not installed")


class Fake(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=30).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    for args in (("init", "-q", "-b", "main"), ("config", "user.name", "Ada"), ("config", "user.email", "ada@example.com"),
                 ("config", "commit.gpgsign", "false"), ("config", "core.hooksPath", str(tmp_path / "hooks")),
                 ("config", "core.autocrlf", "false")):
        git(repo, *args)
    (repo / "clean.py").write_bytes(b"clean = 1\n")
    (repo / "src" / "a b é.py").write_bytes(b"dirty = 0\n")
    (repo / ".gitignore").write_bytes(b"*.log\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "start")
    (repo / "src" / "a b é.py").write_bytes(b"dirty = 'my own work'\r\n\xff")
    (repo / "new.txt").write_bytes(b"untracked\n")
    (repo / "keep.log").write_bytes(b"ignored\n")
    return repo.resolve()


@pytest.fixture
def run(repo, tmp_path):
    """run(code) runs that Python in the repository through the run_command tool. run.session is the chat."""
    store = Store(tmp_path / "t.db")
    session = Session(Fake(messages=iter([])), Workspace(repo, mode="yolo"), store, session_id=store.create_session(repo))
    session._saved, session._turn_id = True, 100

    def run(code, **kwargs):
        script = tmp_path / "do.py"
        script.write_text("import os, shutil, subprocess, time\nfrom pathlib import Path\n" + code, encoding="utf-8")
        return session.workspace.run_command(f'"{sys.executable}" "{script}"', **kwargs)
    run.session, run.store = session, store
    yield run
    store.close()


def names(paths):
    return sorted(os.path.basename(p) for p in paths)


def test_deleted_files_come_back_byte_for_byte(repo, run):
    before = {p: (repo / p).read_bytes() for p in ("clean.py", "src/a b é.py", "new.txt")}
    out = run("shutil.rmtree('src')\nPath('clean.py').unlink()\nPath('new.txt').unlink()")
    assert out.endswith("\n[changed: clean.py, new.txt, src/a b é.py]")
    again = Session(Fake(messages=iter([])), Workspace(repo), run.store, session_id=run.session.id)  # after a restart
    assert names(again.undo()) == ["a b é.py", "clean.py", "new.txt"]
    assert {p: (repo / p).read_bytes() for p in before} == before
    assert again.undo() == []


def test_changed_and_new_files(repo, run):
    run("Path('clean.py').write_text('formatted')\nPath('made.txt').write_text('x')\nPath('src/a b é.py').write_text('y')")
    assert {(c["path"].rpartition(os.sep)[2], c["status"]) for c in run.session.changes()} == {
        ("clean.py", "modified"), ("made.txt", "added"), ("a b é.py", "modified")}
    run.session.undo()
    assert (repo / "clean.py").read_bytes() == b"clean = 1\n" and not (repo / "made.txt").exists()
    assert (repo / "src" / "a b é.py").read_bytes() == b"dirty = 'my own work'\r\n\xff"


def test_git_restore_does_not_lose_the_users_work(repo, run):
    run("subprocess.run(['git', 'checkout', '--', 'src'])")
    assert (repo / "src" / "a b é.py").read_bytes() == b"dirty = 0\n"
    run.session.undo()
    assert (repo / "src" / "a b é.py").read_bytes() == b"dirty = 'my own work'\r\n\xff"


@pytest.mark.parametrize("moves", [["checkout", "-q", "-b", "other"], ["commit", "-qam", "x"], ["stash", "-q"]])
def test_nothing_is_kept_when_git_itself_moved(repo, run, moves):
    out = run(f"Path('clean.py').write_text('z')\nsubprocess.run(['git', *{moves}])")
    assert "[changed" not in out and run.session.undo() == []


def test_a_file_that_changed_again_is_left_alone(repo, run):
    run("Path('clean.py').write_text('by the command')\nPath('new.txt').write_text('by the command')")
    (repo / "clean.py").write_text("the user went on")
    assert names(run.session.undo()) == ["new.txt"]
    assert (repo / "clean.py").read_text() == "the user went on" and "clean.py" in run.session.undo_note


def test_a_file_that_was_only_hidden_from_git_is_not_deleted(repo, run):
    time.sleep(0.05)
    run("Path('.gitignore').write_text('')")
    run.session.undo()
    assert (repo / "keep.log").read_bytes() == b"ignored\n" and (repo / ".gitignore").read_bytes() == b"*.log\n"


def test_caches_secrets_and_links_are_not_kept(repo, run):
    out = run("Path('src/__pycache__').mkdir()\nPath('src/__pycache__/a.pyc').write_text('x')\nPath('server.pem').write_text('x')\n"
              "try: os.symlink('clean.py', 'link')\nexcept OSError: pass")
    assert "[changed" not in out and run.session.undo() == []


def test_an_edit_and_a_command_in_one_turn(repo, run):
    ws = run.session.workspace
    ws.read_file("clean.py")
    ws.edit_file("clean.py", "clean = 1", "clean = 2")
    run("Path('clean.py').write_text('formatted')")
    run("Path('new.txt').write_text('formatted')")
    ws.read_file("new.txt")
    ws.edit_file("new.txt", "formatted", "edited")
    assert run.store.command_files(run.session.id) == {}  # both are the agent's own edits now: auto-commit takes them
    run.session.undo()
    assert (repo / "clean.py").read_bytes() == b"clean = 1\n" and (repo / "new.txt").read_bytes() == b"untracked\n"


def test_auto_commit_leaves_out_what_only_a_command_changed(repo, run):
    from pathlib import Path

    ws = run.session.workspace
    ws.read_file("clean.py")
    ws.edit_file("clean.py", "clean = 1", "clean = 2")
    run("Path('made.txt').write_text('x')")
    event = run.session._commit_turn(Path(repo), 0, set(), "change it")
    assert names(event["files"]) == ["clean.py"] and git(repo, "show", "--name-only", "--format=") == "clean.py"


def test_commands_do_not_start_the_checks_or_a_review(repo, run):
    run.session._edited, run.session._review_due = False, False
    run("Path('clean.py').write_text('z')")
    assert run.session._edited is False and run.session._review_due is False


def test_a_stopped_or_late_command_can_be_undone(repo, run):
    out = run("Path('clean.py').write_text('half')\ntime.sleep(30)", timeout=2)
    assert "did not finish" in out and "[changed: clean.py]" in out
    run.session.undo()
    assert (repo / "clean.py").read_bytes() == b"clean = 1\n"
    ws, real = run.session.workspace, run.session.workspace._run

    def stopped(*a, **kw):
        real(*a, **kw)
        ws.cancel()
        return -9, ""
    ws._run = stopped
    with pytest.raises(ToolError, match=r"\[changed: clean.py\]"):
        run("Path('clean.py').write_text('half')")
    assert names(run.session.undo()) == ["clean.py"]


def test_rewind_and_checkpoints_cover_commands(repo, run):
    run("Path('clean.py').write_text('one')")
    run.session._turn_id = 200
    run("Path('clean.py').write_text('two')\nPath('new.txt').unlink()")
    assert [len(c["files"]) for c in run.session.checkpoints()] == [2, 1]
    (repo / "new.txt").write_text("written again by the user")
    assert names(run.session.restore_checkpoint("vesper-turn-100")) == ["clean.py"]
    assert (repo / "clean.py").read_bytes() == b"clean = 1\n" and "new.txt" in run.session.undo_note
    assert run.store.command_files(run.session.id) == {}


@pytest.mark.skipif(os.name == "nt", reason="no executable bit")
def test_a_deleted_script_is_still_a_program(repo, run):
    (repo / "go.sh").write_text("#!/bin/sh\n")
    (repo / "go.sh").chmod(0o755)
    git(repo, "add", "go.sh")
    git(repo, "commit", "-qm", "go")
    run("Path('go.sh').unlink()")
    run.session.undo()
    assert os.access(repo / "go.sh", os.X_OK)


def test_line_endings_come_back_as_git_wrote_them(repo, run):
    git(repo, "config", "core.autocrlf", "true")
    (repo / "clean.py").unlink()
    git(repo, "checkout", "--", "clean.py")
    assert (repo / "clean.py").read_bytes() == b"clean = 1\r\n"
    run("Path('clean.py').write_text('z')")
    run.session.undo()
    assert (repo / "clean.py").read_bytes() == b"clean = 1\r\n"


def test_too_much_is_not_kept_in_part(repo, run, monkeypatch):
    monkeypatch.setattr(shellwatch, "MAX_FILES", 3)
    out = run("for i in range(4): Path(f'f{i}').write_text('x')")
    assert "[changed" not in out and run.session.undo() == []
    assert any(kind == "notice" and "undo" in data["text"] for kind, data in run.session._pending)


def test_where_nothing_is_watched(repo, run, tmp_path, monkeypatch):
    assert shellwatch.look(tmp_path) is None  # not a repository
    monkeypatch.setattr("pathlib.Path.home", lambda: repo)
    assert shellwatch.look(repo) is None  # the home folder is one: far too much
    looks = []
    monkeypatch.setattr(shellwatch, "look", lambda *a: looks.append(a))
    run.session.workspace.run_command("git status")
    assert looks == []


def test_a_slow_repository_is_not_looked_at_again(repo, monkeypatch):
    monkeypatch.setattr(shellwatch, "SLOW_S", 0.0)
    ws = Workspace(repo, mode="yolo")
    ws.on_command = lambda *a: None
    looks, real = [], shellwatch.look
    monkeypatch.setattr(shellwatch, "look", lambda *a: looks.append(a) or real(*a))
    ws.run_command("echo one > one.txt")
    ws.run_command("echo two > two.txt")
    assert len(looks) == 1


def test_the_whole_way_through_the_agent(repo, tmp_path):
    script = tmp_path / "do.py"
    script.write_text("open('clean.py', 'w').write('z')")
    call = AIMessage("", tool_calls=[{"name": "run_command", "args": {"command": f'"{sys.executable}" "{script}"'}, "id": "1"}])
    store = Store(tmp_path / "t.db")
    s = Session(Fake(disable_streaming=True, messages=iter([call, AIMessage("done")])), Workspace(repo, mode="yolo"), store)
    events = list(s.ask("format it"))
    assert any(kind == "tool_end" and data["output"].endswith("[changed: clean.py]") for kind, data in events)
    assert names(s.undo()) == ["clean.py"] and (repo / "clean.py").read_bytes() == b"clean = 1\n"
    store.close()


def test_undo_says_why_when_everything_was_left_alone(repo, run):
    run("Path('clean.py').write_text('by the command')")
    (repo / "clean.py").write_text("the user went on")
    assert run.session.undo() == [] and "clean.py" in run.session.undo_note
    assert run.session.undo() == [] and run.session.undo_note == ""
