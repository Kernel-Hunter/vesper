"""What a command changed in the repository, so `/undo` can put it back.

`look` notes the state before the command and `changed` compares it with the state after. Files that were
clean get their old bytes from the commit; dirty and untracked ones are copied beforehand. All of it is
read only, inside `gitnet.looking`, and every doubt means "not covered", which the user is told: a wrong
undo is worse than none. `Rescue` keeps what an undo replaces or removes, so an undo never destroys anything.

Not covered: what git ignores, caches, secret files, links, and commands during which git itself moved
(a commit, a checkout, a stash): the old bytes do not belong on top of another commit.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import subprocess
import tempfile
import time
import unicodedata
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
KEEP_RESCUED_DAYS = 30
MIXED = "!"                  # an `after` that never matches: somebody else worked on the file between two commands
MOVES_SHOW = os.name != "nt"  # a move changes `st_ctime`; on Windows that is when the file was made, wherever that was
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
    sizes: dict[str, int]    # of every tracked file: proof that bytes taken from the commit are the old ones
    files: dict[str, tuple] = field(default_factory=dict)  # not as in the commit: path: (signature, mode, bytes)


# ---------------------------------------------------------------- one file
def mark(data: bytes | None) -> str:
    return "" if data is None else hashlib.sha256(data).hexdigest()


def digest(path: Path) -> str:
    """Tells whether a file is still what a command left: "" when nothing is there, "?" for a link or a folder."""
    if not os.path.lexists(path):
        return ""
    try:
        return mark(path.read_bytes()) if _plain(path) else "?"
    except OSError:
        return "?"


def replaceable(path: Path) -> bool:
    """Whether undo may write here. Not through a link, which can lead anywhere, and not over a folder."""
    for p in (path, *path.parents):
        found = _stat(p)
        if found is None:
            continue
        # A junction, too. Not every reparse point: files in OneDrive are some.
        if stat.S_ISLNK(found.st_mode) or getattr(found, "st_reparse_tag", 0) == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1):
            return False
        if not (stat.S_ISREG if p == path else stat.S_ISDIR)(found.st_mode):
            return False
    return True


def same(a: Path, b: Path) -> bool:
    """Two names of one file: `notes.txt` and `Notes.txt` where the file system ignores case."""
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return False


def _stat(path: Path) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except (OSError, ValueError):
        return None


def _plain(path: Path) -> os.stat_result | None:
    found = _stat(path)
    return found if found is not None and stat.S_ISREG(found.st_mode) else None


def _signature(found: os.stat_result | None) -> tuple | None:
    return found and (found.st_size, found.st_mtime_ns, found.st_ctime_ns)


def _private(rel: str) -> bool:
    """A file whose name says it holds secrets: its content never enters the database."""
    from vesper import surroundings
    from vesper.workspace import SECRET_NAMES, Workspace

    name = rel.rpartition("/")[2]
    if SECRET_NAMES.match(name) or surroundings._MAYBE.match(name) or Workspace._is_secret(Path(rel)):
        return True
    return bool(surroundings._PRIVATE.match(name) and not surroundings._EXAMPLE.search(name))


# ---------------------------------------------------------------- the repository
def _status(repo: Path) -> tuple[tuple, dict[str, str]] | None:
    """((commit, branch), {path: its mode in the commit, "" when it is not there}) of everything that differs."""
    from vesper.workspace import IGNORED_DIRS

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
    return (head, branch), {p: v for p, v in found.items() if not p.endswith("/") and not IGNORED_DIRS.intersection(p.split("/"))}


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
        code, tracked = gitnet.git(repo, "ls-files", "-z", raw=True, timeout=TIMEOUT_S)
    if at is None or status is None or code != 0 or len(status[1]) > MAX_DIRTY:
        return None
    sizes = {}
    for rel in filter(None, tracked.split("\0")):
        try:
            sizes[rel] = os.lstat(f"{repo}/{rel}").st_size
        except OSError:
            continue
    state, total = State(repo, (status[0], at), started, sizes), 0
    for rel in status[1]:
        found = _stat(repo / rel)
        data = None if found is None else ...  # ...: there, and not kept
        if found is not None and stat.S_ISREG(found.st_mode) and found.st_size <= MAX_FILE_BYTES and not _private(rel):
            try:
                data = (repo / rel).read_bytes()
            except OSError:
                data = ...
        total += len(data) if isinstance(data, bytes) else 0
        if total > MAX_TOTAL_BYTES:
            return None
        state.files[rel] = (_signature(found), stat.S_IMODE(found.st_mode) if found else 0, data)
    return state


def changed(state: State) -> tuple[list[Change], list[str]]:
    """(what differs from `state`, files that differ and cannot be put back). Raises TooMuch when it is more than is kept."""
    repo = state.repo
    found: list[Change] = []
    missed: list[str] = []
    clean: dict[str, str] = {}  # path: mode in the commit
    with gitnet.looking(repo):
        at, status = _at(repo), _status(repo)
        if at is None or status is None or (status[0], at) != state.at:
            return [], []
        renamed = _case_only(repo, {*state.files, *status[1]}, state.sizes)
        for rel in sorted({*state.files, *status[1]}):
            path = repo / rel
            if rel in renamed:
                missed.append(rel)
                continue
            now = _stat(path)
            plain = now is not None and stat.S_ISREG(now.st_mode)
            if rel in state.files:
                signature, mode, data = state.files[rel]
                if _signature(now) == signature:
                    continue
                if data is ... or (now is not None and not plain):
                    missed.append(rel)
                elif data is None:
                    if _fresh(now, state):
                        found.append(Change(path, None, digest(path)))
                    elif not MOVES_SHOW:
                        missed.append(rel)
                elif now is None or now.st_size != len(data) or path.read_bytes() != data:
                    found.append(Change(path, data, digest(path), mode))
            elif status[1][rel]:
                if _private(rel) or not status[1][rel].startswith("100") or (now is not None and not plain):
                    missed.append(rel)
                else:
                    clean[rel] = status[1][rel]
            elif plain:
                if not _fresh(now, state):  # git ignored it until now, or, on Windows, it was moved here
                    missed += [] if MOVES_SHOW else [rel]
                elif _private(rel):
                    missed.append(rel)
                else:
                    found.append(Change(path, None, digest(path)))
        if len(found) + len(clean) > MAX_FILES:
            raise TooMuch
        old = _from_commit(repo, status[0][0], {rel: state.sizes[rel] for rel in clean if state.sizes.get(rel, MAX_FILE_BYTES + 1) <= MAX_FILE_BYTES})
        for rel, mode in clean.items():
            if rel not in old:
                missed.append(rel)
            elif not (repo / rel).exists() or (repo / rel).read_bytes() != old[rel]:
                found.append(Change(repo / rel, old[rel], digest(repo / rel), int(mode, 8) & 0o777))
    if sum(len(c.before or b"") for c in found) > MAX_TOTAL_BYTES:
        raise TooMuch
    return sorted(found, key=lambda c: c.path), sorted(missed)


def _case_only(repo: Path, names: set[str], tracked: dict[str, int]) -> set[str]:
    """Names that differ from another one only in case and mean the same file. Undoing "notes.txt became
    Notes.txt" as one file gone and one new would remove the only copy."""
    def fold(name: str) -> str:
        return unicodedata.normalize("NFC", name).casefold()

    groups: dict[str, set[str]] = {fold(name): {name} for name in names}
    for name in (*names, *tracked):
        if (group := groups.get(fold(name))) is not None:
            group.add(name)
    return {a for group in groups.values() if len(group) > 1 for a in group & names
            if any(a != b and same(repo / a, repo / b) for b in group)}


def _fresh(now: os.stat_result, state: State) -> bool:
    """Made since the command started. A file that git ignored until now is older, and not the command's."""
    return now.st_ctime_ns >= state.started - 20_000_000  # some file systems keep the time in steps


def _from_commit(repo: Path, head: str, sizes: dict[str, int]) -> dict[str, bytes]:
    """The old bytes of files that were as in the commit. Only those whose size is the one they had: with
    `core.autocrlf` and friends, a file can hold other line endings than git would write now."""
    if not sizes:
        return {}
    listed = "\0".join(sizes).encode() + b"\0"
    found: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory(prefix="vesper-", ignore_cleanup_errors=True) as tmp:
        # git writes the files itself, elsewhere, from an index of its own: the user's index stays as it is.
        index, old = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}, Path(tmp) / "old"
        if _feed(repo, b"", "read-tree", head, env=index) is None:
            return {}
        # Filters (Git LFS and others) are programs, and the commit holds only their short form of the file.
        # Attributes count from the commit and from the folder: git looks at both when it writes a file.
        special = set()
        for where in (["--cached"], []):
            asked = _feed(repo, listed, "check-attr", *where, "-z", "--stdin", "filter", "ident", "working-tree-encoding", env=index)
            if asked is None:
                return {}
            words = asked.decode("utf-8", "surrogateescape").split("\0")
            special |= {words[i] for i in range(0, len(words) - 2, 3) if words[i + 2] not in ("unspecified", "unset")}
        names = [rel for rel in sizes if rel not in special]
        if not names or _feed(repo, "\0".join(names).encode() + b"\0", "checkout-index", "-z", "--stdin",
                              f"--prefix={old.as_posix()}/", env=index) is None:
            return {}
        for rel in names:
            try:
                data = (old / rel).read_bytes()
            except OSError:
                continue
            unix = data.replace(b"\r\n", b"\n")
            data = next((d for d in (data, unix, unix.replace(b"\n", b"\r\n")) if len(d) == sizes[rel]), None)
            if data is not None:
                found[rel] = data
    return found


def _feed(repo: Path, text: bytes, *args: str, env: dict[str, str] | None = None) -> bytes | None:
    try:
        done = subprocess.run(["git", *args], cwd=repo, input=text, capture_output=True, timeout=TIMEOUT_S,
                              env=child_env(**(gitnet._looking.get() or {}), **(env or {})))
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


# ---------------------------------------------------------------- nothing is lost
class Rescue:
    """A folder for what one undo replaces, removes or could not put back: `~/.vesper/undone/<time>/`."""

    def __init__(self) -> None:
        from vesper import providers

        self.home = providers.HOME / "undone"
        self.folder: Path | None = None

    def _place(self, kind: str, name: str) -> Path:
        if self.folder is None:
            self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
            self._tidy()
            stamp, n = time.strftime("%Y-%m-%d %H.%M.%S"), 1
            while self.folder is None:
                folder = self.home / (stamp if n == 1 else f"{stamp} {n}")
                try:
                    folder.mkdir(mode=0o700)
                    self.folder = folder
                except FileExistsError:  # another undo in the same second
                    n += 1
        (self.folder / kind).mkdir(exist_ok=True)
        place, n = self.folder / kind / name, 2
        while os.path.lexists(place):
            place, n = self.folder / kind / f"{n} {name}", n + 1
        return place

    def _tidy(self) -> None:
        limit = time.time() - KEEP_RESCUED_DAYS * 86400
        for old in self.home.iterdir():
            try:
                if old.is_dir() and not old.is_symlink() and old.stat().st_mtime < limit:
                    shutil.rmtree(old, ignore_errors=True)
            except OSError:
                continue

    def copy(self, path: Path) -> None:
        shutil.copy2(path, self._place("replaced", path.name))

    def take(self, path: Path) -> None:
        shutil.move(path, self._place("removed", path.name))

    def write(self, name: str, data: bytes) -> None:
        self._place("before", name).write_bytes(data)

    def __str__(self) -> str:
        try:
            return f"~/{self.folder.relative_to(Path.home()).as_posix()}"
        except ValueError:
            return str(self.folder)
