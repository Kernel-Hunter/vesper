"""What the desktop app shows beside a chat: the folder's git state, its real changes, the instruction
files, notes and tool servers in use, commands that still run, and the branch's pull request."""
from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from pathlib import Path

from vesper import gitnet
from vesper.providers import child_env

MAX_FILES = 300              # listed; the totals count them all
MAX_READ = 1_000_000         # bytes of a new file whose lines are counted
MAX_NEW = 500                # new files whose lines are counted
PR_FRESH_S = 45
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def _lines(path: Path) -> int | None:
    """Lines of a new file; None for a binary, a huge one, or one that cannot be read."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_READ:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    return None if b"\0" in data[:8000] else data.count(b"\n") + (bool(data) and not data.endswith(b"\n"))


def changes(repo: Path, base: str = "") -> dict:
    """Everything that differs from the last commit, whoever changed it; in a separate copy, from the
    branch it started on. {"files": [{path, status, add, del}], "add", "del", "count", "uncommitted", "failed"}"""
    since = "HEAD"
    if base:
        code, found = gitnet.git(repo, "merge-base", "HEAD", base)
        since = found.strip() if code == 0 and found.strip() else since
    if gitnet.git(repo, "rev-parse", "-q", "--verify", "HEAD")[0] != 0:
        since = EMPTY_TREE  # no commit yet
    options = ("--no-renames", "--no-ext-diff", "--no-textconv", "-z", since, "--")
    files: dict[str, dict] = {}
    code, out = gitnet.git(repo, "diff", "--name-status", *options, raw=True)
    failed = code != 0
    parts = out.split("\0") if code == 0 else []
    for status, path in zip(parts[::2], parts[1::2]):
        files[path] = {"path": path, "status": {"A": "added", "D": "deleted"}.get(status[:1], "modified"), "add": None, "del": None}
    code, out = gitnet.git(repo, "diff", "--numstat", *options, raw=True)
    failed = failed or code != 0
    for row in out.split("\0") if code == 0 else []:
        add, _, rest = row.partition("\t")
        gone, _, path = rest.partition("\t")
        if path in files and add.isdigit() and gone.isdigit():
            files[path] |= {"add": int(add), "del": int(gone)}
    # Without a lock on the index, diff also lists a file written again with its old content (undo does that).
    # It is a change only if status, which compares the content, says so, or a commit since the start has it.
    code, out = gitnet.git(repo, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=no", raw=True)
    if code == 0 and since != EMPTY_TREE:
        real = {entry[3:] for entry in out.split("\0")}
        if since != "HEAD":
            code, out = gitnet.git(repo, "diff", "--name-only", "--no-renames", "-z", since, "HEAD", "--", raw=True)
            real |= set(out.split("\0")) if code == 0 else set(files)
        files = {path: f for path, f in files.items() if f["status"] != "modified" or path in real}
    code, out = gitnet.git(repo, "ls-files", "--others", "--exclude-standard", "-z", raw=True)
    failed = failed or code != 0  # a very big or a damaged repository: say so instead of "nothing changed"
    for n, path in enumerate(p for p in (out.split("\0") if code == 0 else []) if p):
        count = _lines(repo / path) if n < MAX_NEW else None
        files[path] = {"path": path, "status": "added", "add": count, "del": 0 if count is not None else None}
    listed = sorted(files.values(), key=lambda f: f["path"].lower())
    return {"files": listed[:MAX_FILES], "count": len(listed), "add": sum(f["add"] or 0 for f in listed),
            "del": sum(f["del"] or 0 for f in listed), "uncommitted": len(gitnet.dirty(repo)), "failed": failed}


def web_address(repo: Path) -> str:
    """https address of the repository `origin` points to; "" when it is not on a web host."""
    code, url = gitnet.git(repo, "remote", "get-url", "origin")
    found = code == 0 and re.fullmatch(r"(?:https?://(?:[^@/\s]+@)?|ssh://(?:[^@/\s]+@)?|[\w.-]+@)([\w.-]+)(?::\d+)?[:/]([\w./~-]+?)(?:\.git)?/?", url.strip())
    return f"https://{found[1]}/{found[2]}" if found else ""


def git_state(root: Path) -> dict:
    with gitnet.looking(root):
        return _git_state(root)


def _git_state(root: Path) -> dict:
    repo = gitnet.repo_root(root) if root.is_dir() else None
    if repo is None:
        return {"repo": None}
    tree = gitnet.worktree_of(root)
    branch = gitnet.git(repo, "branch", "--show-current")[1].strip()
    code, counts = gitnet.git(repo, "rev-list", "--left-right", "--count", "HEAD...@{upstream}")
    both = counts.split() if code == 0 else []
    ahead, behind = (int(both[0]), int(both[1])) if len(both) == 2 and all(n.isdigit() for n in both) else (0, 0)
    code, main = gitnet.git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    return {"repo": str(repo), "branch": branch, "head": gitnet.git(repo, "rev-parse", "--short", "HEAD")[1].strip() if not branch else "",
            "upstream": bool(both), "ahead": ahead, "behind": behind, "remote": gitnet.git(repo, "remote", "get-url", "origin")[0] == 0,
            "web": web_address(repo), "default_branch": main.strip().removeprefix("origin/") if code == 0 else "",
            "auto": gitnet.enabled(root), "blocked": gitnet.blocked(repo), "changes": changes(repo, tree["base"] if tree else ""),
            "worktree": None if tree is None else {"branch": tree["branch"], "base": tree["base"], "main": str(tree["main"]),
                                                   "lost": list(gitnet.discard_counts(tree))}}


def describe(root: Path) -> dict:
    from vesper import instructions, mcp, memory

    try:
        servers = [{"name": s["name"], "status": s["status"]} for s in mcp.status(root)]
    except Exception:  # noqa: BLE001 - a broken server list has its own page in Settings
        servers = []
    return {"folder": str(root), "exists": root.is_dir(), "instructions": instructions.files(root),
            "notes": [{"scope": scope, "text": text} for scope, text in memory.listing(root)], "servers": servers, "git": git_state(root)}


def running(workspace) -> list[dict]:
    """The chat's commands that go on in the background."""
    return [{"number": j.number, "command": j.command, "seconds": int(time.monotonic() - j.started)}
            for j in list(workspace.jobs.values()) if j.running]


# ---------------------------------------------------------------- commit and push
_PRIVATE = re.compile(r"(?i)^(\.env(\..+)?|.+\.env|\.git-credentials|\.pypirc|\.htpasswd|(client_)?secrets?\.(json|ya?ml|toml|txt)"
                      r"|credentials(\.(json|ya?ml|toml|ini|txt|csv|xml|enc))?|(.*[-_.])?service[-_]?account.*\.json|.+\.(jks|kdbx|ppk|tfvars))$")
_EXAMPLE = re.compile(r"(?i)(^|[-_.])(example|sample|template|dist|default)s?([-_.]|$)")
_MAYBE = re.compile(r"(?i)^(\.npmrc|\.yarnrc(\.yml)?|\.envrc|pip\.conf|nuget\.config|settings\.xml)$")  # only with a key inside
_KEY_INSIDE = re.compile(r"(?i)(auth|token|secret|passw(or)?d|api_?key)\w*[\"']?\s*[=:>]\s*[\"']?(?![\s\"'$%<{])[^\s\"'$<]{8,}")


def _private(path: Path) -> bool:
    from vesper.workspace import SECRET_NAMES

    if not path.is_file():
        return False
    if SECRET_NAMES.match(path.name):
        return True  # a key is a key, whatever it is called
    if _EXAMPLE.search(path.name) and not path.name.lower().endswith((".jks", ".kdbx", ".ppk", ".tfvars")):
        return False
    if _PRIVATE.match(path.name):
        return True
    try:
        return bool(_MAYBE.match(path.name) and _KEY_INSIDE.search(path.read_text(encoding="utf-8", errors="replace")[:MAX_READ]))
    except OSError:
        return True


def commit_all(repo: Path, message: str) -> str:
    """Commits every uncommitted change. Returns what happened; ValueError says why it could not."""
    message = message.strip()
    if not message:
        raise ValueError("Write a message for the commit.")
    if why := gitnet.blocked(repo):
        raise ValueError(f"Cannot commit now: {why}.")
    files = gitnet.dirty(repo)
    if not files:
        raise ValueError("There is nothing to commit.")
    # Asked of the last commit and not of the index: a file can be staged and still be new to history.
    if private := sorted(p.relative_to(repo).as_posix() for p in map(Path, files) if p.is_relative_to(repo) and _private(p)
                         and gitnet.git(repo, "cat-file", "-e", f"HEAD:{p.relative_to(repo).as_posix()}")[0] != 0):
        raise ValueError(f"{private[0]} looks like it holds secrets and was never committed. Add it to .gitignore, "
                         "or commit it with git yourself if it belongs in the project.")
    code, out = gitnet.git(repo, "add", "-A")
    if code == 0:
        code, out = gitnet.git(repo, "commit", "-q", "-m", message, timeout=180)  # hooks may take a while
    if code != 0:
        raise ValueError(f"git did not commit: {out.splitlines()[-1] if out else 'unknown error'}")
    return f"Committed {len(files)} file{'s' if len(files) != 1 else ''} as {gitnet.git(repo, 'rev-parse', '--short', 'HEAD')[1].strip()}."


def push(repo: Path) -> str:
    branch = gitnet.git(repo, "branch", "--show-current")[1].strip()
    if not branch:
        raise ValueError("No branch is checked out, so there is nothing to push.")
    try:
        done = subprocess.run(["git", "push", "-u", "origin", f"refs/heads/{branch}:refs/heads/{branch}"], cwd=repo, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=180, stdin=subprocess.DEVNULL, env=child_env(GIT_TERMINAL_PROMPT="0"))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"git push did not finish: {exc}") from None
    if done.returncode != 0:
        told = [line for line in done.stderr.splitlines() if re.search(r"rejected|denied|error|fatal|could not", line, re.I)]
        raise ValueError(f"git did not push: {(told or done.stderr.splitlines() or ['unknown error'])[0].strip()}")
    _pulls.clear()
    return f"Pushed {branch} to origin."


# ---------------------------------------------------------------- the pull request of the branch
_pulls: dict[tuple[str, str], tuple[float, dict]] = {}
_lock = threading.Lock()


def pull_request(root: Path) -> dict:
    """{"pull": {number, title, url, state, checks: {pass, fail, pending}} or None}. Needs GitHub's `gh`."""
    with gitnet.looking(root):
        repo = gitnet.repo_root(root) if root.is_dir() else None
        branch = gitnet.git(repo, "branch", "--show-current")[1].strip() if repo else ""
    if not branch or not web_address(repo):
        return {"pull": None}
    key = (str(repo), branch)
    with _lock:
        if key in _pulls and time.time() - _pulls[key][0] < PR_FRESH_S:
            return _pulls[key][1]
    found = {"pull": None}
    try:
        done = subprocess.run(["gh", "pr", "view", branch, "--json", "number,title,url,state,isDraft,statusCheckRollup"], cwd=repo, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=20, stdin=subprocess.DEVNULL, env=child_env(GH_PROMPT_DISABLED="1"))
        if done.returncode == 0:
            found = {"pull": _pull(json.loads(done.stdout))}
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        pass  # no gh, not signed in, no network: the panel just has no pull request
    with _lock:
        _pulls[key] = (time.time(), found)
    return found


def _pull(data: dict) -> dict:
    checks = {"pass": 0, "fail": 0, "pending": 0}
    for c in data.get("statusCheckRollup") or []:
        state = str(c.get("conclusion") or c.get("state") or "").upper()
        if state in ("SUCCESS",):
            checks["pass"] += 1
        elif state in ("FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE"):
            checks["fail"] += 1
        elif state not in ("SKIPPED", "NEUTRAL", "STALE"):
            checks["pending"] += 1
    url = str(data["url"])
    return {"number": int(data["number"]), "title": str(data["title"]), "url": url if url.startswith("https://") else "",
            "state": "draft" if data.get("isDraft") and data["state"] == "OPEN" else str(data["state"]).lower(), "checks": checks}
