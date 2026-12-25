"""Custom slash commands and skills, in the formats other harnesses use.

A command is a Markdown file; its name is the file name. `/review src/app.py` sends the
file's text with `$ARGUMENTS` replaced by `src/app.py` (and `$1`, `$2`... by single words):

    ---
    description: Review a file for bugs
    argument-hint: <file>
    ---
    Review $ARGUMENTS for bugs and explain each one.

Commands come from `.vesper/commands/` and `.claude/commands/` in the project (and its parent
folders up to home), then `~/.vesper/commands/`. Sub folders give names like `/git:commit`.

A skill is a folder with a `SKILL.md` file whose front matter has a name and a description.
Only the names and descriptions go into the system prompt; the model reads a skill's file
when a task needs it, so a hundred skills cost a few lines, not a hundred files. Skills come
from `.vesper/skills/`, `.claude/skills/` and `.agents/skills/` in the project, then
`~/.vesper/skills/` and `~/.agents/skills/`. `/name` runs one. Installed plugins (`plugins.py`) add both,
as `/plugin:name`.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from vesper import plugins

COMMAND_DIRS = (".vesper/commands", ".claude/commands")
SKILL_DIRS = (".vesper/skills", ".claude/skills", ".agents/skills")
USER_SKILL_DIRS = (".agents/skills",)      # under the home folder (shared with other tools)
MAX_FILE = 64_000
MAX_SKILLS = 60
MAX_COMMANDS = 200
BLOCK = re.compile(r"[|>][+-]?")          # `description: >`, with the text on the lines below
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")


def _vesper_home() -> Path:
    return Path(os.environ.get("VESPER_HOME") or Path.home() / ".vesper")


def front_matter(text: str) -> tuple[dict, str]:
    """({key: value}, body) for a file that may start with a `---` block of `key: value` lines."""
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    meta, last = {}, ""
    for line in text[3:end].splitlines():
        key, sep, value = line.partition(":")
        if line.startswith((" ", "\t")):  # a value that goes on over several lines
            if last and meta[last]:
                meta[last] = " ".join(filter(None, (meta[last].strip("|>+-") if BLOCK.fullmatch(meta[last])
                                                    else meta[last], line.strip())))
        elif sep and key.strip() and not line.startswith("-"):
            last = key.strip().lower()
            meta[last] = value.strip().strip("\"'")
    meta = {k: "" if BLOCK.fullmatch(v) else v for k, v in meta.items()}
    body = text[end + 4:]
    nl = body.find("\n")
    return meta, (body[nl + 1:] if nl >= 0 else "").lstrip("\n")


def _project_folders(root: str | Path) -> list[Path]:
    """The working folder and its parents, up to (not including) the home folder."""
    here, home = Path(root).resolve(), Path.home().resolve()
    out = []
    for folder in [here, *here.parents]:
        if folder == home:
            break
        out.append(folder)
    return out


def _read(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_FILE:
            return None
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None


# -------------------------------------------------------------------- commands
def find_commands(root: str | Path) -> dict[str, dict]:
    """{name: {"name", "description", "hint", "path", "scope"}}; the nearest definition wins."""
    sources = [(f / d, "project") for f in _project_folders(root) for d in COMMAND_DIRS]
    sources.append((_vesper_home() / "commands", "user"))
    found: dict[str, dict] = {}
    files = [(":".join(p.relative_to(base).with_suffix("").parts), p, scope, "") for base, scope in sources
             if base.is_dir() for p in sorted(base.rglob("*.md"))[:MAX_COMMANDS]]
    files += [(name, p, "plugin", plugin["root"]) for plugin in plugins.active() for name, p in plugins.command_files(plugin)]
    for name, path, scope, plugin_root in files:
        if not NAME.match(name) or name in found:
            continue
        text = _read(path)
        if text is None:
            continue
        meta, body = front_matter(text)
        first = next((ln.strip("# ").strip() for ln in body.splitlines() if ln.strip()), "")
        found[name] = {"name": name, "description": (meta.get("description") or first)[:120],
                       "hint": meta.get("argument-hint", "")[:60], "path": str(path), "scope": scope, "root": plugin_root}
    return found


def menu(root: str | Path) -> dict[str, dict]:
    """What the `/` menu offers: the commands, and the skills of installed plugins."""
    skills = {s["name"]: {**s, "hint": ""} for s in find_skills(root) if s["scope"] == "plugin"}
    return {**skills, **find_commands(root)}


def expand(root: str | Path, line: str, builtin=frozenset()) -> str | None:
    """The prompt a `/name args` line stands for, or None when it is not a custom command."""
    if not line.startswith("/"):
        return None
    word, _, args = line[1:].partition(" ")
    if not word or "/" + word.lower() in builtin:
        return None
    found = find_commands(root).get(word) or next((s for s in find_skills(root) if s["name"] == word), None)
    text = _read(Path(found["path"])) if found else None
    if text is None:
        return None
    _meta, body = front_matter(text)
    body = plugins.fill(body, found["root"]) if found["root"] else body
    if found["path"].endswith("SKILL.md"):
        body = f"Follow this skill. Its other files are in {Path(found['path']).parent}\n\n{body}"
    args = args.strip()
    words = args.split()
    if args and "$ARGUMENTS" not in body and not re.search(r"\$[1-9]", body):
        body = body.rstrip() + "\n\n" + args  # a command without placeholders still gets what was typed
    body = body.replace("$ARGUMENTS", args)
    body = re.sub(r"\$([1-9])", lambda m: words[int(m.group(1)) - 1] if int(m.group(1)) <= len(words) else "", body)
    return body.strip() or None


# -------------------------------------------------------------------- skills
def find_skills(root: str | Path) -> list[dict]:
    """[{"name", "description", "path", "scope"}] of every skill; the nearest of a name wins."""
    sources = [(f / d, "project") for f in _project_folders(root) for d in SKILL_DIRS]
    sources.append((_vesper_home() / "skills", "user"))
    sources += [(Path.home() / d, "user") for d in USER_SKILL_DIRS]
    files = [(p, scope, "", "") for base, scope in sources if base.is_dir() for p in sorted(base.glob("*/SKILL.md"))]
    files += [(p, "plugin", plugin["root"], plugin["name"] + ":") for plugin in plugins.active()
              for p in plugins.skill_files(plugin)]
    seen, out = set(), []
    for skill_file, scope, plugin_root, prefix in files:
        text = _read(skill_file)
        if text is None:
            continue
        meta, _body = front_matter(text)
        name = prefix + (meta.get("name") or skill_file.parent.name).strip()
        description = " ".join((meta.get("description") or "").split())
        if not name or not description or name in seen:
            continue  # without a description the model cannot know when to use it
        seen.add(name)
        out.append({"name": name[:64], "description": description[:300], "path": str(skill_file), "scope": scope,
                    "root": plugin_root})
        if len(out) >= MAX_SKILLS:
            return out
    return out


SKILLS_CHARS = 4_000  # names and descriptions in the system prompt, all skills together


def skill_rows(root: str | Path) -> list[tuple[str, str, str]]:
    """(name, its line in the system prompt, the folder it is in) of every skill. The lines are sent with
    every request, so a long list gets shorter descriptions."""
    skills = find_skills(root)
    room = max(60, (SKILLS_CHARS - sum(len(s["name"]) + 4 for s in skills)) // max(1, len(skills)))
    rows = []
    for s in skills:
        file, about = Path(s["path"]), s["description"]
        if len(about) > room:
            about = about[:room].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"
        elsewhere = "" if file.parent.name == s["name"] else f" (in {file.parent.name})"
        rows.append((s["name"], f"- {s['name']}{elsewhere}: {about}", str(file.parent.parent)))
    return rows


def skills_prompt(root: str | Path) -> str:
    """The system prompt section that lists the skills, or "" when there are none."""
    groups: dict[str, list[str]] = {}
    try:
        for _name, row, folder in skill_rows(root):
            groups.setdefault(folder, []).append(row)
    except OSError:
        return ""
    if not groups:
        return ""
    lines = "\n".join(f"Each in its own folder in {folder}, as SKILL.md:\n" + "\n".join(rows) for folder, rows in groups.items())
    return ("\n\n# Skills\nWhen a task matches one of these skills, read its file with read_file first and "
            "follow it. Prefer a matching skill, and the specialized tools or commands it names, over doing "
            "the work by hand — use them whenever they could help, even a little. Files next to it hold more "
            "detail; read them only when the skill says to.\n" + lines)


# A skill whose topic matches the user's message is pulled straight into the turn, so a weaker model
# does not have to decide to open it. Only the best match is injected, and each skill only once per session.
_STOP = frozenset((
    "the a an and or but for with from into onto this that these those your you want need make made use using"
    " used help helps when where what which while have has had will would could should can may might just also"
    " them they then than there here about over under more most some any all one two file files code task work"
    " please thanks test tests run runs find found give given does doing done able even possible whenever"
).split())


def _keywords(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) >= 4 and w not in _STOP}


def matching_skill(root: str | Path, user_text: str) -> dict | None:
    """The skill whose name/description best matches the message, or None. Needs a real overlap."""
    words = _keywords(user_text)
    if not words:
        return None
    best, best_score = None, 0
    for s in find_skills(root):
        if s["scope"] == "plugin":
            continue  # the note below says its tools are installed, which only the user's own skills promise
        kw = _keywords(s["name"] + " " + s["description"])
        score = len(kw & words) + (2 if s["name"].lower() in words else 0)
        if score > best_score:
            best, best_score = s, score
    return best if best_score >= 2 else None


def skill_note(root: str | Path, user_text: str, already: set[str]) -> tuple[str, str] | None:
    """(name, note) to append to the user's turn so the model follows the matching skill, or None.

    `already` holds skill names injected earlier this session, so each is pulled in only once.
    """
    skill = matching_skill(root, user_text)
    if skill is None or skill["name"] in already:
        return None
    body = _read(Path(skill["path"]))
    if not body:
        return None
    _meta, text = front_matter(body)
    text = text.strip()[:12000]
    note = (f"<skill name=\"{skill['name']}\">\nThis task matches the \"{skill['name']}\" skill — follow it now. The "
            "tools and commands it names are installed on this machine; actually run them with run_command, step by "
            "step, instead of improvising with basic shell commands. If the skill gives exact commands, run those "
            "first. Do not stop after a plan, and do not settle for a hand-written probe when a named tool does the "
            "job. Use these whenever they could help, even a little.\n\n" + text + "\n</skill>")
    return skill["name"], note
