"""Agents from files, in the format Claude Code uses: one Markdown file each, with a name, a description
and the tools it may use. The main agent hands a task to one by name (`subagents.py`).

    ---
    name: test-writer
    description: Writes missing tests. Use it after a feature is finished.
    tools: Read, Edit, Bash(npm test:*)
    ---
    You write small, clear tests...

They come from `.vesper/agents/` and `.claude/agents/` in the project (and its parent folders up to home), then
from the same folders under home, then from installed plugins (`plugin:name`).

A file can only take tools away. What it limits in a way Vesper cannot hold (`Edit(docs/**)`) is left out, a
tools line that names nothing Vesper knows leaves only reading, and `permissionMode` never lifts a question.
"""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

from vesper import plugins
from vesper.commands import BLOCK, MAX_FILE, _project_folders, _read, _vesper_home, front_matter

DIRS = (".vesper/agents", ".claude/agents")
READ = ("list_files", "read_file", "glob", "grep")
WEB = ("web_fetch", "web_search")
CHANGE = ("write_file", "edit_file", "run_command")
TOOLS = (*READ, *WEB, *CHANGE)
NAMES = {"read": READ, "grep": READ, "glob": READ, "ls": READ, "webfetch": ("web_fetch",), "websearch": ("web_search",),
         "write": ("write_file",), "edit": ("edit_file",), "multiedit": ("edit_file",), "bash": ("run_command",),
         **{name: (name,) for name in TOOLS}}
CAN = {"read": "Read, Grep, Glob, WebFetch, WebSearch"}
CAN |= {"edit": CAN["read"] + ", Edit, Write", "run": CAN["read"] + ", Edit, Write, Bash"}
UNUSED = {"model": "model", "effort": "effort", "skills": "skills", "mcpservers": "mcpServers", "hooks": "hooks",
          "memory": "memory", "isolation": "isolation", "background": "background"}
OFF_KEY = "agents_off"
STEPS = 50              # model calls for one task, unless the file says maxTurns
MAX_STEPS = 200
MAX_AGENTS = 40
MAX_FILES = 200
MAX_PROMPT = 6000       # characters all the lines together may take, before descriptions are cut
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


# ---------------------------------------------------------------- what a file allows
def _fields(text: str) -> tuple[dict[str, list[str]], bool]:
    """({key in lower case: its lines, without comments}, clear). `front_matter` is made for words, not for limits: it keeps
    comments, drops lists, and misses a key in quotes. `clear` is False when a limit is written in a way not read here."""
    end = text.find("\n---", 3)
    fields: dict[str, list[str]] = {}
    clear, key = True, ""
    for line in text[3:end].splitlines() if text.startswith("---") and end > 0 else []:
        line = re.sub(r"(^|\s)#.*$", "", line)
        if (at := re.match(r"([\"']?)([\w-]+)\1\s*:(?:\s(.*))?$", line)) is not None:
            key = at[2].lower().replace("-", "").replace("_", "")
            key = "tools" if key == "allowedtools" else key  # what skills and commands call it
            if key in fields and key in ("tools", "disallowedtools", "permissionmode"):
                clear = False  # said twice
            fields[key] = ["" if BLOCK.fullmatch((at[3] or "").strip()) else at[3] or ""]
        elif re.match(r"\W*(allowed[-_]?tools|disallowed[-_]?tools|tools|permission[-_]?mode)\W*([:=]|$)", line, re.I):
            clear = False
        elif key:
            fields[key].append(re.sub(r"^\s*-\s+", "", line))
    return fields, clear


def _word(fields: dict[str, list[str]], key: str) -> str:
    return " ".join(fields.get(key, [])).strip().strip("\"'")


def _listed(fields: dict[str, list[str]], key: str) -> list[tuple[str, str | None]] | None:
    """The tools a key names: [(name, what its brackets hold or None)]. None: the key is not there. An empty value is an
    empty list: read as "no limit" it would hand out every tool."""
    if key not in fields:
        return None
    joined = re.sub(r"[\"']", "", ",".join(fields[key])).strip(" ,[]")
    return [(name, spec[1:].removesuffix(")") if spec else None) for name, spec in re.findall(r"([^\s,()]+)\s*(\([^)]*\)?)?", joined)]


def _commands(spec: str) -> list[str]:
    """`git diff:*, npm test` as rules: "git diff *" is the command with anything behind it, "npm test" only itself."""
    out = []
    for part in spec.split(","):
        part = " ".join(part.split())
        rule = re.sub(r"(:|\s)\*$", "", part)
        if part == "*":
            return ["*"]
        if rule and "*" not in rule:
            out.append(rule if rule == part else rule + " *")
    return out


def _allowed(text: str) -> tuple[list[str], list[str] | None]:
    """(tools, the only commands run_command may run or None for any)."""
    fields, clear = _fields(text)
    if not clear:
        return list(READ), None
    named, denied = _listed(fields, "tools"), _listed(fields, "disallowedtools") or []
    tools, commands = set(TOOLS), []
    if named is not None:
        tools = set(READ)
        for name, spec in named:
            if name == "*":
                tools, commands = set(TOOLS), ["*"]
            elif spec is None:
                tools.update(NAMES.get(name.lower(), ()))
                commands += ["*"] if name.lower() in ("bash", "run_command") else []
            elif name.lower() in ("bash", "run_command") and (rules := _commands(spec)):
                tools.add("run_command")
                commands += rules
    for name, _spec in denied:  # also with a limit: Vesper cannot forbid part of a tool, so it forbids the tool
        tools -= set(TOOLS) if name == "*" else set(NAMES.get(name.lower(), ()))
    if _word(fields, "permissionmode").lower() == "plan":
        tools -= set(CHANGE)
    limited = named is not None and "run_command" in tools and "*" not in commands
    return [t for t in TOOLS if t in tools], list(dict.fromkeys(commands)) if limited else None


def may_run(command: str, commands: list[str] | None) -> bool:
    """Whether an agent held to `commands` may run this one. What only reads is always fine."""
    from vesper import permissions

    def fine(part: str) -> bool:
        words = " ".join(part.split())
        return permissions.is_safe(part) or any(
            permissions.matches(part, rule[:-2]) if rule.endswith(" *") else permissions.is_simple(part.strip()) and words == rule
            for rule in commands or ())

    return commands is None or permissions._every_part(command, fine, os.name == "nt")


# ---------------------------------------------------------------- finding them
def _off() -> set[str]:
    from vesper.onboarding import load_config

    names = load_config().get(OFF_KEY)
    return {n for n in names if isinstance(n, str)} if isinstance(names, list) else set()


def _about(text: str) -> str:
    """The description in one line, without the worked examples some files put behind it."""
    text = re.split(r"(?i)\s*(?:\bexamples?:\s*)?<example>", text.replace("\\n", " "))[0]
    return " ".join(text.split())[:300]


def read(path: Path, scope: str, plugin_root: str = "", prefix: str = "") -> dict | None:
    """The agent in a file, or None when it holds none."""
    text = _read(path) if path.is_file() else None
    if text is None:
        return None
    meta, body = front_matter(text)
    fields, _clear = _fields(text)
    name, about = "-".join((meta.get("name") or path.stem).split()), _about(meta.get("description") or "")
    if not NAME.match(name) or not about or not body.strip():
        return None  # without a description the model cannot know when to use it
    tools, commands = _allowed(text)
    steps = _word(fields, "maxturns")
    ignored = [label for key, label in UNUSED.items() if key in fields and not (key == "model" and _word(fields, key).lower() in ("", "inherit"))]
    return {"name": prefix + name, "description": about, "path": str(path), "scope": scope, "root": plugin_root,
            "tools": tools, "commands": commands, "changes": bool({*tools} & {*CHANGE}), "ignored": ignored,
            "steps": min(MAX_STEPS, max(1, int(steps[:6]))) if steps.isascii() and steps.isdigit() else STEPS}


def find(root: str | Path) -> list[dict]:
    """Every agent, the nearest of a name wins: [{name, description, path, scope, root, tools, commands, changes,
    steps, ignored, on}]."""
    home = [Path(_vesper_home()) / "agents", Path.home() / ".claude" / "agents"]
    sources = [(f / d, "project") for f in _project_folders(root) for d in DIRS] + [(p, "user") for p in home]
    files = [(p, scope, "", "") for base, scope in sources if base.is_dir() for p in sorted(base.rglob("*.md"))[:MAX_FILES]]
    files += [(p, "plugin", plugin["root"], plugin["name"] + ":") for plugin in plugins.active() for p in plugins.agent_files(plugin)]
    seen, out, off = set(), [], _off()
    for file in files:
        agent = read(*file)
        if agent is None or agent["name"].lower() in seen:
            continue
        seen.add(agent["name"].lower())
        out.append({**agent, "on": agent["name"] not in off})
        if len(out) >= MAX_AGENTS:
            break
    return out


def named(root: str | Path, name: str) -> dict | None:
    """The agent called `name`, unless it is switched off. A plugin's also by its short name, when only one has it."""
    name, on = "-".join(name.split()).lower(), [a for a in find(root) if a["on"]]
    whole = [a for a in on if a["name"].lower() == name]
    short = [a for a in on if a["scope"] == "plugin" and a["name"].partition(":")[2].lower() == name]
    return whole[0] if whole else short[0] if len(short) == 1 else None


def text_of(agent: dict) -> str:
    return _read(Path(agent["path"])) or ""


def instructions(agent: dict) -> str:
    _meta, body = front_matter(text_of(agent))
    return (plugins.fill(body, agent["root"]) if agent["root"] else body).strip()


def line(agent: dict) -> str:
    return f"- {agent['name']}{' (can change files)' if agent['changes'] else ''}: {agent['description']}"


def listed(root: str | Path) -> list[tuple[dict, str]]:
    """The agents that are on, each with its line in the prompt; many of them get shorter ones."""
    on = [a for a in find(root) if a["on"]]
    room = max(60, MAX_PROMPT // max(1, len(on)) - 60)
    if sum(len(line(a)) for a in on) > MAX_PROMPT:
        on = [{**a, "description": a["description"] if len(a["description"]) <= room else a["description"][:room].rstrip() + "..."} for a in on]
    return [(a, line(a)) for a in on]


def prompt(root: str | Path) -> str:
    """The system prompt section that lists the agents, or "" when there are none."""
    try:
        shown = [text for _agent, text in listed(root)]
    except OSError:
        return ""
    return ("\n\n# Agents\nThe user set up these helpers for certain tasks. When a task fits one, or the user names one (also as @name), call subagent "
            "with its name as `agent` and hand it the whole task.\n" + "\n".join(shown)) if shown else ""


# ---------------------------------------------------------------- changing them
def switch(name: str, on: bool) -> None:
    from vesper.onboarding import save_config

    save_config({OFF_KEY: sorted(_off() - {name} if on else _off() | {name})})


def create(root: str | Path, name: str, description: str, body: str, can: str, scope: str) -> Path:
    """Writes a new agent file. `can`: read, edit or run. `scope`: project or user."""
    from vesper.workspace import DEVICE_NAMES

    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    slug, about = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:64].strip("-"), " ".join(description.split())
    if not slug or slug.upper() in DEVICE_NAMES:
        raise ValueError("Give the agent a name with letters or numbers.")
    if not about or not body.strip():
        raise ValueError("Say when to use the agent, and what it should do.")
    if can not in CAN or scope not in ("project", "user"):
        raise ValueError("Pick what the agent may do and where to keep it.")
    folder = Path(root) / DIRS[0] if scope == "project" else _vesper_home() / "agents"
    path = folder / f"{slug}.md"
    if not _about(front_matter(f"---\ndescription: {about}\n---\n")[0].get("description", "")):
        raise ValueError("Say in plain words when to use the agent.")
    if len(body.encode()) > MAX_FILE - 1000:
        raise ValueError("That is too long for an agent.")
    twin = next((a for a in find(root) if a["name"].lower() == slug), None)
    if twin and scope == "user" and twin["scope"] == "project":
        raise ValueError(f"An agent of this project is called {slug} and would come first. Pick another name.")
    if path.exists() or twin and twin["scope"] == scope:
        raise ValueError(f"There is already an agent called {slug}.")
    quoted = f'"{about}"' if not re.search(r'["\\]', about) else about  # other tools read the file as YAML
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: {slug}\ndescription: {quoted}\ntools: {CAN[can]}\n---\n\n{body.strip()}\n", encoding="utf-8")
    return path


def save(root: str | Path, name: str, text: str) -> None:
    """The user edited an agent's file. Refuses what would make the agent disappear."""
    found = next((a for a in find(root) if a["name"] == name and a["scope"] != "plugin"), None)
    if found is None:
        raise ValueError("Only your own agents can be changed here. A plugin's come with the plugin.")
    text = text.replace("\r\n", "\n").strip() + "\n"
    meta, body = front_matter(text)
    if not _about(meta.get("description") or "") or not body.strip():
        raise ValueError("The file needs a description between the two --- lines, and instructions below them.")
    if "-".join((meta.get("name") or Path(found["path"]).stem).split()) != name:
        raise ValueError(f"Keep the name {name}. For another name, make a new agent.")
    if len(text.encode()) > MAX_FILE:
        raise ValueError("That is too long for an agent.")
    Path(found["path"]).write_text(text, encoding="utf-8")
