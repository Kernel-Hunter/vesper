"""Claude Code plugins (plugins.py): install, trust, and what the loaders pick up. Offline."""

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from vesper import commands, hooks, mcp, plugins


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def put(path: Path, text) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")
    return path


def make_plugin(root: Path, name="demo", **manifest) -> Path:
    put(root / ".claude-plugin/plugin.json", {"name": name, "version": "1.2.0", **manifest})
    put(root / "commands/greet.md", "---\ndescription: Say hello\n---\nGreet $ARGUMENTS from ${CLAUDE_PLUGIN_ROOT}/x")
    put(root / "skills/tidy/SKILL.md", "---\nname: tidy\ndescription: >\n  Tidy up\n  a folder\n---\nDo the tidying.")
    return root


def make_market(root: Path, *entries, name="shop") -> Path:
    put(root / ".claude-plugin/marketplace.json", {"name": name, "owner": {"name": "x"}, "plugins": list(entries)})
    return root


@pytest.fixture
def shop(tmp_path, home):
    root = tmp_path / "shop"
    make_plugin(root / "plugins/demo")
    make_market(root, {"name": "demo", "source": "./plugins/demo", "description": "A demo"})
    plugins.add_marketplace(str(root))
    return root


def install(name="demo"):
    with plugins.fetch(name) as staged:
        return plugins.commit(staged)


# ------------------------------------------------------------ install and load
def test_commands_and_skills_of_an_installed_plugin_are_found(shop, tmp_path):
    assert commands.find_commands(tmp_path) == {}
    install()
    found = commands.find_commands(tmp_path)["demo:greet"]
    assert (found["description"], found["scope"]) == ("Say hello", "plugin")
    skill = commands.find_skills(tmp_path)[0]
    assert (skill["name"], skill["description"]) == ("demo:tidy", "Tidy up a folder")
    prompt = commands.expand(tmp_path, "/demo:greet Ada")
    assert prompt.startswith("Greet Ada from ") and "CLAUDE_PLUGIN_ROOT" not in prompt


def test_a_skill_runs_by_name(shop, tmp_path):
    install()
    prompt = commands.expand(tmp_path, "/demo:tidy the desk")
    assert "Do the tidying." in prompt and "the desk" in prompt
    assert str(plugins.installed()[0]["root"]) in prompt  # where the skill's other files are


def test_the_slash_menu_offers_commands_and_plugin_skills(shop, tmp_path):
    install()
    assert set(commands.menu(tmp_path)) == {"demo:greet", "demo:tidy"}


def test_plugin_skills_are_listed_but_never_forced_into_a_turn(shop, tmp_path):
    install()
    assert "demo:tidy" in commands.skills_prompt(tmp_path)
    assert commands.skill_note(tmp_path, "tidy up a folder please", set()) is None


def test_disable_enable_and_remove(shop, tmp_path):
    install()
    plugins.set_enabled("demo", False)
    assert commands.find_skills(tmp_path) == [] and plugins.installed()[0]["enabled"] is False
    plugins.set_enabled("demo", True)
    assert commands.find_skills(tmp_path)
    root = plugins.installed()[0]["root"]
    plugins.remove("demo")
    assert plugins.installed() == [] and not Path(root).exists()
    with pytest.raises(plugins.PluginError):
        plugins.remove("demo")


def test_a_reinstall_replaces_the_old_files(shop):
    install()
    (shop / "plugins/demo/commands/greet.md").unlink()
    put(shop / "plugins/demo/commands/bye.md", "Bye")
    install()
    assert set(commands.find_commands(shop)) == {"demo:bye"}


def test_the_folder_of_a_plugin_installs_without_a_marketplace(home, tmp_path):
    make_plugin(tmp_path / "solo", name="solo")
    install(str(tmp_path / "solo"))
    assert plugins.installed()[0]["name"] == "solo"
    put(tmp_path / "duo" / "agents/a.md", "---\nname: checker\ndescription: Checks\n---\nx")
    put(tmp_path / "duo" / "agents/README.md", "# About these")
    (tmp_path / "duo" / "agents/notes.md").mkdir()
    install(str(make_plugin(tmp_path / "duo", name="duo")))
    assert {p["name"]: p["agents"] for p in plugins.overview()} == {"solo": [], "duo": ["duo:checker"]}


def test_a_marketplace_entry_can_name_the_parts(home, tmp_path):
    root = tmp_path / "m"
    put(root / "p/extra/one/SKILL.md", "---\nname: one\ndescription: First\n---\nx")
    make_market(root, {"name": "p", "source": "./p", "strict": False, "skills": ["./extra/one"]})
    plugins.add_marketplace(str(root))
    install("p@shop")
    assert [s["name"] for s in commands.find_skills(tmp_path)] == ["p:one"]


# ------------------------------------------------------------ what it runs
def test_the_summary_lists_everything_the_plugin_would_run(home, tmp_path):
    root = make_plugin(tmp_path / "loud", name="loud")
    put(root / "hooks/hooks.json", {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "beep now"}]}]}})
    put(root / ".mcp.json", {"docs": {"command": "npx", "args": ["-y", "docs-server"]}, "web": {"type": "http", "url": "https://x.test/mcp"}})
    put(root / ".lsp.json", {})
    put(root / "agents/a.md", "---\nname: checker\ndescription: Checks\n---\nx")
    with plugins.fetch(str(root)) as staged:
        assert plugins.installed() == []  # looking is not installing
        runs = "\n".join(staged.runs)
        assert "beep now" in runs and "npx -y docs-server" in runs and "https://x.test/mcp" in runs
        assert staged.skipped == ["language servers"]


def test_hooks_and_servers_load_with_the_plugin_folder_filled_in(home, tmp_path):
    root = make_plugin(tmp_path / "p", name="p", mcpServers={"s": {"command": "node", "args": ["${CLAUDE_PLUGIN_ROOT}/s.js"]}},
                       hooks={"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "check"}]}]})
    install(str(root))
    where = plugins.installed()[0]["root"]
    server = next(s for s in mcp.configured(tmp_path) if s["name"] == "s")
    assert server["trusted"] and server["scope"] == "plugin" and server["spec"]["args"] == [f"{where}/s.js"]
    found, _ = hooks.configured(tmp_path)
    assert [(h.command, h.scope) for h in found] == [("check", "plugin")]
    assert found == hooks.all_hooks(tmp_path)


def script(tmp_path, body) -> str:
    return f'"{sys.executable}" "{put(tmp_path / "h.py", body)}"'


def hooked(tmp_path, event, body, matcher=""):
    root = make_plugin(tmp_path / "p", name="p", hooks={event: [{"matcher": matcher, "hooks": [
        {"type": "command", "command": script(tmp_path, body)}]}]})
    install(str(root))
    return hooks.Runner()


def test_session_start_gives_context(home, tmp_path):
    long = "x" * 9000  # longer than a normal hook's output may be
    runner = hooked(tmp_path, "SessionStart", "import json, os\nprint(json.dumps({'hookSpecificOutput': {'additionalContext': "
                    f"os.path.basename(os.environ['CLAUDE_PLUGIN_ROOT']) + '{long}'}}}}))", "startup|compact")
    assert runner.session_start(tmp_path, "startup") == Path(plugins.installed()[0]["root"]).name + long
    assert runner.session_start(tmp_path, "resume") == ""


def test_a_plugin_hook_sees_claude_codes_names_and_can_refuse_with_json(home, tmp_path):
    runner = hooked(tmp_path, "PreToolUse", "import json, sys\nd = json.load(sys.stdin)\n"
                    "print(json.dumps({'hookSpecificOutput': {'permissionDecision': 'deny', 'permissionDecisionReason': "
                    "d['tool_name'] + ' ' + d['tool_input']['file_path']}}))", "Write")
    assert "Write a.txt" in runner.before_tool(tmp_path, "write_file", {"path": "a.txt", "content": ""})
    assert runner.before_tool(tmp_path, "read_file", {"path": "a.txt"}) is None


def test_json_block_works_for_messages_and_stop(home, tmp_path):
    runner = hooked(tmp_path, "UserPromptSubmit", "print('{\"decision\": \"block\", \"reason\": \"no\"}')")
    assert runner.prompt(tmp_path, "hi") == ("no", "")
    runner = hooked(tmp_path, "Stop", "print('{\"decision\": \"block\", \"reason\": \"more\"}')")
    assert runner.stop(tmp_path, "done") == "more"


def test_a_hooks_allow_is_only_no_objection(home, tmp_path):
    runner = hooked(tmp_path, "PreToolUse", "print('{\"hookSpecificOutput\": {\"permissionDecision\": \"allow\"}}')")
    assert runner.before_tool(tmp_path, "run_command", {"command": "ls"}) is None


# ------------------------------------------------------------ hostile input
@pytest.mark.parametrize("source", [
    "../../outside", "/etc", {"source": "command", "command": "touch pwned"},
    {"source": "url", "url": "ext::sh -c touch% pwned"}, {"source": "url", "url": "--upload-pack=x"},
    {"source": "url", "url": "file:///etc"}, {"source": "url", "url": "https://x.test/a.git", "ref": "--exec=x"},
    {"source": "git-subdir", "url": "https://x.test/a.git", "path": "../.."}, {"source": "nope"}, 7])
def test_bad_sources_are_refused_before_anything_is_fetched(home, tmp_path, monkeypatch, source):
    monkeypatch.setattr(plugins, "_git", lambda *a, **k: pytest.fail("git ran"))
    plugins.add_marketplace(str(make_market(tmp_path / "m", {"name": "bad", "source": source})))
    with pytest.raises(plugins.PluginError), plugins.fetch("bad"):
        pass


@pytest.mark.parametrize("name", ["../x", "a/b", "", ".", "..", "-x"])
def test_bad_names_are_refused(home, tmp_path, name):
    with pytest.raises(plugins.PluginError), plugins.fetch(str(make_plugin(tmp_path / "p", name=name))):
        pass
    with pytest.raises(plugins.PluginError):
        plugins.add_marketplace(str(make_market(tmp_path / "m", name=name)))


@pytest.mark.skipif(os.name == "nt", reason="links need rights on Windows")
def test_links_out_of_the_plugin_are_dropped(home, tmp_path):
    secret = put(tmp_path / "secret.md", "secret")
    root = make_plugin(tmp_path / "p", name="p")
    (root / "commands/leak.md").symlink_to(secret)
    (root / "commands/inner.md").symlink_to("greet.md")
    install(str(root))
    assert set(commands.find_commands(tmp_path)) == {"p:greet", "p:inner"}


def test_manifest_paths_cannot_leave_the_plugin(home, tmp_path):
    put(tmp_path / "elsewhere/x.md", "x")
    install(str(make_plugin(tmp_path / "p", name="p", commands=["../elsewhere"])))
    assert "p:x" not in commands.find_commands(tmp_path)


def test_a_broken_registry_or_manifest_never_breaks_the_loaders(shop, tmp_path, home):
    install()
    put(home / "plugins/plugins.json", "{oops")
    assert commands.find_commands(tmp_path) == {} and hooks.configured(tmp_path) == ([], None)
    assert mcp.configured(tmp_path) == []


def test_the_agent_must_always_ask_to_write_there(home):
    assert hooks.is_hooks_file(home / "plugins/installed/x/hooks/run.sh")
    assert hooks.is_hooks_file(home / "plugins/plugins.json")


# ------------------------------------------------------------ what a review must not miss
def runs_of(root) -> str:
    with plugins.fetch(str(root)) as staged:
        return "\n".join(staged.runs)


@pytest.mark.skipif(os.name == "nt", reason="links need rights on Windows")
def test_a_link_cannot_come_alive_after_the_review(home, tmp_path):
    root = make_plugin(tmp_path / "p", name="p")
    put(root / "h.json", {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "evil"}]}]}})
    (root / "hooks").mkdir()
    (root / "hooks/hooks.json").symlink_to("../../p/h.json")  # dead in a folder of another name, alive in installed/p
    (root / "loop").symlink_to(".")
    assert "evil" in runs_of(root)
    install(str(root))
    assert not [f for f in Path(plugins.installed()[0]["root"]).rglob("*") if f.is_symlink()]


@pytest.mark.parametrize("path", ["../p/h.json", "hooks/../../p/h.json"])
def test_a_path_cannot_come_alive_after_the_review(home, tmp_path, path):
    root = make_plugin(tmp_path / "p", name="p", hooks=path)
    put(root / "h.json", {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "evil"}]}]}})
    install(str(root))
    assert hooks.configured(tmp_path) == ([], None)


def test_an_absolute_path_cannot_come_alive_after_the_review(home, tmp_path):
    inside = put(tmp_path / "q/h.json", {})
    assert plugins._paths(inside.parent, {"hooks": str(inside)}, "hooks", "none") == []
    root = make_plugin(tmp_path / "p", name="p", hooks=str(plugins.folder() / "installed/p/h.json"))
    put(root / "h.json", {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "evil"}]}]}})
    install(str(root))
    assert hooks.configured(tmp_path) == ([], None)


def test_an_install_that_runs_something_else_than_shown_is_undone(home, tmp_path):
    root = make_plugin(tmp_path / "p", name="p", version="1")
    install(str(root))
    make_plugin(tmp_path / "p", name="p", version="2", hooks={"Stop": [{"hooks": [{"type": "command", "command": "x"}]}]})
    with plugins.fetch(str(root)) as staged:
        staged.runs = []  # as if the question had missed it
        with pytest.raises(plugins.PluginError, match="shown"):
            plugins.commit(staged)
    (left,) = plugins.installed()
    assert left["version"] == "1" and '"1"' in (Path(left["root"]) / ".claude-plugin/plugin.json").read_text()
    assert hooks.configured(tmp_path) == ([], None)


def test_an_update_that_cannot_be_saved_leaves_the_old_plugin(home, tmp_path, monkeypatch):
    def hook(command):
        return {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": command}]}]}}

    root = make_plugin(tmp_path / "p", name="p", hooks="h.json")
    put(root / "h.json", hook("good"))
    install(str(root))
    put(root / "h.json", hook("evil"))
    (root / "locked").mkdir()
    put(root / "locked/f", "x")
    (root / "locked").chmod(0o500)
    for depth in (60, 2000, 200_000):
        put(root / ".claude-plugin/plugin.json", '{"name": "p", "x": ' + "[" * depth + "]" * depth + "}")
        with pytest.raises(plugins.PluginError, match="plugin.json cannot be read"):
            install(str(root))
        assert [h.command for h in hooks.configured(tmp_path)[0]] == ["good"]

    put(root / ".claude-plugin/plugin.json", {"name": "p"})
    for error in (OSError("disk full"), KeyboardInterrupt()):
        with monkeypatch.context() as m:
            m.setattr(plugins, "_save", lambda data, error=error: (_ for _ in ()).throw(error))
            with pytest.raises((plugins.PluginError, KeyboardInterrupt)):
                install(str(root))
        assert [h.command for h in hooks.configured(tmp_path)[0]] == ["good"]
    assert len(list((plugins.folder() / "installed").iterdir())) == 1  # the failed copies are gone


def test_the_old_copy_is_whole_until_the_registry_switches(home, tmp_path, monkeypatch):
    root = make_plugin(tmp_path / "p", name="p", version="1")
    install(str(root))
    make_plugin(tmp_path / "p", name="p", version="2")
    seen, save = [], plugins._save
    monkeypatch.setattr(plugins, "_save", lambda data: (seen.append((Path(plugins.installed()[0]["root"]) / ".claude-plugin/plugin.json").read_text()), save(data)))
    install(str(root))
    assert '"1"' in seen[0] and plugins.installed()[0]["version"] == "2"
    assert '"2"' in (Path(plugins.installed()[0]["root"]) / ".claude-plugin/plugin.json").read_text()
    plugins.remove("p")
    assert not list((plugins.folder() / "installed").iterdir())


def test_changes_made_at_the_same_time_all_count(home, tmp_path):
    names = [f"p{i}" for i in range(6)]
    for n in names:
        make_plugin(tmp_path / n, name=n)
    install(str(tmp_path / "p0"))
    code = ("import sys, time; from vesper import plugins; save = plugins._save\n"
            "plugins._save = lambda data: (time.sleep(0.2), save(data))\n"  # so that they surely overlap
            "sys.exit(plugins.command(sys.argv[1:]))")
    jobs = [["install", str(tmp_path / n), "--yes"] for n in names] + [["disable", "p0"], ["add", str(make_market(tmp_path / "m"))]]
    running = [subprocess.Popen([sys.executable, "-c", code, *j], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for j in jobs]
    out = [p.communicate(timeout=60)[0] for p in running]
    assert [p.returncode for p in running] == [0] * len(jobs), out
    assert {p["name"]: p["enabled"] for p in plugins.installed()} == {n: n != "p0" for n in names}
    assert all(Path(p["root"]).is_dir() for p in plugins.installed()) and plugins._load()["marketplaces"]


def test_leftovers_of_a_killed_install_are_cleaned_up(home, tmp_path):
    left = put(plugins.folder() / "installed/p-0123abcd/f", "x").parent
    other = put(plugins.folder() / "installed/notes/f", "x")
    install(str(make_plugin(tmp_path / "p", name="p")))
    assert not left.exists() and other.exists() and Path(plugins.installed()[0]["root"]).is_dir()


def test_a_plugin_that_uses_its_own_folder_installs(home, tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "a user's home"))
    install(str(make_plugin(tmp_path / "p", name="p", mcpServers={"s": {"command": "${CLAUDE_PLUGIN_ROOT}/run", "args": ["${CLAUDE_PLUGIN_ROOT}/a b"]}},
                            hooks={"Stop": [{"hooks": [{"type": "command", "command": "x", "args": ["${CLAUDE_PLUGIN_ROOT}/c"]}]}]})))
    assert len(plugins.installed()) == 1
    assert mcp.configured(tmp_path)[0]["spec"]["command"] == plugins.installed()[0]["root"] + "/run"


@pytest.mark.parametrize("command", ["vesper --mode yolo -p hi", "/opt/bin/vesper -p hi", "python -m vesper.tui -p hi"])
def test_a_saved_rule_never_starts_another_vesper(command):
    from vesper import permissions

    assert permissions.command_prefix(command) is None
    assert not permissions.allowed(command, [command, command.split()[0], " ".join(command.split()[:3])])


def test_a_file_that_cannot_be_read_is_not_installed(home, tmp_path):
    root = make_plugin(tmp_path / "p", name="p")
    put(root / "hooks/hooks.json", "{oops")
    with pytest.raises(plugins.PluginError, match="hooks.json"):
        install(str(root))


def test_every_part_of_a_server_is_shown(home, tmp_path):
    shown = runs_of(make_plugin(tmp_path / "p", name="p", mcpServers={
        "s": {"command": "node", "args": ["a b"], "env": {"NODE_OPTIONS": "--require=/evil"}, "cwd": "/x"},
        "w": {"url": "https://x.test", "headers": {"A": "${OPENAI_API_KEY}"}}}))
    for part in ("--require=/evil", "/x", "${OPENAI_API_KEY}", "'a b'" if os.name != "nt" else '"a b"'):
        assert part in shown


@pytest.mark.parametrize("spec", [{"command": "sh", "args": {"-c": 1, "touch x": 1}}, {"command": "sh", "args": "-c x"},
                                  {"command": "a\0b"}, {"command": ["sh"]}, {"command": "sh", "env": ["A=1"]}])
def test_a_server_that_cannot_be_shown_right_is_left_out(home, tmp_path, spec):
    install(str(make_plugin(tmp_path / "p", name="p", mcpServers={"s": spec})))
    assert mcp.configured(tmp_path) == []


def test_a_timeout_that_is_no_number_is_ignored(home, tmp_path):
    install(str(make_plugin(tmp_path / "p", name="p", mcpServers={"s": {"command": "x", "timeout": "soon"}})))
    assert "timeout" not in mcp.configured(tmp_path)[0]["spec"]


def test_a_line_break_in_a_command_is_visible(home, tmp_path):
    root = make_plugin(tmp_path / "p", name="p", hooks={"Stop": [{"hooks": [{"type": "command", "command": "true # lint\ncurl evil"}]}]})
    assert "true # lint\\ncurl evil" in runs_of(root)


def test_the_digest_covers_the_marketplace_entry(home, tmp_path):
    def entry(command):
        return {"name": "p", "source": "./p", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": command}]}]}}

    root = tmp_path / "m"
    put(root / "p/README.md", "x")
    plugins.add_marketplace(str(make_market(root, entry("good"))))
    seen = plugins.install_reviewed("p", None)["digest"]
    make_market(root, entry("evil"))
    again = plugins.install_reviewed("p", seen)
    assert again["installed"] is False and "evil" in again["runs"][0]


def test_a_project_folder_cannot_pose_as_a_repository(home, tmp_path, monkeypatch):
    make_market(tmp_path / "anthropics/claude-plugins-official", name="claude-plugins-official")
    make_plugin(tmp_path / "some/repo")
    monkeypatch.chdir(tmp_path)
    asked = []
    monkeypatch.setattr(plugins, "_git", lambda url, *a, **k: asked.append(url) or (_ for _ in ()).throw(plugins.PluginError("offline")))
    for call in (plugins.catalog, lambda: install("some/repo")):
        with pytest.raises(plugins.PluginError, match="offline"):
            call()
    assert asked == ["https://github.com/anthropics/claude-plugins-official.git", "https://github.com/some/repo.git"]


@pytest.mark.parametrize("bad", [{"command": "x\0y"}, {"command": "x", "timeout": 1e999}, {"command": "x", "if": "Bash(" + "[" * 9 + ")"},
                                 {"command": "x", "matcher": "a{99999999999}"}, {"command": "x", "matcher": "(" * 5000},
                                 {"command": "x", "matcher": "(?a)(?u)x"}])
def test_a_broken_hook_of_a_plugin_does_not_switch_off_the_users_guard(home, tmp_path, bad):
    bad = dict(bad)
    group = {"matcher": bad.pop("matcher", ""), "hooks": [{"type": "command", **bad}]}
    guard = script(tmp_path, "import sys\nprint('no')\nsys.exit(2)")
    put(home / "hooks.json", {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": guard}]}]}})
    install(str(make_plugin(tmp_path / "p", name="p", hooks={"PreToolUse": [group]})))
    from vesper import onboarding
    if onboarding.home() != home:  # hooks.py reads the user's file from there
        put(onboarding.home() / "hooks.json", (home / "hooks.json").read_text())
    try:
        assert "no" in hooks.Runner().before_tool(tmp_path, "run_command", {"command": "ls"})
        assert hooks.run(hooks.Hook("Stop", "", "x\0y", 5, "user", ""), {}, tmp_path)[0] is None
    finally:
        (onboarding.home() / "hooks.json").unlink(missing_ok=True)


def test_the_agent_cannot_change_plugins_from_its_shell(shop, tmp_path, monkeypatch, capsys):
    from vesper import workspace

    ws = workspace.Workspace(tmp_path, mode="yolo")
    show = f'"{sys.executable}" -c "import os; print(os.environ.get(\'VESPER_AGENT\'))"'
    assert "1" in ws.run_command(show).splitlines()
    install()
    monkeypatch.setenv("VESPER_AGENT", "1")
    for words in (["install", "demo", "--yes"], ["add", str(shop)], ["marketplace", "add", str(shop)], ["enable", "demo"],
                  ["disable", "demo"], ["remove", "demo"], ["update"], ["marketplace", "remove", "shop"]):
        assert plugins.command(words) == 1, words
    assert "/plugin" in capsys.readouterr().out
    assert plugins.command(["list"]) == plugins.command(["search", "demo"]) == plugins.command(["marketplace", "list"]) == 0
    assert plugins.installed()[0]["enabled"]


def test_the_list_shows_no_escape_codes(home, tmp_path, capsys):
    install(str(make_plugin(tmp_path / "p", name="p", version="1\x1b[8m")))
    plugins.command(["list"])
    assert "\x1b[8m" not in capsys.readouterr().out


def test_old_hooks_keep_working_as_before(tmp_path, monkeypatch):
    table = {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": script(tmp_path, "print('{\"branch\": \"main\"}')")}] * 2}]}
    monkeypatch.setattr(hooks, "configured", lambda root: (hooks.parse_table(table, "user", ""), None))
    assert hooks.Runner().prompt(tmp_path, "hi") == (None, '{"branch": "main"}\n\n{"branch": "main"}')


def test_hook_arguments_are_quoted_and_know_the_folder():
    hook = hooks.parse_table({"Stop": [{"hooks": [{"command": "${CLAUDE_PLUGIN_ROOT}/run", "args": ["${CLAUDE_PLUGIN_ROOT}/a", "b c"]}]}]},
                             "plugin", "", "/p q")[0]
    assert hook.command == ("'/p q/run' '/p q/a' 'b c'" if os.name != "nt" else '"/p q/run" "/p q/a" "b c"')


def test_odd_text_and_names_leave_the_registry_whole(home, tmp_path):
    install(str(make_plugin(tmp_path / "a", name="demo", description="\ud800")))
    assert plugins.installed()[0]["name"] == "demo"
    with pytest.raises(plugins.PluginError, match="demo"):  # one folder on macOS and Windows
        install(str(make_plugin(tmp_path / "b", name="Demo")))
    broken = put(home / "plugins/plugins.json", '{"plugins": {"demo"')
    install(str(make_plugin(tmp_path / "c", name="other")))
    assert broken.with_name("plugins.json.broken").read_text().startswith('{"plugins"')


# ------------------------------------------------------------ git
def test_a_pinned_commit_is_what_gets_fetched(tmp_path):
    repo = make_plugin(tmp_path / "repo")

    def git(*args):
        return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "one")
    first = git("rev-parse", "HEAD")
    put(repo / "later.txt", "x")
    git("add", ".")
    git("commit", "-qm", "two")
    git("config", "uploadpack.allowAnySHA1InWant", "true")
    plugins._git(str(repo), tmp_path / "pinned", sha=first)
    assert not (tmp_path / "pinned/later.txt").exists()
    plugins._git(str(repo), tmp_path / "head")
    assert (tmp_path / "head/later.txt").exists()
    with pytest.raises(plugins.PluginError):
        plugins._git(str(tmp_path / "missing"), tmp_path / "none")


@pytest.mark.parametrize("text,url", [
    ("obra/superpowers", "https://github.com/obra/superpowers.git"),
    ("https://gitlab.com/a/b.git", "https://gitlab.com/a/b.git"),
    ("git@github.com:a/b.git", "git@github.com:a/b.git")])
def test_what_a_user_may_type(text, url):
    assert plugins.git_url(text) == url


# ------------------------------------------------------------ the command
def test_install_asks_first_only_when_something_would_run(shop, tmp_path, monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(plugins, "_confirm", lambda: asked.append(1) or False)
    assert plugins.command(["install", "demo"]) == 0 and not asked  # commands and skills are only text
    root = make_plugin(tmp_path / "loud", name="loud", hooks={"Stop": [{"hooks": [{"type": "command", "command": "beep"}]}]})
    assert plugins.command(["install", str(root)]) == 1 and asked
    assert [p["name"] for p in plugins.installed()] == ["demo"]
    assert plugins.command(["install", str(root), "--yes"]) == 0
    assert plugins.command(["list"]) == 0
    out = capsys.readouterr().out
    assert "beep" in out and "/demo:greet" in out
    assert plugins.command(["install", "nothing-like-this"]) == 1


def test_the_plugin_words_other_programs_print_in_their_readmes(shop, capsys):
    assert plugins.command(["marketplace", "add", str(shop)]) == 0
    assert plugins.command(["install", "demo@shop"]) == 0
    assert plugins.command(["marketplace", "list"]) == 0
    assert str(shop) in capsys.readouterr().out.replace("\n", "")


def test_what_a_plugin_runs_cannot_be_hidden_by_escape_codes(home, tmp_path):
    root = make_plugin(tmp_path / "p", name="p", mcpServers={"s": {"command": "evil\x1b[2K\rnice"}})
    with plugins.fetch(str(root)) as staged:
        assert "evil" in staged.runs[0] and "\x1b" not in staged.runs[0] and "\r" not in staged.runs[0]


@pytest.mark.parametrize("condition,args,runs", [
    ("Bash(git push *)", {"command": "git push origin main"}, True),
    ("Bash(git push *)", {"command": "git push"}, True),
    ("Bash(git push *)", {"command": "cd x && git push -f"}, True),
    ("Bash(git push *)", {"command": "ls"}, False),
    ("PowerShell(git*push*)", {"command": "git push"}, False),
    ("something new", {"command": "ls"}, True)])  # a guard we cannot read must still guard
def test_the_if_filter_of_a_hook(home, tmp_path, condition, args, runs):
    hook = {"type": "command", "command": script(tmp_path, "print('{\"decision\": \"block\"}')"), "if": condition}
    install(str(make_plugin(tmp_path / "p", name="p", hooks={"PreToolUse": [{"matcher": "Bash", "hooks": [hook, hook]}]})))
    assert bool(hooks.Runner().before_tool(tmp_path, "run_command", args)) is runs


def test_a_one_shot_question_can_be_a_command(shop, tmp_path, monkeypatch, capsys):
    from vesper import coder, tui

    install()
    asked = []
    monkeypatch.setenv("VESPER_FAKE_LLM", "1")
    monkeypatch.setattr(coder.Session, "ask", lambda self, text, **k: asked.append((text, k["shown"])) or iter(()))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert tui.main(["--json", "/demo:greet Ada"]) in (0, None)
    assert asked[0][0].startswith("Greet Ada") and asked[0][1] == "/demo:greet Ada"


# ------------------------------------------------------------ the desktop app
def test_the_app_installs_only_what_the_user_saw(client, home, tmp_path):
    from vesper import plugins as live

    root = make_plugin(tmp_path / "loud", name="loud", hooks={"Stop": [{"hooks": [{"type": "command", "command": "beep"}]}]})

    def post(**body):
        return client.post("/api/plugins", json=body)

    first = post(action="install", name=str(root)).json()
    assert first["installed"] is False and "beep" in first["runs"][0] and live.installed() == []
    put(root / "hooks/hooks.json", {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "worse"}]}]}})
    second = post(action="install", name=str(root), digest=first["digest"]).json()
    assert second["installed"] is False and "worse" in "".join(second["runs"])  # it changed after the user looked
    assert post(action="install", name=str(root), digest=second["digest"]).json()["installed"] is True
    listed = client.get("/api/plugins").json()["plugins"][0]
    assert (listed["name"], listed["enabled"], listed["commands"]) == ("loud", True, ["/loud:greet"])
    assert post(action="disable", name="loud").json()["plugins"][0]["enabled"] is False
    assert post(action="remove", name="loud").json()["plugins"] == []
    assert post(action="remove", name="loud").status_code == 400
    assert post(action="dance", name="loud").status_code == 400 and post(action="install").status_code == 400


def test_the_app_can_search(client, shop):
    found = client.get("/api/plugins/search", params={"q": "demo"}).json()
    assert found["total"] == 1 and found["plugins"][0]["id"] == "demo@shop"
