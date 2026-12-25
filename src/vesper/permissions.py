"""Which shell commands and web hosts may run without asking.

Checked in `Workspace._gate`, the first that applies counts:

    never            what the user forbade, in every mode ("deny_rules")
    always ask       what asks in every mode, whatever was allowed before ("ask_rules")
    safe commands    read-only commands such as `ls` or `git status`: never ask
    saved rules      prefixes the user answered "always" to, kept in config.json:
                     "git commit" allows `git commit -m "..."` in every later session
    everything else  asks (unless the mode says otherwise)

A rule is a command prefix and matches whole words: "npm test" allows `npm test -- -t x`
but not `npm testx`. A command joined with `&&`, `||`, `;` or `|` runs without asking only when
every part of it would. One that redirects or substitutes (`>`, `$(...)`) always asks,
except for `2>&1` and `/dev/null`, which write no file.

"never" and "always ask" rules are looked for anywhere in a command, also behind `sudo` or in
`bash -c "..."`. They keep the agent from doing what the user does not want; a script that hides
the command from sight still gets through, so they are no wall against hostile code.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
from pathlib import Path

# Tools whose second word decides what they do: the rule keeps both words ("git push").
TWO_WORD = {
    "git", "npm", "pnpm", "yarn", "bun", "npx", "cargo", "go", "docker", "kubectl", "pip", "pip3", "uv",
    "poetry", "make", "brew", "gh", "dotnet", "mvn", "gradle", "./gradlew", "swift", "terraform", "apt",
    "apt-get", "conda", "deno", "composer", "bundle", "rails", "php", "flutter", "dart", "mix",
}
# `python -m pytest` and friends: the module is part of the rule.
MODULE_RUNNERS = {"python", "python3", "py"}
# Never offered as an "always" rule: too easy to do damage with different arguments.
NO_RULE = {
    "rm", "rmdir", "sudo", "su", "dd", "mkfs", "chmod", "chown", "kill", "killall", "pkill", "mv", "shutdown",
    "reboot", "curl", "wget", "ssh", "scp", "eval", "exec", "sh", "bash", "zsh", "fish", "powershell", "cmd",
    "del", "format", "diskutil", "launchctl", "systemctl", "open", "osascript", "xargs", "find", "env",
    # Windows
    "rd", "erase", "remove-item", "ri", "pwsh", "reg", "diskpart", "format-volume", "clear-disk", "taskkill",
    "stop-process", "move", "copy", "xcopy", "robocopy", "iex", "invoke-expression", "invoke-webrequest", "iwr",
    "invoke-restmethod", "irm", "start", "start-process", "wsl", "certutil", "bitsadmin", "mshta", "rundll32",
    "wscript", "cscript", "schtasks", "sc", "net", "icacls", "takeown", "attrib", "call", "for", "if",
}
SAFE_COMMANDS = (
    "ls", "pwd", "whoami", "which", "wc", "uname", "du", "df", "file", "stat",
    "git status", "git diff", "git log", "git show", "git rev-parse", "git blame", "git ls-files",
    "git stash list", "git branch --show-current", "git remote -v",
)
EXACT = {"git remote -v", "git branch --show-current"}  # another word after these can change the repository
WRITES_A_FILE = re.compile(r"(^|\s)(-o|--o(u(t(p(u(t)?)?)?)?)?)(\s|=|$)")  # `git diff --output=file`, or shorter
OPERATORS = re.compile(r"[;&|<>`\n]|\$\(|\$\{")
# Redirects that write no file. In cmd, /dev/null would be a file and NUL is the name for nothing.
QUIET = re.compile(r"[ \t]+(2>&1|[12]?>[ \t]*/dev/null)(?=[ \t;|]|$)")
QUIET_WINDOWS = re.compile(r"[ \t]+(2>&1|[12]?>[ \t]*nul)(?=[ \t;|]|$)", re.I)
MAX_RULES = 200


def without_quiet(command: str, windows: bool = os.name == "nt") -> str:
    """The command without the redirects that write no file. Only to compare it with rules, never to run it."""
    return (QUIET_WINDOWS if windows else QUIET).sub(" ", command)


def is_simple(command: str) -> bool:
    """One plain command: nothing chained, piped, redirected or substituted."""
    return bool(command.strip()) and not OPERATORS.search(command)


def _is_vesper(words: list[str]) -> bool:
    """Another Vesper picks its own mode, so a saved rule for it would allow everything."""
    names = [re.split(r"[\\/]", w.strip("\"'"))[-1].lower().removesuffix(".exe") for w in words[:3]]
    return names[:1] == ["vesper"] or (names[1:2] == ["-m"] and names[2:] != [] and names[2].split(".")[0] == "vesper")


def command_prefix(command: str) -> str | None:
    """The rule an "always" answer saves for this command, or None when no rule is safe to offer."""
    command = without_quiet(command)
    if not is_simple(command):
        return None
    try:
        # On Windows a backslash is part of a path, not an escape: keep it, or the rule never matches.
        words = shlex.split(command, posix=os.name != "nt")
    except ValueError:
        return None
    if not words or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[0]):  # VAR=value cmd: no rule
        return None
    first = words[0]
    name = re.sub(r"\.(exe|cmd|bat|com|ps1)$", "", re.split(r"[\\/]", first.strip("\"'"))[-1].lower())
    if name in NO_RULE or first.startswith("-") or _is_vesper(words):
        return None
    if name in MODULE_RUNNERS:
        if len(words) >= 3 and words[1] == "-m":
            return " ".join(words[:3])
        return None  # `python script.py` and `python -c` run arbitrary code
    if name in TWO_WORD:
        if len(words) >= 2 and not words[1].startswith("-"):
            return f"{first} {words[1]}"
        return None
    return first


def matches(command: str, rule: str) -> bool:
    if not is_simple(command.strip()):  # before joining the words: a new line starts a second command
        return False
    command = " ".join(command.split())
    return command == rule or command.startswith(rule + " ")


def parts(command: str, windows: bool = os.name == "nt") -> list[str] | None:
    """The commands joined by `&&`, `||`, `;` or `|`, or None when there is anything else that needs
    a closer look: a redirect, a substitution, `&`, a new line, an escape, an open quote."""
    if re.search(r"[<>`$\n\r]" + ("|[%^]" if windows else r"|\\"), command):
        return None
    out, quote, start, i = [], "", 0, 0
    while i < len(command):
        c = command[i]
        if quote:
            quote = "" if c == quote else quote
        elif c == '"' or (c == "'" and not windows):
            quote = c
        elif c in ";&|":
            double = command[i:i + 2] in ("&&", "||")
            if (c == "&" and not double) or (c == ";" and windows) or (not double and command[i + 1:i + 2] in ("&", "|", ";")):
                return None
            out.append(command[start:i].strip())
            i += double
            start = i + 1
        i += 1
    out.append(command[start:].strip())
    return None if quote or not all(out) else out


def _every_part(command: str, fine, windows: bool) -> bool:
    command = without_quiet(command, windows)
    if is_simple(command):
        return fine(command)
    found = parts(command, windows) or []
    checked = [p for p in found if not re.fullmatch(r"""cd\s+("[^"]+"|'[^']+'|[^\s"']+)""", p)]
    return bool(checked) and all(fine(re.sub(r"[;&|]", " ", p)) for p in checked)  # operators left here are quoted text


def _only_reads(command: str, windows: bool = False) -> bool:
    if not any(command.split() == safe.split() if safe in EXACT else matches(command, safe) for safe in SAFE_COMMANDS):
        return False
    if re.search(r"[${]" + (r"|[*?\[]" if command.split()[0] == "git" else ""), command):
        return False  # the shell makes other words of these: an option, or a file named like one
    if windows and command.split()[0] == "git" and re.search(r"\^|%[^%]+%", command):
        return False  # cmd drops the ^ and fills in %NAME%
    if WRITES_A_FILE.search(re.sub(r"[\"'\\]", "", command)):
        return False
    # git shows what is in files, also in ones the user closed
    shows = re.match(r"git\s+(diff|show|blame)\b|git\s+(log|stash)\b.*\s[\"']?(-p|-u|-L|-c|-m|--patch|--cc)", command)
    return not (shows and any(rule.startswith("file ") for rule in guards("deny")))


def is_safe(command: str, windows: bool = os.name == "nt") -> bool:
    """Read-only commands that never need a yes."""
    return _every_part(command, lambda part: _only_reads(part, windows), windows)


def allowed(command: str, rules, windows: bool = os.name == "nt") -> bool:
    def fine(c: str) -> bool:
        return is_safe(c, windows) or not _is_vesper(c.split()) and any(matches(c, rule) for rule in rules)

    return _every_part(command, fine, windows)


# ---------------------------------------------------------------- never and always ask (config.json)
GUARDS = {"deny": "deny_rules", "ask": "ask_rules"}
KINDS = {"file": "file", "site": "web", "mcp": "mcp"}  # the first word of a rule; anything else is a command
# Programs that start the command given to them: the rule is looked for in everything after them.
STARTERS = {
    "sudo", "doas", "env", "command", "builtin", "nohup", "time", "exec", "nice", "timeout", "stdbuf", "xargs", "find", "eval",
    "sh", "bash", "zsh", "fish", "dash", "cmd", "powershell", "pwsh", "start", "call", "wsl", "npx", "uv",
    "then", "do", "else", "elif", "if", "while", "until", "!",
}
_guards: dict = {"seen": None, "deny": [], "ask": []}


def guards(effect: str) -> list[str]:
    """The user's "deny" or "ask" rules. Read again when the settings change; while the file cannot
    be read, the last ones stay in force."""
    path = _config_path()
    try:
        stat = path.stat()
        seen = (str(path), stat.st_mtime_ns, stat.st_size)
        if seen != _guards["seen"]:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            for name, key in GUARDS.items():
                value = data.get(key) if isinstance(data, dict) else None
                _guards[name] = [r for r in value if isinstance(r, str) and r.strip()] if isinstance(value, list) else []
            _guards["seen"] = seen
    except FileNotFoundError:
        _guards.update(seen=None, deny=[], ask=[])
    except (OSError, ValueError):
        if not _guards["seen"] or _guards["seen"][0] != str(path):
            return []
    return list(_guards[effect])


def unreadable() -> bool:
    """The settings cannot be read and never could be since Vesper started: rules may be missing, so
    everything asks."""
    guards("deny")
    path = _config_path()
    return (not _guards["seen"] or _guards["seen"][0] != str(path)) and path.exists()


def add_guard(effect: str, rule: str) -> str:
    """Save a rule: "git push", "file secrets", "site example.com", "mcp linear". Returns it as saved."""
    rule = " ".join(rule.split())
    first, _, rest = rule.partition(" ")
    if not rule or len(rule) > 500:
        raise ValueError("Say what the rule is about.")
    if first in KINDS and not rest:
        raise ValueError(f"Say which {first} the rule is about.")
    if first not in KINDS and not is_simple(rule):
        raise ValueError("A rule names one command, without ; && | or >.")
    now = guards(effect)
    if rule not in now:
        _write({GUARDS[effect]: [*now, rule]})
    return rule


def remove_guard(effect: str, rule: str) -> bool:
    now = guards(effect)
    if rule not in now:
        return False
    _write({GUARDS[effect]: [r for r in now if r != rule]})
    return True


def _program(word: str) -> str:
    return re.sub(r"\.(exe|cmd|bat|com)$", "", re.split(r"[\\/]", word)[-1].lower())


def _pieces(command: str, windows: bool) -> list[str]:
    """The text cut at operators, but not inside quotes, plus what `$(...)` and backticks run inside double quotes."""
    out, quote, start, i = [], "", 0, 0
    while i < len(command):
        c = command[i]
        if c == "\\" and not windows and quote != "'":
            i += 1
        elif quote:
            if c == quote:
                quote = ""
            elif quote == '"' and not windows and (c == "`" or command[i:i + 2] == "$("):
                out += _pieces(re.split(r"`" if c == "`" else r"\)(?=[^)]*$)", command[i + 1 + (c == "$"):], maxsplit=1)[0], windows)
        elif c == '"' or (c == "'" and not windows):
            quote = c
        elif c in ";&|<>\n`(){}":
            out.append(command[start:i])
            start = i + 1
        i += 1
    if quote:  # never closed: look at everything
        return re.split(r"[;&|<>\n`(){}\"']", command)
    return [*out, command[start:]]


def _spoken(command: str, windows: bool) -> list[list[str]]:
    """Every command in the text, as its words."""
    out = []
    for piece in _pieces(re.sub(r"[\\^`]\r?\n", " ", command), windows):  # a line that goes on in the next
        try:
            words = shlex.split(piece, posix=not windows)
        except ValueError:
            words = piece.split()
        words = [w.strip("\"'") for w in words]
        while words and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[0], re.S):
            words = words[1:]
        if not words:
            continue
        out.append(words)
        name = _program(words[0])
        if name in STARTERS:
            for i in range(1, len(words)):
                if words[i]:
                    out += [words[i:], *_module(words[i:])]
            for w in words[1:]:
                if " " in w:
                    out += _spoken(w, windows)
        out += _module(words)
    return out


def _module(words: list[str]) -> list[list[str]]:
    """`python -m pip install x` is `pip install x`."""
    if re.fullmatch(r"py|python[\d.]*", _program(words[0])) and "-m" in words[:-1]:
        return [words[words.index("-m") + 1:]]
    return []


def _has_option(words: list[str], option: str) -> bool:
    """`--force` is also `-f` and `--force-with-lease`; `-rf` is also `-fr`, `-r -f` and `--recursive --force`."""
    letters = {c for w in words if re.fullmatch(r"-[A-Za-z]+", w) for c in w[1:]}
    long = [w for w in words if w.startswith("--")]
    if option.startswith("--"):
        return any(w.startswith(option) for w in long) or option[2:3] in letters
    if option in words:
        return True
    return bool(re.fullmatch(r"-[A-Za-z]+", option)) and all(c in letters or any(w[2:3] == c for w in long) for c in option[1:])


GIT_VALUES = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}  # git's options with a word after them


def _says(words: list[str], rule: list[str]) -> bool:
    """`git -C x push --force` says "git push" and "git push --force", but not "git pull"."""
    program = _program(words[0])
    if program != _program(rule[0]) or any(w.startswith("-") and not _has_option(words[1:], w) for w in rule[1:]):
        return False
    at = 1
    for want in (w for w in rule[1:] if not w.startswith("-")):
        while at < len(words) and words[at] != want:
            option = words[at]
            if not option.startswith("-"):
                return False
            at += 1
            value = option in GIT_VALUES if program == "git" else "=" not in option
            if value and at < len(words) and words[at] != want and not words[at].startswith("-"):
                at += 1
        if at >= len(words):
            return False
        at += 1
    return True


def _is_file(path: Path, pattern: str) -> bool:
    """`secrets`, `*.env` (a name anywhere), `config/prod` (the end of a path) or a full path; a folder covers what is in it."""
    pattern = os.path.expanduser(pattern).replace("\\", "/").rstrip("/").lower()
    pattern = re.sub(r"(/\*\*?)+$", "", pattern).removeprefix("./")
    whole = pattern.startswith("/") or pattern[1:2] == ":"
    if not whole and "/" in pattern:
        pattern = "*/" + pattern
    for p in {path, path.resolve()}:
        for q in (p, *p.parents):
            if fnmatch.fnmatchcase((q.as_posix() if "/" in pattern else q.name).lower(), pattern):
                return True
    return False


def guard(effect: str, kind: str, subject, windows: bool = os.name == "nt") -> str | None:
    """The first rule that covers this command ("run"), site ("web"), MCP "server/tool" or file (a Path)."""
    spoken = None
    for rule in guards(effect):
        first, _, rest = rule.partition(" ")
        if KINDS.get(first, "run") != kind:
            continue
        if kind == "run":
            spoken = _spoken(subject, windows) if spoken is None else spoken
            hit = any(_says(words, rule.split()) for words in spoken)
        elif kind == "web":
            host = re.sub(r"^\w+://|^\*?\.|/.*$", "", rest).lower()
            hit = subject.lower() == host or subject.lower().endswith("." + host)
        elif kind == "mcp":
            hit = subject == rest or subject.startswith(rest + "/")
        else:
            hit = _is_file(Path(subject), rest)
        if hit:
            return rule
    return None


def forbidden(rule: str) -> str:
    """What the agent is told."""
    return f"The user set a rule that never allows this: {rule}. Do not try to reach the same thing another way; tell them about the rule."


# ---------------------------------------------------------------- saved rules (config.json)
def _config_path() -> Path:
    from vesper import providers as prov

    return prov.HOME / "config.json"


def _read() -> dict:
    try:
        data = json.loads(_config_path().read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(patch: dict) -> None:
    path = _config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("config.json.tmp")
    tmp.write_text(json.dumps({**_read(), **patch}, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_rules(key: str = "allow_commands") -> list[str]:
    """Saved rules: `allow_commands` (command prefixes) or `allow_hosts` (web hosts)."""
    value = _read().get(key)
    return [r for r in value if isinstance(r, str) and r.strip()][:MAX_RULES] if isinstance(value, list) else []


def save_rule(rule: str, key: str = "allow_commands") -> None:
    rules = load_rules(key)
    if rule and rule not in rules:
        try:
            _write({key: [*rules, rule][-MAX_RULES:]})
        except OSError:
            pass  # the rule still holds for this session


def remove_rule(rule: str, key: str = "allow_commands") -> bool:
    rules = load_rules(key)
    if rule not in rules:
        return False
    _write({key: [r for r in rules if r != rule]})
    return True
