"""Updates: tell the user when a newer Vesper is out, and install it.

The latest release's tag is read from where github.com/<repo>/releases/latest redirects to
(no API quota), at most once a day, and kept in the cache folder. The terminal app shows one
line when a newer version exists. `vesper update` (or /update) installs it the way install.sh
does, with uv. With "auto_update" on (the default) the terminal app installs it when you quit,
so the next start runs the new version. The desktop app downloads and swaps its own build
(apps/desktop/src/updater.ts) and asks the engine here for the latest tag and the setting.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from vesper import __version__, onboarding
from vesper.providers import child_env

REPO = "Kernel-Hunter/vesper"
CHECK_EVERY_S = 24 * 60 * 60
RELEASES_URL = f"https://github.com/{REPO}/releases/latest"


def _parse(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version.lstrip("v").split("-")[0])[:3])


def newer(a: str, b: str) -> bool:
    """True when version `a` comes after version `b` ("v0.44.0" > "0.43.1")."""
    return _parse(a) > _parse(b)


def current() -> str:
    """This build's version; VESPER_VERSION_OVERRIDE pretends to be another (to test updates)."""
    return os.environ.get("VESPER_VERSION_OVERRIDE") or __version__


def checks_off() -> bool:
    if os.environ.get("VESPER_NO_UPDATE_CHECK") or os.environ.get("VESPER_FAKE_LLM"):
        return True
    return onboarding.load_config().get("update_check") is False


def auto_on() -> bool:
    return onboarding.load_config().get("auto_update", True) is not False


def _cache() -> Path:
    from vesper.providers import HOME

    return HOME / "cache" / "update.json"


def latest_tag(timeout: float = 5) -> str | None:
    """The newest release's tag, from the redirect of the releases/latest page."""
    request = urllib.request.Request(RELEASES_URL, method="HEAD", headers={"User-Agent": "vesper"})
    from vesper.webtools import _tls  # certifi's list: the packaged app has no usable system one

    with urllib.request.urlopen(request, timeout=timeout, context=_tls()) as response:  # a fixed https URL
        found = re.search(r"/releases/tag/([^/?#]+)", response.geturl())
    return found.group(1) if found else None


def _read() -> dict:
    try:
        data = json.loads(_cache().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def check(force: bool = False, fetch: bool = True) -> dict | None:
    """{"current", "latest", "available"}, or None when checks are off or nothing is known yet.

    Reads GitHub only when the saved answer is older than a day (or `force`); with fetch=False
    it never touches the network, so the terminal app can call it before showing its prompt.
    """
    if checks_off() and not force:
        return None
    saved = _read()
    tag = saved.get("tag")
    if fetch and (force or time.time() - saved.get("at", 0) > CHECK_EVERY_S):
        try:
            tag = latest_tag() or tag
        except Exception:  # noqa: BLE001, S110 - offline or GitHub down: keep the last answer, try again tomorrow
            pass
        try:
            _cache().parent.mkdir(parents=True, exist_ok=True)
            _cache().write_text(json.dumps({"at": time.time(), "tag": tag}), encoding="utf-8")
        except OSError:
            pass
    if not tag:
        return None
    return {"current": current(), "latest": tag.lstrip("v"), "available": newer(tag, current())}


def _uv() -> str | None:
    home = Path.home()
    for candidate in (shutil.which("uv"), home / ".local" / "bin" / "uv", home / ".cargo" / "bin" / "uv",
                      home / ".local" / "bin" / "uv.exe"):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def install_command(tag: str) -> list[str] | None:
    """The uv command that installs `tag` over this copy, or None when this copy was not
    installed with install.sh / install.ps1 (a source checkout, pip, the desktop app's engine)."""
    uv = _uv()
    if uv is None or getattr(sys, "frozen", False):
        return None
    try:
        tools = subprocess.run([uv, "tool", "dir"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=10, check=True, env=child_env()).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if not tools or Path(sys.prefix).resolve().parent != Path(tools).resolve():
        return None
    return [uv, "tool", "install", "--force", "--python", "3.12",
            f"vesper-agent @ https://github.com/{REPO}/archive/{tag}.tar.gz"]


MANUAL = ("This copy of Vesper was not installed with the install script, so it cannot update itself. "
          "Update it the way you installed it, or run: "
          + (f"irm https://raw.githubusercontent.com/{REPO}/main/install.ps1 | iex" if sys.platform == "win32"
             else f"curl -fsSL https://raw.githubusercontent.com/{REPO}/main/install.sh | bash"))


_helper: subprocess.Popen | None = None  # one install script per run, however many times the update is asked for


def _windows_helper(command: list[str]) -> subprocess.Popen:
    """Windows cannot replace vesper.exe (or the Scripts folder around it) while it runs, and a
    failed attempt leaves the install half deleted. This detached script waits until this process
    and its launcher are gone, then runs uv, trying again while a file is still locked."""
    global _helper
    if _helper is not None:
        return _helper
    cache = _cache().parent
    cache.mkdir(parents=True, exist_ok=True)
    script = cache / "update.cmd"
    log = cache / "update.log"
    lines = [
        "@echo off",
        "chcp 65001 >nul",  # the paths below are UTF-8 (a user folder with non-English letters)
        "setlocal",
        f"set PIDS={os.getpid()} {os.getppid()}",
        "for %%P in (%PIDS%) do call :wait %%P",
        "set N=0",
        ":again",
        f'{subprocess.list2cmdline(command)} >> "{log}" 2>&1',
        "if not errorlevel 1 goto done",
        "set /a N+=1",
        "if %N% lss 30 (ping -n 3 127.0.0.1 >nul & goto again)",
        f'echo Update failed after 30 tries. Run: uv tool install --force --python 3.12 "{command[-1]}" >> "{log}"',
        "exit /b 1",
        ":done",
        f'echo Update finished. >> "{log}"',
        "exit /b 0",
        ":wait",
        'tasklist /FI "PID eq %1" 2>nul | "%SystemRoot%\\System32\\find.exe" "%1" >nul',
        "if errorlevel 1 exit /b 0",
        "ping -n 2 127.0.0.1 >nul",
        "goto wait",
    ]
    script.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    # A hidden console, not DETACHED_PROCESS: without any console `tasklist | find` never ends.
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200) | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    _helper = subprocess.Popen(["cmd.exe", "/d", "/c", str(script)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True, env=child_env())
    return _helper


def install(tag: str) -> tuple[bool, str]:
    """Install `tag`. Returns (ok, message). On Windows the install starts when Vesper closes."""
    command = install_command(tag)
    if command is None:
        return False, MANUAL
    if sys.platform == "win32":
        try:
            _windows_helper(command)
        except OSError as exc:
            return False, f"Could not start the update: {exc}"
        return True, (f"Vesper {tag.lstrip('v')} will install in the background as soon as you close Vesper. "
                      f"Wait a minute, then start vesper again. (Log: {_cache().with_name('update.log')})")
    done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, env=child_env())
    if done.returncode != 0:
        return False, (done.stderr or done.stdout).strip()[-1500:] or "uv failed."
    return True, f"Vesper {tag.lstrip('v')} is installed. Start vesper again to use it."


def install_after_exit(tag: str) -> bool:
    """Start the install in the background as this process ends, so files of the running copy
    are not replaced under it."""
    command = install_command(tag)
    if command is None:
        return False
    import atexit

    def start() -> None:
        try:
            if sys.platform == "win32":
                _windows_helper(command)
                return
            log = _cache().with_name("update.log")
            with open(log, "ab") as out:
                subprocess.Popen(command, stdout=out, stderr=out, stdin=subprocess.DEVNULL, start_new_session=True, env=child_env())
        except OSError:
            pass

    atexit.register(start)
    return True


def command(argv: list[str]) -> int:
    """`vesper update`: install the newest version. `--check` only says whether there is one;
    `--auto on|off` turns installing updates by themselves on or off."""
    import argparse

    ap = argparse.ArgumentParser(prog="vesper update", description="Install the newest Vesper.")
    ap.add_argument("--check", action="store_true", help="only say whether a newer version is out")
    ap.add_argument("--auto", choices=["on", "off"], help="install updates by themselves when you quit vesper")
    args = ap.parse_args(argv)
    if args.auto:
        onboarding.save_config({"auto_update": args.auto == "on"})
        print(f"Automatic updates are {args.auto}.")
        return 0
    info = check(force=True)
    if info is None:
        print("Could not reach GitHub to look for a newer version. Try again later.", file=sys.stderr)
        return 1
    if not info["available"]:
        print(f"Vesper {info['current']} is the newest version.")
        return 0
    if args.check:
        print(f"Vesper {info['latest']} is out (you have {info['current']}). Run: vesper update")
        return 0
    print(f"Installing Vesper {info['latest']}…", flush=True)
    ok, message = install("v" + info["latest"])
    print(message, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1
