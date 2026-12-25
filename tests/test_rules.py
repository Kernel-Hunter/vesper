"""Rules the user sets: never allowed, always asked, and allowed commands in a chain. Offline."""
import json
import os

import pytest

from vesper import permissions as perm
from vesper.workspace import ToolError, Workspace


@pytest.fixture(autouse=True)
def own_home(tmp_path, monkeypatch):
    from vesper import providers as prov

    monkeypatch.setattr(prov, "HOME", tmp_path / "vesper-home")
    monkeypatch.setattr(prov, "USER_ENV", tmp_path / "vesper-home/.env")


@pytest.fixture
def ws(tmp_path):
    asked = []
    w = Workspace(tmp_path, mode="yolo", approve=lambda action: asked.append(action) or "no")
    w.asked = asked
    return w


# ---------------------------------------------------------------- never
@pytest.mark.parametrize("command", [
    "git push", "git push origin main", "git   push", "git -C ../x push", "git -c a=b --no-pager push -f",
    "npm test && git push", "true; git push", "echo $(git push)", "echo `git push`", "(git push)", "true | git push",
    "sudo git push", "env A=1 git push", "A=1 git push", "/usr/bin/git push", "bash -c 'git push'", "sh -c \"cd x && git push\"",
    "true\ngit push", "nohup git push &", "time git push", "'git' push", "command git push", "if true; then git push; fi",
])
def test_a_forbidden_command_is_found_wherever_it_is(ws, command):
    perm.add_guard("deny", "git push")
    with pytest.raises(ToolError, match="git push"):
        ws.run_command(command)
    assert ws.asked == []


@pytest.mark.parametrize("command", ["git log --grep push", "git pushx", "git status", "echo push", "git commit -m push", "gitk push"])
def test_other_commands_are_not(command):
    perm.add_guard("deny", "git push")
    assert perm.guard("deny", "run", command) is None


def test_windows_spellings():
    perm.add_guard("deny", "git push")
    for command in (r'"C:\Program Files\Git\cmd\git.exe" push', "GIT.EXE push", "cmd /c git push", 'powershell -Command "git push"'):
        assert perm.guard("deny", "run", command, windows=True) == "git push", command


def test_a_rule_can_name_an_option(ws):
    perm.add_guard("deny", "git push --force")
    assert perm.guard("deny", "run", "git push origin main --force") and not perm.guard("deny", "run", "git push origin main")


def test_forbidden_files_are_not_read_searched_attached_or_changed(ws, tmp_path):
    from vesper import attachments as att

    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets/a.txt").write_text("needle")
    (tmp_path / "x.env").write_text("needle")
    (tmp_path / "ok.txt").write_text("needle")
    perm.add_guard("deny", "file secrets")
    perm.add_guard("deny", "file *.env")
    for path in ("secrets/a.txt", "x.env"):
        with pytest.raises(ToolError, match="rule"):
            ws.read_file(path)
        with pytest.raises(ToolError, match="rule"):
            ws.write_file(path, "new")
        with pytest.raises(ToolError, match="rule"):
            ws.edit_file(path, "needle", "new")
        assert att.attach(ws, [path]).blocks == []
    found = ws.grep("needle")
    assert "ok.txt" in found and "a.txt" not in found and "x.env" not in found
    with pytest.raises(ToolError, match="rule"):
        ws.write_file("secrets/new.txt", "x")
    assert (tmp_path / "x.env").read_text() == "needle" and not (tmp_path / "secrets/new.txt").exists()


def test_forbidden_sites_cover_their_subdomains():
    perm.add_guard("deny", "site example.com")
    assert perm.guard("deny", "web", "docs.example.com") and perm.guard("deny", "web", "Example.com")
    assert not perm.guard("deny", "web", "notexample.com")


def test_a_forbidden_site_is_not_fetched_not_even_through_a_redirect(ws, monkeypatch):
    import io
    import urllib.request
    from email.message import Message

    from vesper import attachments as att

    perm.add_guard("deny", "site example.com")
    page = io.BytesIO(b"secret page")
    page.headers, page.geturl = Message(), lambda: "https://docs.example.com/x"
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: page)
    for url in ("https://example.com", "https://short.link/x"):
        with pytest.raises(ToolError, match="rule"):
            ws.web_fetch(url)
    assert "secret" not in "".join(att.mentions(ws, "@https://example.com/x").blocks)


def test_forbidden_mcp_servers_and_tools():
    perm.add_guard("deny", "mcp linear")
    perm.add_guard("deny", "mcp github/delete_repo")
    assert perm.guard("deny", "mcp", "linear/create") and perm.guard("deny", "mcp", "github/delete_repo")
    assert not perm.guard("deny", "mcp", "github/list")


# ---------------------------------------------------------------- always ask
def test_an_ask_rule_asks_in_every_mode_and_always_does_not_end_it(ws):
    perm.add_guard("ask", "npm publish")
    with pytest.raises(ToolError, match="declined"):
        ws.run_command("npm publish")
    assert ws.asked[0]["strict"] is True
    ws.rules.append("npm publish")
    with pytest.raises(ToolError, match="declined"):
        ws.run_command("cd x && npm publish")


def test_deny_wins_over_ask_and_allow(ws):
    perm.add_guard("ask", "npm publish")
    perm.add_guard("deny", "npm publish")
    ws.rules.append("npm publish")
    with pytest.raises(ToolError, match="rule"):
        ws.run_command("npm publish")
    assert ws.asked == []


def test_rules_are_read_again_when_the_file_changes(tmp_path):
    perm.add_guard("deny", "git push")
    assert perm.guards("deny") == ["git push"]
    data = json.loads(perm._config_path().read_text())
    perm._config_path().write_text(json.dumps({**data, "deny_rules": ["rm", 7, ""]}))
    os.utime(perm._config_path(), (1, 1))
    assert perm.guards("deny") == ["rm"]
    assert perm.remove_guard("deny", "rm") and not perm.remove_guard("deny", "rm") and perm.guards("deny") == []


def test_a_broken_settings_file_keeps_the_last_rules(tmp_path):
    perm.add_guard("deny", "git push")
    assert perm.guards("deny") == ["git push"]
    perm._config_path().write_text("{broken")
    os.utime(perm._config_path(), (2, 2))
    assert perm.guards("deny") == ["git push"]


@pytest.mark.parametrize("bad", ["", "   ", "file", "site", "a; b", "x" * 600])
def test_a_rule_that_could_never_match_is_refused(bad):
    with pytest.raises(ValueError):
        perm.add_guard("deny", bad)


def test_the_agent_cannot_change_vespers_settings_without_a_yes(tmp_path, monkeypatch):
    from vesper import providers as prov

    asked = []
    w = Workspace(tmp_path, mode="yolo", approve=lambda action: asked.append(action) or "no")
    prov.HOME.mkdir(parents=True, exist_ok=True)
    for name in ("config.json", "mcp.json"):
        with pytest.raises(ToolError, match="declined"):
            w.write_file(str(prov.HOME / name), "{}")
    assert len(asked) == 2 and all(a["strict"] for a in asked)


# ---------------------------------------------------------------- chains of allowed commands
@pytest.mark.parametrize("command", [
    "cd web && npm test", "npm test && git status", "npm test || git status", "npm test; git diff", "git status && git diff --stat",
    'npm test -- -t "a && b"', "git log | git status",
])
def test_a_chain_runs_when_every_part_is_allowed(command):
    assert perm.allowed(command, ["npm test"], windows=False), command


@pytest.mark.parametrize("command", [
    "npm test && rm -rf x", "cd x", "npm test & rm x", "npm test > out", "npm test && echo $(rm x)", "npm test\nrm x", "npm test &&",
    "&& npm test", "npm test `rm x`", "npm test && $X", "cd $(rm x) && npm test", "npm test \\&& rm x",
    "git diff && git diff --output=x", "npm test && vesper x", "npm test |& rm x", "npm test && (rm x)", "cd a b && npm test",
])
def test_a_chain_asks_when_one_part_is_not(command):
    assert not perm.allowed(command, ["npm test"], windows=False), command


def test_a_single_quote_hides_nothing_on_windows():
    assert not perm.allowed("git log 'a && del x'", [], windows=True)
    assert not perm.allowed("git status ^& del x", [], windows=True)
    assert not perm.allowed("cd %X% && git log", [], windows=True) and perm.allowed('git log "a && b"&&git status', [], windows=True)


# ---------------------------------------------------------------- the terminal command
def test_the_permissions_command(tmp_path, monkeypatch, capsys):
    from vesper import tui

    monkeypatch.setenv("VESPER_FAKE_LLM", "1")
    app = tui.App(tmp_path, "ask", {}, None)
    app.build()
    app.command("/permissions never git push")
    app.command("/permissions ask npm publish")
    app.command("/permissions never file secrets")
    assert perm.guards("deny") == ["git push", "file secrets"] and perm.guards("ask") == ["npm publish"]
    app.command("/permissions")
    out = capsys.readouterr().out
    assert "never" in out and "git push" in out and "always asks" in out and "npm publish" in out
    app.command("/permissions remove 1")
    assert perm.guards("deny") == ["file secrets"]
    app.command("/permissions never")
    assert "/permissions never" in capsys.readouterr().out


# ---------------------------------------------------------------- found in review
@pytest.mark.parametrize("rule,command", [
    ("git push --force", "git push -f"), ("git push --force", "git push origin main --force-with-lease"),
    ("git push --force", "git push --force=x"), ("rm -rf", "rm -fr x"), ("rm -rf", "rm -r -f x"), ("rm -rf", "rm --recursive -f x"),
    ("rm -rf", "rm -vrf x"), ("pip install", "python3 -m pip install x"), ("pip install", "sudo python -m pip install x"),
    ("git push", "git \\\n  push"), ("git push", 'echo "$(git push)"'), ("git push", 'echo "`git push`"'), ("git push", 'bash -c "true; git push"'),
    ("git push", "git 'pu'sh"), ("git push", 'eval "git push"'), ("git push", "git push 'unclosed"),
])
def test_other_spellings_are_found(rule, command):
    perm.add_guard("deny", rule)
    assert perm.guard("deny", "run", command, windows=False) == rule


@pytest.mark.parametrize("rule,command", [
    ("git push", 'git commit -m "docs: build; git push is manual"'), ("git push", "git commit -m 'explain (git push) flow'"),
    ("git push", "git --no-pager log push"), ("git push --force", "git push -u origin main"), ("rm -rf", "rm -r x"), ("rm -rf", "rm -f x"),
    ("git push", 'grep -rn "a|git push" docs'),
])
def test_ordinary_commands_are_not_refused(rule, command):
    perm.add_guard("deny", rule)
    assert perm.guard("deny", "run", command, windows=False) is None


def test_a_closed_file_is_not_searched_by_name_or_shown_from_git(ws, tmp_path):
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets/a.txt").write_text("needle")
    assert perm.is_safe("git show HEAD") and perm.is_safe("git diff")
    perm.add_guard("deny", "file secrets")
    with pytest.raises(ToolError, match="rule"):
        ws.grep("needle", "secrets/a.txt")
    for command in ("git show HEAD", "git diff", "git log -p", "git blame secrets/a.txt", "git stash list -p", "cd x && git show HEAD"):
        assert not perm.is_safe(command), command
    assert perm.is_safe("ls *.py") and perm.is_safe("git stash list") and perm.is_safe("git log --oneline") and perm.is_safe("git status")


@pytest.mark.parametrize("command", [
    "git remote -v remove origin", "cd x && git remote -v set-url origin y", 'git log "--output=F" --pretty=format:TEXT', "git log --out\\put=F",
    "git diff --outp=F", "git log '--output' F", "git log -1 $@--output=o1", "git log -1 $'--output=o2'", "git log -1 --out{put,}=o3",
    "git log *", "git diff ?-output=x", "ls $X", "git branch --show-current -D main",
])
def test_commands_that_only_look_read_only_ask(command):
    assert not perm.is_safe(command, windows=False)


@pytest.mark.parametrize("command", ["git log --out^put=o", "git log ^--output=o", "git log %X%--output=o", "cd x && git diff %X%"])
def test_cmd_cannot_hide_an_option(command):
    assert not perm.is_safe(command, windows=True)
    assert perm.is_safe("git log --format=%h", windows=True) and perm.is_safe("git status", windows=True)


def test_settings_that_cannot_be_read_at_the_start_make_everything_ask(ws):
    perm._config_path().parent.mkdir(parents=True, exist_ok=True)
    perm._config_path().write_text('{"deny_rules": ["git push"')
    with pytest.raises(ToolError, match="declined"):
        ws.run_command("npm test")
    assert ws.asked and perm.unreadable()
    perm._config_path().write_text("{}")
    assert not perm.unreadable()


@pytest.mark.parametrize("command", [
    "python3 -m unittest 2>&1",
    "python3 -m unittest -v 2>&1 && git status",
    "python3 -m unittest 2>/dev/null",
    "python3 -m unittest > /dev/null 2>&1",
    "git status 2>&1; python3 -m unittest",
])
def test_a_redirect_that_writes_no_file_changes_nothing(command):
    assert perm.allowed(command, ["python3 -m unittest"], windows=False)


@pytest.mark.parametrize("command", [
    "python3 -m unittest > out.txt",
    "python3 -m unittest 2>&1 > out.txt",
    "python3 -m unittest 2>/dev/null.txt",
    "python3 -m unittest 2>/dev/nullx",
    "python3 -m unittest 2>/dev/null/../sda",
    "python3 -m unittest >&out.txt",
    "python3 -m unittest 2>&1out",
    "python3 -m unittest 2>&1 & rm -r x",
    "python3 -m unittest 2>&1& rm -r x",
    "python3 -m unittest 2>&1\nrm -r x",
    "python3 -m unittest 2>&1; rm -r x",
    "python3 -m unittest 2>&1 $(rm -r x)",
    "python3 -m unittest 2>&1 `rm -r x`",
    "python3 -m unittest < 2>&1",
    "2>&1",
])
def test_other_redirects_still_ask(command):
    assert not perm.allowed(command, ["python3 -m unittest"], windows=False)


def test_windows_has_its_own_nothing():
    rules = ["pytest"]
    assert perm.allowed("pytest -q 2>nul", rules, windows=True)
    assert perm.allowed("pytest -q 2>&1", rules, windows=True)
    assert not perm.allowed("pytest -q 2>/dev/null", rules, windows=True)  # a file there
    assert not perm.allowed("pytest -q 2>nul", rules, windows=False)  # a file here


def test_always_saves_the_rule_without_the_redirect():
    assert perm.command_prefix("python3 -m unittest 2>&1") == "python3 -m unittest"
    assert perm.command_prefix("python3 -m unittest > out.txt") is None


def test_a_deny_rule_still_finds_a_command_with_a_redirect(ws):
    perm.add_guard("deny", "git push")
    assert perm.guard("deny", "run", "git push 2>&1", windows=False)


def test_commands_that_only_read_may_have_a_quiet_redirect():
    assert perm.is_safe("git status 2>&1", windows=False) and perm.is_safe("ls 2>/dev/null", windows=False)
    assert not perm.is_safe("git diff 2>&1 --output=x", windows=False)
    assert not perm.is_safe("ls 2>&1 > out", windows=False)
