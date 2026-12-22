"""`vesper doctor`: every problem is found, and comes with what to do about it."""

import json

import pytest

from vesper import doctor, hooks, mcp, plugins, sandbox
from vesper import providers as prov


@pytest.fixture
def clean(tmp_path, monkeypatch):
    """A computer where all is well: a home of its own, a model that answers, no network."""
    monkeypatch.setattr(prov, "HOME", tmp_path / "home")
    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    (tmp_path / "work").mkdir()
    for p in prov.PROVIDERS.values():
        if p.key_env:
            monkeypatch.delenv(p.key_env, raising=False)
    monkeypatch.setattr(prov, "refresh_keys", lambda: None)
    monkeypatch.setenv("GROQ_API_KEY", "gsk-secret")
    monkeypatch.setattr(prov, "model_catalog", lambda pid, timeout=0: {"models": [{"id": "good"}], "live": True, "error": None})
    monkeypatch.setattr(doctor.updates, "check", lambda force=False: {"current": "1", "latest": "1", "available": False})
    monkeypatch.setattr(sandbox, "problem", lambda: None)
    monkeypatch.setattr("vesper.browser.find_binary", lambda: "/usr/bin/chrome")
    monkeypatch.setattr(doctor.shutil, "which", lambda name: f"/usr/bin/{name}")
    save(tmp_path, {"provider": "groq", "model": "good"})
    return tmp_path


def save(tmp_path, config):
    (tmp_path / "home/config.json").write_text(config if isinstance(config, str) else json.dumps(config))


def bad(tmp_path):
    return {c.area: c for c in doctor.examine(tmp_path / "work") if c.state != "ok"}


def test_nothing_to_report_when_all_is_well(clean, capsys):
    assert bad(clean) == {}
    assert doctor.command([], clean / "work") == 0
    assert "Nothing needs fixing" in capsys.readouterr().out


def test_no_key_and_no_provider(clean, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY")
    found = bad(clean)["model"]
    assert found.state == "bad" and "key" in found.text and "/key" in found.fix
    save(clean, {"provider": "gone"})
    assert "gone" in bad(clean)["model"].text


def test_a_provider_that_refuses_and_a_model_it_does_not_have(clean, monkeypatch):
    save(clean, {"provider": "groq", "model": "old"})
    assert "old" in bad(clean)["model"].text
    monkeypatch.setattr(prov, "model_catalog", lambda pid, timeout=0: {"models": [], "live": False, "error": "Groq refused the key"})
    assert bad(clean)["model"].state == "bad" and "refused" in bad(clean)["model"].text


def test_a_local_server_that_vesper_starts_itself_is_fine(clean, monkeypatch):
    save(clean, {"provider": "colibri", "model": "mine"})
    monkeypatch.setattr(prov, "model_catalog", lambda pid, timeout=0: {"models": [{"id": "mine"}], "live": False, "error": "not running"})
    monkeypatch.setattr("vesper.localserver.models_for", lambda pid: ["mine"])
    assert "model" not in bad(clean)


def test_settings_files_that_cannot_be_read(clean):
    save(clean, '{"provider": "groq",')
    (clean / "home/hooks.json").write_text("{oops")
    (clean / "home/mcp.json").write_text("{oops")
    found = bad(clean)
    assert "config.json" in found["settings"].text and "hooks.json" in found["hooks"].text and "mcp.json" in found["mcp"].text


def test_the_user_is_told_once_that_a_hooks_file_is_broken(clean):
    (clean / "home/hooks.json").write_text("{oops")
    told = []
    runner = hooks.Runner(notice=told.append)
    for _ in range(2):
        runner.before_tool(clean / "work", "run_command", {"command": "ls"})
    assert len(told) == 1 and "hooks.json" in told[0]


def test_a_projects_hooks_that_wait_for_a_yes(clean):
    (clean / "work/.vesper").mkdir()
    (clean / "work/.vesper/hooks.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "x"}]}]}}))
    assert bad(clean)["hooks"].fix == "/hooks approve"


def test_mcp_servers_that_fail_or_wait_for_a_yes(clean):
    (clean / "home/mcp.json").write_text(json.dumps({"mcpServers": {"nope": {"command": "vesper-no-such-program"}}}))
    (clean / "work/.mcp.json").write_text(json.dumps({"mcpServers": {"theirs": {"command": "x"}}}))
    found = [c for c in doctor.examine(clean / "work") if c.area == "mcp"]
    mcp.manager().close()
    assert any(c.state == "bad" and "nope" in c.text for c in found)
    assert any(c.state == "warn" and "theirs" in c.text and "/mcp approve" in c.fix for c in found)


def test_a_plugin_whose_files_are_gone(clean, monkeypatch):
    monkeypatch.setattr(plugins, "installed", lambda: [{"name": "demo", "root": str(clean / "gone"), "enabled": True, "manifest": {}}])
    assert "demo" in bad(clean)["plugins"].text


def test_the_sandbox_says_why_and_what_to_do(clean, monkeypatch):
    monkeypatch.setattr(sandbox, "problem", lambda: ("bubblewrap is blocked", "do this"))
    assert (bad(clean)["sandbox"].text, bad(clean)["sandbox"].fix) == ("bubblewrap is blocked", "do this")


def test_one_broken_check_does_not_hide_the_others(clean, monkeypatch):
    monkeypatch.setattr(hooks, "configured", lambda root: 1 / 0)
    save(clean, {"provider": "groq", "model": "old"})
    assert {"hooks", "model"} <= set(bad(clean))


def test_json_and_exit_codes_and_no_secrets(clean, monkeypatch, capsys):
    monkeypatch.setattr(prov, "model_catalog", lambda pid, timeout=0: {"models": [], "live": False, "error": "refused"})
    assert doctor.command(["--json"], clean / "work") == 1
    out = capsys.readouterr().out
    assert any(c["state"] == "bad" and c["area"] == "model" for c in json.loads(out)["checks"]) and "gsk-secret" not in out
    assert doctor.command(["--nonsense"], clean / "work") == 2


@pytest.mark.parametrize("restricted,has_bwrap,words", [("1", True, "AppArmor"), ("0", True, "blocked"), ("0", False, "not installed")])
def test_why_there_is_no_sandbox_on_linux(monkeypatch, restricted, has_bwrap, words):
    monkeypatch.setattr(sandbox, "kind", lambda: None)
    monkeypatch.setattr(sandbox, "enabled", lambda: False)
    monkeypatch.delenv("VESPER_SANDBOX", raising=False)
    monkeypatch.setattr(sandbox, "wanted", lambda: True)
    monkeypatch.setattr(sandbox.sys, "platform", "linux")
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: "/usr/bin/bwrap" if has_bwrap else None)
    monkeypatch.setattr(sandbox, "_userns_restricted", lambda: restricted == "1")
    text, fix = sandbox.problem()
    assert words in text + fix and fix


def test_the_linux_check_tries_the_command_that_is_used(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(sandbox.sys, "platform", "linux")
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: "/usr/bin/bwrap")
    monkeypatch.setattr(sandbox.subprocess, "run", lambda args, **k: seen.append(args) or type("R", (), {"returncode": 0})())
    sandbox.kind.cache_clear()
    try:
        used = sandbox.wrap("true", tmp_path)
    finally:
        sandbox.kind.cache_clear()
    assert used[:len(seen[0]) - 1] == seen[0][:-1]


def test_vesper_doctor_is_a_command(clean, monkeypatch):
    from vesper import tui

    monkeypatch.setattr(doctor, "command", lambda argv, root=None: 7 if argv == ["--json"] else 0)
    assert tui._dispatch(["doctor", "--json"]) == 7
    assert "/doctor" in tui.SLASH and any("/doctor" in names for _t, names in tui.HELP_GROUPS)
