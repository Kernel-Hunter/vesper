"""What a command changed in the repository, so `/undo` can put it back.

`look` notes the state before the command and `changed` compares it with the state after. Files that were
clean get their old bytes from the commit; dirty and untracked ones are copied beforehand. All of it is
read only, inside `gitnet.looking`, and every doubt means "not kept": a wrong undo is worse than none.

Not covered: what git ignores, caches, secret files, links, and commands during which git itself moved
(a commit, a checkout, a stash): the old bytes do not belong on top of another commit.
"""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from vesper import gitnet
from vesper.providers import child_env

MAX_FILES = 500              # changed by one command; more is an install or a build, not an edit
MAX_DIRTY = 2000             # dirty and untracked files to look after
MAX_FILE_BYTES = 5_000_000
MAX_TOTAL_BYTES = 30_000_000
SLOW_S = 1.0                 # a look that takes longer would be felt before every command
TIMEOUT_S = 4.0
_MOVES = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")


class TooMuch(Exception):
    """The command changed more than is kept."""


@dataclass
class Change:
    path: Path
    before: bytes | None     # None: the file is new
    after: str               # `digest` of what the command left
    mode: int = 0            # of the old file, to make it a program again; 0 when not known


@dataclass
class State:
    repo: Path
    at: tuple                # commit, branch, stash, merge in progress
    started: int
    files: dict[str, tuple] = field(default_factory=dict)  # path in the repository: (size, mtime, mode, bytes)


def digest(path: Path) -> str:
    """Tells whether a file is still what a command left; "" when there is no file."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest() if _plain(path) else ""
    except OSError:
        return "?"


def _plain(path: Path) -> os.stat_result | None:
    try:
        found = os.lstat(path)
    except (OSError, ValueError):
        return None
    return found if stat.S_ISREG(found.st_mode) else None


def _wanted(rel: str) -> bool:
    from vesper.workspace import IGNORED_DIRS, Workspace

    parts = rel.split("/")
    return not IGNORED_DIRS.intersection(parts) and not rel.endswith("/") and not Workspace._is_secret(Path(rel))


def _status(repo: Path) -> tuple[tuple, dict[str, str]] | None:
    """((commit, branch), {path: its mode in the commit, "" when it is not there}) of everything that differs."""
    code, out = gitnet.git(repo, "status", "--porcelain=v2", "--branch", "-z", "--untracked-files=all", "--no-renames",
                           raw=True, timeout=TIMEOUT_S)
    if code != 0:
        return None
    head, branch, found = "", "", {}
    for line in out.split("\0"):
        kind, _, rest = line.partition(" ")
        if line.startswith("# branch.oid "):
            head = line[13:]
        elif line.startswith("# branch.head "):
            branch = line[14:]
        elif kind == "?":
            found[rest] = ""
        elif kind == "1":
            _xy, sub, mode, _index, _tree, blob, _staged, path = rest.split(" ", 7)
            if not sub.startswith("S"):
                found[path] = "" if set(blob) == {"0"} else mode
        elif kind == "u":
            return None  # a conflict is being solved
    return (head, branch), {p: v for p, v in found.items() if _wanted(p)}


def _at(repo: Path) -> tuple | None:
    code, out = gitnet.git(repo, "rev-parse", "--absolute-git-dir", "--git-common-dir", timeout=TIMEOUT_S)
    if code != 0 or len(lines := out.splitlines()) != 2:
        return None
    own, common = Path(lines[0]), repo / lines[1]
    try:
        stash = (common / "logs" / "refs" / "stash").stat().st_size
    except OSError:
        stash = 0
    return stash, tuple(name for name in _MOVES if (own / name).exists())


def look(root: Path) -> State | None:
    """The repository around `root` as it is now, or None when it is not one to watch."""
    started = time.time_ns()
    with gitnet.looking(root):
        repo = gitnet.repo_root(root)
        home = Path.home().resolve()
        if repo is None or repo in (home, *home.parents):
            return None
        at, status = _at(repo), _status(repo)
    if at is None or status is None or len(status[1]) > MAX_DIRTY:
        return None
    state, total = State(repo, (status[0], at), started), 0
    for rel in status[1]:
        if (found := _plain(repo / rel)) is None:
            state.files[rel] = (0, 0, 0, None)  # deleted already, or a link
            continue
        try:
            data = (repo / rel).read_bytes() if found.st_size <= MAX_FILE_BYTES else ...
        except OSError:
            data = ...
        total += 0 if data is ... else len(data)
        if total > MAX_TOTAL_BYTES:
            return None
        state.files[rel] = (found.st_size, found.st_mtime_ns, stat.S_IMODE(found.st_mode), data)
    return state


def changed(state: State) -> list[Change]:
    """What differs from `state`. Raises TooMuch when it is more than is kept."""
    repo = state.repo
    with gitnet.looking(repo):
        at, status = _at(repo), _status(repo)
        if at is None or status is None or (status[0], at) != state.at:
            return []
        found: list[Change] = []
        clean: dict[str, str] = {}  # path: mode in the commit
        for rel in sorted({*state.files, *status[1]}):
            path, now = repo / rel, _plain(repo / rel)
            if rel in state.files:
                size, mtime, mode, data = state.files[rel]
                if data is ... or (now is not None and data is not None and (now.st_size, now.st_mtime_ns) == (size, mtime)):
                    continue
                if now is None and (data is None or os.path.lexists(path)):
                    continue
                if data is None and not _fresh(now, state):
                    continue
                if now is None or now.st_size > MAX_FILE_BYTES or path.read_bytes() != data:
                    found.append(Change(path, data, digest(path), mode))
            elif status[1][rel]:
                clean[rel] = status[1][rel]
            elif now is not None and _fresh(now, state):
                found.append(Change(path, None, digest(path)))
        if len(found) + len(clean) > MAX_FILES:
            raise TooMuch
        found += _from_commit(repo, status[0][0], clean)
    if sum(len(c.before or b"") for c in found) > MAX_TOTAL_BYTES:
        raise TooMuch
    return sorted(found, key=lambda c: c.path)


def _fresh(now: os.stat_result, state: State) -> bool:
    """Made since the command started. A file that git ignored until now is older, and not the command's."""
    return now.st_ctime_ns >= state.started - 20_000_000  # some file systems keep the time in steps


def _from_commit(repo: Path, head: str, clean: dict[str, str]) -> list[Change]:
    """The old bytes of files that were as in the commit, with the line endings git gives them here."""
    names = [rel for rel, mode in clean.items() if mode.startswith("100")
             and (not os.path.lexists(repo / rel) or _plain(repo / rel))]
    if not names:
        return []
    # A filter (Git LFS and others) is a program, and the commit holds only its short form of the file.
    asked = _feed(repo, "\0".join(names).encode() + b"\0", "check-attr", "-z", "--stdin", "filter")
    if asked is None:
        return []
    words = asked.decode("utf-8", "surrogateescape").split("\0")
    filtered = {words[i] for i in range(0, len(words) - 2, 3) if words[i + 2] not in ("unspecified", "unset")}
    names = [rel for rel in names if rel not in filtered]
    found = []
    with tempfile.TemporaryDirectory(prefix="vesper-", ignore_cleanup_errors=True) as tmp:
        # git writes the files itself, elsewhere, from an index of its own: the user's index stays as it is.
        # (`cat-file --batch --filters` would be simpler, but it gives the size from before the conversion.)
        index, old = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}, Path(tmp) / "old"
        if _feed(repo, b"", "read-tree", head, env=index) is None or _feed(
                repo, "\0".join(names).encode() + b"\0", "checkout-index", "-z", "--stdin", f"--prefix={old.as_posix()}/", env=index) is None:
            return []
        for rel in names:
            path, before = repo / rel, (old / rel).read_bytes()
            if _plain(path) is None or path.read_bytes() != before:
                found.append(Change(path, before, digest(path), int(clean[rel], 8) & 0o777))
    return found


def _feed(repo: Path, text: bytes, *args: str, env: dict[str, str] | None = None) -> bytes | None:
    try:
        done = subprocess.run(["git", *args], cwd=repo, input=text, capture_output=True, timeout=TIMEOUT_S,
                              env=child_env(**(gitnet._looking.get() or {}), **(env or {})))
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None
