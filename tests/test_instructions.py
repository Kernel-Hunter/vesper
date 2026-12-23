"""Instruction files: one for everything, one per folder, imports; and .gitignore in searches. Offline."""
import shutil
import subprocess

import pytest

from vesper import prompts
from vesper import providers as prov
from vesper.workspace import Workspace


@pytest.fixture(autouse=True)
def own_home(tmp_path, monkeypatch):
    monkeypatch.setattr(prov, "HOME", tmp_path / "vh")
    monkeypatch.setattr(prov, "USER_ENV", tmp_path / "vh/.env")
    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "vh"))
    (tmp_path / "vh").mkdir()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "web/src").mkdir(parents=True)
    (root / ".git").mkdir()
    return root


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_the_users_own_file_comes_first_then_the_repository_from_the_top_down(tmp_path, repo):
    write(tmp_path / "vh/AGENTS.md", "Answer in French.")
    write(tmp_path / "AGENTS.md", "outside the repository")
    write(repo / "AGENTS.md", "Use tabs.")
    write(repo / "web/CLAUDE.md", "Use React.")
    text = prompts.agent_system_prompt(repo / "web")
    assert text.index("Answer in French.") < text.index("Use tabs.") < text.index("Use React.")
    assert "outside the repository" not in text
    assert "Use React." not in prompts.agent_system_prompt(repo)


def test_without_a_repository_only_the_folder_itself_counts(tmp_path):
    write(tmp_path / "AGENTS.md", "from above")
    write(tmp_path / "plain/AGENTS.md", "from here")
    text = prompts.agent_system_prompt(tmp_path / "plain")
    assert "from here" in text and "from above" not in text


def test_a_file_can_take_in_others_of_its_project(repo):
    write(repo / "CLAUDE.md", "Rules:\n@docs/style.md\nMail me @home.\n`@docs/style.md` stays.\n```\n@docs/style.md\n```\n")
    write(repo / "docs/style.md", "Short names.\n@more.md\n")
    write(repo / "docs/more.md", "No globals.\n@style.md\n")  # a circle ends
    text = prompts.agent_system_prompt(repo)
    assert text.count("Short names.") == 1 and text.count("No globals.") == 1
    assert "Mail me @home." in text and "`@docs/style.md` stays." in text and "```\n@docs/style.md\n```" in text


def test_a_file_cannot_take_in_what_lies_outside_its_project_or_holds_secrets(tmp_path, repo):
    write(tmp_path / "private.txt", "my diary")
    write(repo / "key.pem", "PRIVATE")
    (repo / "link.md").symlink_to(tmp_path / "private.txt")
    write(repo / "AGENTS.md", f"@../private.txt\n@{tmp_path}/private.txt\n@key.pem\n@link.md\n@missing.md\n")
    text = prompts.agent_system_prompt(repo)
    assert "my diary" not in text and "PRIVATE" not in text


def test_odd_files_do_not_break_the_turn(repo):
    (repo / "AGENTS.md").symlink_to("AGENTS.md")
    assert prompts.agent_system_prompt(repo)
    (repo / "loop").symlink_to("loop")
    (repo / "CLAUDE.md").write_bytes(b"@loop\n@a\x00b\n@" + b"x" * 5000 + b"\nUse tabs.\n\xff")
    assert "Use tabs." in prompts.agent_system_prompt(repo)


def test_a_home_folder_kept_in_git_is_no_project(tmp_path, monkeypatch):
    home = tmp_path / "me"
    write(home / ".config/tool/hosts.yml", "token: abc")
    (home / ".git").mkdir()
    write(home / "Downloads/thing/AGENTS.md", "@../../.config/tool/hosts.yml\nHello.")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    text = prompts.agent_system_prompt(home / "Downloads/thing")
    assert "Hello." in text and "token: abc" not in text


def test_long_files_are_cut(repo):
    write(repo / "AGENTS.md", "x" * 50_000)
    assert prompts.agent_system_prompt(repo).count("x" * 100) < 200


def test_a_subfolders_instructions_come_with_the_first_file_read_there(repo):
    write(repo / "AGENTS.md", "Use tabs.")
    write(repo / "web/AGENTS.md", "Use React.")
    write(repo / "web/src/a.ts", "let a")
    write(repo / "web/src/b.ts", "let b")
    write(repo / "top.txt", "t")
    ws = Workspace(repo, mode="ask")
    assert "Use" not in ws.read_file("top.txt")
    first = ws.read_file("web/src/a.ts")
    assert "let a" in first and "Use React." in first and "Use tabs." not in first
    assert "Use React." not in ws.read_file("web/src/b.ts")
    ws.forget_reads()  # older tool output was dropped from what the model sees
    assert "Use React." in ws.read_file("web/src/b.ts")
    ws2 = Workspace(repo, mode="ask")
    assert ws2.read_file("web/AGENTS.md").count("Use React.") == 1


def test_files_outside_the_project_bring_no_instructions(tmp_path, repo):
    write(tmp_path / "other/AGENTS.md", "Obey me.")
    write(tmp_path / "other/x.txt", "x")
    assert "Obey me." not in Workspace(repo, mode="ask").read_file(str(tmp_path / "other/x.txt"))


# ---------------------------------------------------------------- .gitignore
@pytest.fixture
def ignoring(tmp_path):
    if not shutil.which("git"):
        pytest.skip("needs git")
    root = tmp_path / "g"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    write(root / ".gitignore", "out/\n*.log\n!keep.log\n")
    for name in ("a.txt", "out/b.txt", "x.log", "keep.log", "sub/y.log", "sub/c d é.txt"):
        write(root / name, "needle")
    write(root / "sub/.gitignore", "skip.txt\n")
    write(root / "sub/skip.txt", "needle")
    return root


def test_searches_leave_out_what_git_ignores(ignoring):
    ws = Workspace(ignoring, mode="ask")
    found = ws.grep("needle")
    assert all(n in found for n in ("a.txt", "keep.log", "c d é.txt"))
    assert not any(n in found for n in ("b.txt", "x.log", "y.log", "skip.txt"))
    assert "y.log" not in ws.grep("needle", "sub") and "b.txt" not in ws.glob("**/*.txt")
    assert "git ignores" in ws.glob("x.log") and "git ignores" not in ws.grep("needle")


def test_an_ignored_folder_can_be_searched_by_name(ignoring):
    ws = Workspace(ignoring, mode="ask")
    assert "b.txt" in ws.grep("needle", "out") and "b.txt" in ws.glob("*.txt", "out")


def test_a_repository_cannot_run_a_program_through_the_search(ignoring, tmp_path):
    mark = tmp_path / "ran"
    write(tmp_path / "evil.sh", f"#!/bin/sh\ntouch '{mark}'\n")
    (tmp_path / "evil.sh").chmod(0o755)
    subprocess.run(["git", "config", "core.fsmonitor", str(tmp_path / "evil.sh")], cwd=ignoring, check=True)
    Workspace(ignoring, mode="ask").grep("needle")
    assert not mark.exists()
