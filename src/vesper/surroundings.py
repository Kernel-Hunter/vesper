"""What the desktop app shows beside a chat: the folder's git state, its real changes, the instruction
files, notes and tool servers in use, commands that still run, and the branch's pull request."""
from __future__ import annotations

import json
import os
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
MAX_DIFF_FILE = 200_000      # characters of one file's diff
MAX_DIFF_PAGE = 2_000_000    # and of all of them together
MAX_ASKED = 12_000           # characters of a change a model reads to describe it
PR_FRESH_S = 45
TOO_SLOW = "Git could not list the changes of this repository in time."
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


def _start(repo: Path, base: str = "") -> str:
    """What the changes are counted from: the last commit, or where a separate copy left `base`."""
    if gitnet.git(repo, "rev-parse", "-q", "--verify", "HEAD")[0] != 0:
        return EMPTY_TREE  # no commit yet
    code, found = gitnet.git(repo, "merge-base", "HEAD", base) if base else (1, "")
    return found.strip() if code == 0 and found.strip() else "HEAD"


def changes(repo: Path, base: str = "") -> dict:
    """Everything that differs from the last commit, whoever changed it; in a separate copy, from the
    branch it started on. {"files": [{path, status, add, del, committed, secret}], "add", "del", "count", "uncommitted", "failed"}"""
    since = _start(repo, base)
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
    waiting = _uncommitted(repo) if since not in ("HEAD", EMPTY_TREE) else set(files)
    listed = [{**f, "committed": f["path"] not in waiting,
               "secret": f["status"] == "added" and _private(repo / f["path"])} for f in sorted(files.values(), key=lambda f: f["path"].lower())]
    return {"files": listed[:MAX_FILES], "count": len(listed), "add": sum(f["add"] or 0 for f in listed),
            "del": sum(f["del"] or 0 for f in listed), "uncommitted": len(gitnet.dirty(repo)), "failed": failed}


def _patches(repo: Path, wanted: set[str] | None, *what: str) -> dict[str, str] | None:
    """{path: its part of `git diff`} from the first `---` line on; "" for a binary or a change of mode only.
    Only the `wanted` paths, or all of them. None when git could not say."""
    options = ("--no-renames", "--no-ext-diff", "--no-textconv", "--no-color", "--submodule=short", "--src-prefix=a/", "--dst-prefix=b/")
    code, names = gitnet.git(repo, "diff", "--name-only", "-z", *options, *what, "--", raw=True)
    if code != 0:
        return None
    paths = [p for p in names.split("\0") if p and (wanted is None or p in wanted)]
    code, out = gitnet.git(repo, "-c", "core.quotePath=false", "diff", *options, *what, "--", raw=True)
    if code != 0:
        return None
    heads = re.split(r"^diff --git (.*)\n", out, flags=re.M)[1:]
    parts: dict[str, list[str]] = {}
    for head, part in zip(heads[::2], heads[1::2]):
        parts.setdefault(head, []).append(part)
    found = {}
    for n, path in enumerate(paths):
        mine = parts.get(f"a/{path} b/{path}", [])
        if len(mine) == 1:
            part = mine[0]
        elif n < MAX_FILES:  # a name that git quotes, or a file that became a link and has two parts: ask for it alone
            part = gitnet.git(repo, "--literal-pathspecs", "diff", *options, *what, "--", path, raw=True)[1]
        else:
            part = ""
        found[path] = part[at.start():] if (at := re.search(r"^--- ", part, re.M)) else ""
    return found


def diffs(repo: Path, base: str = "") -> dict:
    """Every uncommitted change with its text, for the review pane; in a separate copy, everything since the
    branch it started on. {"files": what `changes` lists, plus "diff" and "binary"; "failed"}"""
    with gitnet.looking(repo):
        seen = changes(repo, base)
        patches = _patches(repo, {f["path"] for f in seen["files"]}, _start(repo, base))
    out, room = [], MAX_DIFF_PAGE
    for f in seen["files"]:
        text = (patches or {}).get(f["path"])
        if text is None:
            text = _new_file(repo / f["path"]) if f["status"] == "added" else ""
        binary = f["add"] is None and not text
        if len(text) > (limit := min(MAX_DIFF_FILE, max(0, room))):
            text = text[:limit] + "\n... (diff cut: the file changed a lot)"
        room -= len(text)
        out.append({**f, "add": f["add"] or 0, "del": f["del"] or 0, "diff": text, "binary": binary})
    return {"files": out, "failed": seen["failed"] or patches is None}


def _new_file(path: Path) -> str:
    """A file git does not know yet, as a diff."""
    if _lines(path) is None:
        return ""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(["--- /dev/null", f"+++ b/{path.name}", f"@@ -0,0 +1,{len(lines)} @@", *("+" + line for line in lines)])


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
    main = default_branch(repo)
    own = gitnet.git(repo, "rev-list", "--count", f"refs/remotes/origin/{main}..HEAD")[1].strip() if main else ""
    return {"repo": str(repo), "branch": branch, "own": int(own) if own.isdigit() else 0,
            "subject": gitnet.git(repo, "log", "-1", "--format=%s")[1].strip() if own not in ("", "0") else "",
            "head": gitnet.git(repo, "rev-parse", "--short", "HEAD")[1].strip() if not branch else "",
            "upstream": bool(both), "ahead": ahead, "behind": behind, "remote": gitnet.git(repo, "remote", "get-url", "origin")[0] == 0,
            "web": web_address(repo), "default_branch": main,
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


def _private(path: Path, text: str | None = None) -> bool:
    """Whether a file holds secrets, going by its name and its content, or by `text` instead of the content."""
    from vesper.workspace import SECRET_NAMES

    if text is None and not path.is_file():
        return False
    if SECRET_NAMES.match(path.name):
        return True  # a key is a key, whatever it is called
    if _EXAMPLE.search(path.name) and not path.name.lower().endswith((".jks", ".kdbx", ".ppk", ".tfvars")):
        return False
    if _PRIVATE.match(path.name):
        return True
    try:
        return bool(_MAYBE.match(path.name) and _KEY_INSIDE.search(path.read_text(encoding="utf-8", errors="replace")[:MAX_READ] if text is None else text))
    except OSError:
        return True


def _uncommitted(repo: Path) -> set[str]:
    """Paths with uncommitted changes, as git writes them."""
    code, out = gitnet.git(repo, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all", raw=True)
    return {entry[3:] for entry in out.split("\0") if len(entry) > 3} if code == 0 else set()


def commit_all(repo: Path, message: str, chosen: list[str] | None = None) -> str:
    """Commits every uncommitted change, or only the `chosen` paths; what else is staged stays staged.
    Returns what happened; ValueError says why it could not."""
    message = message.strip()
    if not message:
        raise ValueError("Write a message for the commit.")
    if why := gitnet.blocked(repo):
        raise ValueError(f"Cannot commit now: {why}.")
    files = gitnet.dirty(repo)
    if not files:
        raise ValueError("There is nothing to commit.")
    if chosen is not None:
        if not chosen:
            raise ValueError("Choose at least one file.")
        if unknown := sorted(set(chosen) - _uncommitted(repo)):
            raise ValueError(f"{unknown[0]} has no change to commit.")
        chosen = list(dict.fromkeys(chosen))
        known = set(gitnet.git(repo, "ls-files", "-z", raw=True)[1].split("\0"))
        new = [p for p in chosen if p not in known and os.path.lexists(repo / p)]
        # `git rm --cached`: committing the path would bring in the file on the disk instead.
        if new and (out := set(gitnet.git(repo, "ls-tree", "-r", "-z", "--name-only", "HEAD", raw=True)[1].split("\0")) & set(new)):
            raise ValueError(f"{min(out)} was taken out of git but is still on your disk. Commit it with git yourself, or commit every file at once.")
        files = [str(repo / p) for p in chosen]
    # Asked of the last commit and not of the index: a file can be staged and still be new to history.
    if private := sorted(p.relative_to(repo).as_posix() for p in map(Path, files) if p.is_relative_to(repo) and _private(p)
                         and gitnet.git(repo, "cat-file", "-e", f"HEAD:{p.relative_to(repo).as_posix()}")[0] != 0):
        raise ValueError(f"{private[0]} looks like it holds secrets and was never committed. Add it to .gitignore, "
                         "or commit it with git yourself if it belongs in the project.")
    # Chosen files go in past the index (`commit` with paths), which only has to know that the new ones exist.
    code, out = gitnet.git(repo, "add", "-A") if chosen is None else gitnet.git(repo, "add", "-N", paths=new) if new else (0, "")
    if code == 0:
        code, out = gitnet.git(repo, "commit", "-q", "-m", message, paths=chosen, timeout=180)  # hooks may take a while
    if code != 0:
        if chosen is not None and new:
            gitnet.git(repo, "reset", "-q", paths=new)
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


def new_branch(repo: Path, name: str) -> str:
    """A new branch from here, with the uncommitted changes. ValueError says why it could not."""
    name = name.strip()
    if not name:
        raise ValueError("Give the branch a name.")
    if gitnet.worktree_of(repo) is not None:  # its branch is how Vesper knows where to merge it
        raise ValueError("This separate copy has a branch of its own already.")
    if name.upper() == "HEAD" or "@{" in name or gitnet.git(repo, "check-ref-format", "--branch", name)[0] != 0:
        raise ValueError(f"git cannot use {name!r} as a branch name. Use letters, digits, - and /.")
    if gitnet.git(repo, "rev-parse", "-q", "--verify", f"refs/heads/{name}")[0] == 0:
        raise ValueError(f"There is already a branch {name}.")
    code, out = gitnet.git(repo, "switch", "-q", "-c", name)
    if code != 0:
        raise ValueError(f"git did not make the branch: {out.splitlines()[-1] if out else 'unknown error'}")
    return f"Now on the new branch {name}."


def default_branch(repo: Path) -> str:
    """The branch pull requests go to; "" when `origin` does not say."""
    code, main = gitnet.git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if code == 0:
        return main.strip().removeprefix("origin/")
    return next((b for b in ("main", "master") if gitnet.git(repo, "rev-parse", "-q", "--verify", f"refs/remotes/origin/{b}")[0] == 0), "")


# ---------------------------------------------------------------- the words of a commit or a pull request
def _for_model(patches: dict[str, str], repo: Path) -> str:
    """The changes as a model reads them: each file gets its share, and files that hold secrets only their name."""
    from vesper.providers import hide_keys

    share = max(300, MAX_ASKED // max(1, len(patches)))
    out = []
    for path, text in patches.items():
        shown = "(not shown: it holds secrets)" if _private(repo / path, text) else "(binary)" if not text else hide_keys(text)
        out.append(f"## {path}\n{shown if len(shown) <= share else shown[:share] + chr(10) + '... (cut)'}")
    text = "\n\n".join(out)
    return text if len(text) <= MAX_ASKED else text[:MAX_ASKED] + "\n... (more files are not shown)"


def _recent_subjects(repo: Path) -> str:
    with gitnet.looking(repo):
        return gitnet.git(repo, "log", "-8", "--no-merges", "--format=- %s")[1][:800]


def for_message(repo: Path, chosen: list[str] | None = None) -> str:
    """What a model reads to write a commit message."""
    seen = diffs(repo)
    if seen["failed"]:
        raise ValueError(TOO_SLOW)
    patches = {f["path"]: f["diff"] for f in seen["files"] if chosen is None or f["path"] in chosen}
    return f"Earlier commit subjects here, for their style:\n{_recent_subjects(repo) or '(none)'}\n\nThe change to describe:\n{_for_model(patches, repo)}"


def for_pull(repo: Path, base: str) -> str:
    """What a model reads to write a pull request: the commits since `base` and what they changed together."""
    start = f"origin/{base}" if gitnet.git(repo, "rev-parse", "-q", "--verify", f"refs/remotes/origin/{base}")[0] == 0 else base
    with gitnet.looking(repo):
        commits = gitnet.git(repo, "log", "--reverse", "--no-merges", "--format=- %B", f"{start}..HEAD")[1][:4000]
        patches = _patches(repo, None, f"{start}...HEAD")
    if patches is None:
        raise ValueError(TOO_SLOW)
    return f"The commits:\n{commits}\n\nWhat they change together:\n{_for_model(patches, repo)}"


_CREDIT = re.compile(r"(?i)^\W*(co-authored-by|signed-off-by|assisted-by|generated (with|by)|created (with|by))\b.*$")


def clean_message(said: str) -> tuple[str, str]:
    """(title, body) from a model's reply, without fences, labels, quotes or a line that credits a tool."""
    text = re.sub(r"(?s)<think>.*?</think>", "", said).strip()
    text = re.sub(r"^```\w*\n(.*?)\n?```$", r"\1", text, flags=re.S).strip()
    lines = [line.rstrip() for line in text.splitlines() if not _CREDIT.match(line)]
    first = next((i for i, line in enumerate(lines) if line.strip()), None)
    if first is None:
        return "", ""
    label = r"(?i)^\W*(title|subject|body|description|message)\W*:\W*"
    title = re.sub(label, "", lines[first]).strip().strip("\"'`*").strip().lstrip("# ")
    body = "\n".join(lines[first + 1:]).strip()
    body = re.sub(label.replace("\\W*:\\W*", "[ *]*:[ *]*\\n?"), "", body).strip()
    return title[:200], body


# ---------------------------------------------------------------- the pull request of the branch
def open_pull(repo: Path, title: str, body: str, draft: bool) -> dict:
    """Pushes the branch and opens its pull request with GitHub's `gh`. {"message", "url"}; ValueError says why not."""
    branch, base = gitnet.git(repo, "branch", "--show-current")[1].strip(), default_branch(repo)
    if not web_address(repo):
        raise ValueError("This repository has no address on GitHub.")
    if not branch or branch == base:
        raise ValueError("A pull request needs its own branch. Make a new branch first.")
    if not base or gitnet.git(repo, "rev-list", "--count", f"origin/{base}..HEAD")[1].strip() == "0":
        raise ValueError(f"This branch has no commit that {base or 'the main branch'} does not have. Commit first.")
    title = " ".join(title.split())
    if not title:
        raise ValueError("Give the pull request a title.")
    code, ahead = gitnet.git(repo, "rev-list", "--count", f"refs/remotes/origin/{branch}..HEAD")  # it may track another remote
    if code != 0 or ahead.strip() != "0":
        push(repo)
    command = ["gh", "pr", "create", "--head", branch, "--base", base, "--title", title, "--body-file", "-", *(["--draft"] if draft else [])]
    try:
        done = subprocess.run(command, cwd=repo, input=body, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=60, env=child_env(GH_PROMPT_DISABLED="1"))
    except FileNotFoundError:
        raise ValueError("The branch is pushed. Opening the pull request from here needs GitHub's program gh: https://cli.github.com") from None
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"The branch is pushed, but gh did not finish: {exc}") from None
    _pulls.clear()
    if done.returncode != 0:
        why = next((line.strip() for line in done.stderr.splitlines() if line.strip()), "unknown error")
        raise ValueError(f"The branch is pushed, but GitHub did not open the pull request: {why}")
    found = re.search(r"https://\S+/pull/\d+", done.stdout)
    return {"message": f"Opened {'a draft of ' if draft else ''}the pull request.", "url": found[0] if found else ""}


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
