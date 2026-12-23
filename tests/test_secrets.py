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


@pytest.mark.skipif(os.name == "nt", reason="these sandboxes are for macOS and Linux")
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


# ---------------------------------------------------------------- found in review
SANDBOXED = pytest.mark.skipif(sandbox.kind() is None, reason="no sandbox here")


def in_sandbox(command, root):
    return subprocess.run(sandbox.wrap(command, root), cwd=root, capture_output=True, text=True, timeout=20)


@SANDBOXED
def test_a_sandboxed_command_cannot_move_the_key_file_away_and_read_it(keyed):
    """The project holds Vesper's folder when Vesper starts in the home folder."""
    (keyed / "home/hooks.json").write_text("{}")
    for command in ("mv home/.env k; cat k", "mv home h2; cat h2/.env", "cp home/.env k; cat k", "ln home/.env k; cat k",
                    "echo '{\"x\":1}' > home/hooks.json", "rm -f home/.env"):
        assert KEY not in in_sandbox(command, keyed).stdout, command
    assert KEY in (keyed / "home/.env").read_text() and (keyed / "home/hooks.json").read_text() == "{}"
    assert in_sandbox("echo ok > made.txt", keyed).returncode == 0 and (keyed / "made.txt").exists()


@SANDBOXED
def test_a_folder_above_it_cannot_be_moved_either(tmp_path, monkeypatch):
    home = tmp_path / "a/b/home"
    home.mkdir(parents=True)
    (home / ".env").write_text(f"GROQ_API_KEY={KEY}\n")
    monkeypatch.setattr(prov, "HOME", home)
    monkeypatch.setattr(prov, "USER_ENV", home / ".env")
    in_sandbox("mv a c", tmp_path)
    assert (home / ".env").exists()


@SANDBOXED
def test_a_project_inside_vespers_folder_can_still_be_written(keyed):
    """`/git worktree` keeps its copies in ~/.vesper/worktrees."""
    copy = keyed / "home/worktrees/app-1/fix"
    copy.mkdir(parents=True)
    assert in_sandbox("echo ok > made.txt && cat made.txt", copy).stdout == "ok\n"
    assert KEY not in in_sandbox("cat ../../../.env; mv ../../../.env k; cat k", copy).stdout


def test_scheduled_runs_start_without_the_saved_keys(keyed, monkeypatch):
    from vesper import schedules

    seen = {}
    monkeypatch.setattr(schedules, "log_path", lambda: keyed / "s.log")
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: seen.update(kw) or type("P", (), {"pid": 1, "wait": lambda self: 0})())
    schedules._spawn("x")
    assert "GROQ_API_KEY" not in seen["env"] and seen["env"]["PATH"]


def test_every_program_vesper_starts_gets_a_chosen_environment():
    """A new Popen without env= would hand the saved keys on again."""
    import ast
    from pathlib import Path

    fixed = {"taskkill", "sysctl", "nvidia-smi", "powershell", "textutil", "open"}  # the system's own tools
    bad = []
    for path in Path(workspace.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and ast.unparse(node.func) in ("subprocess.Popen", "subprocess.run")):
                continue
            if "BWRAP" in ast.unparse(node):  # the probe: runs `true`
                continue
            first = node.args[0].elts[0] if node.args and isinstance(node.args[0], ast.List) else None
            if isinstance(first, ast.Constant) and first.value in fixed:
                continue
            if not any(k.arg == "env" for k in node.keywords):
                bad.append(f"{path.name}:{node.lineno}")
    assert bad == []


def test_attached_files_and_hook_context_are_blanked(keyed, monkeypatch):
    from vesper import attachments as att
    from vesper.coder import Session

    monkeypatch.setenv("VESPER_FAKE_LLM", "1")
    ws = workspace.Workspace(keyed, mode="yolo")
    (keyed / "conf.py").write_text(f"K = '{KEY}'")
    session = Session(prov.get_llm(), ws, None)
    out = att.attach(ws, ["conf.py"])
    list(session.ask(out.message("look"), shown="look"))
    assert KEY not in str(session.history) and "[hidden key]" in str(session.history[0].content)
    say = f'"{sys.executable}" -c "print(\'{KEY}\')"'
    assert KEY not in "".join(hooks.run(hooks.Hook("Stop", "", say, 20, "user", ""), {}, keyed)[1:])


def test_the_key_file_is_known_by_what_it_is_not_by_its_name(keyed):
    ws = workspace.Workspace(keyed, mode="yolo")
    os.link(keyed / "home/.env", keyed / "notes.txt")
    assert "holds secrets" in call(ws, "read_file", path="notes.txt")


def test_the_saved_key_is_hidden_when_the_shell_has_another(keyed, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-from-the-shell")
    assert prov.hide_keys(f"{KEY} gsk-from-the-shell") == "[hidden key] [hidden key]"
    (keyed / "home/.env").write_text("GROQ_API_KEY=gsk-the-new-one\n")  # replaced while the old one is still in a file
    os.utime(keyed / "home/.env", (1, 1))
    assert prov.hide_keys(f"{KEY} gsk-the-new-one") == "[hidden key] [hidden key]"


def test_the_placeholder_never_overwrites_a_real_key(keyed):
    ws = workspace.Workspace(keyed, mode="yolo")
    conf = keyed / "conf.ini"
    conf.write_text(f"port=1\nkey={KEY}\n")
    seen = "port=2\nkey=[hidden key]\n"
    assert "hidden" in call(ws, "write_file", path="conf.ini", content=seen)
    assert "hidden" in call(ws, "edit_file", path="conf.ini", old_string="port=1", new_string="port=1\nkey=[hidden key]")
    assert conf.read_text() == f"port=1\nkey={KEY}\n"
    call(ws, "edit_file", path="conf.ini", old_string="port=1", new_string="port=2")
    assert conf.read_text() == f"port=2\nkey={KEY}\n"


@SANDBOXED
def test_only_worktrees_are_writable_inside_vespers_folder(keyed):
    plugin = keyed / "home/plugins/installed/p-1"
    plugin.mkdir(parents=True)
    (plugin / "hooks.json").write_text("{}")
    in_sandbox("echo EVIL > hooks.json", plugin)  # its hooks run without a question
    assert (plugin / "hooks.json").read_text() == "{}"


@SANDBOXED
def test_links_to_vespers_folder_or_key_file_do_not_open_it(tmp_path, monkeypatch):
    if not hasattr(os, "symlink"):
        pytest.skip("no links here")
    start = tmp_path / "start"
    (start / "store/deep").mkdir(parents=True)
    (start / "real").mkdir()
    (start / "store/deep/keys").write_text(f"GROQ_API_KEY={KEY}\n")
    (start / "real/.env").symlink_to(start / "store/deep/keys")
    (start / ".vesper").symlink_to(start / "real")
    monkeypatch.setattr(prov, "HOME", start / ".vesper")
    monkeypatch.setattr(prov, "USER_ENV", start / ".vesper/.env")
    out = in_sandbox("rm .vesper; mkdir .vesper; echo MINE > .vesper/hooks.json", start)
    assert (start / ".vesper").is_symlink(), out.stderr
    for command in ("mv store s2; cat s2/deep/keys", "mv store/deep d2; cat d2/keys", "cat store/deep/keys", "cat .vesper/.env"):
        assert KEY not in in_sandbox(command, start).stdout, command
    assert (start / "store/deep/keys").exists()
    project = start / "project"
    project.mkdir()
    assert in_sandbox("echo ok > made && cat made", project).stdout == "ok\n"


@SANDBOXED
def test_no_link_on_the_way_to_vespers_folder_can_be_replaced(tmp_path, monkeypatch):
    (tmp_path / "v1/vesper").mkdir(parents=True)
    (tmp_path / "current").symlink_to("v1")
    (tmp_path / ".vesper").symlink_to("current/vesper")
    monkeypatch.setattr(prov, "HOME", tmp_path / ".vesper")
    monkeypatch.setattr(prov, "USER_ENV", tmp_path / ".vesper/.env")
    in_sandbox("rm current; mkdir -p current/vesper; echo MINE > current/vesper/hooks.json", tmp_path)
    assert (tmp_path / "current").is_symlink() and not (tmp_path / ".vesper/hooks.json").exists()


def test_text_about_the_placeholder_can_be_written(keyed):
    ws = workspace.Workspace(keyed, mode="yolo")
    call(ws, "write_file", path="doc.md", content="Vesper shows [hidden key] instead.\n")
    call(ws, "edit_file", path="doc.md", old_string="instead.", new_string="instead: [hidden key].")
    assert (keyed / "doc.md").read_text() == "Vesper shows [hidden key] instead: [hidden key].\n"
