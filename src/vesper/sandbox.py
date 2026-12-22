"""Run shell commands inside an operating system sandbox.

In `auto-edit` mode a command that no allow rule covers runs in a sandbox instead of asking:
it can read everything but write only in the project folder and the temp folders, and it has
no network except this computer (localhost), so tests and builds work while nothing outside
the project changes. When a command needs more, it fails in the sandbox and the agent can run
it again with `sandbox=false`, which asks the user as before.

macOS uses Seatbelt (`sandbox-exec`, part of the system); Linux uses bubblewrap (`bwrap`) when
it is installed. Elsewhere, or with `"sandbox": false` in config.json, commands ask as before.
"""

from __future__ import annotations

import functools
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SEATBELT = "/usr/bin/sandbox-exec"
# Words in a failed command's output that point at the sandbox, not at the command itself.
DENIED_HINTS = ("operation not permitted", "read-only file system", "permission denied",
                "could not resolve host", "name or service not known", "temporary failure in name resolution",
                "network is unreachable", "couldn't connect to server", "nodename nor servname", "getaddrinfo", "enotfound", "eai_again")


BWRAP = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--unshare-net", "--die-with-parent"]
UBUNTU_FIX = """Allow bubblewrap to make its own namespace, then start Vesper again:
printf 'abi <abi/4.0>,\\ninclude <tunables/global>\\nprofile bwrap /usr/bin/bwrap flags=(unconfined) {\\n  userns,\\n}\\n' | sudo tee /etc/apparmor.d/bwrap
sudo apparmor_parser -r /etc/apparmor.d/bwrap"""


def wanted() -> bool:
    from vesper.onboarding import load_config

    if os.environ.get("VESPER_SANDBOX", "").lower() in ("0", "off", "false", "no"):
        return False
    return load_config().get("sandbox", True) is not False


def enabled() -> bool:
    return wanted() and kind() is not None


def _userns_restricted() -> bool:
    try:
        return Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns").read_text().strip() == "1"
    except OSError:
        return False


def problem() -> tuple[str, str] | None:
    """(why commands are not sandboxed on this computer, what to do), or None when they can be."""
    if not wanted() or kind() is not None:
        return None
    asks = "In auto-edit mode Vesper asks before each command instead."
    if not sys.platform.startswith("linux"):
        return f"There is no command sandbox on this system. {asks}", ""
    if not shutil.which("bwrap"):
        return f"The command sandbox needs bubblewrap, which is not installed. {asks}", "Install the package bubblewrap, for example: sudo apt install bubblewrap"
    if _userns_restricted():
        return f"This system's AppArmor settings block bubblewrap, the command sandbox. {asks}", UBUNTU_FIX
    return f"bubblewrap is installed but blocked here, as in many containers. {asks}", "Allow user namespaces, or run Vesper outside the container."


@functools.lru_cache(maxsize=1)
def kind() -> str | None:
    """"seatbelt", "bubblewrap", or None when this computer has no sandbox Vesper can use."""
    if sys.platform == "darwin" and os.path.exists(SEATBELT):
        return "seatbelt"
    if sys.platform.startswith("linux") and shutil.which("bwrap"):
        try:  # bwrap can be installed but blocked (no user namespaces in some containers)
            ok = subprocess.run([*BWRAP, "true"],
                                capture_output=True, timeout=10, check=False).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            ok = False
        return "bubblewrap" if ok else None
    return None


def writable(root: Path) -> list[str]:
    """Folders a sandboxed command may write: the project and the temp folders."""
    places = {str(Path(root).resolve()), os.path.realpath(tempfile.gettempdir())}
    if sys.platform == "darwin":
        places |= {"/private/tmp", "/private/var/tmp"}
    else:
        places |= {"/tmp", "/var/tmp"}
    return sorted(p for p in places if os.path.isdir(p))


def _key_file() -> str:
    from vesper import providers

    return str(providers.USER_ENV.resolve())


def _own_folder() -> str:
    """Vesper's folder (~/.vesper): keys, hooks that run without a question, saved permissions."""
    from vesper import providers

    return str(providers.HOME.resolve())


def _above(path: str) -> list[str]:
    """The folders above `path`, outermost first. Moving one would move what it holds out of reach of the rules."""
    return [str(p) for p in reversed(Path(path).parents)][1:]


def _inside_own(root: Path) -> str | None:
    """The project when it is one of the copies `/git worktree` keeps in Vesper's folder. Nothing
    else there may be written: plugins bring hooks, which run without a question."""
    project = Path(root).resolve()
    return str(project) if Path(_own_folder(), "worktrees") in project.parents else None


def _links(path: Path) -> list[str]:
    """Every link on the way to `path`, by its real place. Replacing one would lead somewhere else."""
    found: list[str] = []
    here, rest = Path(path.anchor), list(path.parts[1:])
    while rest and len(found) < 40:  # the system's own limit for links that lead to links
        here = here / rest.pop(0)
        if here.is_symlink():
            found.append(str(here))
            target = Path(os.path.normpath(here.parent / os.readlink(here)))
            here, rest = Path(target.anchor), [*target.parts[1:], *rest]
    return found


def _names() -> list[str]:
    """The links that lead to Vesper's folder and key file."""
    from vesper import providers

    return list(dict.fromkeys(_links(providers.HOME.absolute()) + _links(providers.USER_ENV.absolute())))


def _quote(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def seatbelt_profile(root: Path) -> str:
    folders = " ".join(f"(subpath {_quote(p)})" for p in writable(root))
    inside = _inside_own(root)
    fixed = " ".join(f"(literal {_quote(p)})" for p in sorted(
        {q for p in (_own_folder(), _key_file(), *_names()) for q in (p, *_above(p))}))
    return f"""(version 1)
(allow default)
(deny file-write*)
(allow file-write* {folders}
  (literal "/dev/null") (literal "/dev/zero") (literal "/dev/dtracehelper")
  (regex #"^/dev/tty") (regex #"^/dev/fd/") (regex #"^/dev/ptmx$"))
(deny file-write* (subpath {_quote(_own_folder())}))
{f"(allow file-write* (subpath {_quote(inside)}))" if inside else ""}
(deny file-write* {fixed})
(deny file-read* (literal {_quote(_key_file())}))
(deny network*)
(allow network-bind (local ip "*:*"))
(allow network-inbound (local ip "localhost:*"))
(allow network-outbound (remote ip "localhost:*"))
(allow network* (remote unix-socket) (local unix-socket))
"""
# Not `(allow network* (local ip "localhost:*"))`: Seatbelt then lets every outgoing connection through.


def wrap(command: str, root: Path) -> list[str]:
    """The argument list that runs `command` with /bin/sh inside the sandbox."""
    which = kind()
    if which == "seatbelt":
        return [SEATBELT, "-p", seatbelt_profile(root), "/bin/sh", "-c", command]
    if which == "bubblewrap":
        args = list(BWRAP)
        folders = writable(root)
        own = _own_folder()
        if not os.path.isdir(own):
            for folder in folders:
                args += ["--bind", folder, folder]
        else:
            above = [Path(p) for p in sorted({*_above(own), *_above(_key_file())})]

            def open_up(folder: str) -> None:
                nonlocal args
                args += ["--bind", folder, folder]
                for p in above:  # a mount point cannot be moved
                    if Path(folder) in p.parents:
                        args += ["--bind", str(p), str(p)]

            for folder in folders:
                open_up(folder)
            for link in _names():  # a link can only be kept by closing its folder
                holder = os.path.dirname(link)
                args += ["--ro-bind", holder, holder]
                for folder in folders:
                    if Path(holder) in Path(folder).parents:
                        open_up(folder)
            args += ["--ro-bind", own, own]
            if inside := _inside_own(root):
                args += ["--bind", inside, inside]
        if os.path.exists(_key_file()):  # after the binds: one of them may hold it
            args += ["--ro-bind", "/dev/null", _key_file()]
        return args + ["--chdir", str(Path(root).resolve()), "/bin/sh", "-c", command]
    raise RuntimeError("no sandbox on this computer")


def note(code: int | None, output: str) -> str:
    """What to add after a sandboxed command's output, so the agent knows its options."""
    if code in (0, None):
        return ""
    low = output.lower()
    if any(h in low for h in DENIED_HINTS):
        return ("\n[This ran in a sandbox: it can write only in the project and temp folders and has no internet. "
                "If the failure comes from that, run the same command again with sandbox=false; the user will be asked.]")
    return ""
