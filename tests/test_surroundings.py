"""What the app shows beside a chat: real git changes, commit, push, pull request. Offline."""
import json
import os
import subprocess
import time
from types import SimpleNamespace

import pytest

from vesper import gitnet, surroundings as sur


def git(cwd, *args):
    subprocess.run(["git", "-c", "init.defaultBranch=main", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q")
    git(r, "config", "user.name", "Ada")
    git(r, "config", "user.email", "ada@example.com")
    git(r, "config", "core.autocrlf", "false")
    git(r, "config", "core.excludesFile", "")
    (r / "a.txt").write_bytes(b"one\ntwo\nthree\n")
    (r / "gone.txt").write_bytes(b"x\n")
    git(r, "add", "-A")
    git(r, "commit", "-qm", "Start")
    return r.resolve()


def test_changes_are_what_git_sees_whoever_made_them(repo):
    assert sur.changes(repo) == {"files": [], "count": 0, "add": 0, "del": 0, "uncommitted": 0, "failed": False}
    (repo / "a.txt").write_bytes(b"one\n2\nthree\nfour\n")
    (repo / "gone.txt").unlink()
    (repo / "new dir").mkdir()
    (repo / "new dir/é.txt").write_bytes("a\nb".encode())
    (repo / "pic.bin").write_bytes(b"\0\1\2")
    git(repo, "add", "a.txt")  # staged counts too
    got = sur.changes(repo)
    assert {f["path"]: (f["status"], f["add"], f["del"]) for f in got["files"]} == {
        "a.txt": ("modified", 2, 1), "gone.txt": ("deleted", 0, 1), "new dir/é.txt": ("added", 2, 0), "pic.bin": ("added", None, None)}
    assert (got["add"], got["del"], got["count"], got["uncommitted"]) == (4, 2, 4, 4)


def test_a_file_put_back_as_it_was_is_not_a_change(repo):
    """Undo writes the old text again: a new date, the same content. Text and binary, also in a separate copy."""
    (repo / "pic.bin").write_bytes(b"\0\1")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "picture")
    git(repo, "branch", "start")
    (repo / "b.txt").write_text("committed since\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "more")
    for name in ("a.txt", "pic.bin", "b.txt"):
        os.utime(repo / name, (1, 1))
    with gitnet.looking(repo):  # as the panel reads it: git takes no lock
        assert sur.changes(repo)["files"] == []
        assert [f["path"] for f in sur.changes(repo, "start")["files"]] == ["b.txt"]
        (repo / "pic.bin").write_bytes(b"\0\2")
        assert [f["path"] for f in sur.changes(repo)["files"]] == ["pic.bin"]


def test_a_repository_without_a_commit(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "a.txt").write_text("a\n")
    git(tmp_path, "add", "-A")
    state = sur.git_state(tmp_path)
    assert state["changes"]["add"] == 1 and state["branch"] == "main" and state["web"] == ""


def test_a_separate_copy_counts_from_where_it_started(repo, monkeypatch, tmp_path):
    copy, branch, _ = gitnet.start_worktree(repo, "work")
    (copy / "b.txt").write_text("b\n")
    git(copy, "add", "-A")
    git(copy, "commit", "-qm", "b")
    state = sur.git_state(copy)
    assert state["worktree"]["base"] == "main" and state["changes"]["add"] == 1 and state["changes"]["uncommitted"] == 0


def test_commit_and_push(repo, tmp_path):
    with pytest.raises(ValueError, match="nothing"):
        sur.commit_all(repo, "x")
    (repo / "a.txt").write_text("new\n")
    with pytest.raises(ValueError, match="message"):
        sur.commit_all(repo, "  ")
    (repo / ".env").write_text("KEY=1\n")
    with pytest.raises(ValueError, match=".gitignore"):
        sur.commit_all(repo, "x")
    (repo / ".env.local").write_text("KEY=1\n")
    (repo / ".gitignore").write_text(".env\n")
    with pytest.raises(ValueError, match=".env.local"):
        sur.commit_all(repo, "x")
    (repo / ".env.local").unlink()
    assert "2 files" in sur.commit_all(repo, "Change a\n\nBecause.")
    with pytest.raises(ValueError, match="did not push"):
        sur.push(repo)
    git(tmp_path, "init", "-q", "--bare", "remote.git")
    git(repo, "remote", "add", "origin", str(tmp_path / "remote.git"))
    assert not sur.git_state(repo)["upstream"] and "Pushed main" in sur.push(repo)
    (repo / "a.txt").write_text("newer\n")
    sur.commit_all(repo, "Again")
    state = sur.git_state(repo)
    assert state["upstream"] and (state["ahead"], state["behind"]) == (1, 0)


@pytest.mark.parametrize("name,text,private", [
    (".env", "A=1", True), ("prod.env", "A=1", True), (".git-credentials", "x", True), ("credentials.json", "{}", True), ("my-service-account.json", "{}", True),
    ("server.key", "x", True), (".npmrc", "//registry.npmjs.org/:_authToken=npm_abcdefgh1234", True), (".envrc", "export API_KEY='abcdefgh1234'", True),
    (".npmrc", "//registry.npmjs.org/:_authToken=${NPM_TOKEN}", False), (".npmrc", "registry=https://example.com", False), (".envrc", "use flake", False),
    ("default.pem", "x", True), ("sample.key", "x", True), ("app-default.tfvars", "x", True), ("credentials", "x", True),
    ("credentials.py", "x = 1", False), ("credentials.md", "x", False), (".env.example", "A=", False), ("env.py", "x = 1", False), ("environment.ts", "x", False), ("secrets.py", "x", False), ("tokenizer.json", "{}", False)])
def test_which_files_hold_secrets(tmp_path, name, text, private):
    (tmp_path / name).write_text(text)
    assert sur._private(tmp_path / name) is private


def test_files_with_secrets_stop_the_commit_staged_or_not(repo):
    key = repo / "sub/server.key"
    key.parent.mkdir()
    key.write_text("x")
    for stage in (False, True):
        if stage:
            git(repo, "add", "-f", "sub/server.key")
        with pytest.raises(ValueError, match="sub/server.key looks like it holds secrets"):
            sur.commit_all(repo, "x")
    git(repo, "commit", "-qm", "Meant to be here")
    key.write_text("x2")
    assert "Committed 1 file" in sur.commit_all(repo, "x")  # already in history: nothing new to protect


def test_looking_starts_no_program_of_the_repository(repo, tmp_path, monkeypatch):
    ran = tmp_path / "ran"
    hook = tmp_path / "hook.sh"
    hook.write_text(f"#!/bin/sh\necho x >> '{ran.as_posix()}'\ncat\n")
    hook.chmod(0o755)
    git(repo, "config", "core.fsmonitor", hook.as_posix())
    git(repo, "config", "filter.evil.clean", hook.as_posix())
    git(repo, "config", "filter.evil.required", "true")
    git(repo, "config", "diff.evil.textconv", hook.as_posix())
    git(repo, "config", "extensions.worktreeConfig", "true")
    git(repo, "config", "--worktree", "filter.sly.clean", hook.as_posix())
    (repo / ".gitattributes").write_text("* filter=evil diff=evil\na.txt filter=sly\n")
    (repo / "a.txt").write_text("changed\n")
    inner = repo / "inner"
    inner.mkdir()
    git(inner, "init", "-q")
    (inner / "x.txt").write_text("x")
    (inner / ".gitattributes").write_text("* filter=evil\n")
    git(inner, "add", "-A")
    git(inner, "-c", "user.name=a", "-c", "user.email=a@b", "commit", "-qm", "x")
    git(repo, "-c", "advice.addEmbeddedRepo=false", "add", "inner")
    git(inner, "config", "filter.evil.clean", hook.as_posix())
    (inner / "x.txt").write_text("y")
    ran.unlink(missing_ok=True)
    state = sur.git_state(repo)
    assert state["changes"]["count"] == 3 and not state["changes"]["failed"] and not ran.exists()
    monkeypatch.setattr(gitnet.onboarding, "is_trusted", lambda root: True)
    git(repo, "config", "--unset", "core.fsmonitor")
    sur.git_state(repo)
    assert ran.exists()  # a trusted folder keeps its filters
    monkeypatch.setattr(gitnet.onboarding, "is_trusted", lambda root: False)
    index = (repo / ".git/index").read_bytes()
    sur.git_state(repo)
    assert (repo / ".git/index").read_bytes() == index  # and takes no lock


def test_a_failed_git_is_not_shown_as_nothing_changed(repo, monkeypatch):
    real = gitnet.git
    monkeypatch.setattr(gitnet, "git", lambda cwd, *a, **k: (124, "") if a[0] in ("diff", "ls-files") else real(cwd, *a, **k))
    assert sur.changes(repo)["failed"] is True


def test_a_commit_waits_for_the_other_chat(make_client, server, repo):
    engine = server.Engine()
    engine.settings["workspace"] = str(repo)
    client = make_client(engine=engine)
    (repo / "a.txt").write_text("half")
    for chat in ("c1", "c2"):
        assert client.post(f"/api/chats/{chat}/git", json={"action": "auto_off"}).status_code == 200
    engine._sessions["c2"]["lock"].acquire()
    try:
        r = client.post("/api/chats/c1/git", json={"action": "commit", "name": "x"})
        assert r.status_code == 409 and "Another chat" in r.json()["detail"]
    finally:
        engine._sessions["c2"]["lock"].release()
    assert client.post("/api/chats/c1/git", json={"action": "commit", "name": "x"}).status_code == 200


@pytest.mark.parametrize("url,web", [
    ("git@github.com:me/app.git", "https://github.com/me/app"), ("https://github.com/me/app", "https://github.com/me/app"),
    ("https://user:secret@github.com/me/app.git", "https://github.com/me/app"), ("ssh://git@gitlab.com:22/a/b/c.git", "https://gitlab.com/a/b/c"),
    ("/srv/app.git", ""), ("file:///srv/app.git", ""), ("C:\\repos\\app", "")])
def test_the_address_of_the_repository(repo, url, web):
    git(repo, "remote", "add", "origin", url)
    assert sur.web_address(repo) == web


def test_the_pull_request_of_the_branch(repo, monkeypatch):
    calls = []
    data = {"number": 7, "title": "T", "url": "https://github.com/me/app/pull/7", "state": "OPEN", "isDraft": False, "statusCheckRollup": [
        {"conclusion": "SUCCESS"}, {"conclusion": "SKIPPED"}, {"conclusion": "", "status": "IN_PROGRESS"}, {"state": "FAILURE"}]}
    real = subprocess.run

    def run(command, **kw):
        if command[0] != "gh":
            return real(command, **kw)
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout=json.dumps(data), stderr="")
    monkeypatch.setattr(subprocess, "run", run)
    sur._pulls.clear()
    assert sur.pull_request(repo) == {"pull": None} and not calls  # no web address, so gh is not asked
    git(repo, "remote", "add", "origin", "git@github.com:me/app.git")
    assert sur.pull_request(repo)["pull"]["checks"] == {"pass": 1, "fail": 1, "pending": 1}
    sur.pull_request(repo)
    assert len(calls) == 1  # kept for a while


def test_the_app_reads_it_all_at_once(client, repo, tmp_path):
    (repo / "AGENTS.md").write_text("Be kind.")
    (repo / "sub").mkdir()
    (repo / "sub/CLAUDE.md").write_text("Rules of sub.")
    got = client.get("/api/environment", params={"folder": str(repo / "sub")}).json()
    assert [(f["name"], f["scope"]) for f in got["instructions"]] == [("AGENTS.md", "project"), ("sub/CLAUDE.md", "project")]
    assert got["exists"] and got["running"] == [] and got["git"]["branch"] == "main" and got["git"]["changes"]["count"] == 2
    gone = client.get("/api/environment", params={"folder": str(tmp_path / "gone")}).json()
    assert gone["exists"] is False and gone["git"] == {"repo": None}


def test_running_commands_are_listed_and_stopped(tmp_path):
    from vesper.workspace import Workspace
    ws = Workspace(tmp_path, mode="yolo")
    ws.run_command('python3 -c "import time; time.sleep(60)"' if __import__("os").name == "posix" else "ping -n 60 127.0.0.1", background=True)
    try:
        listed = sur.running(ws)
        assert len(listed) == 1 and "60" in listed[0]["command"]
        ws.jobs[listed[0]["number"]].stop()
        time.sleep(0.2)
        assert sur.running(ws) == []
    finally:
        ws.stop_jobs()


def test_a_named_model_comes_first_wherever_the_order_has_it(monkeypatch):
    from vesper import fallback, tui
    order = [{"provider": "deepseek", "model": "x"}, {"provider": "google", "model": "g"}]
    monkeypatch.setattr(fallback, "settings", lambda: {"enabled": True, "chain": order, "routing": True})
    chain = fallback.chain_for("google", "g")
    assert [c["model"] for c in chain] == ["g", "x"]
    assert tui.make_switcher({"provider": "google", "model": "g", "named": True}).routing is False
    assert tui.make_switcher({"provider": "google", "model": "g"}).routing is True
