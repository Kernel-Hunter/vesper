"""The agent's tools: look around, read, search, edit files and run commands.

`Workspace.root` is the working directory. It is where relative paths start and where
commands run, and the agent can move it with `change_directory`. Paths are not confined to
it: absolute paths and `~` work, like in a shell.

Reading, listing and searching run freely. Writing a file, editing a file and running a
shell command go through `approve`, which the terminal UI turns into a y/n prompt and the
desktop app into an Allow/Deny card. Read-only commands and commands the user saved a
rule for skip the question (`permissions.py`). Three things are stricter than the approval
mode: commands that can wipe a disk and edits to credential folders always ask, and files
that hold secrets are never read. In plan mode nothing is changed at all.

Tool errors come back as text starting with "Error:" so the model can recover.
"""

from __future__ import annotations

import ast
import atexit
import difflib
import fnmatch
import json
import math
import os
import re
import signal
import subprocess
import tempfile
import threading
import time
import weakref
from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

from langchain.tools import tool
from pydantic import BeforeValidator

from vesper import diagnostics, hooks, permissions
from vesper.providers import HIDDEN, child_env, hide_keys, key_hider

STEP: ContextVar[str] = ContextVar("step", default="")  # id of the tool call the agent runs in this thread

IGNORED_DIRS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "env", "__pycache__", ".mypy_cache",
    ".pytest_cache", ".ruff_cache", ".tox", "dist", "build", ".next", ".nuxt", "target", ".idea",
    ".vscode", ".gradle", ".cache", ".DS_Store", "Pods", ".terraform",
}
MAX_READ_BYTES = 2_000_000          # text files larger than this are read in part only
MAX_LINE_CHARS = 2000
DEFAULT_READ_LINES = 400
MAX_LIST_ENTRIES = 300
MAX_MATCHES = 100
MAX_GREP_FILE_BYTES = 2_000_000
MAX_JOBS = 8                      # background commands running at once
JOB_BUFFER_CHARS = 200_000        # newest output kept per background command
JOB_FIRST_LOOK_S = 1.5            # wait before reporting a new background command's first output
MAX_OUTPUT_CHARS = 12_000         # command output and web pages returned to the model
MAX_WRITE_CHARS = 1_000_000
MAX_SCAN_FILES = 50_000             # glob and grep stop walking after this many files
MAX_TASKS = 20

READ_ONLY = {"list_files", "read_file", "glob", "grep"}          # same call, same answer
CHANGES_THINGS = {"write_file", "edit_file", "run_command", "change_directory", "call_mcp"}  # after these, read again
CIRCLE_NUDGE = ("\n[You made the same call again and got the same result. Repeating it will not change that: try "
                "something else, or tell the user what blocks you.]")
LEFT_OUT = re.compile(r"\[[\d,]+ characters left out to save tokens(; read the file to see them)?\.\]")
REPEATED = ("You already made this exact call in this turn and nothing has changed since. "
            "Use the result you have; do not call it again.")
PLAN_REFUSAL = ("Plan mode is on: files are not changed and commands are not run yet. "
                "Finish reading, then answer with the plan and stop.")

# What `approve` returns: "yes" (this call), "always" (this kind of action for the session), "no".
Approver = Callable[[dict], str]
MODES = ("ask", "auto-edit", "yolo", "plan")

# Commands that can destroy a disk or a home folder. These ask even in yolo mode.
DANGEROUS_COMMAND = re.compile(
    r"""(?ix)
    \brm\s+(-[a-z]*\s+)*(/|~/?|\$HOME/?|/\*|~/\*)\s*($|[;&|])  # rm -rf / or ~
    | \bmkfs(\.\w+)?\b | \bdd\b[^|;&]*\bof=/dev/ | >\s*/dev/(sd|disk|nvme)
    | \bdiskutil\s+(erase|partition|zero) | \bformat\s+[a-z]:
    | :\(\)\s*\{.*\};\s*:                                    # fork bomb
    | (^|[;&|]\s*)(sudo\s+)?(shutdown|reboot|halt)(\s|$)
    # Windows: a recursive delete aimed at a drive root, the home folder or a system folder
    | \b(rd|rmdir|del|erase|remove-item|ri|rm)(\.exe)?\b (?=[^|;&\n]*?(\s/s\b|\s-r[a-z]*\b))
      [^|;&\n]*?(?<=[\s"'])
      ( [a-z]:[\\/]? | [a-z]:[\\/](users|windows|program\ files(\ \(x86\))?|programdata)([\\/][^\\/\s"'*]+)?[\\/]?
      | %userprofile% | %homedrive%%homepath% | %systemdrive% | %windir% | %systemroot% | %appdata% | %localappdata%
      | \$env:(userprofile|homepath|systemdrive|windir|appdata|localappdata) | \$home | ~ | \\ )
      ([\\/]?\*(\.\*)?)? ["']? (?=\s*($|[;&|\n])|\s)
    | \bdiskpart\b | \b(format-volume|clear-disk)\b
    """
)
# Folders whose contents are credentials. Edits there always ask.
CREDENTIAL_DIRS = (".ssh", ".aws", ".gnupg", ".kube", ".config/gcloud", ".docker")
# Files that hold secrets. They are never read into the conversation.
SECRET_NAMES = re.compile(r"(?i)^(id_(rsa|dsa|ecdsa|ed25519)|.*\.(pem|key|p12|pfx|keystore)|\.netrc|credentials)$")


DEVICE_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
LEFTOVER_GRACE_S = 2.0  # how long a finished command's output may stay open before its leftovers are stopped


class ToolError(Exception):
    """A problem the model should see and work around (bad path, no match, refused)."""


def _deny_all(_action: dict) -> str:
    return "no"


MAX_OPTIONS = 8


def no_answer(action: dict) -> str:
    """What a front end returns when the user cannot answer: a refusal, or for a question nothing."""
    return "" if action.get("kind") == "question" else "no"


def pick(typed: str, options: list[str], multiple: bool = False) -> str:
    """What the user means: "2" is the second option and "1, 3" are two of them; any other text is the answer."""
    typed = typed.strip()
    parts = re.split(r"[\s,]+", typed) if multiple else [typed]
    if parts and all(re.fullmatch(r"[0-9]{1,2}", p) and 1 <= int(p) <= len(options) for p in parts):
        return ", ".join(dict.fromkeys(options[int(p) - 1] for p in parts))
    return next((o for o in options if o.lower() == typed.lower()), typed)


def starts_vesper(command: str) -> bool:
    """Whether a shell command starts an interactive Vesper (a session, or the Telegram bot or its setup)."""
    for part in re.split(r"[;&|]+", command):
        words = part.split()
        if not words or re.split(r"[\\/]", words[0].strip("\"'"))[-1].lower().removesuffix(".exe") != "vesper":
            continue
        rest, skip = [], False
        for w in words[1:]:  # what is left after options (and the values of -C, --model, --mode)
            if skip:
                skip = False
            elif w in ("-C", "--dir", "--model", "-m", "--mode"):
                skip = True
            elif not w.startswith("-"):
                rest.append(w)
        if not rest or rest[0] == "telegram" and (len(rest) == 1 or rest[1] in ("run", "setup")):
            return "--version" not in words and "--help" not in words and "-h" not in words
    return False


def stops_vesper(command: str) -> bool:
    """Whether a shell command would kill this Vesper process (pkill/killall of "vesper", or kill of our pid)."""
    if re.search(r"\b(pkill|killall|taskkill|stop-process)\b[^;&|]*vesper", command, re.I):
        return True
    pids = {str(os.getpid()), str(os.getppid())}
    return any(re.search(rf"\b(kill|taskkill|stop-process)\b[^;&|]*(?<![\w-]){pid}\b", command, re.I) for pid in pids)


def _refuse_hidden(new: str, old: str) -> None:
    """The model sees `[hidden key]` where a file holds one of the user's keys; saving that would lose the key."""
    if hide_keys(old) != old and new.count(HIDDEN) > old.count(HIDDEN):
        raise ToolError(f"{HIDDEN} stands for an API key of the user that is hidden from you, so writing it would "
                        "destroy or break the key. Change only the other lines with edit_file, or read the key from "
                        "an environment variable.")


def _refuse_note(new: str, old: str) -> None:
    """A model sometimes copies the note that stands for a file's text in an old call (`coder.left_out`)."""
    if len(LEFT_OUT.findall(new)) > len(LEFT_OUT.findall(old)):
        raise ToolError("That text is only a note for text left out of this conversation, not the text itself. "
                        "Read the file, then send the real text.")


_MARKS = {"done": "x", "completed": "x", "complete": "x", "active": ">", "in_progress": ">", "in-progress": ">", "doing": ">"}


def as_lines(value) -> str:
    """One item per line. Many models send such a list as JSON, the way other agents' tools want it, or as Python writes it.
    What is not understood comes back as it was sent, never as nothing."""
    sent = value
    if isinstance(value, str):
        if not value.lstrip().startswith(("[{", '["', "['", "[\n", '{"', "{'")):
            return value
        try:
            value = json.loads(value)
        except ValueError:
            try:
                value = ast.literal_eval(value.strip())  # a list as Python writes it; only plain values, nothing runs
            except (ValueError, SyntaxError, MemoryError, RecursionError):
                return value
    if isinstance(value, dict):  # {"tasks": [...]}
        value = next((v for v in value.values() if isinstance(v, list)), None) or value.get("tasks") or value.get("todos") or [value]
    if isinstance(value, str):
        return value
    lines = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict):
            text = next((str(item[k]) for k in ("text", "content", "subject", "title", "task", "label", "option", "value", "description", "name") if item.get(k)), "")
            status = str(item.get("status") or "").lower()
            item = f"[{_MARKS.get(status, ' ')}] {text}" if status and text else text
        lines.append(" ".join(str(item).split()))
    if lines and all(lines):
        return "\n".join(lines)
    return sent if isinstance(sent, str) else json.dumps(sent, ensure_ascii=False)


Lines = Annotated[str, BeforeValidator(lambda v: as_lines(v) if isinstance(v, (list, dict)) else v)]


@dataclass
class Workspace:
    root: Path
    approve: Approver = _deny_all
    ask: Approver | None = None  # puts a question to the user and returns the answer, "" for none; None: nobody is there
    mode: str = "ask"  # ask | auto-edit (edits run without asking) | yolo (nothing asks) | plan (read only)
    on_cwd: Callable[[Path], None] | None = None        # the working directory changed
    on_auto: Callable[[dict], None] | None = None       # an edit or command ran without asking
    on_output: Callable[[str], None] | None = None      # a line of output from a running command
    step: str = ""                                      # id of the tool call that runs now: one reply may call a tool twice
    on_helper: Callable[[str, str], None] | None = None  # a step of a helper: (line, the tool call it works for); else on_output
    on_rule: Callable[[str, str], None] | None = None   # the user saved a rule: (config key, rule)
    on_change: Callable[[Path, bytes | None], None] | None = None  # a file is about to change (its old bytes)
    on_command: Callable[[list | None, list], None] | None = None  # files a command changed (shellwatch), and those not kept
    on_tasks: Callable[[list], None] | None = None      # the agent updated its task list
    always: set[str] = field(default_factory=set)       # "edit", or exact commands, allowed for this session
    sandbox: bool | None = None  # auto-edit runs unlisted commands in a sandbox; None: config "sandbox" (on)
    _browser_hosts: set[str] = field(default_factory=set, repr=False)  # sites the browser was allowed to show
    rules: list[str] = field(default_factory=list)      # command prefixes that never ask
    hosts: list[str] = field(default_factory=list)      # web hosts that never ask
    tasks: list[dict] = field(default_factory=list)     # [{"text", "status": pending | active | done}]
    images: list[dict] = field(default_factory=list)    # images a tool produced, shown to the model next (coder.py)
    _recent: list = field(default_factory=list, repr=False)  # the last calls with their results, to notice circles
    _instructed: set = field(default_factory=set, repr=False)  # folders whose instructions the model was given
    _seen: set = field(default_factory=set, repr=False)  # read-only calls already answered this turn
    _running: list = field(default_factory=list, repr=False)  # stop functions of commands in progress
    waited: float = 0.0  # seconds spent waiting for the user to answer approvals
    stopped: bool = False  # the user stopped the turn: tools refuse to start until the next one
    mcp_servers: list = field(default_factory=list, repr=False)  # MCP servers whose tools the agent gets
    jobs: dict = field(default_factory=dict, repr=False)  # background commands: {number: _Job}
    confined: bool = False  # `--read-only`: reads files below the root and does nothing else
    parent: "Workspace | None" = field(default=None, repr=False)  # a helper's: stopping the parent stops it
    only: list[str] | None = None  # the only commands a helper may run besides those that just read (agents.py)
    hooks: object = field(default=None, repr=False)  # hooks.Runner: the user's commands around each step
    _unwatched: set = field(default_factory=set, repr=False)  # folders where looking at the repository takes too long
    _turn: threading.RLock = field(default_factory=threading.RLock, repr=False)
    _asking: threading.Lock = field(default_factory=threading.Lock, repr=False)  # one question at a time; shared with agents

    def __post_init__(self) -> None:
        self.root = Path(self.root).expanduser().resolve()
        if not self.root.is_dir():
            raise ValueError(f"{self.root} is not a folder")
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")

    @property
    def halted(self) -> bool:
        return self.stopped or (self.parent is not None and self.parent.stopped)

    # ---------------------------------------------------------------- paths
    def resolve(self, path: str = ".") -> Path:
        """Absolute form of `path`. Relative paths start at the working directory; `~` is home."""
        text = str(path or ".").strip().strip('"\'')
        raw = Path(os.path.expanduser(text or "."))
        if os.name == "nt":  # reading or writing "aux" or "con" waits on a device forever
            for part in raw.parts[1 if raw.anchor else 0:]:
                if part.split(".")[0].rstrip(" ").upper() in DEVICE_NAMES:
                    raise ToolError(f"{part!r} is a reserved device name on Windows, not a file. Use another name.")
        found = (raw if raw.is_absolute() else self.root / raw).resolve()
        if self.confined and not (found == self.root or self.root in found.parents and ".git" not in found.relative_to(self.root).parts):
            raise ToolError(f"{path} is outside the folder this run may read.")
        return found

    def rel(self, path: Path) -> str:
        """How a path is shown: relative inside the working directory, `~/...` or absolute outside."""
        try:
            return path.relative_to(self.root).as_posix() or "."
        except ValueError:
            pass
        try:
            return "~/" + path.relative_to(Path.home()).as_posix()
        except ValueError:
            return str(path)

    def change_directory(self, path: str) -> str:
        target = self.resolve(path)
        if not target.exists():
            raise ToolError(f"{path} does not exist.")
        if not target.is_dir():
            raise ToolError(f"{path} is a file, not a folder.")
        if target != self.root:
            self.root = target
            if self.on_cwd is not None:
                self.on_cwd(target)
        try:
            names = sorted(p.name + ("/" if p.is_dir() else "") for p in target.iterdir() if p.name not in IGNORED_DIRS)
        except OSError as exc:
            raise ToolError(f"Cannot read {target}: {exc.strerror}") from None
        shown = ", ".join(names[:40]) + (f", ... {len(names) - 40} more" if len(names) > 40 else "")
        return f"Working directory is now {target}\nContains: {shown or '(empty)'}"

    @staticmethod
    def _is_secret(p: Path) -> bool:
        from vesper import providers

        if SECRET_NAMES.match(p.name):
            return True
        for own in (providers.USER_ENV, Path.home() / ".vesper" / ".env"):
            try:
                if p == own or p.samefile(own):  # any spelling, a link, a second name
                    return True
            except OSError:
                continue
        return False

    @staticmethod
    def _is_settings(p: Path) -> bool:
        """Files that decide what runs without a question: a project's hooks, and Vesper's own settings."""
        from vesper import providers

        return hooks.is_hooks_file(p) or p.parent in (providers.HOME, providers.HOME.resolve())

    @staticmethod
    def _is_credential_path(p: Path) -> bool:
        home = Path.home()
        return any(p == home / d or (home / d) in p.parents for d in CREDENTIAL_DIRS)

    @staticmethod
    def _git_ignores(start: Path) -> set[str]:
        """What .gitignore leaves out below `start`. Nothing when `start` itself is ignored: then it was asked for."""
        from vesper import gitnet

        safe = ("-c", "core.fsmonitor=false")  # a repository's settings must not start a program here
        if not any((p / ".git").exists() for p in (start, *start.parents)):
            return set()
        if gitnet.git(start, *safe, "check-ignore", "-q", ".", timeout=5)[0] == 0:
            return set()
        code, out = gitnet.git(start, *safe, "ls-files", "-z", "--others", "--ignored", "--exclude-standard",
                               "--directory", timeout=10, raw=True)
        return {os.path.join(start, *entry.rstrip("/").split("/")) for entry in out.split("\0") if entry} if code == 0 else set()

    def _walk(self, start: Path, budget: list[int] | None = None):
        """Files under `start`, skipping ignored folders, in a stable order.

        `budget` is a one-item list holding how many files may still be visited; the walk
        stops when it reaches zero, so a search started in a huge folder cannot hang.
        """
        closed = any(rule.startswith("file ") for rule in permissions.guards("deny"))
        skip = self._git_ignores(start)
        for dirpath, dirnames, filenames in os.walk(start):
            dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS and os.path.join(dirpath, d) not in skip)
            for name in sorted(filenames):
                if name in IGNORED_DIRS or os.path.join(dirpath, name) in skip:
                    continue
                if budget is not None:
                    if budget[0] <= 0:
                        return
                    budget[0] -= 1
                if closed and permissions.guard("deny", "file", Path(dirpath) / name):
                    continue
                if self.confined and os.path.islink(os.path.join(dirpath, name)):
                    continue  # it can lead out of the folder; the file itself is found when it is inside
                yield Path(dirpath) / name

    @staticmethod
    def _open(p: Path) -> Path:
        """`p`, unless a rule of the user closes it."""
        if rule := permissions.guard("deny", "file", p):
            raise ToolError(permissions.forbidden(rule))
        return p

    # ---------------------------------------------------------------- approval
    def sandboxing(self) -> bool:
        """Whether auto-edit may run a command in the OS sandbox instead of asking."""
        from vesper import sandbox as sb

        return (sb.enabled() if self.sandbox is None else self.sandbox and sb.kind() is not None)

    def _gate(self, kind: str, action: dict, strict: bool = False, sandboxable: bool = False) -> bool:
        """kind: "edit" (write or edit a file), "run" (shell command), "web" (fetch a page) or "mcp"
        (a tool of an MCP server).

        Raises ToolError if refused. `strict` actions (see the module docstring) ask whatever
        the mode, and "always" does not cover them. Returns True when a `sandboxable` command
        is to run in the sandbox without asking (auto-edit mode, no rule covers it).
        """
        command, host = action.get("command", ""), action.get("host", "")
        about = {"run": command, "web": host, "mcp": f"{action.get('server')}/{action.get('mcp_tool')}"}.get(kind)
        about, what = (self.resolve(action["path"]), "file") if kind == "edit" else (about, kind)
        if rule := permissions.guard("deny", what, about):
            raise ToolError(permissions.forbidden(rule))
        strict = strict or permissions.unreadable() or permissions.guard("ask", what, about) is not None
        rule = {"run": permissions.command_prefix(command), "web": host, "mcp": action.get("rule_name")}.get(kind)

        def free() -> bool:
            if kind == "run":
                listed = permissions.allowed(command, self.rules) or command in self.always
            else:
                listed = {"web": host in self.hosts, "mcp": rule in self.rules}.get(kind, "edit" in self.always)
            return self.mode == "yolo" or listed or (self.mode == "auto-edit" and kind in ("edit", "web"))

        if self.mode == "plan" and kind != "web" and not (kind == "run" and permissions.is_safe(command)):
            raise ToolError(PLAN_REFUSAL)
        action = {**action, "kind": kind, "strict": strict, "rule": None if strict else rule, "step": self.step}
        if free() and not strict:
            if self.on_auto is not None:
                self.on_auto(action)
            return False
        if sandboxable and not strict and kind == "run" and self.mode == "auto-edit" and self.sandboxing():
            if self.on_auto is not None:
                self.on_auto({**action, "sandboxed": True})
            return True
        with self._question():
            if free() and not strict:  # the question before this one was answered with "always", or the mode changed
                return False
            answer = (self.approve(action) or "no").lower()
        if answer == "always" and not strict:
            self._remember(kind, command, rule)
            return False
        if answer in ("yes", "always"):
            return False
        raise ToolError("The user declined this action. Do not retry it; ask what they want instead.")

    @contextmanager
    def _question(self):
        """One question of the chat at a time, whoever asks it: the agent or one of the helpers beside it."""
        began = time.monotonic()
        while not self._asking.acquire(timeout=0.2):
            if self.halted:
                break
        else:
            asked = time.monotonic()
            try:
                if not self.halted:
                    yield
                    return
            finally:
                self._asking.release()
                self.waited += time.monotonic() - began
                if self.parent is not None:
                    self.parent.waited += time.monotonic() - asked
        raise ToolError("The user stopped the turn.")

    def _remember(self, kind: str, command: str, rule: str | None) -> None:
        """An "always" answer: edits for this session, commands and hosts as a saved rule."""
        if kind == "edit":
            self.always.add("edit")
        elif not rule:
            self.always.add(command)  # no safe rule for it: this exact command, this session
        else:
            target, key = (self.rules, "allow_commands") if kind in ("run", "mcp") else (self.hosts, "allow_hosts")
            if rule not in target:
                target.append(rule)
                if self.on_rule is not None:
                    self.on_rule(key, rule)

    def _changing(self, p: Path) -> None:
        """Called just before a file is written, so its old content can be kept for undo."""
        if self.on_change is not None:
            try:
                self.on_change(p, p.read_bytes() if p.is_file() else None)
            except OSError:
                pass

    # ---------------------------------------------------------------- read side
    def list_files(self, path: str = ".", depth: int = 2) -> str:
        base = self.resolve(path)
        if not base.is_dir():
            raise ToolError(f"{path} is not a folder.")
        depth = max(1, min(int(depth), 6))
        lines: list[str] = []
        total = 0

        def walk(d: Path, level: int) -> None:
            nonlocal total
            try:
                entries = sorted(d.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            except OSError as exc:
                lines.append(f"{'  ' * level}(cannot read: {exc.strerror})")
                return
            for p in entries:
                if p.name in IGNORED_DIRS:
                    continue
                total += 1
                if len(lines) >= MAX_LIST_ENTRIES:
                    continue
                if p.is_dir():
                    lines.append(f"{'  ' * level}{p.name}/")
                    if level + 1 < depth and not (self.confined and p.is_symlink()):
                        walk(p, level + 1)
                else:
                    try:
                        size = p.stat().st_size
                    except OSError:
                        size = 0
                    lines.append(f"{'  ' * level}{p.name}  ({_size(size)})")

        walk(base, 0)
        head = f"{self.rel(base)}/"
        if not lines:
            return f"{head}\n(empty)"
        more = f"\n... {total - len(lines)} more entries; list a subfolder to see them." if total > len(lines) else ""
        return head + "\n" + "\n".join(lines) + more

    def read_file(self, path: str, offset: int = 1, limit: int = DEFAULT_READ_LINES) -> str:
        p = self._open(self.resolve(path))
        if p.is_dir():
            raise ToolError(f"{path} is a folder. Use list_files.")
        if not p.exists():
            raise ToolError(f"{path} does not exist.")
        if self._is_secret(p):
            raise ToolError(f"{self.rel(p)} holds secrets (keys or passwords), so Vesper does not read it. "
                            "Ask the user for the specific value you need.")
        offset, limit = max(1, int(offset)), max(1, min(int(limit), 2000))
        from vesper import attachments as att

        if p.suffix.lower() in att.IMAGE_TYPES:
            if p.stat().st_size > att.MAX_IMAGE_BYTES:
                raise ToolError(f"{self.rel(p)} is over 5 MB, too big to show.")
            return self._show_image(p.read_bytes(), att.IMAGE_TYPES[p.suffix.lower()], self.rel(p))
        if p.suffix.lower() == ".pdf":
            return self._read_pdf(p, offset, limit)
        from vesper import documents

        if p.suffix.lower() in documents.DOCUMENT_TYPES:
            try:
                text = documents.extract(p)
            except documents.DocumentError as exc:
                raise ToolError(str(exc)) from None
            except Exception as exc:  # a damaged file must not end the turn
                raise ToolError(f"Could not read {self.rel(p)}: {type(exc).__name__}: {str(exc)[:200]}") from None
            if not text.strip():
                return f"{self.rel(p)} has no text in it (it may hold only images)."
            return self._page(p, text, offset, limit, truncated=False)
        with open(p, "rb") as f:
            raw = f.read(MAX_READ_BYTES + 1)
        if b"\x00" in raw[:8192]:
            return f"{self.rel(p)} is a binary file ({_size(p.stat().st_size)}); it cannot be shown as text."
        from vesper import instructions

        shown = self._page(p, raw[:MAX_READ_BYTES].decode("utf-8-sig", errors="replace"), offset, limit,
                           truncated=len(raw) > MAX_READ_BYTES)
        return shown + instructions.below(self.root, p, self._instructed)

    def _page(self, p: Path, text: str, offset: int, limit: int, truncated: bool) -> str:
        """Lines `offset`.. of `text`, numbered, with a note on how to read on."""
        lines = text.splitlines()
        chunk = lines[offset - 1: offset - 1 + limit]
        if not chunk:
            return f"{self.rel(p)} has {len(lines)} lines; nothing at line {offset}."
        body = "\n".join(f"{i}\t{_clip(line)}" for i, line in enumerate(chunk, start=offset))
        end = offset + len(chunk) - 1
        note = ""
        if end < len(lines):
            note = f"\n(lines {offset}-{end} of {len(lines)}; call read_file with offset={end + 1} for more)"
        if truncated:
            note += f"\n(file is {_size(p.stat().st_size)}; only the first {_size(MAX_READ_BYTES)} were read)"
        return body + note

    def _read_pdf(self, p: Path, first_page: int, pages: int) -> str:
        from pypdf import PdfReader

        try:
            reader = PdfReader(str(p))
            total = len(reader.pages)
        except Exception as exc:
            raise ToolError(f"Could not read {self.rel(p)} as a PDF: {exc}") from None
        pages = min(pages, 30)
        out = []
        for n in range(first_page, min(total, first_page + pages - 1) + 1):
            try:
                text = reader.pages[n - 1].extract_text() or ""
            except Exception:
                text = "(this page could not be read)"
            out.append(f"[page {n}]\n{text.strip()}")
        if not out:
            return f"{self.rel(p)} has {total} pages; nothing at page {first_page}."
        last = first_page + len(out) - 1
        more = f"\n(pages {first_page}-{last} of {total}; call read_file with offset={last + 1} for more)" if last < total else ""
        return "\n\n".join(out) + more

    def glob(self, pattern: str, path: str = ".") -> str:
        pattern = (pattern or "").strip()
        if not pattern:
            raise ToolError("Give a pattern such as **/*.py.")
        base = self.resolve(path)
        # A pattern with a fixed folder in front ("~/notes/*.md", "/tmp/**/*.log") searches that folder.
        fixed = []
        parts = Path(os.path.expanduser(pattern)).parts
        while parts and not any(ch in parts[0] for ch in "*?["):
            fixed.append(parts[0])
            parts = parts[1:]
        if fixed and parts and (Path(*fixed).is_absolute() or ".." in fixed):
            base, pattern = self.resolve(str(Path(*fixed))), Path(*parts).as_posix()
        if not base.is_dir():
            raise ToolError(f"{self.rel(base)} is not a folder.")
        hits = []
        budget = [MAX_SCAN_FILES]
        for p in self._walk(base, budget):
            r = p.relative_to(base).as_posix()
            if fnmatch.fnmatch(r, pattern) or fnmatch.fnmatch(r, pattern.removeprefix("**/")) or fnmatch.fnmatch(p.name, pattern):
                hits.append(p)
        cut = _SCAN_NOTE if budget[0] <= 0 else ""
        if not hits:
            return f"No files match {pattern}.{cut}{self._ignored_note(base)}"
        hits.sort(key=lambda p: _mtime(p), reverse=True)
        shown = [self.rel(p) for p in hits[:MAX_MATCHES]]
        more = f"\n... and {len(hits) - MAX_MATCHES} more" if len(hits) > MAX_MATCHES else ""
        return "\n".join(shown) + more + cut

    def _ignored_note(self, base: Path) -> str:
        if not base.is_dir() or not self._git_ignores(base):
            return ""
        return " Files that git ignores were left out; give the path of an ignored folder to search in it."

    def grep(self, pattern: str, path: str = ".", file_glob: str = "", ignore_case: bool = False) -> str:
        try:
            rx = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
        except re.error as exc:
            raise ToolError(f"Bad regular expression: {exc}") from None
        base = self.resolve(path)
        budget = [MAX_SCAN_FILES]
        files = [self._open(base)] if base.is_file() else self._walk(base, budget)
        out: list[str] = []
        count = 0
        for p in files:
            if file_glob and not fnmatch.fnmatch(p.name, file_glob) and not fnmatch.fnmatch(self.rel(p), file_glob):
                continue
            if self._is_secret(p):
                continue
            try:
                if p.stat().st_size > MAX_GREP_FILE_BYTES:
                    continue
                data = p.read_bytes()
            except OSError:
                continue
            if b"\x00" in data[:8192]:
                continue
            for n, line in enumerate(data.decode("utf-8-sig", errors="replace").splitlines(), start=1):
                if rx.search(line):
                    count += 1
                    if len(out) < MAX_MATCHES:
                        out.append(f"{self.rel(p)}:{n}: {_clip(line.strip(), 300)}")
        cut = _SCAN_NOTE if budget[0] <= 0 else ""
        if not out:
            return f"No matches for {pattern!r}.{cut}{self._ignored_note(base)}"
        more = f"\n... {count - len(out)} more matches; narrow the search." if count > len(out) else ""
        return "\n".join(out) + more + cut

    # ---------------------------------------------------------------- write side
    def write_file(self, path: str, content: str) -> str:
        p = self._open(self.resolve(path))
        if p.is_dir():
            raise ToolError(f"{path} is a folder.")
        if len(content) > MAX_WRITE_CHARS:
            raise ToolError("That file is too large to write in one call.")
        existed = p.exists()
        old = _read_text(p) if existed else None
        _refuse_hidden(content, old or "")
        _refuse_note(content, old or "")
        if old is not None and _is_crlf(old) and "\r\n" not in content:
            content = content.replace("\n", "\r\n")  # keep the file's line endings
        if old is not None and old == content:
            return f"{self.rel(p)} already has this content; nothing changed."
        # the language server starts while the user reads the diff (plan mode refuses the write)
        check = diagnostics.start(p, old) if self.mode != "plan" else None
        self._gate("edit", {
            "tool": "write_file", "path": self.rel(p), "new": not existed,
            "diff": _diff(self.rel(p), old or "", content),
        }, strict=self._is_credential_path(p) or self._is_settings(p))
        self._changing(p)
        p.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(p, content)
        verb = "Wrote" if existed else "Created"
        done = f"{verb} {self.rel(p)} ({len(content.splitlines())} lines)."
        return done + (check.report(content, self.rel(p)) if check else "")

    def edit_file(self, path: str, old_string: str, new_string: str, replace_all: bool = False) -> str:
        p = self._open(self.resolve(path))
        if not p.is_file():
            raise ToolError(f"{path} does not exist. Use write_file to create it.")
        text = _read_text(p)
        if text is None:
            raise ToolError(f"{path} is not a text file.")
        try:
            p.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            raise ToolError(f"{path} is not saved as UTF-8 (it is probably ANSI), so editing it would damage its "
                            "non-English characters. Ask the user to save it as UTF-8, or rewrite it with write_file "
                            "only if they agree.") from None
        bom = "\ufeff" if text.startswith("\ufeff") else ""
        crlf = _is_crlf(text)
        original, text = text, text[len(bom):]
        if crlf:  # match and edit with plain newlines, then write the file's own line endings back
            text = text.replace("\r\n", "\n")
            old_string, new_string = old_string.replace("\r\n", "\n"), new_string.replace("\r\n", "\n")
        if not old_string:
            raise ToolError("old_string is empty. Use write_file to replace a whole file.")
        if old_string == new_string:
            raise ToolError("old_string and new_string are the same.")
        if old_string not in text and "\\n" in old_string and "\n" not in old_string:
            # Small models sometimes escape the newlines twice: "\\n" arrives as backslash + n.
            old_string, new_string = _unescape(old_string), _unescape(new_string)
        if old_string not in text:
            old_string, new_string = _without_line_numbers(old_string, new_string)
        hits, how = text.count(old_string), ""
        if hits:
            if hits > 1 and not replace_all:
                raise ToolError(f"old_string appears {hits} times in {path}. Add surrounding lines to make it unique, or set replace_all.")
            new_text = text.replace(old_string, new_string) if replace_all else text.replace(old_string, new_string, 1)
        else:
            # Small models often get the indentation or the spaces at line ends wrong. If the
            # lines match once when that is ignored, the edit is still unambiguous.
            blocks = _find_block(text, old_string)
            if not blocks:
                raise ToolError(f"old_string was not found in {path}.{_closest(text, old_string)} "
                                "Copy the exact text from read_file, without the line numbers.")
            if len(blocks) > 1:
                raise ToolError(f"old_string matches {len(blocks)} places in {path} when indentation is ignored. "
                                "Add surrounding lines to make it unique.")
            start, end = blocks[0]
            new_text = text[:start] + _fit_block(text[start:end], old_string, new_string) + text[end:]
            hits, how = 1, "; matched ignoring indentation"
        _refuse_hidden(new_text, text)
        _refuse_note(new_text, text)
        check = diagnostics.start(p, original) if self.mode != "plan" else None
        self._gate("edit", {"tool": "edit_file", "path": self.rel(p), "diff": _diff(self.rel(p), text, new_text)},
                   strict=self._is_credential_path(p) or self._is_settings(p))
        self._changing(p)
        _atomic_write(p, bom + (new_text.replace("\n", "\r\n") if crlf else new_text))
        n = hits if replace_all else 1
        done = f"Edited {self.rel(p)} ({n} change{'s' if n > 1 else ''}{how})."
        return done + (check.report(new_text, self.rel(p)) if check else "")

    def remember(self, note: str, scope: str = "project") -> str:
        """Keep a note for later conversations (memory.py). Asks first, like an edit."""
        from vesper import memory

        scope = (scope or "project").strip().lower()
        if scope not in memory.SCOPES:
            raise ToolError("scope must be 'project' or 'user'.")
        text = memory.clean(note)
        if not text:
            raise ToolError("The note is empty.")
        path = memory.file_for(self.root, scope)
        self._gate("edit", {"tool": "remember", "path": str(path), "scope": scope,
                            "diff": _diff(path.name, "", f"- {text}\n")})
        memory.add(self.root, text, scope)
        return f"Saved to memory ({'about the user' if scope == 'user' else 'this project'}): {text}"

    # ---------------------------------------------------------------- tasks and the web
    def ask_user(self, question: str, options: str = "", multiple: bool = False) -> str:
        question = (question or "").strip()[:1000]
        if not question:
            raise ToolError("Give the question.")
        listed = as_lines(options).strip()
        listed = listed.split(" | ") if "\n" not in listed else listed.splitlines()  # "A | B" on one line is a list too
        lines = (re.sub(r"^\s*(?:[-*•]|\d{1,2}[.)])\s+", "", line).strip()[:200] for line in listed)
        choices = list(dict.fromkeys(line for line in lines if line))[:MAX_OPTIONS]
        decide = "Choose the most sensible way yourself, go on, and say in your answer what you assumed."
        if self.ask is None:
            return f"Nobody is there to answer. {decide}"
        with self._question():
            answer = self.ask({"kind": "question", "tool": "ask_user", "question": question, "options": choices,
                               "multiple": bool(multiple and choices), "step": self.step})
        if self.stopped:
            raise ToolError("The user stopped the turn.")
        answer = (answer or "").strip()
        return f"The user answered: {answer}" if answer else f"The user did not answer. {decide}"

    def update_tasks(self, tasks: str) -> str:
        items = []
        for line in as_lines(tasks).splitlines():
            m = re.match(r"\s*(?:[-*]\s*|\d+[.)]\s*)?(?:\[(?=.?\])|(?=[xX>~ ]?\]))(.?)\]\s*(.+)", line)
            mark, text = (m.group(1).lower(), m.group(2)) if m else (" ", line.strip(" \t-*"))
            if text.strip():
                status = "done" if mark == "x" else "active" if mark in (">", "~") else "pending"
                items.append({"text": text.strip()[:200], "status": status})
        if not items:
            raise ToolError("Give one task per line: [x] done, [>] in progress, [ ] to do.")
        self.tasks = items[:MAX_TASKS]
        if self.on_tasks is not None:
            self.on_tasks(self.tasks)
        done = sum(t["status"] == "done" for t in self.tasks)
        return f"Task list saved ({done} of {len(self.tasks)} done)."

    def web_fetch(self, url: str, offset: int = 0) -> str:
        from vesper import webtools as web

        try:
            url = web.check_url(url)
            self._gate("web", {"tool": "web_fetch", "url": url, "host": web.host_of(url)})
            return web.fetch(url, MAX_OUTPUT_CHARS, max(0, int(offset)))
        except web.WebError as exc:
            raise ToolError(str(exc)) from None

    def _show_image(self, data: bytes, mime: str, name: str) -> str:
        from vesper import attachments as att

        self.images = [*self.images, att.image_block(data, mime, name)][-att.MAX_IMAGES:]
        return f"{name}: image ({len(data) // 1024} KB). It is shown to you in the next message."

    def browser(self, action: str, url: str = "", target: int = 0, text: str = "", offset: int = 0) -> str:
        """The headless browser (browser.py): open a page, read it, click, type, go back, close."""
        from vesper import browser as br
        from vesper import webtools as web

        action = (action or "").strip().lower()
        if action not in ("open", "read", "click", "type", "back", "close", "screenshot"):
            raise ToolError("action must be open, read, click, type, back, screenshot or close")
        if action == "close":
            br.shutdown()
            return "The browser is closed."
        if action in ("click", "type") and self.mode == "plan":
            raise ToolError("Plan mode is on: the browser can open and read pages, but not click or type.")
        try:
            if action == "open":
                url = web.check_url(url)
                self._gate("web", {"tool": "browser", "url": url, "host": web.host_of(url)})
                self._browser_hosts.add(web.host_of(url))
                b = br.get()
                b.open(url)
            else:
                if not br.running():
                    raise ToolError("No page is open yet: use action=open with a url first.")
                b = br.get()
                if action == "click":
                    b.click(int(target))
                elif action == "type":
                    b.type(int(target), str(text))
                elif action == "back":
                    b.back()
                elif action == "screenshot":
                    return self._show_image(b.screenshot(), "image/png", f"screenshot of {b.url()}")
            now = b.url()
            host = web.host_of(now) if now.startswith(("http://", "https://")) else ""
            if now and not now.startswith(("http://", "https://", "about:")):
                b.open("about:blank")
                raise ToolError("The page went to an address that is not http or https; it was left.")
            if host and host not in self._browser_hosts:  # a click or a form led to another site
                try:
                    self._gate("web", {"tool": "browser", "url": now, "host": host})
                except ToolError:
                    b.open("about:blank")
                    raise
                self._browser_hosts.add(host)
            return _clip(b.snapshot(max(0, int(offset)) if action == "read" else 0), MAX_OUTPUT_CHARS)
        except br.BrowserError as exc:
            raise ToolError(f"Browser: {exc}") from None
        except web.WebError as exc:
            raise ToolError(str(exc)) from None

    def web_search(self, query: str) -> str:
        from vesper import webtools as web

        try:
            return web.search(query)
        except web.WebError as exc:
            raise ToolError(str(exc)) from None

    def run_command(self, command: str, timeout: int = 120, background: bool = False, sandbox: bool = True) -> str:
        command = (command or "").strip()
        if not command:
            raise ToolError("Empty command.")
        timeout = max(1, min(int(timeout), 600))
        moved = re.fullmatch(r"(?i:cd|chdir)(?:(?:\s+/[dD])?\s+(?P<to>[^;&|<>\r\n]+)|(?P<dots>\.\.[^;&|<>\s]*))?", command)
        if moved and self.parent is not None:
            raise ToolError("A helper stays in its folder. Use `cd folder && command`, or paths from here.")
        if moved:  # a bare `cd`: make it last, like the user expects
            to = (moved.group("to") or moved.group("dots") or "").strip().strip("\"'")
            if os.name == "nt":
                if not to:  # cmd.exe prints the folder it is in
                    return str(self.root)
                to = os.path.expandvars(to)
            return self.change_directory(to or "~")
        if starts_vesper(command):
            raise ToolError("That starts Vesper itself, which waits for a person at a keyboard and would hang. "
                            "Tell the user to type it in a terminal window, or for the Telegram bot to use "
                            "/telegram inside Vesper.")
        if stops_vesper(command):
            raise ToolError("That would stop Vesper itself, which is running this conversation. "
                            "Ask the user to quit Vesper (Ctrl+D) or stop it from another terminal instead.")
        if self.only is not None:
            from vesper.agents import may_run

            if not may_run(command, self.only):
                raise ToolError(f"This helper may only run: {', '.join(self.only)}, and commands that just read. "
                                "Do not try another way; say in your answer what is left to run.")
        if background and self.parent is not None:
            raise ToolError("A helper cannot leave a command running. Run it to its end, or say in your answer that it should be started.")
        if background and sum(j.running for j in self.jobs.values()) >= MAX_JOBS:
            raise ToolError(f"{MAX_JOBS} background commands are already running; stop one with command_output first.")
        boxed = self._gate("run", {"tool": "run_command", "command": command, "cwd": str(self.root)},
                           strict=bool(DANGEROUS_COMMAND.search(command)), sandboxable=bool(sandbox))
        if background:
            return self._start_job(command, boxed)
        before, files = self._look(command), ""
        try:
            code, text = self._run(command, timeout, boxed)
        finally:
            if before is not None:  # also after Stop: half of the work is still a change
                files = self._report_changes(before)
        if self.halted:
            raise ToolError(f"The user stopped this command.{files}\n{_middle(text)}".rstrip())
        if code is None:
            return f"Error: the command did not finish within {timeout} s and was stopped.{files}\n{_middle(text)}".rstrip()
        hint = ""
        if boxed:
            from vesper import sandbox as sb

            hint = sb.note(code, text)
        text = _middle(text).strip()
        return (f"exit code {code}{files}\n{text}" if text else f"exit code {code} (no output){files}") + hint

    def _look(self, command: str):
        """The state of the repository before `command`, for undo. None when it only reads or nobody asks."""
        if self.on_command is None or self.root in self._unwatched or permissions.is_safe(command):
            return None
        from vesper import shellwatch

        started = time.monotonic()
        try:
            state = shellwatch.look(self.root)
        except Exception:  # noqa: BLE001 - undo must never stop a command
            return None
        if time.monotonic() - started > shellwatch.SLOW_S:
            self._unwatched.add(self.root)
        return state

    def _report_changes(self, before) -> str:
        """Hands what the command changed to `on_command`. Returns the end of the result's first line."""
        from vesper import shellwatch

        try:
            changes, missed = shellwatch.changed(before)
            if changes or missed:
                self.on_command(changes, missed)
            if not changes:
                return ""
        except shellwatch.TooMuch:
            self.on_command(None, [])
            return ""
        except Exception:  # noqa: BLE001
            return ""
        names = [" ".join(c.path.relative_to(before.repo).as_posix().split()) for c in changes]
        return f" [changed: {', '.join(names[:8])}{f' and {len(names) - 8} more' if len(names) > 8 else ''}]"

    def _run(self, command: str, timeout: int, boxed: bool = False) -> tuple[int | None, str]:
        """Runs `command` in a shell. Returns (exit code, output); the code is None after a timeout.

        Output is read as it arrives so the UI can show it live (`on_output`). The command gets
        its own process group, so a timeout or Ctrl+C stops everything it started.
        """
        posix = os.name == "posix"
        from vesper import sandbox as sb

        command, script = _as_one_command(command)
        proc = subprocess.Popen(
            sb.wrap(command, self.root) if boxed else command, shell=not boxed, cwd=self.root, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=posix,
            env=child_env(VESPER_AGENT="1", PAGER="cat", GIT_PAGER="cat", TERM="dumb", PYTHONUTF8="1", PYTHONIOENCODING="utf-8"),
        )
        tree = _ProcessTree(proc)
        chunks: list[str] = []

        hide = key_hider()

        def pump() -> None:
            for raw in iter(proc.stdout.readline, b""):
                line = hide(decode_output(raw))
                chunks.append(line)
                if self.on_output is not None:
                    try:
                        self.on_output(line.rstrip("\r\n"))
                    except Exception:  # noqa: BLE001 - drawing must never break the command
                        pass

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()

        def stop() -> None:
            try:
                if posix:
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    tree.kill()
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
            except (OSError, ProcessLookupError):
                proc.kill()

        self._running.append(stop)
        if self.halted:  # Stop was pressed while the command was starting
            stop()
        leftovers = False
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            stop()
            code = None
        except BaseException:  # Ctrl+C: stop the command, then let the interrupt through
            stop()
            raise
        finally:
            # The shell has ended, but something it started with `&` can still hold the output
            # open (a dev server, a watcher). Waiting for it would block this answer forever, and
            # Stop could not reach it: end what is left of the command's process group instead.
            reader.join(timeout=LEFTOVER_GRACE_S)
            if reader.is_alive():
                leftovers = True
                stop()
                reader.join(timeout=2)
            self._running.remove(stop)
            tree.close()
            _discard(script)
            if not reader.is_alive():  # closing while the reader still reads would deadlock
                proc.stdout.close()
        out = "".join(chunks)
        if leftovers:
            out += ("\n[Processes this command started in the background were stopped when it ended. "
                    "To keep a server or watcher running, use run_command with background=true.]")
        return code, out

    # ---------------------------------------------------------------- background commands
    def _start_job(self, command: str, boxed: bool = False) -> str:
        number = max(self.jobs, default=0) + 1
        job = _Job(number, command, self.root, boxed)
        self.jobs[number] = job
        time.sleep(JOB_FIRST_LOOK_S)  # a server that fails at once says so in its first lines
        status, out = job.read()
        head = (f"Started job {number} in the background: it keeps running after this answer. "
                f"Read new output with command_output(job={number}); stop it with command_output(job={number}, stop=true).")
        return f"{head}\n{status}" + (f"\n{_middle(out).strip()}" if out.strip() else "")

    def command_output(self, job: int, stop: bool = False) -> str:
        found = self.jobs.get(int(job))
        if found is None:
            known = ", ".join(str(n) for n in self.jobs) or "none"
            raise ToolError(f"There is no job {job}. Jobs: {known}.")
        if stop:
            found.stop()
        status, out = found.read()
        return f"{status}\n{_middle(out).strip()}" if out.strip() else f"{status} (no new output)"

    def stop_jobs(self) -> None:
        """End every background command (the app or the terminal is closing)."""
        for job in list(self.jobs.values()):
            job.stop()

    def forget_reads(self) -> None:
        """Older tool output is no longer shown to the model: it may read, and be told, again."""
        self._seen.clear()
        self._instructed.clear()

    def note_call(self, name: str, args: tuple, result: str) -> bool:
        """Remember a call and its result. True when the same few calls keep giving the same results."""
        if name != "command_output":  # waiting for a background command looks the same each time
            self._recent = [*self._recent, hash((name, repr(args), result))][-12:]
            last = self._recent
            return len(last) >= 3 and (len(set(last[-3:])) == 1 or len(last) >= 6 and len(set(last[-6:])) <= 2)
        return False

    def in_circles(self) -> bool:
        """Pointing it out did not help: the turn should end before it burns more tokens."""
        last = self._recent
        return len(last) >= 8 and len(set(last[-8:])) == 1 or len(last) >= 12 and len(set(last)) <= 2

    def cancel(self) -> None:
        """The user pressed Ctrl+C or Stop: end running commands and let no new tool start.

        `stopped` is cleared when the next turn begins (`Session.ask`).
        """
        self.stopped = True
        for stop in list(self._running):
            stop()
        if self._browser_hosts:  # this chat used the browser: a stopped turn closes it
            from vesper import browser

            browser.shutdown()

    # ---------------------------------------------------------------- MCP
    def call_mcp(self, server: str, tool: str, args_json: str, step: str = "") -> str:
        """Run a tool of an MCP server; asks first unless the server marks it read-only."""
        from vesper import mcp

        try:
            s, t = mcp.lookup(self.mcp_servers, server, tool)
            args = json.loads(args_json or "{}")
        except mcp.MCPError as exc:
            raise ToolError(str(exc)) from None
        except ValueError:
            raise ToolError("arguments must be a JSON object") from None
        if not isinstance(args, dict):
            raise ToolError("arguments must be a JSON object")
        if rule := permissions.guard("deny", "mcp", f"{server}/{tool}"):
            raise ToolError(permissions.forbidden(rule))
        if not mcp.read_only(t) or permissions.guard("ask", "mcp", f"{server}/{tool}"):
            shown = json.dumps(args, ensure_ascii=False, indent=1)
            self._gate("mcp", {"tool": step or mcp.tool_name(server, tool), "server": server, "mcp_tool": tool,
                               "rule_name": mcp.tool_name(server, tool),
                               "command": f"{server} / {tool}",
                               "args": shown if len(shown) <= 4000 else shown[:4000] + "\n…"})
        try:
            return s.call(tool, args)
        except mcp.MCPError as exc:
            raise ToolError(f"{server} / {tool}: {exc}") from None

    # ---------------------------------------------------------------- LangChain tools
    def tools(self) -> list:
        ws = self

        def safe(fn, *args):
            result = checked(fn, *args)
            if isinstance(result, str) and result != REPEATED and ws.note_call(fn.__name__, args, result):
                result += CIRCLE_NUDGE
            if isinstance(result, str):
                return hide_keys(result)
            if isinstance(result, list):
                return [{**part, "text": hide_keys(part["text"])} if isinstance(part, dict) and isinstance(part.get("text"), str)
                        else part for part in result]
            return result

        def checked(fn, *args):
            # One tool at a time, in the order the model asked: a model may call several at
            # once, and "go to folder" next to "edit file" must not race.
            # Helpers read side by side, but what changes files goes one at a time for the whole chat:
            # undo and the files a command changed are told apart by looking before and after.
            name, key = fn.__name__, (fn.__name__, args)
            with ws._turn, ws.parent._turn if ws.parent is not None and name in CHANGES_THINGS else nullcontext():
                if ws.halted:
                    return "Error: the user stopped this request. Do not continue; wait for the next message."
                if ws.parent is not None:
                    ws.mode = ws.parent.mode  # the user may have switched it since
                if key in ws._seen:  # a model going in circles: answer in a few tokens, not the whole file again
                    ws.note_call(name, args, REPEATED)
                    return REPEATED
                if name in CHANGES_THINGS:
                    ws._seen.clear()
                hook_tool, hook_args = ws.hooks.tool_input(fn, args) if ws.hooks is not None else ("", {})
                if ws.hooks is not None:
                    blocked = ws.hooks.before_tool(ws.root, hook_tool, hook_args)
                    if blocked:
                        return blocked
                ws.step = STEP.get()
                try:
                    result = fn(*args)
                except ToolError as exc:
                    return f"Error: {exc}"
                except (OSError, ValueError) as exc:
                    return f"Error: {getattr(exc, 'strerror', None) or exc}"
                finally:
                    ws.step = ""  # a check that runs later is no part of this call
                if name in READ_ONLY:
                    ws._seen.add(key)
                if ws.hooks is not None and isinstance(result, str) and not result.startswith("Error:"):
                    result += ws.hooks.after_tool(ws.root, hook_tool, hook_args, result)
                return result

        @tool
        def list_files(path: str = ".", depth: int = 2) -> str:
            """List files and folders under `path` as a tree."""
            return safe(ws.list_files, path, depth)

        @tool
        def read_file(path: str, offset: int = 1, limit: int = DEFAULT_READ_LINES) -> str:
            """Read a text file or document (Word, Excel, PowerPoint, OpenDocument, RTF, EPUB) with line numbers (`offset` = first line), or a PDF (`offset` and `limit` count pages)."""
            return safe(ws.read_file, path, offset, limit)

        @tool
        def glob(pattern: str, path: str = ".") -> str:
            """Find files by name pattern, e.g. '**/*.py' or 'docs/*.md'. Newest first."""
            return safe(ws.glob, pattern, path)

        @tool
        def change_directory(path: str) -> str:
            """Change the working directory, like `cd`. Later tool calls and commands run there."""
            return safe(ws.change_directory, path)

        @tool
        def grep(pattern: str, path: str = ".", file_glob: str = "", ignore_case: bool = False) -> str:
            """Search file contents with a regular expression. Returns path:line: text. `file_glob` filters files, e.g. '*.ts'."""
            return safe(ws.grep, pattern, path, file_glob, ignore_case)

        @tool
        def write_file(path: str, content: str) -> str:
            """Create a file or replace its whole content. Use edit_file to change part of a file."""
            return safe(ws.write_file, path, content)

        @tool
        def edit_file(path: str, old_string: str, new_string: str, replace_all: bool = False) -> str:
            """Replace text in a file. `old_string` is copied from the file (no line numbers) and must be unique unless replace_all is true."""
            return safe(ws.edit_file, path, old_string, new_string, replace_all)

        @tool
        def run_command(command: str, timeout: int = 120, background: bool = False, sandbox: bool = True) -> str:
            """Run a shell command in the working directory. `timeout` in seconds (max 600). Long output is cut in the middle. background=true for servers and watchers. In auto-edit mode a command may run in a sandbox (writes only in the project, no internet); sandbox=false runs it outside, after asking the user."""
            return safe(ws.run_command, command, timeout, background, sandbox)

        @tool
        def command_output(job: int, stop: bool = False) -> str:
            """New output of a background command started with run_command(background=true); stop=true ends it."""
            return safe(ws.command_output, job, stop)

        @tool
        def update_tasks(tasks: Lines) -> str:
            """Show the user your task list. One task per line: '[x] done', '[>] in progress', '[ ] to do'. Send the whole list each time, in the same step as the work it announces."""
            return safe(ws.update_tasks, tasks)

        @tool
        def ask_user(question: str, options: Lines = "", multiple: bool = False) -> str:
            """Ask the user one question and wait for the answer. `options`: up to 8 choices, one per line, the one you recommend first; the user can also write their own answer. multiple=true lets them pick several."""
            return safe(ws.ask_user, question, options, multiple)

        @tool
        def remember(note: str, scope: str = "project") -> str:
            """Keep a lasting fact for future conversations: scope 'project' (about this project) or 'user' (a preference that holds everywhere)."""
            return safe(ws.remember, note, scope)

        @tool
        def web_fetch(url: str, offset: int = 0) -> str:
            """Read a web page as text. `offset` continues a long page."""
            return safe(ws.web_fetch, url, offset)

        @tool
        def web_search(query: str) -> str:
            """Search the web. Returns titles, addresses and snippets; read a result with web_fetch."""
            return safe(ws.web_search, query)

        builtin = [list_files, read_file, glob, grep, change_directory, write_file, edit_file,
                   run_command, command_output, update_tasks, ask_user, remember, web_fetch, web_search]
        if self.confined:
            return [t for t in builtin if t.name in ("list_files", "read_file", "glob", "grep", "update_tasks")]
        from vesper import browser as br

        if br.find_binary() is not None:
            @tool
            def browser(action: str, url: str = "", target: int = 0, text: str = "", offset: int = 0) -> str:
                """Drive a headless browser: action open (url), read (offset), click (target), type (target, text; end with \\n to press Enter), back, screenshot (to see the layout) or close. Returns page text, numbered elements and page errors."""
                return safe(ws.browser, action, url, target, text, offset)

            builtin.append(browser)
        if not ws.mcp_servers:
            return builtin
        from vesper import mcp

        return builtin + mcp.langchain_tools(ws.mcp_servers, lambda server, tool, args, step: safe(ws.call_mcp, server, tool, args, step))


# -------------------------------------------------------------------- background commands
class _Job:
    """A command that runs on after the tool call returns (a dev server, a watcher)."""

    def __init__(self, number: int, command: str, cwd: Path, boxed: bool = False):
        self.number, self.command, self.started = number, command, time.monotonic()
        self._buf: list[str] = []
        self._size = 0
        self._read_to = 0
        self._dropped = 0
        self._lock = threading.Lock()
        posix = os.name == "posix"
        command, self._script = _as_one_command(command)
        try:
            from vesper import sandbox as sb

            self.proc = subprocess.Popen(
                sb.wrap(command, cwd) if boxed else command, shell=not boxed, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, start_new_session=posix,
                env=child_env(VESPER_AGENT="1", PAGER="cat", GIT_PAGER="cat", TERM="dumb", PYTHONUTF8="1", PYTHONIOENCODING="utf-8"),
                **({} if posix else {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}))
        except OSError as exc:
            raise ToolError(f"Could not start the command: {exc.strerror or exc}") from None
        self.tree = _ProcessTree(self.proc)
        _ALL_JOBS.add(self)
        threading.Thread(target=self._pump, daemon=True, name=f"job-{number}").start()

    def _pump(self) -> None:
        hide = key_hider()
        for raw in iter(self.proc.stdout.readline, b""):
            line = hide(decode_output(raw))
            with self._lock:
                self._buf.append(line)
                self._size += len(line)
                while self._size > JOB_BUFFER_CHARS and len(self._buf) > 1:  # keep the newest output
                    gone = self._buf.pop(0)
                    self._size -= len(gone)
                    self._dropped += 1
                    self._read_to = max(0, self._read_to - 1)
        self.proc.stdout.close()
        _discard(self._script)

    @property
    def running(self) -> bool:
        return self.proc.poll() is None

    def read(self) -> tuple[str, str]:
        """(status line, output since the last read)."""
        with self._lock:
            new = "".join(self._buf[self._read_to:])
            self._read_to = len(self._buf)
        seconds = int(time.monotonic() - self.started)
        code = self.proc.poll()
        status = (f"job {self.number} is running ({seconds} s): {self.command}" if code is None
                  else f"job {self.number} ended with exit code {code}: {self.command}")
        return status, new

    def stop(self) -> None:
        self.tree.kill()  # Windows: also what the command started with `start /b`, after the shell ended
        if self.proc.poll() is not None:
            return
        try:
            if os.name == "posix":
                os.killpg(self.proc.pid, signal.SIGKILL)
            else:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)], capture_output=True, check=False)
        except (OSError, ProcessLookupError):
            self.proc.kill()
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass


_ALL_JOBS: "weakref.WeakSet[_Job]" = weakref.WeakSet()


def stop_all_jobs() -> None:
    """Every background command of this process (the program is exiting)."""
    for job in list(_ALL_JOBS):
        job.stop()


atexit.register(stop_all_jobs)


# -------------------------------------------------------------------- helpers
def _size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"


_SCAN_NOTE = f"\n(stopped after {MAX_SCAN_FILES:,} files; give a narrower path to search the rest)"


def _middle(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    """Long output keeps its start and end; the middle is cut."""
    if len(text) <= limit:
        return text
    text = hide_keys(text)  # before the cut: half a key would not be recognized later
    half = limit // 2
    return text[:half] + f"\n... ({len(text) - limit} characters cut) ...\n" + text[-half:]


def _clip(line: str, limit: int = MAX_LINE_CHARS) -> str:
    # keys first: half a key at the cut would not be recognized later
    return line if len(line) <= limit else hide_keys(line)[:limit] + " …"


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def _read_text(p: Path) -> str | None:
    data = p.read_bytes()
    if b"\x00" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace")


def _atomic_write(p: Path, content: str) -> None:
    tmp = p.with_name(f".{p.name}.vesper-tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        if p.exists():
            try:
                os.chmod(tmp, p.stat().st_mode & 0o7777)
            except OSError:
                pass
        for attempt in range(20):
            try:
                os.replace(tmp, p)
                break
            except PermissionError:
                # Windows refuses to replace a file another process has open for a moment
                # (antivirus, the search indexer, a language server reading it): try again.
                if os.name != "nt" or attempt == 19:
                    raise
                time.sleep(0.05)
    finally:
        if tmp.exists():
            try:
                os.chmod(tmp, 0o666)  # it took over a read-only flag
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def _is_crlf(text: str) -> bool:
    """Every line ends with CRLF (a Windows file), not a mix."""
    return "\r\n" in text and text.count("\r\n") == text.count("\n")


def decode_output(raw: bytes) -> str:
    """A command's output as text: UTF-8, else (Windows) the console's own code page."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("oem" if os.name == "nt" else "utf-8", errors="replace")


def _as_one_command(command: str) -> tuple[str, Path | None]:
    """cmd.exe runs only the first line of a command: put several lines in a temporary batch file."""
    if os.name != "nt" or "\n" not in command.strip():
        return command, None
    handle, name = tempfile.mkstemp(suffix=".cmd", prefix="vesper-")
    with os.fdopen(handle, "w", encoding="utf-8", newline="") as f:
        f.write("@echo off\r\nchcp 65001 >nul\r\n" + command.strip().replace("\r\n", "\n").replace("\n", "\r\n") + "\r\n")
    return f'call "{name}"', Path(name)


def _discard(script: Path | None) -> None:
    if script is not None:
        try:
            script.unlink(missing_ok=True)
        except OSError:
            pass


class _ProcessTree:
    """Windows: a job object holding a command and everything it starts, so all of it can be stopped
    (taskkill /T cannot find programs whose parent has already ended). Does nothing elsewhere."""

    def __init__(self, proc):
        self.handle = None
        if os.name != "nt":
            return
        import ctypes
        from ctypes import wintypes

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        self._k = k
        handle = k.CreateJobObjectW(None, None)
        if handle and k.AssignProcessToJobObject(handle, int(proc._handle)):
            self.handle = handle
        elif handle:
            k.CloseHandle(handle)

    def kill(self) -> None:
        if self.handle:
            self._k.TerminateJobObject(self.handle, 1)

    def close(self) -> None:
        if self.handle:
            self._k.CloseHandle(self.handle)
            self.handle = None


LINE_NUMBER = re.compile(r"^ *\d+\t")


def _without_line_numbers(old: str, new: str) -> tuple[str, str]:
    """A model may copy read_file's "12<tab>" prefixes into an edit; drop them."""
    lines = old.splitlines()
    if not lines or not all(LINE_NUMBER.match(line) for line in lines if line.strip()):
        return old, new
    strip = lambda text: "\n".join(LINE_NUMBER.sub("", line) for line in text.split("\n"))  # noqa: E731
    return strip(old), strip(new)


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def _unescape(s: str) -> str:
    """Text whose newlines, tabs and quotes came escaped once too often."""
    return s.replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"')


def _find_block(text: str, old: str) -> list[tuple[int, int]]:
    """Places where the lines of `old` are in `text` when indentation and spaces at line ends
    are ignored, as (start, end) offsets of whole lines."""
    want = [line.strip() for line in old.strip("\n").splitlines()]
    if not any(want):
        return []
    lines = text.splitlines(keepends=True)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line))
    return [(starts[i], starts[i + len(want)]) for i in range(len(lines) - len(want) + 1)
            if all(lines[i + j].strip() == want[j] for j in range(len(want)))]


def _step(widths: list[int]) -> int:
    """The indent unit of a block: the greatest common divisor of its indent widths (0 if flat)."""
    return math.gcd(*widths) if widths else 0


def _fit_block(found: str, old: str, new: str) -> str:
    """`new`, indented like the block it replaces (`found`) instead of like `old`.

    Each indent width of `old` maps to the indent of the matching line in the file, so a model
    that wrote 2 and 4 spaces where the file has 4 and 8 (or spaces where it has tabs) still
    lands on the file's levels. Lines of `new` deeper or shallower than any line of `old` move
    by whole levels in the file's own unit."""
    def width(line: str) -> int:
        return len(_indent(line).expandtabs(4))

    file_lines = [line for line in found.splitlines() if line.strip()]
    old_lines = [line for line in old.splitlines() if line.strip()]
    lines = new.strip("\n").splitlines()
    levels: dict[int, str] = {}
    for o, f in zip(old_lines, file_lines):
        levels.setdefault(width(o), _indent(f))
    if levels:
        model_unit = _step([width(x) for x in old_lines + lines if x.strip()]) or 4
        file_indents = [_indent(f) for f in file_lines]
        unit = "\t" if any("\t" in i for i in file_indents) else " " * (_step([len(i) for i in file_indents]) or model_unit)

        def fit(line: str) -> str:
            w, body = width(line), line.lstrip(" \t")
            if w in levels:
                return levels[w] + body
            below = [k for k in levels if k < w]
            if below:  # deeper than the nearest known level: add whole levels
                k = max(below)
                return levels[k] + unit * round((w - k) / model_unit) + body
            k = min(levels)  # shallower than every known level: take whole levels off
            drop = len(unit) * round((k - w) / model_unit)
            return levels[k][: max(0, len(levels[k]) - drop)] + body

        lines = [fit(line) if line.strip() else line for line in lines]
    newline = "\r\n" if "\r\n" in found else "\n"  # keep the file's line endings
    return newline.join(lines) + (newline if found.endswith("\n") else "")


def _closest(text: str, old: str) -> str:
    """A hint for a failed edit: the line of the file most like the first line of `old`."""
    first = next((line.strip() for line in old.splitlines() if line.strip()), "")
    lines = [line.strip() for line in text.splitlines()]
    near = difflib.get_close_matches(first, lines, n=1, cutoff=0.6) if first else []
    return f" The closest line is {lines.index(near[0]) + 1}: {_clip(near[0], 160)!r}." if near else ""


def _diff(name: str, old: str, new: str, limit: int = 400) -> str:
    lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(), f"a/{name}", f"b/{name}", lineterm="", n=2))
    if len(lines) > limit:
        lines = lines[:limit] + [f"... ({len(lines) - limit} more diff lines)"]
    return "\n".join(lines)
