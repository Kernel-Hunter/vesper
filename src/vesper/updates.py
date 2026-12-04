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
    with urllib.request.urlopen(request, timeout=timeout) as response:  # a fixed https URL
        found = re.search(r"/releases/tag/([^/?#]+)", response.geturl())
    return found.group(1) if found else None


def _read() -> dict:
    try:
        data = json.loads(_cache().read_text())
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
            _cache().write_text(json.dumps({"at": time.time(), "tag": tag}))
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
        tools = subprocess.run([uv, "tool", "dir"], capture_output=True, text=True, timeout=10, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if not tools or Path(sys.prefix).resolve().parent != Path(tools).resolve():
        return None
    return [uv, "tool", "install", "--force", "--python", "3.12",
            f"vesper-agent @ https://github.com/{REPO}/archive/{tag}.tar.gz"]


MANUAL = ("This copy of Vesper was not installed with the install script, so it cannot update itself. "
          "Update it the way you installed it, or run: curl -fsSL "
          f"https://raw.githubusercontent.com/{REPO}/main/install.sh | bash")


def install(tag: str) -> tuple[bool, str]:
    """Install `tag` now. Returns (ok, message)."""
    command = install_command(tag)
    if command is None:
        return False, MANUAL
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        return False, (done.stderr or done.stdout).strip()[-1500:] or "uv failed."
    return True, f"Vesper {tag.lstrip('v')} is installed. Start vesper again to use it."


def install_after_exit(tag: str) -> bool:
    """Start the install in the background as this process ends, so files of the running copy
    are not replaced under it. Not on Windows, where the running vesper.exe cannot be replaced."""
    command = install_command(tag)
    if command is None or sys.platform == "win32":
        return False
    import atexit

    def start() -> None:
        log = _cache().with_name("update.log")
        with open(log, "ab") as out:
            subprocess.Popen(command, stdout=out, stderr=out, stdin=subprocess.DEVNULL, start_new_session=True)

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
