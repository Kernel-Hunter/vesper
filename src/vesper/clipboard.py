"""Put text on the clipboard from the terminal.

The system's own tool is used where there is one. Without one, as over SSH, the terminal is asked
to do it (the OSC 52 escape sequence, which most terminals know).
"""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys

from vesper.providers import child_env

# PowerShell instead of clip.exe, which garbles anything outside the console's code page.
_WINDOWS = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
            "[Console]::InputEncoding = [Text.UTF8Encoding]::new($false); Set-Clipboard -Value ([Console]::In.ReadToEnd())"]


def _tools() -> list[list[str]]:
    if sys.platform == "darwin":
        return [["pbcopy"]]
    if os.name == "nt":
        return [_WINDOWS]
    wayland, x11 = ["wl-copy"], ["xclip", "-selection", "clipboard"]
    tools = [wayland] if os.environ.get("WAYLAND_DISPLAY") else []
    if os.environ.get("DISPLAY"):
        tools += [x11, ["xsel", "--clipboard", "--input"]]
    return tools


def _to_terminal(sequence: str) -> None:
    sys.stdout.write(sequence)
    sys.stdout.flush()


def copy(text: str, write=_to_terminal) -> bool:
    """Whether `text` was handed over. The terminal gives no answer, so that way counts as done."""
    remote = os.environ.get("SSH_TTY") or os.environ.get("SSH_CONNECTION")  # its clipboard is on the other computer
    for command in [] if remote else _tools():
        if not shutil.which(command[0]):
            continue
        try:
            done = subprocess.run(command, input=text.encode("utf-8"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  timeout=20, check=False, env=child_env(LC_CTYPE="UTF-8"),
                                  **({"creationflags": 0x08000000} if os.name == "nt" else {}))
        except (OSError, subprocess.TimeoutExpired):
            continue
        if done.returncode == 0:
            return True
    write(f"\x1b]52;c;{base64.b64encode(text.encode('utf-8')).decode()}\x07")
    return True
