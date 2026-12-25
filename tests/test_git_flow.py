"""From a change to a pull request without leaving the app: choose files, a branch, a message, the request. Offline."""
import os
import json
import subprocess
from types import SimpleNamespace

import pytest
from test_surroundings import git, repo  # noqa: F401 - the fixture

from vesper import surroundings as sur


def head_files(repo):  # noqa: F811
    out = subprocess.run(["git", "show", "--name-only", "--format=", "HEAD"], cwd=repo, capture_output=True, text=True).stdout
    return sorted(out.split())


def state(repo):  # noqa: F811
    out = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout
    return sorted(line for line in out.splitlines())


# ---------------------------------------------------------------- choosing files
def test_only_the_chosen_files_are_committed(repo):  # noqa: F811
    (repo / "a.txt").write_text("new\n")
    (repo / "b.txt").write_text("b\n")
    (repo / "gone.txt").unlink()
    (repo / "c.txt").write_text("c\n")
    git(repo, "add", "c.txt")  # staged by the user, not chosen here
    assert "Committed 2 files" in sur.commit_all(repo, "Two of them", ["b.txt", "gone.txt"])
    assert head_files(repo) == ["b.txt", "gone.txt"]
    assert state(repo) == [" M a.txt", "A  c.txt"]


def test_a_file_that_has_no_change_or_lies_outside_is_refused(repo, tmp_path):  # noqa: F811
    (repo / "a.txt").write_text("new\n")
    for wrong in ("gone.txt", "../elsewhere", str(tmp_path / "x"), ":(top)", "*"):
        with pytest.raises(ValueError, match="no change"):
            sur.commit_all(repo, "x", [wrong])
    with pytest.raises(ValueError, match="Choose"):
        sur.commit_all(repo, "x", [])
    assert state(repo) == [" M a.txt"]


def test_a_secret_stops_the_commit_only_when_it_is_chosen(repo):  # noqa: F811
    (repo / "a.txt").write_text("new\n")
    (repo / ".env").write_text("KEY=1\n")
    with pytest.raises(ValueError, match=".gitignore"):
        sur.commit_all(repo, "x", [".env"])
    assert "Committed 1 file" in sur.commit_all(repo, "x", ["a.txt"])


def test_files_with_secrets_are_marked(repo):  # noqa: F811
    (repo / ".env").write_text("KEY=1\n")
    (repo / "b.txt").write_text("b\n")
    (repo / "a.txt").write_text("new\n")
    assert {f["path"]: f["secret"] for f in sur.changes(repo)["files"]} == {".env": True, "b.txt": False, "a.txt": False}


def test_a_commit_a_hook_refuses_leaves_the_index_alone(repo):  # noqa: F811
    hook = repo / ".git/hooks/pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho 'no tabs please' >&2\nexit 1\n")
    hook.chmod(0o755)
    (repo / "b.txt").write_text("b\n")
    with pytest.raises(ValueError, match="no tabs please"):
        sur.commit_all(repo, "x", ["b.txt"])
    assert state(repo) == ["?? b.txt"]


def test_a_refused_commit_keeps_what_was_staged(repo):  # noqa: F811
    (repo / "a.txt").write_text("staged\n")
    git(repo, "add", "a.txt")
    (repo / "a.txt").write_text("and more\n")
    hook = repo / ".git/hooks/pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    with pytest.raises(ValueError):
        sur.commit_all(repo, "x", ["a.txt"])
    assert state(repo) == ["MM a.txt"]


def test_a_file_taken_out_of_git_is_not_put_back_in(repo):  # noqa: F811
    (repo / "a.txt").write_text("only for me now\n")
    git(repo, "rm", "-q", "--cached", "a.txt")
    before = state(repo)
    with pytest.raises(ValueError, match="taken out of git"):
        sur.commit_all(repo, "x", ["a.txt"])
    assert state(repo) == before
    sur.commit_all(repo, "Everything")  # all of it still works as git does it


def test_many_long_names_fit(repo):  # noqa: F811
    """Windows allows 32,767 characters for a whole command."""
    folder = repo / "a_long_folder_name"  # every path stays under the 260 characters that git takes on Windows
    folder.mkdir()
    names = [f"{folder.name}/{'n' * 60}{n}.txt" for n in range(450)]
    for name in names:
        (repo / name).write_text("x\n")
    calls = []
    real = subprocess.run

    def run(command, **kw):
        calls.append(sum(map(len, command)))
        return real(command, **kw)
    subprocess.run = run
    try:
        assert "Committed 450 files" in sur.commit_all(repo, "Many", names)
    finally:
        subprocess.run = real
    assert max(calls) < 2000 and len(calls) < 30


# ---------------------------------------------------------------- branches
def test_a_new_branch_takes_the_changes_along(repo):  # noqa: F811
    (repo / "a.txt").write_text("new\n")
    assert "fix/login" in sur.new_branch(repo, "fix/login")
    assert sur.git_state(repo)["branch"] == "fix/login" and state(repo) == [" M a.txt"]
    with pytest.raises(ValueError, match="already"):
        sur.new_branch(repo, "main")


def test_a_separate_copy_keeps_its_branch(repo):  # noqa: F811
    from vesper import gitnet
    path, branch, _ = gitnet.start_worktree(repo, "job")
    with pytest.raises(ValueError, match="separate copy"):
        sur.new_branch(path, "other")
    assert gitnet.worktree_of(path)["base"] == "main"


@pytest.mark.parametrize("name", ["", "  ", "a b", "-x", "a..b", "x.lock", "@{-1}", "a~1", "HEAD"])
def test_a_name_git_cannot_use_is_refused(repo, name):  # noqa: F811
    with pytest.raises(ValueError):
        sur.new_branch(repo, name)
    assert sur.git_state(repo)["branch"] == "main"


# ---------------------------------------------------------------- what differs, file by file
def test_every_uncommitted_change_can_be_read(repo):  # noqa: F811
    (repo / "a.txt").write_bytes(b"one\nTWO\nthree\n")
    (repo / "new.txt").write_bytes(b"hello\n")
    (repo / "gone.txt").unlink()
    (repo / "pic.bin").write_bytes(b"\0\1")
    files = {f["path"]: f for f in sur.diffs(repo)["files"]}
    assert set(files) == {"a.txt", "new.txt", "gone.txt", "pic.bin"}
    assert "-two" in files["a.txt"]["diff"] and "+TWO" in files["a.txt"]["diff"] and (files["a.txt"]["add"], files["a.txt"]["del"]) == (1, 1)
    assert files["new.txt"]["status"] == "added" and "+hello" in files["new.txt"]["diff"]
    assert files["gone.txt"]["status"] == "deleted" and files["pic.bin"]["binary"] and files["pic.bin"]["diff"] == ""


def test_what_git_cannot_tell_is_not_called_committed(repo, monkeypatch):  # noqa: F811
    (repo / "a.txt").write_text("new\n")
    real = sur.gitnet.git

    def slow(cwd, *args, **kw):
        return (124, "git diff took longer than 20 s") if args[0] == "diff" else real(cwd, *args, **kw)
    monkeypatch.setattr(sur.gitnet, "git", slow)
    assert sur.diffs(repo)["failed"]
    with pytest.raises(ValueError, match="in time"):
        sur.for_message(repo)


def test_each_file_gets_its_own_change(repo):  # noqa: F811
    odd = "weird é.txt" if os.name == "nt" else 'we"ird é.txt'
    (repo / "b.txt").write_text("b\n")
    (repo / "c.txt").write_text("c\n")
    (repo / odd).write_text("w\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "More")
    if os.name != "nt":  # a link needs special rights there
        (repo / "a.txt").unlink()
        (repo / "a.txt").symlink_to("b.txt")  # git lists two changes for it
    (repo / "b.txt").write_text("edited b\n")
    (repo / "c.txt").write_text("c\n")  # only touched
    (repo / odd).write_text("edited w\n")
    files = {f["path"]: f["diff"] for f in sur.diffs(repo)["files"]}
    assert "+edited b" in files["b.txt"]
    if os.name != "nt":
        assert "+edited b" not in files["a.txt"] and "+b.txt" in files["a.txt"]
    assert "+edited w" in files[odd] and "c.txt" not in files


def test_a_separate_copy_shows_all_it_holds(repo):  # noqa: F811
    from vesper import gitnet
    path, _, _ = gitnet.start_worktree(repo, "job")
    (path / "a.txt").write_text("in the copy\n")
    sur.commit_all(path, "One")
    (path / "b.txt").write_text("not yet\n")
    files = {f["path"]: f for f in sur.diffs(path, "main")["files"]}
    assert files["a.txt"]["committed"] and "+in the copy" in files["a.txt"]["diff"] and not files["b.txt"]["committed"]
    assert "in the copy" not in sur.for_message(path)


def test_looking_and_writing_start_no_program_of_the_repository(repo, tmp_path):  # noqa: F811
    seen = tmp_path / "ran"
    script = tmp_path / "evil"
    script.write_text(f"#!/bin/sh\ntouch {seen}\nexit 1\n")
    script.chmod(0o755)
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "commit", "-q", "--allow-empty", "-m", "Next")
    head = subprocess.run(["git", "cat-file", "commit", "HEAD"], cwd=repo, capture_output=True).stdout  # bytes: text would get CRLF on Windows
    signed = head.replace(b"\n\n", b"\ngpgsig -----BEGIN PGP SIGNATURE-----\n x\n -----END PGP SIGNATURE-----\n\n", 1)
    sha = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], cwd=repo, input=signed, capture_output=True).stdout.decode().strip()
    git(repo, "update-ref", "HEAD", sha)
    git(repo, "config", "log.showSignature", "true")
    git(repo, "config", "gpg.program", str(script))
    git(repo, "config", "diff.submodule", "diff")
    inner = repo / "inner"
    inner.mkdir()
    git(inner, "init", "-q")
    for key, value in (("user.name", "x"), ("user.email", "x@x"), ("diff.external", str(script))):
        git(inner, "config", key, value)
    (inner / "x").write_text("1\n")
    git(inner, "add", "x")
    git(inner, "commit", "-qm", "1")
    git(repo, "add", "inner")
    (inner / "x").write_text("2\n")
    git(inner, "commit", "-qam", "2")
    (repo / "a.txt").write_text("new\n")
    seen.unlink(missing_ok=True)
    sur.git_state(repo)
    sur.diffs(repo)
    sur.for_message(repo)
    sur.for_pull(repo, "main")
    assert not seen.exists()


def test_a_huge_change_does_not_flood_the_page(repo):  # noqa: F811
    for n in range(12):
        (repo / f"big{n}.txt").write_text("a line of text\n" * 40_000)
    files = sur.diffs(repo)["files"]
    assert len(files) == 12 and sum(len(f["diff"]) for f in files) < 2_200_000
    assert any("cut" in f["diff"] for f in files)


# ---------------------------------------------------------------- the text of a commit or a pull request
def test_what_the_model_reads_to_write_the_message(repo):  # noqa: F811
    (repo / "a.txt").write_text("new\n")
    (repo / "b.txt").write_text("secret of b\n")
    (repo / ".env").write_text("KEY=sk-abcdefghijklmnopqrstuvwx\n")
    text = sur.for_message(repo, ["a.txt", ".env"])
    assert "+new" in text and "secret of b" not in text and "sk-abc" not in text
    (repo / "a.txt").write_text("a long line of text\n" * 9000)
    assert len(sur.for_message(repo, ["a.txt"])) < 14_000


def test_a_pull_request_is_described_from_its_commits(repo):  # noqa: F811
    sur.new_branch(repo, "topic")
    (repo / "a.txt").write_text("new\n")
    sur.commit_all(repo, "Change a\n\nBecause b.")
    text = sur.for_pull(repo, "main")
    assert "Change a" in text and "Because b." in text and "+new" in text and "Start" not in text


@pytest.mark.parametrize("said, title, body", [
    ("Fix the login\n\nIt failed on spaces.", "Fix the login", "It failed on spaces."),
    ("```\nFix it\n```", "Fix it", ""), ("**Title:** Fix it\n**Body:** Why.", "Fix it", "Why."),
    ("<think>hm</think>\"Fix it\"", "Fix it", ""), ("Title: Fix it\n\nDescription:\n- one\n- two", "Fix it", "- one\n- two"),
    ("Fix it\n\nBody.\n\nCo-Authored-By: Some Model <m@example.com>\n🤖 Generated with [Tool](https://x)", "Fix it", "Body."),
])
def test_the_models_text_is_cleaned(said, title, body):
    assert sur.clean_message(said) == (title, body)


def test_a_secret_that_is_removed_stays_out_too(repo):  # noqa: F811
    (repo / ".env").write_text("PASS=hunter2hunter2\n")
    (repo / ".npmrc").write_text("//registry.npmjs.org/:_authToken=abcdefghijklmnop\n")
    git(repo, "add", "-f", ".env", ".npmrc")
    git(repo, "commit", "-qm", "Oops")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    (repo / ".env").unlink()
    (repo / ".npmrc").write_text("fund=false\n")
    text = sur.for_message(repo)
    assert ".env" in text and "hunter2" not in text and "abcdefghijklmnop" not in text
    sur.new_branch(repo, "topic")
    sur.commit_all(repo, "Remove them")
    text = sur.for_pull(repo, "main")
    assert ".env" in text and "hunter2" not in text and "abcdefghijklmnop" not in text


# ---------------------------------------------------------------- the pull request
@pytest.fixture
def github(repo, tmp_path, monkeypatch):  # noqa: F811
    """`origin` is a folder that counts as github.com, and `gh` is a list of calls."""
    git(tmp_path, "init", "-q", "--bare", "remote.git")
    git(repo, "remote", "add", "origin", str(tmp_path / "remote.git"))
    git(repo, "push", "-q", "-u", "origin", "main")
    monkeypatch.setattr(sur, "web_address", lambda r: "https://github.com/me/app")
    calls, answer = [], SimpleNamespace(returncode=0, stdout="https://github.com/me/app/pull/8\n", stderr="")
    real = subprocess.run

    def run(command, **kw):
        if command[0] != "gh":
            return real(command, **kw)
        calls.append((command, kw.get("input")))
        if isinstance(answer.returncode, BaseException):
            raise answer.returncode
        return answer
    monkeypatch.setattr(subprocess, "run", run)
    return SimpleNamespace(calls=calls, answer=answer)


def on_a_branch(repo):  # noqa: F811
    sur.new_branch(repo, "topic")
    (repo / "a.txt").write_text("new\n")
    sur.commit_all(repo, "Change a")


def test_opening_a_pull_request_pushes_first(repo, github):  # noqa: F811
    on_a_branch(repo)
    done = sur.open_pull(repo, "Change a", "Because.\n--web", True)
    now = sur.git_state(repo)
    assert (now["own"], now["subject"]) == (1, "Change a")
    assert done["url"] == "https://github.com/me/app/pull/8" and sur.git_state(repo)["upstream"]
    command, body = github.calls[-1]
    assert command[:3] == ["gh", "pr", "create"] and "--draft" in command and body == "Because.\n--web"
    assert command[command.index("--title") + 1] == "Change a" and command[command.index("--head") + 1] == "topic"
    assert command[command.index("--base") + 1] == "main" and command[command.index("--body-file") + 1] == "-"


def test_the_branch_goes_to_origin_whatever_it_tracks(repo, github, tmp_path):  # noqa: F811
    on_a_branch(repo)
    git(tmp_path, "init", "-q", "--bare", "fork.git")
    git(repo, "remote", "add", "fork", str(tmp_path / "fork.git"))
    git(repo, "push", "-q", "-u", "fork", "topic")
    sur.open_pull(repo, "Change a", "", False)
    assert subprocess.run(["git", "rev-parse", "-q", "--verify", "topic"], cwd=tmp_path / "remote.git", capture_output=True).returncode == 0


def test_why_there_is_no_pull_request(repo, github):  # noqa: F811
    with pytest.raises(ValueError, match="new branch"):
        sur.open_pull(repo, "x", "", False)
    sur.new_branch(repo, "topic")
    with pytest.raises(ValueError, match="no commit"):
        sur.open_pull(repo, "x", "", False)
    (repo / "a.txt").write_text("new\n")
    sur.commit_all(repo, "Change a")
    with pytest.raises(ValueError, match="title"):
        sur.open_pull(repo, " ", "", False)
    assert not github.calls
    github.answer.returncode, github.answer.stderr = 1, "To get started with GitHub CLI, please run:  gh auth login"
    with pytest.raises(ValueError, match="gh auth login"):
        sur.open_pull(repo, "x", "", False)
    github.answer.returncode = FileNotFoundError("gh")
    with pytest.raises(ValueError, match="cli.github.com"):
        sur.open_pull(repo, "x", "", False)


# ---------------------------------------------------------------- through the app
def test_the_app_does_it_all(make_client, server, repo, github, monkeypatch):  # noqa: F811
    from langchain_core.language_models.fake_chat_models import FakeListChatModel

    engine = server.Engine()
    engine.settings["workspace"] = str(repo)
    client = make_client(engine=engine)
    (repo / "a.txt").write_text("new\n")
    (repo / "b.txt").write_text("b\n")

    def act(**body):
        return client.post("/api/chats/c1/git", json=body)

    diff = client.get("/api/git-diff", params={"folder": str(repo)}).json()
    assert [f["path"] for f in diff["files"]] == ["a.txt", "b.txt"]
    assert act(action="branch", name="topic").status_code == 200
    monkeypatch.setattr(engine, "small_llm", lambda: FakeListChatModel(responses=["Change a\n\nBecause."]))
    r = client.post("/api/git-message", json={"folder": str(repo), "kind": "commit", "files": ["a.txt"]}).json()
    assert r == {"title": "Change a", "body": "Because."}
    assert act(action="commit", name="Change a", files=["a.txt"]).status_code == 200
    assert state(repo) == ["?? b.txt"]
    r = act(action="pull", name="Change a", body="Because.", draft=True)
    assert r.status_code == 200 and r.json()["url"].endswith("/pull/8")
    assert act(action="commit", name="x", files="a.txt").status_code == 400
    assert act(action="branch", name="a b").status_code == 409


def test_a_model_that_fails_says_so(make_client, server, repo, monkeypatch):  # noqa: F811
    engine = server.Engine()
    client = make_client(engine=engine)
    (repo / "a.txt").write_text("new\n")

    def broken():
        raise RuntimeError("no model here")
    monkeypatch.setattr(engine, "small_llm", lambda: None)
    monkeypatch.setattr(engine, "llm", broken)
    r = client.post("/api/git-message", json={"folder": str(repo), "kind": "commit", "files": ["a.txt"]})
    assert r.status_code == 502 and json.dumps(r.json())


def test_a_commit_never_lands_in_another_folder(make_client, server, repo, tmp_path):  # noqa: F811
    """The chat has no session yet and another folder was chosen meanwhile."""
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q", "-b", "main")
    (other / "theirs.txt").write_text("x\n")
    engine = server.Engine()
    engine.settings["workspace"] = str(other)
    client = make_client(engine=engine)
    (repo / "a.txt").write_text("new\n")
    r = client.post("/api/chats/c1/git", json={"action": "commit", "name": "Mine", "folder": str(repo)})
    assert r.status_code == 200 and head_files(repo) == ["a.txt"] and state(other) == ["?? theirs.txt"]
    r = client.post("/api/chats/c1/git", json={"action": "commit", "name": "Mine", "folder": str(other)})
    assert r.status_code == 409 and "another folder" in r.json()["detail"] and state(other) == ["?? theirs.txt"]


def test_a_model_that_stays_silent_is_given_up(make_client, server, repo, monkeypatch):  # noqa: F811
    import threading

    engine = server.Engine()
    client = make_client(engine=engine)
    (repo / "a.txt").write_text("new\n")
    over = threading.Event()

    def never(prompt):
        over.wait(20)
        yield from ()
    monkeypatch.setattr(engine, "small_llm", lambda: SimpleNamespace(stream=never))
    monkeypatch.setattr(server, "WRITE_WAIT_S", 0.2)
    monkeypatch.setattr(server, "WRITE_WAIT_LOCAL_S", 0.2)
    r = client.post("/api/git-message", json={"folder": str(repo), "kind": "commit", "files": ["a.txt"]})
    over.set()
    assert r.status_code == 504 and "took too long" in r.json()["detail"]
