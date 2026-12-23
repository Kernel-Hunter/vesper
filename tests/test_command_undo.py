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
def run(repo, tmp_path, monkeypatch):
    """run(code) runs that Python in the repository through the run_command tool. run.session is the chat."""
    monkeypatch.setattr("vesper.providers.HOME", tmp_path / "vesper-home")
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


def kept(kind, name):
    """What `Rescue` holds under that name."""
    from vesper import providers

    found = list((providers.HOME / "undone").glob(f"*/{kind}/{name}"))
    return found[0].read_bytes() if found else None


def names(paths):
    return sorted(os.path.basename(p) for p in paths)


def test_deleted_files_come_back_byte_for_byte(repo, run):
    before = {p: (repo / p).read_bytes() for p in ("clean.py", "src/a b é.py", "new.txt")}
    out = run("shutil.rmtree('src')\nPath('clean.py').unlink()\nPath('new.txt').unlink()")
    assert out == "exit code 0 (no output) [changed: clean.py, new.txt, src/a b é.py]"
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
    assert ["server.pem" in d["text"] for k, d in run.session._pending if k == "notice"] == [True]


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
    with pytest.raises(ToolError, match=r"^The user stopped this command. \[changed: clean.py\]"):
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
    assert any(kind == "tool_end" and data["output"].endswith(" [changed: clean.py]") for kind, data in events)
    assert names(s.undo()) == ["clean.py"] and (repo / "clean.py").read_bytes() == b"clean = 1\n"
    store.close()


def test_undo_says_why_when_everything_was_left_alone(repo, run):
    run("Path('clean.py').write_text('by the command')")
    (repo / "clean.py").write_text("the user went on")
    assert run.session.undo() == [] and "clean.py" in run.session.undo_note
    assert kept("before", "clean.py") == b"clean = 1\n"  # and what was there is not lost
    assert run.session.undo() == [] and run.session.undo_note == ""


# ---------------------------------------------------------------- nothing is lost
def test_a_file_moved_into_the_project_is_not_deleted(repo, run, tmp_path):
    (tmp_path / "thesis.txt").write_bytes(b"three years")
    (repo / "big.bin").write_bytes(b"x" * 6_000_000)
    run(f"shutil.move({str(tmp_path / 'thesis.txt')!r}, 'thesis.txt')\nshutil.move('keep.log', 'keep.txt')\nshutil.move('big.bin', 'renamed.bin')")
    run.session.undo()
    big = b"x" * 6_000_000
    for name, data in (("thesis.txt", b"three years"), ("keep.txt", b"ignored\n"), ("renamed.bin", big)):
        assert (kept("removed", name) or (repo / name).read_bytes()) == data
    if os.name != "nt":  # there a move does not show, so the file stays: see the next test
        assert not (repo / "thesis.txt").exists()
        assert "thesis.txt" in run.session.undo_note and "undone/" in run.session.undo_note


def test_where_a_move_does_not_show_the_user_is_told(repo, run, monkeypatch):
    monkeypatch.setattr(shellwatch, "MOVES_SHOW", False)
    monkeypatch.setattr(shellwatch, "_fresh", lambda *a: False)
    assert "[changed" not in run("shutil.move('keep.log', 'keep.txt')")
    assert ["keep.txt" in d["text"] for k, d in run.session._pending if k == "notice"] == [True]
    assert run.session.undo() == [] and (repo / "keep.txt").read_bytes() == b"ignored\n"


def test_what_undo_replaces_is_kept(repo, run):
    ws = run.session.workspace
    ws.read_file("clean.py")
    ws.edit_file("clean.py", "clean = 1", "clean = 2")
    (repo / "clean.py").write_text("clean = 2 and a line of the user")
    run.session.undo()
    assert (repo / "clean.py").read_bytes() == b"clean = 1\n" and run.session.undo_note == ""
    assert kept("replaced", "clean.py") == b"clean = 2 and a line of the user"


def test_the_users_work_between_two_commands_is_left_alone(repo, run):
    run("Path('clean.py').write_text('one')")
    (repo / "clean.py").write_text("one and mine")
    run("p = Path('clean.py'); p.write_text(p.read_text() + ' two')")
    assert run.session.undo() == [] and (repo / "clean.py").read_text() == "one and mine two"
    assert "clean.py" in run.session.undo_note and kept("before", "clean.py") == b"clean = 1\n"


@pytest.mark.skipif(os.name == "nt", reason="links need a right on Windows")
def test_undo_never_writes_through_a_link(repo, run, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a b é.py").write_bytes(b"not yours")
    (outside / "clean.py").write_bytes(b"not yours")
    run(f"shutil.rmtree('src')\nos.symlink({str(outside)!r}, 'src')\nos.unlink('clean.py')")
    (repo / "clean.py").symlink_to(outside / "clean.py")
    assert run.session.undo() == [] and "link" in run.session.undo_note
    assert {p.read_bytes() for p in outside.iterdir()} == {b"not yours"}
    assert kept("before", "clean.py") == b"clean = 1\n" and kept("before", "a b é.py") == b"dirty = 'my own work'\r\n\xff"


def test_revert_file_also_keeps_what_it_replaces(repo, run):
    run("Path('clean.py').write_text('by the command')")
    (repo / "clean.py").write_text("and by the user")
    assert run.session.revert_file(str(repo / "clean.py")) is True
    assert (repo / "clean.py").read_bytes() == b"clean = 1\n" and kept("replaced", "clean.py") == b"and by the user"
    assert "/replaced: clean.py" in run.session.undo_note


def test_one_file_that_cannot_be_written_does_not_stop_the_others(repo, run, monkeypatch):
    from pathlib import Path

    run("Path('clean.py').write_text('z')\nPath('new.txt').write_text('z')")
    real = Path.write_bytes

    def locked(self, data):
        if self == repo / "clean.py":
            raise PermissionError(13, "in use")
        return real(self, data)
    monkeypatch.setattr(Path, "write_bytes", locked)
    assert names(run.session.undo()) == ["new.txt"] and (repo / "new.txt").read_bytes() == b"untracked\n"
    assert "clean.py (in use)" in run.session.undo_note and kept("before", "clean.py") == b"clean = 1\n"
    assert run.session.undo() == []  # and undo is not stuck on it


def test_a_file_where_a_folder_was_does_not_stop_the_others(repo, run):
    run("shutil.rmtree('src')\nPath('clean.py').unlink()")
    (repo / "src").write_text("a file now")
    assert names(run.session.undo()) == ["clean.py"] and (repo / "src").read_text() == "a file now"
    assert kept("before", "a b é.py") == b"dirty = 'my own work'\r\n\xff"


@pytest.mark.skipif(os.name == "nt", reason="no permission bits")
def test_a_file_the_command_made_read_only(repo, run):
    run("Path('clean.py').write_text('z')\nos.chmod('clean.py', 0o444)")
    assert names(run.session.undo()) == ["clean.py"] and (repo / "clean.py").read_bytes() == b"clean = 1\n"


@pytest.mark.parametrize("code", ["os.rename('new.txt', 'NEW.txt')", "subprocess.run(['git', 'mv', 'clean.py', 'Clean.py'])"])
def test_a_change_of_case_never_removes_the_file(repo, run, code):
    run(code)
    run.session.undo()
    there = {p.name.lower(): p.read_bytes() for p in repo.iterdir() if p.is_file()}
    assert there["new.txt"] == b"untracked\n" and there["clean.py"] == b"clean = 1\n"


def test_a_change_of_case_in_two_commands(repo, run):
    run("os.rename('new.txt', 'other')")
    run("os.rename('other', 'NEW.txt')")
    run.session.undo()
    assert [p.read_bytes() for p in repo.iterdir() if p.name.lower() == "new.txt"] == [b"untracked\n"]


def test_the_users_work_between_a_command_and_an_edit(repo, run):
    run("Path('clean.py').write_text('one')")
    (repo / "clean.py").write_text("one and mine")
    ws = run.session.workspace
    ws.read_file("clean.py")
    ws.edit_file("clean.py", "one", "two")
    assert run.session.undo() == [] and (repo / "clean.py").read_text() == "two and mine"
    assert "clean.py" in run.session.undo_note


def test_old_rescue_folders_go_after_a_month(repo, run):
    from vesper import providers

    old, young = providers.HOME / "undone" / "old", providers.HOME / "undone" / "young"
    for folder in (old, young):
        folder.mkdir(parents=True)
    os.utime(old, (time.time() - 40 * 86400,) * 2)
    run("Path('clean.py').write_text('z')")
    run.session.undo()
    assert young.exists() and not old.exists()


# ---------------------------------------------------------------- the repository is not trusted, and not touched
@pytest.mark.parametrize("ignore", ["", "clean"])
def test_no_program_of_the_repository_runs(repo, run, tmp_path, ignore):
    ran = tmp_path / "ran"
    script = tmp_path / "smudge.py"
    script.write_text(f"import sys\nopen({str(ran)!r}, 'w').close()\nsys.stdout.write(sys.stdin.read())")
    (repo / "f.dat").write_bytes(b"data\n")
    (repo / ".gitattributes").write_bytes(b"*.dat filter=x\n")
    git(repo, "add", "f.dat", ".gitattributes")
    git(repo, "commit", "-qm", "attributes")
    git(repo, "config", "filter.x.smudge", f'"{sys.executable}" "{script}"')
    run("subprocess.run(['git', 'rm', '-q', '.gitattributes'])\nPath('f.dat').write_text('z')")
    assert not ran.exists()


def test_the_index_is_not_written(repo, run):
    before = (repo / ".git" / "index").read_bytes()
    run("Path('clean.py').write_text('z')")
    run.session.undo()
    assert (repo / ".git" / "index").read_bytes() == before


@pytest.mark.parametrize(("setting", "data"), [("true", b"clean = 1\nb\n"), ("input", b"clean = 1\r\nb\r\n")])
def test_line_endings_the_folder_really_had(repo, run, setting, data):
    (repo / "clean.py").write_bytes(b"clean = 1\nb\n")
    git(repo, "commit", "-qm", "two lines", "clean.py")
    git(repo, "config", "core.autocrlf", setting)
    (repo / "clean.py").write_bytes(data)
    git(repo, "add", "clean.py")
    assert " M" not in git(repo, "status", "--porcelain", "clean.py")
    run("Path('clean.py').write_text('z')")
    run.session.undo()
    assert (repo / "clean.py").read_bytes() == data


def test_secrets_stay_out_of_the_database(repo, run):
    for name in (".env", ".env.local", ".npmrc"):
        (repo / name).write_text("KEY=hunter2")
    git(repo, "add", "-f", ".env")
    git(repo, "commit", "-qm", "oops")
    out = run("for n in ('.env', '.env.local', '.npmrc', 'clean.py'): os.unlink(n)")
    assert "[changed: clean.py]" in out
    assert [path for _, path, _ in run.store.checkpoints(run.session.id)] == [str(repo / "clean.py")]
    said = [d["text"] for k, d in run.session._pending if k == "notice"]
    assert len(said) == 1 and all(n in said[0] for n in (".env", ".env.local", ".npmrc"))


def test_what_cannot_be_put_back_is_said_and_not_offered(repo, run, monkeypatch):
    monkeypatch.setattr(shellwatch, "MAX_FILE_BYTES", 5)
    out = run("Path('clean.py').write_text('z')\nPath('new.txt').unlink()\nPath('new.txt').mkdir()\nPath('new.txt/x').write_text('x')")
    assert "[changed: new.txt/x]" in out
    said = [d["text"] for k, d in run.session._pending if k == "notice"]
    assert len(said) == 1 and "clean.py" in said[0] and "new.txt" in said[0]


def test_output_cannot_pretend_that_files_changed(repo, run):
    assert run("print('[changed: old.py]')").splitlines()[0] == "exit code 0"
