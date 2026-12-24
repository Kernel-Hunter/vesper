"""Agents from files: what is found, and what each may do."""
import pytest

from vesper import agents, plugins

READ = {"list_files", "read_file", "glob", "grep"}
ALL = READ | {"web_fetch", "web_search", "write_file", "edit_file", "run_command"}


@pytest.fixture
def place(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("VESPER_HOME", str(home / ".vesper"))
    monkeypatch.setattr("vesper.providers.HOME", home / ".vesper")
    monkeypatch.setattr("pathlib.Path.home", lambda: home)
    monkeypatch.setattr(plugins, "active", lambda: [])
    root = home / "work" / "app"
    root.mkdir(parents=True)

    def put(where: str, text: str):
        path = home / where if where.startswith(".") else root / where.removeprefix("app/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    put.root = root
    return put


def agent(front: str, body: str = "Be careful.") -> str:
    return f"---\n{front}\n---\n{body}\n"


def test_found_in_the_project_the_users_folders_and_plugins(place, monkeypatch, tmp_path):
    place("app/.vesper/agents/a.md", agent("name: reviewer\ndescription: Mine"))
    place("app/.claude/agents/b.md", agent("name: reviewer\ndescription: Second"))
    place("app/.claude/agents/sub/c.md", agent("description: Writes tests"))
    place(".vesper/agents/d.md", agent("name: docs\ndescription: Writes docs"))
    place(".claude/agents/e.md", agent("name: old\ndescription: From Claude Code"))
    place("app/.vesper/agents/no-description.md", agent("name: silent"))
    place("app/.vesper/agents/bad.md", agent("name: ../../etc\ndescription: Bad name"))
    pack = tmp_path / "pack"
    (pack / "agents").mkdir(parents=True)
    (pack / "agents" / "sec.md").write_text(agent("name: sec\ndescription: Checks", "Read ${CLAUDE_PLUGIN_ROOT}/x"), encoding="utf-8")
    monkeypatch.setattr(plugins, "active", lambda: [{"name": "pack", "root": str(pack), "manifest": {}}])
    found = {a["name"]: a for a in agents.find(place.root)}
    assert {n: (a["description"], a["scope"]) for n, a in found.items()} == {
        "reviewer": ("Mine", "project"), "c": ("Writes tests", "project"), "docs": ("Writes docs", "user"),
        "old": ("From Claude Code", "user"), "pack:sec": ("Checks", "plugin")}
    assert str(pack) in agents.instructions(found["pack:sec"])


@pytest.mark.parametrize("front, tools", [
    ("", ALL),
    ("tools: Read, Grep", READ),
    ("tools: [Read, \"Edit\"]", READ | {"edit_file"}),
    ("tools:\n  - Read\n  - Bash", READ | {"run_command"}),
    ("tools:\n- Read\n- Write", READ | {"write_file"}),
    ("tools: [\n  Read,\n  WebFetch\n]", READ | {"web_fetch"}),
    ("tools: '*'", ALL),
    ("tools: read_file, run_command", READ | {"run_command"}),
    ("Tools: Read, MultiEdit", READ | {"edit_file"}),
    ("tools:", READ),                                   # named but empty: not "everything"
    ("tools: []", READ),
    ("tools: Frobnicate, mcp__github__create_issue, Task", READ),
    ("tools: Read # and nothing else, Bash", READ),
    ("tools: Edit(docs/**), WebFetch(domain:example.com)", READ),  # limits Vesper cannot hold: left out
    ("disallowedTools: Bash, Write", ALL - {"run_command", "write_file"}),
    ("tools: Read, Bash\ndisallowedTools:\n  - Bash(rm:*)", READ),
    ("permissionMode: plan", READ | {"web_fetch", "web_search"}),
    ("tools: Read\npermissionMode: bypassPermissions", READ),
    ("permissionMode: plan  # only plans", READ | {"web_fetch", "web_search"}),
    ("permissionMode: 'plan'", READ | {"web_fetch", "web_search"}),
    ('"tools": Read', READ),
    ("'disallowedTools': Bash, Write, Edit", READ | {"web_fetch", "web_search"}),
    ("  tools: Read", READ),                              # not where it belongs, but plainly meant as a limit
    ("tools = Read", READ),
    ("? tools\n: Read", READ),
    ("allowed-tools: Read", READ),
    ("allowed_tools: Read, Bash", READ | {"run_command"}),
    ("allowedTools: [Read]", READ),
    ("disallowed-tools: Bash, Write, Edit", READ | {"web_fetch", "web_search"}),
    ("permission-mode: plan", READ | {"web_fetch", "web_search"}),
    ("tools: Bash\nallowed-tools: Read", READ),           # two answers to one question: the careful one
])
def test_tools_are_never_wider_than_the_file_says(place, front, tools):
    place("app/.vesper/agents/a.md", agent(f"name: a\ndescription: d\n{front}".rstrip()))
    found = agents.find(place.root)[0]
    assert set(found["tools"]) == tools
    assert found["changes"] == bool(tools & {"write_file", "edit_file", "run_command"})


@pytest.mark.parametrize("front, commands", [
    ("tools: Bash", None),
    ("tools: Bash(git diff:*), Bash(npm test)", ["git diff *", "npm test"]),
    ("tools: Bash(git *)", ["git *"]),
    ("tools: Bash(git diff:*), Bash", None),
    ("tools: Bash(*)", None),
    ("tools: Bash(git add:*, git commit:*), Read", ["git add *", "git commit *"]),
])
def test_a_limit_on_commands_is_kept(place, front, commands):
    place("app/.vesper/agents/a.md", agent(f"name: a\ndescription: d\n{front}"))
    found = agents.find(place.root)[0]
    assert found["commands"] == commands and "run_command" in found["tools"]


def test_steps_and_what_is_ignored(place):
    place("app/.vesper/agents/a.md", agent("name: a\ndescription: d\nmaxTurns: 12\nmodel: opus\nskills: x"))
    place("app/.vesper/agents/b.md", agent("name: b\ndescription: d\nmaxTurns: lots\nmodel: inherit"))
    place("app/.vesper/agents/c.md", agent("name: c\ndescription: d\nmaxTurns: 99999"))
    a, b, c = agents.find(place.root)
    assert (a["steps"], b["steps"], c["steps"]) == (12, agents.STEPS, agents.MAX_STEPS)
    assert a["ignored"] == ["model", "skills"] and b["ignored"] == []


def test_the_prompt_lists_those_that_are_on(place, monkeypatch):
    assert agents.prompt(place.root) == ""
    place("app/.vesper/agents/a.md", agent("name: fixer\ndescription: Fixes tests"))
    place("app/.vesper/agents/b.md", agent("name: finder\ndescription: Finds things\ntools: Read"))
    text = agents.prompt(place.root)
    assert "- fixer (can change files): Fixes tests" in text and "- finder: Finds things" in text
    agents.switch("fixer", False)
    assert "fixer" not in agents.prompt(place.root) and agents.named(place.root, "fixer") is None
    assert [a["on"] for a in agents.find(place.root)] == [False, True]
    agents.switch("fixer", True)
    assert agents.named(place.root, "Fixer")["name"] == "fixer"


def test_a_plugins_agent_answers_to_its_short_name_when_it_is_clear(place, monkeypatch, tmp_path):
    packs = []
    for pack in ("one", "two"):
        folder = tmp_path / pack / "agents"
        folder.mkdir(parents=True)
        (folder / "x.md").write_text(agent(f"name: {'same' if pack == 'one' else 'other'}\ndescription: d"), encoding="utf-8")
        packs.append({"name": pack, "root": str(folder.parent), "manifest": {}})
    monkeypatch.setattr(plugins, "active", lambda: packs)
    assert agents.named(place.root, "same")["name"] == "one:same"
    (tmp_path / "two" / "agents" / "x.md").write_text(agent("name: same\ndescription: d"), encoding="utf-8")
    assert agents.named(place.root, "same") is None


def test_making_one(place):
    path = agents.create(place.root, "Test Writer", "Writes tests: fast", "Write tests.\n---\nNot a header.", "edit", "project")
    assert path == place.root / ".vesper" / "agents" / "test-writer.md"
    made = agents.find(place.root)[0]
    assert (made["name"], made["description"]) == ("test-writer", "Writes tests: fast")
    assert set(made["tools"]) == READ | {"web_fetch", "web_search", "write_file", "edit_file"}
    assert agents.instructions(made) == "Write tests.\n---\nNot a header."
    for bad in (("test writer", "d", "b", "edit", "project"), ("", "d", "b", "read", "project"), ("x", "", "b", "read", "user"),
                ("x", "d", " ", "read", "user"), ("x", "d", "b", "root", "user"), ("x", "d", "b", "read", "elsewhere"), ("../x/..", "d", "b", "sudo", "user")):
        with pytest.raises(ValueError):
            agents.create(place.root, *bad)
    user = agents.create(place.root, "réviseur é", "Two\nlines", "b", "run", "user")
    assert user.parent.name == "agents" and ".vesper" in str(user)
    assert agents.find(place.root)[1]["description"] == "Two lines"


@pytest.mark.parametrize("command, fine", [
    ("git diff", True), ("git diff --stat src", True), ("npm test", True), ("git status", True), ("npm test && git diff", True),
    ("npm test -- --updateSnapshot", False), ("git push", False), ("git diff; rm -rf x", False), ("git diff > file", False),
    ("npm test $(rm x)", False), ("git diffx", False), ("git diff\nrm x", False), ("", False),
])
def test_commands_outside_the_limit_do_not_run(command, fine):
    assert agents.may_run(command, ["git diff *", "npm test"]) is fine
    assert agents.may_run(command, None)


def test_one_bad_file_does_not_hide_the_others(place):
    place("app/.vesper/agents/a.md", agent("name: a\ndescription: d\nmaxTurns: " + "9" * 5000))
    place("app/.vesper/agents/b.md", agent("name: b\ndescription: d\nmaxTurns: 5 # few"))
    (place.root / ".vesper" / "agents" / "folder.md").mkdir()
    a, b = agents.find(place.root)
    assert (a["steps"], b["steps"]) == (agents.MAX_STEPS, 5)


def test_making_one_that_would_not_show_is_refused(place):
    for description, body in (("d", "x" * 70_000), ("|", "b"), ("<example>only</example>", "b")):
        with pytest.raises(ValueError):
            agents.create(place.root, "a", description, body, "read", "user")
    assert not list(place.root.parent.parent.rglob("a.md"))
    agents.create(place.root, "same", "d", "b", "read", "project")
    with pytest.raises(ValueError, match="this project"):
        agents.create(place.root, "same", "d", "b", "read", "user")


def test_many_agents_do_not_fill_a_small_window(place):
    for i in range(45):
        place(f"app/.vesper/agents/a{i:02}.md", agent(f"name: a{i:02}\ndescription: {'long words ' * 40}"))
    text = agents.prompt(place.root)
    assert text.count("\n- a") == agents.MAX_AGENTS and len(text) < agents.MAX_PROMPT + 600
