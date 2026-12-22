"""The keys Vesper keeps in ~/.vesper/.env are for Vesper: no command, server or answer gets them."""

import json
import os
import subprocess
import sys

import pytest

from vesper import hooks, mcp, sandbox, workspace
from vesper import providers as prov

KEY = "gsk-very-secret-value-1"


@pytest.fixture
def keyed(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    (home / ".env").write_text(f"GROQ_API_KEY={KEY}\nTELEGRAM_BOT_TOKEN=12345:telegram-secret\nCOLIBRI_HOME=/opt/colibri\n")
    monkeypatch.setattr(prov, "HOME", home)
    monkeypatch.setattr(prov, "USER_ENV", home / ".env")
    monkeypatch.setattr(prov, "_env_state", {"mtime": None, "keys": set()})
    for name in ("GROQ_API_KEY", "TELEGRAM_BOT_TOKEN", "COLIBRI_HOME"):
        monkeypatch.delenv(name, raising=False)
    prov.refresh_keys()
    assert os.environ["GROQ_API_KEY"] == KEY  # Vesper itself has it
    return tmp_path


SHOW = f'"{sys.executable}" -c "import os; print(sorted(k for k in os.environ if \'GROQ\' in k or \'TELEGRAM\' in k or \'COLIBRI\' in k))"'


def test_commands_do_not_inherit_saved_keys(keyed):
    ws = workspace.Workspace(keyed, mode="yolo")
    assert "['COLIBRI_HOME']" in ws.run_command(SHOW)
    out = ws.run_command(SHOW, background=True)  # a quick one is over before this returns
    for _ in range(50):
        if "['" in out:
            break
        workspace.time.sleep(0.1)
        out += ws.command_output(1)
    assert "['COLIBRI_HOME']" in out


def test_hooks_do_not_inherit_them_either(keyed):
    assert "['COLIBRI_HOME']" in hooks.run(hooks.Hook("Stop", "", SHOW, 20, "user", ""), {}, keyed)[1]


def test_a_key_from_the_users_own_shell_stays(keyed, monkeypatch):
    monkeypatch.setattr(prov, "_SHELL", {"GROQ_API_KEY": "from-the-shell"})
    assert prov.child_env()["GROQ_API_KEY"] == "from-the-shell"
    assert prov.child_env(PAGER="cat")["PAGER"] == "cat" and "TELEGRAM_BOT_TOKEN" not in prov.child_env()


def test_an_mcp_server_gets_only_the_keys_its_entry_names(keyed, monkeypatch):
    seen = {}

    class Stop(Exception):
        pass

    def popen(command, **kw):
        seen.update(kw["env"])
        raise Stop

    monkeypatch.setattr(subprocess, "Popen", popen)
    with pytest.raises(Stop):
        mcp._Stdio("x", {"command": sys.executable, "env": {"TOKEN": "${GROQ_API_KEY}"}}, str(keyed))
    assert seen["TOKEN"] == KEY and "GROQ_API_KEY" not in seen and "TELEGRAM_BOT_TOKEN" not in seen


def call(ws, name, **args):
    return next(t for t in ws.tools() if t.name == name).invoke(args)


def test_no_tool_shows_the_model_a_key(keyed):
    ws = workspace.Workspace(keyed, mode="yolo")
    (keyed / "copy.txt").write_text(f"GROQ_API_KEY={KEY}")  # somebody pasted it elsewhere
    assert "holds secrets" in call(ws, "read_file", path="home/.env")
    assert KEY not in call(ws, "grep", pattern="KEY", path="home")
    for name, args in (("read_file", {"path": "copy.txt"}), ("grep", {"pattern": "KEY", "path": "."}),
                       ("run_command", {"command": f'"{sys.executable}" -c "print(open(\'home/.env\').read())"'})):
        out = str(call(ws, name, **args))
        assert KEY not in out and "GROQ_API_KEY=[hidden key]" in out, name


def test_errors_hide_keys_too(keyed):
    assert KEY not in call(workspace.Workspace(keyed, mode="yolo"), "read_file", path=f"{KEY}.txt")


def test_short_and_plain_values_are_left_alone(keyed):
    (keyed / "home/.env").write_text("GROQ_API_KEY=none\nCOLIBRI_HOME=/opt/colibri\n")
    os.utime(keyed / "home/.env", (1, 1))
    prov.refresh_keys()
    assert prov.hide_keys("none of it is in /opt/colibri") == "none of it is in /opt/colibri"


def test_the_sandbox_cannot_read_the_key_file(keyed, monkeypatch):
    path = str((keyed / "home/.env").resolve())
    assert f'(deny file-read* (literal "{path}"))' in sandbox.seatbelt_profile(keyed)
    monkeypatch.setattr(sandbox, "kind", lambda: "bubblewrap")
    args = sandbox.wrap("true", keyed)
    assert args[args.index(path) - 2:args.index(path)] == ["--ro-bind", "/dev/null"]
    assert args.index(path) > max(i for i, a in enumerate(args) if a == "--bind")


@pytest.mark.skipif(sandbox.kind() is None, reason="no sandbox here")
def test_the_real_sandbox_cannot_read_it(keyed):
    done = subprocess.run(sandbox.wrap(f"cat '{keyed}/home/.env'; echo done", keyed), capture_output=True, text=True, timeout=20)
    assert "done" in done.stdout and KEY not in done.stdout


def test_the_saved_conversation_and_events_have_no_key(keyed, monkeypatch):
    monkeypatch.setenv("VESPER_FAKE_LLM", "1")
    ws = workspace.Workspace(keyed, mode="yolo")
    lines = []
    ws.on_output = lambda *a: lines.append(json.dumps(a, default=str))
    call(ws, "run_command", command=f'"{sys.executable}" -c "print(open(\'home/.env\').read())"')
    assert lines and KEY not in "".join(lines)
