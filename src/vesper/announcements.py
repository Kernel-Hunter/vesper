"""Messages from the makers of Vesper to the people who use it.

They live in announcements.json on the main branch of the repository. Every few hours Vesper reads
that file, picks the messages meant for its version and system, and shows each until it is closed:
as a card in the app, as a line when the terminal app starts. Nothing about the user is sent.
Turning the update check off turns this off too. How to write one: docs/announcements.md.

What the file says is text to show, never something to run: control characters are removed, and a
link can only lead to Vesper's own pages on GitHub. A message that is not right is left out.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import sys
import time
import unicodedata
import urllib.request
from datetime import date
from pathlib import Path

from vesper import updates

URL = f"https://raw.githubusercontent.com/{updates.REPO}/main/announcements.json"
PAGES = f"https://github.com/{updates.REPO}/"
CHECK_EVERY_S = 3 * 60 * 60
MAX_BYTES = 64_000
SYSTEMS = ("windows", "macos", "linux")
PLACES = ("app", "terminal")


def system() -> str:
    return {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")


def _store() -> Path:
    from vesper.providers import HOME

    return HOME / "cache" / "announcements.json"


def _load() -> dict:
    try:
        data = json.loads(_store().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    try:
        _store().parent.mkdir(parents=True, exist_ok=True)
        part = _store().with_suffix(".part")
        part.write_text(json.dumps(data), encoding="utf-8")
        os.replace(part, _store())
    except OSError:
        pass


def _download(timeout: float = 5) -> bytes:
    if local := os.environ.get("VESPER_ANNOUNCEMENTS_FILE"):  # to look at a message before it is published
        return Path(local).read_bytes()
    from vesper.webtools import _tls

    request = urllib.request.Request(URL, headers={"User-Agent": "vesper"})
    with urllib.request.urlopen(request, timeout=timeout, context=_tls()) as response:  # a fixed https URL
        return response.read(MAX_BYTES)


def _text(value: object, limit: int) -> str | None:
    """Plain text without control or direction characters, or None when it is not fit to show."""
    if not isinstance(value, str):
        return None
    clean = " ".join("".join(" " if c.isspace() else c for c in value if c.isspace() or unicodedata.category(c)[0] != "C").split())
    return clean if 0 < len(clean) <= limit else None


def _some_of(value: object, allowed: tuple[str, ...]) -> bool:
    return value is None or (isinstance(value, list) and bool(value) and all(v in allowed for v in value))


def read(message: object) -> dict | None:
    """The message with its text cleaned, or None when anything in it is wrong."""
    if not isinstance(message, dict):
        return None
    title, text, key = _text(message.get("title"), 90), _text(message.get("text"), 500), message.get("id")
    if not title or not text or not isinstance(key, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", key):
        return None
    if not _some_of(message.get("systems"), SYSTEMS) or not _some_of(message.get("where"), PLACES):
        return None
    if any(v is not None and not (isinstance(v, str) and re.fullmatch(r"\d+\.\d+\.\d+", v))
           for v in (message.get("from"), message.get("before"))):
        return None
    try:
        date.fromisoformat(message["until"])
    except (KeyError, TypeError, ValueError):
        return None
    url = message.get("url")
    if url is not None and not (isinstance(url, str) and url.startswith(PAGES) and ".." not in url
                                and re.fullmatch(r"[A-Za-z0-9:/._#?=&-]+", url)):
        return None
    return {**message, "title": title, "text": text, "link": _text(message.get("link"), 30) or "Read more"}


def _for_us(message: dict, where: str) -> bool:
    mine = updates.current()
    return (where in (message.get("where") or PLACES) and system() in (message.get("systems") or SYSTEMS)
            and not (message.get("from") and updates.newer(message["from"], mine))
            and (not message.get("before") or updates.newer(message["before"], mine))
            and date.today() <= date.fromisoformat(message["until"]))


def messages(where: str = "app", fetch: bool = True) -> list[dict]:
    """The messages to show now, in the order of the file. With fetch=False only the saved copy is read."""
    if updates.checks_off():
        return []
    saved = _load()
    at = saved.get("at")
    if fetch and not (isinstance(at, (int, float)) and 0 <= time.time() - at < CHECK_EVERY_S):
        try:
            found = json.loads(_download())
            listed = found.get("messages") if isinstance(found, dict) else None
        except (OSError, ValueError, http.client.HTTPException):  # offline or damaged: keep the last answer and ask again later
            listed = None
        saved = {**_load(), "at": time.time()}
        if isinstance(listed, list):
            saved["messages"] = listed
        _save(saved)
    listed, closed = saved.get("messages"), _closed(saved, where)
    good = (read(m) for m in (listed if isinstance(listed, list) else []))
    return [{"id": m["id"], "title": m["title"], "text": m["text"], **({"url": m["url"], "link": m["link"]} if m.get("url") else {})}
            for m in good if m and m["id"] not in closed and _for_us(m, where)]


def _closed(saved: dict, where: str) -> list:
    closed = saved.get("closed")
    found = closed.get(where) if isinstance(closed, dict) else None
    return found if isinstance(found, list) else []


def close(key: str, where: str = "app") -> None:
    """The user has read it: it does not come back there."""
    saved = _load()
    closed = saved.get("closed") if isinstance(saved.get("closed"), dict) else {}
    _save({**saved, "closed": {**closed, where: [*[k for k in _closed(saved, where) if k != key], key][-100:]}})
