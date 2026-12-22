"""A one-time, one-line hint to star the project on GitHub, from the terminal app.

It counts finished interactive sessions in `cache/star.json` (on this computer only, nothing is
sent anywhere). After the fifth one it prints a single dim line as the app closes, and never
again. It stays silent when output is piped, in CI, with the offline demo model, in print and JSON
modes (they never reach the interactive loop), and when VESPER_NO_STAR_HINT is set. The desktop
app has its own card (apps/web/src/packages/ui-layout/StarCard.tsx).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

REPO_URL = "https://github.com/Kernel-Hunter/vesper"
SESSIONS_NEEDED = 5
# Every user-visible string, in one place so a translation can replace them together.
HINT = "Enjoying Vesper? A star on GitHub helps other people find it: " + REPO_URL


def _file() -> Path:
    from vesper.providers import HOME

    return HOME / "cache" / "star.json"


def _quiet() -> bool:
    if os.environ.get("VESPER_NO_STAR_HINT") or os.environ.get("VESPER_FAKE_LLM") or os.environ.get("CI"):
        return True
    return not (sys.stdin and sys.stdin.isatty() and sys.stdout and sys.stdout.isatty())


def _read() -> dict:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def after_session() -> str | None:
    """Call when an interactive session ends. Returns the hint the first time it is due, else None."""
    if _quiet():
        return None
    state = _read()
    if state.get("shown") is True:
        return None
    count = state.get("sessions") if isinstance(state.get("sessions"), int) else 0
    count += 1
    shown = count >= SESSIONS_NEEDED
    try:
        path = _file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"sessions": count, "shown": shown}), encoding="utf-8")
    except OSError:
        return None  # cannot remember it, so never risk repeating it
    return HINT if shown else None
