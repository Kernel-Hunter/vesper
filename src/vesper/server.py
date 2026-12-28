"""Vesper local API, behind the desktop window.

Binds to 127.0.0.1 only and requires a per-launch token on every /api call, so
other websites and other users on the machine cannot drive it. On top of that:
the Host header must name this server (DNS rebinding), cross-origin writes are
refused, every response carries strict security headers, and all input is
validated and size-capped.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import traceback
from collections import OrderedDict, deque
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders

from vesper import __version__
from vesper import localserver
from vesper import providers as prov

if getattr(sys, "frozen", False):
    BUNDLE = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    WEB_DIR = BUNDLE / "vesper" / "web"
else:
    WEB_DIR = Path(__file__).parent / "web"

CONFIG = prov.HOME / "config.json"
MAX_JSON_BYTES = 256 * 1024
MAX_QUESTION_CHARS = 100_000
MAX_CHAT_BYTES = 48 * 1024 * 1024  # a question with pasted images
MAX_AUDIO_BYTES = 8 * 1024 * 1024
MAX_ATTACHMENTS = 20
STOP_GRACE_S = 1.5  # after Stop, how long the answer may take to finish cleanly before it is cut
STOP_WAIT_S = 95  # how long a new message waits for a stopped answer's model call to return: a silent one ends after providers.SILENCE_S
WRITE_WAIT_S = 120  # how long a commit message may take; the user is looking at the form and can write it
WRITE_WAIT_LOCAL_S = 300  # a local model may have to load first
MAX_MODEL_LEN = 200
MAX_KEY_LEN = 500
AGENT_MODES = ("ask", "auto-edit", "yolo", "plan")
MAX_SESSIONS = 30
APPROVAL_TIMEOUT_S = 24 * 3600  # a question waits until the user is back
NOTICE_WAIT_S = 1.0     # an answer is news when nothing follows it in its chat for this long (a queued message goes first)
PING_S = 10             # a silent stream says something this often: only then does the server notice that a window is gone
MAX_KEPT_OUTPUT = 1000  # lines of command output kept for a window that opens during the answer
MAX_HISTORY_TURNS = 40
CHAT_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SESSION_ID = re.compile(r"^[0-9a-f]{4,32}$")  # an id from the session database, or its first characters
LAB_ID = re.compile(r"^[a-z0-9_-]{1,32}$")  # a bundled lab folder name

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
}

DEFAULTS = {
    "provider": "ollama",
    "model": "",
    "workspace": "",
    "agent_mode": "ask",
    "thinking": "off",
    "small_provider": "",
    "small_model": "",
    "compact_at": 0,  # total tokens at which older turns are summarized; 0: when the model's window asks for it
}


OBSOLETE_SETTINGS = ("embeddings", "embed_model", "chunk_size", "chunk_overlap", "k", "mode", "check")


def friendly_error(exc: Exception, provider: str) -> str:
    """A short message for an error from `provider`'s model."""
    from langgraph.errors import GraphRecursionError

    if isinstance(exc, GraphRecursionError):
        return ("The agent reached its step limit before finishing. Review what it has already done, "
                "then ask it to continue; if it repeated the same actions, narrow the task instead.")
    text = f"{type(exc).__name__}: {exc}"
    low = text.lower()
    p = prov.PROVIDERS.get(provider)
    label, local = (p.label, p.local) if p else (provider or "The provider", False)
    from vesper import fallback

    if fallback.too_long(exc):
        return ("This conversation is longer than the model can hold. Start a new chat, "
                "or use /compact to summarize this one.")
    if re.search(r"\b401\b", text) or "authentication" in low or "invalid x-api-key" in low or "incorrect api key" in low:
        if p is not None and p.key_env and not p.local and not prov._key(p):
            return f"Add your {label} API key first. Open Settings and paste a valid key."
        return f"{label} rejected the API key. Open Settings and paste a valid key."
    if "connection" in low and local:
        return f"Cannot reach {label}. Start it first (for Ollama: open the Ollama app or run `ollama serve`)."
    if re.search(r"\b404\b", text) and "model" in low:
        return f"{label} does not know this model. Pick another one in the model menu."
    if re.search(r"\b429\b", text) or "rate limit" in low or "quota" in low:
        return f"{label} says you hit a rate limit or ran out of credit."
    return text[:400]


# ----- input validation -----

def _bad(message: str):
    raise HTTPException(400, message)


def _text_field(name: str, value, max_len: int) -> str:
    if not isinstance(value, str):
        _bad(f"{name} must be text.")
    if len(value) > max_len:
        _bad(f"{name} must be at most {max_len} characters.")
    if "\n" in value or "\r" in value or "\x00" in value:
        _bad(f"{name} must be a single line.")
    return value.strip()


def _url_field(name: str, value) -> str:
    value = _text_field(name, value, MAX_KEY_LEN)
    if value:
        try:
            u = urlparse(value)
            u.port  # noqa: B018 - a port that is not a number raises here
        except ValueError:
            _bad(f"{name} must be empty or an http(s):// URL.")
        if u.scheme not in ("http", "https") or not u.hostname:
            _bad(f"{name} must be empty or an http(s):// URL.")
        if u.username or u.password:
            _bad(f"{name} must not contain a user name or password. Put the key in the key field.")
        if u.hostname.startswith("169.254.") or u.hostname in ("metadata.google.internal",):
            _bad(f"{name} points at a cloud metadata address.")
    return value


def _check_field(name: str, value) -> object:
    """Validates one setting. Raises HTTPException(400) with a readable message."""
    if name == "provider":
        if not isinstance(value, str) or value not in prov.PROVIDERS:
            _bad(f"Unknown provider {str(value)[:50]!r}.")
        return value
    if name in ("model", "small_model"):
        return _text_field(name, value, MAX_MODEL_LEN)
    if name == "small_provider":
        if not isinstance(value, str) or value not in ("", *prov.PROVIDERS):
            _bad(f"Unknown provider {str(value)[:50]!r}.")
        return value
    if name == "agent_mode":
        if value not in AGENT_MODES:
            _bad("agent_mode must be ask, auto-edit, yolo or plan.")
        return value
    if name == "compact_at":
        if type(value) is not int or not (value == 0 or 1_000 <= value <= 100_000_000):
            _bad("compact_at must be 0 or a number of tokens from 1000.")
        return value
    if name == "thinking":
        if value not in prov.THINKING:
            _bad("thinking must be off, low, medium or high.")
        return value
    if name == "workspace":
        value = _text_field(name, value, 4096)
        if not value:
            return ""
        folder = Path(os.path.expanduser(value))
        if not folder.is_absolute():
            _bad("The folder must be a full path.")
        try:
            folder = folder.resolve()
        except OSError:
            _bad("That folder cannot be opened.")
        if not folder.is_dir():
            _bad("That folder does not exist.")
        return str(folder)
    raise KeyError(name)


def validate_settings(values, current: dict) -> tuple[dict, dict, str | None]:
    """Checks a /api/settings body. Returns (new settings, {env var: key}, custom base URL or None).

    Unknown fields are ignored. Raises HTTPException(400) on the first bad value.
    """
    if not isinstance(values, dict):
        _bad("Settings must be a JSON object.")
    new = dict(current)
    for name, value in values.items():
        if name in DEFAULTS:
            new[name] = _check_field(name, value)

    env: dict[str, str] = {}
    keys = values.get("keys")
    if keys is not None:
        if not isinstance(keys, dict):
            _bad("keys must be an object of provider id to key.")
        for pid, key in keys.items():
            p = prov.PROVIDERS.get(pid)
            if not p or not p.key_env or key is None:
                continue  # unknown providers are ignored
            env[p.key_env] = _text_field(f"The {p.label} key", key, MAX_KEY_LEN)
    extra = values.get("extra_keys")  # {provider: [key2, key3, ...]}: rotated when one hits a limit
    if extra is not None:
        if not isinstance(extra, dict):
            _bad("extra_keys must be an object of provider id to a list of keys.")
        for pid, more in extra.items():
            p = prov.PROVIDERS.get(pid)
            if not p or not p.key_env:
                continue
            if not isinstance(more, list) or len(more) > prov.MAX_KEYS - 1:
                _bad(f"Send at most {prov.MAX_KEYS - 1} extra keys per provider, as a list.")
            more = [_text_field(f"The {p.label} key", k, MAX_KEY_LEN) for k in more if isinstance(k, str) and k.strip()]
            for i in range(2, prov.MAX_KEYS + 1):
                env[f"{p.key_env}_{i}"] = more[i - 2] if i - 2 < len(more) else ""

    custom_url = values.get("custom_base_url")
    if custom_url is not None:
        custom_url = _url_field("custom_base_url", custom_url)
    return new, env, custom_url


def _load_saved_settings() -> dict:
    """config.json, keeping only values that still pass validation."""
    settings = dict(DEFAULTS)
    try:
        saved = json.loads(CONFIG.read_text(encoding="utf-8-sig")) if CONFIG.exists() else {}
    except (OSError, ValueError):
        saved = {}
    if isinstance(saved, dict):
        for name, value in saved.items():
            if name in DEFAULTS:
                try:
                    settings[name] = _check_field(name, value)
                except HTTPException:
                    pass
    return settings


async def read_capped(request: Request, limit: int) -> bytes:
    """The request body, or HTTPException(413) once it grows past `limit` bytes."""
    size = f"{limit // (1024 * 1024)} MB" if limit >= 1024 * 1024 else f"{limit // 1024} KB"
    too_big = HTTPException(413, f"The request is larger than {size}.")
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > limit:
        raise too_big
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > limit:
            raise too_big
    return bytes(data)


class GuardMiddleware:
    """Pure ASGI (so streaming is untouched).

    - Host must be one of `allowed_hosts` (blocks DNS rebinding). None skips this check.
    - Methods other than GET/HEAD with an Origin header must come from this server's origin.
    - Adds SECURITY_HEADERS to every response, including errors.
    """

    def __init__(self, app, allowed_hosts=None):
        self.app = app
        self.hosts = None if allowed_hosts is None else {h.lower() for h in allowed_hosts}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_secure(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for k, v in SECURITY_HEADERS.items():
                    headers[k] = v
            await send(message)

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        host = headers.get("host", "").lower()
        if self.hosts is not None and host not in self.hosts:
            return await JSONResponse({"detail": "bad host"}, 403)(scope, receive, send_secure)
        origin = headers.get("origin")
        if scope["method"] not in ("GET", "HEAD") and origin is not None:
            allowed = {f"http://{h}" for h in (self.hosts if self.hosts is not None else {host})}
            if origin.lower() not in allowed:
                return await JSONResponse({"detail": "bad origin"}, 403)(scope, receive, send_secure)
        await self.app(scope, receive, send_secure)


class Turn:
    """One running answer and everything it said. It belongs to the engine, not to the window that asked: windows read it,
    from the start, as often as they like, and one that goes away takes nothing with it."""

    def __init__(self, question: str):
        self.question, self.id = question, ""
        self.attachments: list[str] = []
        self.asking: dict[str, str] = {}  # what the user has not answered yet: id, and what it is about
        self.done = False
        self._events: list[tuple[str, dict] | None] = []
        self._output: deque[int] = deque()
        self._news = threading.Condition()

    def put(self, item: tuple[str, dict]) -> None:
        with self._news:
            if self.done:
                return
            if item[0] == "turn" and not self.id:
                self.id = item[1]["id"]
            if item[0] == "output":
                self._output.append(len(self._events))
                if len(self._output) > MAX_KEPT_OUTPUT:
                    self._events[self._output.popleft()] = None
            self._events.append(item)
            self._news.notify_all()

    def finish(self) -> None:
        with self._news:
            self.done = True
            self._news.notify_all()

    def last_words(self) -> tuple[bool, str]:
        """(True, the end of the answer), or (False, what went wrong)."""
        with self._news:
            events = list(self._joined(self._events))
        error = next((d["message"] for e, d in events if e == "error"), None)
        return error is None, error or next((d["text"] for e, d in reversed(events) if e == "token"), "")

    def read(self, live: bool = False):
        """Every event until the answer ends. `live` marks where the past ends and the present begins."""
        at = 0
        while True:
            with self._news:
                if at >= len(self._events) and not self.done:
                    self._news.wait(PING_S)
                fresh, at, done = self._events[at:], len(self._events), self.done
            yield from self._joined(fresh)
            if live:
                live = False
                yield "live", {}
            elif not fresh and not done:
                yield "ping", {}
            if done:
                return

    @staticmethod
    def _joined(items: list):
        """Pieces of one text that follow each other become one piece."""
        name, text = "", []
        for item in items:
            if item is None:
                continue
            if item[0] != name and text:
                yield name, {"text": "".join(text)}
                text = []
            name = item[0]
            if name in ("token", "reasoning"):
                text.append(item[1]["text"])
            else:
                yield item
        if text:
            yield name, {"text": "".join(text)}


def notice_line(text: str) -> str:
    """`text` as one short line without Markdown marks, for a system notification."""
    text = " ".join(re.sub(r"(?m)^#+ |\*\*|`", "", str(text)[:2000]).split())
    return text if len(text) <= 160 else text[:159] + "…"


def notice_text(action: dict) -> str:
    """What a chat waits for, in words."""
    kind = action["kind"]
    if kind == "question":
        return notice_line(f"Asks: {action.get('question', '')}")
    what = {"run": f"run {action.get('command')}", "edit": f"change {action.get('path')}", "web": f"open {action.get('url')}",
            "mcp": f"use {action.get('mcp_tool')} of {action.get('server')}"}.get(kind, "go on")
    return notice_line(f"Needs your OK to {what}")


class Engine:
    """Holds the settings, the model and the open chats."""

    def __init__(self):
        prov.HOME.mkdir(parents=True, exist_ok=True)
        try:
            prov.HOME.chmod(0o700)
        except OSError:  # Windows ignores POSIX modes
            pass
        self.settings = _load_saved_settings()
        try:
            self._config_mtime = CONFIG.stat().st_mtime_ns
        except OSError:
            self._config_mtime = None
        self._llm = None
        self._llm_key = None
        self._sessions: OrderedDict[str, dict] = OrderedDict()
        self._sessions_lock = threading.RLock()
        self._approvals: dict[str, dict] = {}
        self._starting: dict[str, threading.Event] = {}  # chats whose model is not ready yet; set by Stop
        self._history_db = None
        self._history_lock = threading.Lock()
        self._news = threading.Condition()  # guards what follows
        self._news_count = 0
        self._finished: deque[dict] = deque(maxlen=20)
        self._finished_count = 0
        self._closing = False

    def history_db(self):
        """The SQLite session store shared with the terminal app; None if it cannot be opened."""
        with self._history_lock:  # the page asks several things at once on start: open the database once
            if self._history_db is None:
                from vesper.store import Store

                try:
                    self._history_db = Store()
                except sqlite3.OperationalError:  # busy (the terminal app holds it): try again on the next request
                    traceback.print_exc()
                except Exception:  # noqa: BLE001 - the app works without saved history
                    traceback.print_exc()
                    self._history_db = False
        return self._history_db or None

    # ----- settings -----
    def sync_settings(self) -> None:
        """Re-read config.json when another Vesper process (the terminal app) changed it."""
        try:
            mtime = CONFIG.stat().st_mtime_ns
        except OSError:
            mtime = None
        if mtime != self._config_mtime:
            fresh = _load_saved_settings()
            if fresh != self.settings:
                self.settings, self._llm = fresh, None
                self._switch_server()
            self._config_mtime = mtime

    def save(self, changed: dict | None = None):
        """Write `changed` (default: every setting) into config.json, keeping what else is there:
        the terminal app keeps its own values in the same file."""
        try:
            current = json.loads(CONFIG.read_text(encoding="utf-8-sig")) if CONFIG.exists() else {}
        except (OSError, ValueError):
            current = {}
        if not isinstance(current, dict):
            current = {}
        for name in OBSOLETE_SETTINGS:  # left by older versions
            current.pop(name, None)
        tmp = CONFIG.with_name(f"config.json.{secrets.token_hex(4)}.tmp")
        tmp.write_text(json.dumps({**current, **(self.settings if changed is None else changed)}, indent=2), encoding="utf-8")
        os.replace(tmp, CONFIG)
        try:
            self._config_mtime = CONFIG.stat().st_mtime_ns
        except OSError:
            pass

    def update(self, values: dict) -> None:
        """Apply new settings; keys go to the .env file the terminal app reads too."""
        self.sync_settings()
        new, env, custom_url = validate_settings(values, self.settings)
        if custom_url is not None:
            env["CUSTOM_BASE_URL"] = custom_url
        if env:
            try:
                prov.save_user_settings(env)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        changed = {k: v for k, v in new.items() if self.settings.get(k) != v}
        self.settings = new
        if changed:
            self.save(changed)
        self._llm = None
        self._switch_server()

    def _switch_server(self) -> None:
        """Start the picked model's local server now, and stop the old one, without holding up the request."""
        s = self.settings
        threading.Thread(target=localserver.use, args=(s["provider"], s["model"] or None), daemon=True).start()

    # ----- chat -----
    def _llm_identity(self) -> tuple:
        """What a chat's model depends on: the choice, and the address and key it is reached with."""
        s = self.settings
        p = prov.PROVIDERS.get(s["provider"])
        return (s["provider"], s["model"], s["thinking"],
                (prov._base_url(p), prov._key(p)) if p is not None else None)

    def llm(self):
        s = self.settings
        key = self._llm_identity()
        if self._llm is None or self._llm_key != key:
            localserver.use(s["provider"], s["model"] or None)
            self._llm = prov.get_llm(s["provider"], s["model"] or None, thinking=s["thinking"])
            self._llm_key = key
        return self._llm

    def small_llm(self):
        """The model for summaries and titles (None: the main model does them)."""
        s = self.settings
        key = (s["small_provider"], s["small_model"])
        if getattr(self, "_small_key", None) != key:
            try:
                self._small = prov.get_small_llm(*key)
            except Exception:  # noqa: BLE001 - a broken small model falls back to the main one
                self._small = None
            self._small_key = key
        return self._small

    def stream_answer(self, question: str, chat_id: str | None = None, history: list | None = None,
                      session_id: str | None = None, attachments: list | None = None, images: list | None = None,
                      retry: bool = False, workspace: str | None = None):
        """Yields (event, data) pairs for the chat stream.

        `session_id` continues a conversation saved in the session database. `attachments` are
        paths of files or folders, `images` are pasted pictures ({name, mime, data} in base64).
        `retry` forgets the chat's last question and answer first, to ask again.
        """
        self.sync_settings()
        yield from self._stream_folder(question, chat_id or "default", history or [], session_id,
                                       attachments or [], images or [], retry, workspace)

    def follow_answer(self, chat_id: str, session_id: str | None = None):
        """The running answer of a conversation, from its beginning, for a window that did not ask for it (a reopened one,
        or a second one). Its `chat_id` can then stop, steer and answer it too. Only "done" when nothing is running."""
        with self._sessions_lock:
            here = self._sessions.get(chat_id)
            entry = here if here and here.get("turn") else next(
                (e for e in self._sessions.values() if session_id and e["session"].id == session_id and e.get("turn")), None)
            turn = entry.get("turn") if entry else None
            if turn is not None and not turn.done:
                self._sessions[chat_id] = entry
        if turn is not None and not turn.done:
            yield "running", {"question": turn.question, "attachments": turn.attachments, "turn": turn.id,
                              "plan": entry["session"].workspace.mode == "plan"}
            yield from turn.read(live=True)
        yield "done", {}

    # ----- notices: what the desktop app tells the user about -----
    def _tell(self, finished: dict | None = None) -> None:
        with self._news:
            self._news_count += 1
            if finished is not None:
                self._finished_count += 1
                self._finished.append({"n": self._finished_count, **finished})
            self._news.notify_all()

    def waiting(self) -> list[dict]:
        """The chats that wait for the user, each once however many windows show it."""
        with self._sessions_lock:
            entries = {id(e): e for e in self._sessions.values() if not e.get("stopping")}.values()
            asking = [(e["session"], turn, dict(turn.asking)) for e in entries if (turn := e.get("turn")) and turn.asking]
        return [{"ids": list(asks), "session": session.id, "title": session.title or notice_line(turn.question),
                 "text": next(iter(asks.values()))} for session, turn, asks in asking if asks]

    def notices(self):
        """The chats that wait, now and after every change, and each answer that ends from now on. One the user stopped
        is no news. The desktop app listens to this for as long as it runs, also while no window is open."""
        shown = None
        with self._news:
            count, told = self._news_count, self._finished_count
        while not self._closing:
            now = self.waiting()
            if now != shown:
                shown = now
                yield "waiting", {"chats": now}
            with self._news:
                fresh = [f for f in self._finished if f["n"] > told]
            for item in fresh:
                told = item["n"]
                yield "finished", item
            with self._news:
                if self._news_count == count and not self._closing:
                    self._news.wait(PING_S)
                quiet, count = self._news_count == count, self._news_count
            if quiet:
                yield "ping", {}

    # ----- folder agent -----
    def _folder_session(self, chat_id: str, history: list, session_id: str | None = None,
                        workspace: str | None = None):
        """The agent session for one chat, with its own working folder and history."""
        from langchain_core.messages import AIMessage, HumanMessage

        from vesper import permissions
        from vesper.coder import Session
        from vesper.workspace import Workspace

        s = self.settings
        key = self._llm_identity()
        rules, hosts = permissions.load_rules("allow_commands"), permissions.load_rules("allow_hosts")
        with self._sessions_lock:
            entry = self._sessions.get(chat_id)
            if entry is None and session_id:
                db = self.history_db()
                saved_ref = db.get_session(session_id) if db is not None else None
                if saved_ref:
                    entry = next((item for item in self._sessions.values()
                                  if item["session"].id == saved_ref["id"]), None)
                    if entry is not None:
                        self._sessions[chat_id] = entry  # aliases of the same saved conversation share its lock
            if entry is not None and (entry["lock"].locked() or entry["key"] == key):
                self._sessions.move_to_end(chat_id)
                if not entry["lock"].locked():
                    ws = entry["session"].workspace
                    ws.mode = s["agent_mode"]
                    ws.rules, ws.hosts = rules, hosts
                return entry
            if entry is not None:  # same chat, new model: keep its jobs, undo, commits and "always" answers
                chat = entry["session"]
                chat.set_llm(self.llm(), s["provider"], s["model"], prov.context_tokens(s["provider"], s["model"]))
                chat.workspace.mode = s["agent_mode"]
                chat.workspace.rules, chat.workspace.hosts = rules, hosts
                entry["key"] = key
                self._sessions.move_to_end(chat_id)
                return entry
            db = self.history_db()
            saved = db.get_session(session_id) if db is not None and session_id and entry is None else None
            # A running or resumed chat must never follow another chat's folder selection.
            cwd = (str(entry["session"].workspace.root) if entry is not None else
                   saved["cwd"] if saved and Path(saved["cwd"]).is_dir() else workspace or s["workspace"])
            ws = Workspace(Path(cwd), mode=s["agent_mode"], rules=rules, hosts=hosts,
                           on_rule=lambda key, rule: permissions.save_rule(rule, key))
            session = Session(self.llm(), ws, db, session_id=saved["id"] if saved else None, source="desktop",
                              provider=s["provider"], model=s["model"],
                              context_tokens=prov.context_tokens(s["provider"], s["model"]))
            if entry is not None:
                old = entry["session"]  # same chat, new model: keep the conversation and its saved row
                session.history, session.id, session.title, session._saved = old.history, old.id, old.title, old._saved
                session._copies, ws.tasks = old._copies, old.workspace.tasks
            elif saved:
                pass  # the history came from the database
            else:
                for turn in history[-MAX_HISTORY_TURNS:]:
                    text = str(turn.get("text", ""))[:20000] if isinstance(turn, dict) else ""
                    if text:
                        session.history.append(HumanMessage(text) if turn.get("role") == "user" else AIMessage(text))
            previous = entry
            entry = {"key": key, "session": session, "lock": threading.Lock()}
            if previous is not None:
                for alias, item in list(self._sessions.items()):
                    if item is previous:
                        self._sessions[alias] = entry
            self._sessions[chat_id] = entry
            while len(self._sessions) > MAX_SESSIONS:
                oldest_idle = next((cid for cid, item in self._sessions.items()
                                    if cid != chat_id and not item["lock"].locked()), None)
                if oldest_idle is None:
                    break  # never lose a running chat's stop and approval controls
                del self._sessions[oldest_idle]
            return entry

    def _stream_folder(self, question: str, chat_id: str, history: list, session_id: str | None = None,
                       attachments: list | None = None, images: list | None = None, retry: bool = False,
                       workspace: str | None = None):
        s = self.settings
        if not s["workspace"]:  # no project opened yet: start in the home folder, like a terminal does
            s["workspace"] = str(Path.home())
        early = self._starting[chat_id] = threading.Event()

        def begun():
            if self._starting.get(chat_id) is early:
                del self._starting[chat_id]

        try:
            self.llm()  # may start a local server and take minutes: not while holding the lock
            with self._sessions_lock:
                entry = self._folder_session(chat_id, history, session_id, workspace)
                acquired = entry["lock"].acquire(blocking=False)
        except Exception as exc:
            begun()
            message = friendly_error(exc, s["provider"])
            if not early.is_set():
                self._tell({"session": session_id or "", "title": notice_line(question), "ok": False, "text": notice_line(message)})
            yield "error", {"message": message}
            yield "done", {}
            return
        if not acquired and entry.get("stopping"):
            # A stopped answer lets go as soon as the model call it was waiting on returns.
            acquired = entry["lock"].acquire(timeout=STOP_WAIT_S)
        if not acquired:
            begun()
            yield "error", {"message": ("The model has not let go of the stopped answer yet. "
                                        "Send your message again in a moment." if entry.get("stopping") else
                                        "This chat is still answering. Wait for it or stop it first.")}
            yield "done", {}
            return

        entry["answering"] = True
        closed = threading.Event()
        mine: list[str] = []
        session = entry["session"]
        turn = entry["turn"] = entry["latest"] = Turn(question)

        def end():  # for the windows; the lock is free when the work has really ended
            if entry.get("stop") is stop:
                entry.pop("stop", None)
            turn.finish()

        def stop():
            if entry["lock"].locked():  # only a turn still running is "stopping"
                entry["stopping"] = True
            closed.set()
            session.workspace.cancel()
            self._tell()
            turn.put(("stopped", {}))
            # Give the turn a moment to save and finish; then end the answer in the app anyway,
            # even if a model call is still waiting on the provider.
            timer = threading.Timer(STOP_GRACE_S, end)
            timer.daemon = True
            timer.start()
            for aid in list(mine):
                slot = self._approvals.get(aid)
                if slot is not None:
                    slot["answer"] = "no"
                    slot["event"].set()

        entry["stop"] = stop
        begun()
        if early.is_set():  # stopped while the model was still starting
            stop()

        def approve(action: dict) -> str:
            from vesper.workspace import no_answer

            none = no_answer(action)
            if closed.is_set():
                return none
            aid = secrets.token_hex(8)
            slot = {"event": threading.Event(), "answer": none, "question": action["kind"] == "question",
                    "lock": threading.Lock()}
            self._approvals[aid] = slot
            mine.append(aid)
            turn.asking[aid] = notice_text(action)
            turn.put(("approval", {"id": aid, **action}))
            self._tell()
            if closed.is_set():  # stop may have raced with creating the approval slot
                slot["event"].set()
            answered = slot["event"].wait(APPROVAL_TIMEOUT_S)
            self._approvals.pop(aid, None)
            turn.asking.pop(aid, None)
            self._tell()
            turn.put(("approval_done", {"id": aid, "answer": slot["answer"]} if answered else  # any window may have answered
                      {"id": aid, "answer": "no", "timeout": True}))
            return slot["answer"] if answered and not closed.is_set() else none

        session.workspace.approve = session.workspace.ask = approve
        # Shown live by the app: output of a running command, and edits that needed no approval.
        session.workspace.on_output = lambda line: turn.put(("output", {"line": line[:2000], "step": session.workspace.step}))
        session.workspace.on_helper = lambda line, call: turn.put(("output", {"line": line[:2000], "call": call}))
        session.workspace.on_auto = lambda action: turn.put(("auto", action))
        session.emit = lambda kind, data: turn.put((kind, data))  # checks show while they run

        def prepare():
            """What the model gets to read. Pages named in the message are fetched here, which takes a while."""
            from vesper.commands import expand

            command = expand(session.workspace.root, question) if question.startswith("/") else None
            text, image_blocks, shown = self._attach(session.workspace, command or question, attachments or [], images or [])
            session.small_llm = self.small_llm()
            self._set_switcher(session)
            turn.attachments = shown["names"]
            turn.put(("session", {"id": session.id, "cwd": str(session.workspace.root)}))
            if shown["names"] or shown["problems"]:
                turn.put(("attached", {"names": shown["names"], "problems": shown["problems"]}))
            return text, image_blocks

        def work():
            try:
                text, image_blocks = ("", []) if closed.is_set() else prepare()
                if closed.is_set():
                    # What was to be asked again is still there. A new chat stopped before its model was ready
                    # stays unsaved: its window has left and knows no id for it.
                    if not retry and (session._saved or not early.is_set()):
                        turn.put(("turn", {"id": session.note_stopped(question)}))
                    return
                if retry:
                    session.drop_last_turn()
                for item in session.ask(text, shown=question, images=image_blocks):  # the chat shows "/name args"
                    if closed.is_set():
                        break
                    if item[0] != "done":
                        turn.put(item)
            except HTTPException as exc:
                turn.put(("error", {"message": exc.detail}))
            except Exception as exc:
                traceback.print_exc()
                turn.put(("error", {"message": friendly_error(exc, s["provider"])}))
            finally:
                # Capture this turn's revision before another window can start a turn.
                ok, words = turn.last_words()
                finished = None if closed.is_set() else {
                    "session": session.id, "title": session.title or notice_line(question), "ok": ok, "text": notice_line(words)}
                try:
                    if closed.is_set():
                        for left in session.left_by_helpers():
                            turn.put(("tool_end", left))
                    db = self.history_db()
                    row = db.get_session(session.id) if db is not None else None
                    if row is not None:
                        db.update_sidebar(session.id, {"unread": True})  # a window that shows this chat takes it back
                        turn.put(("saved", {"id": session.id, "updated_at": row["updated_at"]}))
                finally:
                    closed.set()  # nothing that comes later may ask or run in the name of this answer
                    session.workspace.cancel()
                    for aid in mine:
                        slot = self._approvals.pop(aid, None)
                        if slot is not None:
                            slot["event"].set()
                    if entry.get("turn") is turn:
                        entry["turn"] = None
                    entry["stopping"] = False
                    if entry.get("stop") is stop:
                        entry.pop("stop", None)
                    entry["lock"].release()
                    end()
                    self._tell()
                    if finished is not None:
                        later = threading.Timer(NOTICE_WAIT_S, lambda: self._tell(finished) if entry["latest"] is turn else None)
                        later.daemon = True
                        later.start()

        threading.Thread(target=work, daemon=True).start()
        yield from turn.read()
        yield "done", {}

    @staticmethod
    def _attach(workspace, question: str, refs: list, images: list):
        """(message text, image blocks, {"question", "names", "problems"}) for one question."""
        import base64
        import binascii

        from vesper import attachments as att

        refs = [r for r in refs if isinstance(r, str)][:MAX_ATTACHMENTS]
        named = att.named_paths(workspace, question)[:MAX_ATTACHMENTS]
        out = att.attach(workspace, att.merged(workspace, refs, named))
        att.mentions(workspace, question, out, skip=set(named))  # @https://... pages and @Name definitions
        for img in images[:att.MAX_IMAGES]:
            name = str(img.get("name") or "pasted image")[:120] if isinstance(img, dict) else "image"
            mime = img.get("mime") if isinstance(img, dict) else None
            if mime not in att.IMAGE_TYPES.values():
                out.problems.append(f"{name}: only PNG, JPEG, GIF and WebP images can be attached")
                continue
            try:
                data = base64.b64decode(str(img.get("data", "")), validate=True)
            except (binascii.Error, ValueError):
                out.problems.append(f"{name}: the image data is damaged")
                continue
            if len(data) > att.MAX_IMAGE_BYTES:
                out.problems.append(f"{name}: images must be under 5 MB")
                continue
            out.images.append(att.image_block(data, mime, name))
            out.names.append(name)
        return out.message(question), out.images, {"question": question, "names": out.names, "problems": out.problems}

    def steer_chat(self, chat_id: str, text: str) -> bool:
        """Add a message to a running answer; False when nothing is running."""
        entry = self._sessions.get(chat_id)
        return bool(entry and entry["lock"].locked() and not entry.get("stopping") and entry["session"].steer(text))

    def stop_chat(self, chat_id: str) -> bool:
        """Stop a running answer: end its command and refuse the next tool call."""
        entry = self._sessions.get(chat_id)
        stop = entry.get("stop") if entry else None
        if stop is None:
            if (early := self._starting.get(chat_id)) is not None:
                early.set()
            entry = self._sessions.get(chat_id)
            stop = entry.get("stop") if entry else None  # it may have begun just now
        if stop is None:
            return False
        stop()
        return True

    def shutdown(self, timeout: float = 2.0) -> None:
        """The app is quitting: stop every running answer and give each a moment to save."""
        self._closing = True
        self._tell()
        with self._sessions_lock:
            entries = list({id(e): e for e in self._sessions.values()}.values())
        for entry in entries:
            stop = entry.get("stop")
            if stop is not None and entry["lock"].locked():
                entry["session"]._log("interrupt", "quit")  # shown as "cut off" with a Continue button next time
            if stop is not None:
                stop()
        deadline = time.monotonic() + timeout
        for entry in entries:
            if entry["lock"].acquire(timeout=max(0.0, deadline - time.monotonic())):
                entry["lock"].release()
        from vesper import mcp

        mcp.manager().close()  # the engine exits with os._exit, which skips atexit: stop the servers here
        from vesper.workspace import stop_all_jobs

        stop_all_jobs()  # and the background commands
        from vesper import diagnostics

        diagnostics.manager().close()  # and the language servers
        from vesper import browser

        browser.shutdown()  # and the headless browser
        localserver.stop()  # and the local model server Vesper started

    def rewind_chat(self, chat_id: str, session_id: str | None, from_end: int, expect: str | None, files: bool,
                    turn: str | None = None) -> dict:
        """Forget one of the user's messages and everything after it (to edit and send it again)."""
        entry, session = self._idle_session(chat_id, session_id)
        try:
            return session.rewind(from_end, expect, files, turn=turn)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        finally:
            entry["lock"].release()

    def rename_chat(self, session_id: str, title: str) -> None:
        db = self.history_db()
        if db is None:
            raise HTTPException(503, "The session database cannot be opened.")
        if db.get_session(session_id) is None:
            raise HTTPException(404, "That conversation is not in the history.")
        with self._sessions_lock:
            for entry in self._sessions.values():
                if entry["session"].id == session_id:
                    entry["session"].title = title
        db.update_session(session_id, title=title)

    def asks(self, aid: str) -> bool:
        """The waiting request is a question, which takes any text for an answer."""
        return bool((self._approvals.get(aid) or {}).get("question"))

    def answer_approval(self, aid: str, answer: str) -> bool:
        slot = self._approvals.get(aid)
        if slot is None:
            return False
        with slot["lock"]:  # two windows may ask at the same time: the first answer counts
            if slot["event"].is_set():
                return False
            slot["answer"] = answer
            slot["event"].set()
        return True

    def _idle_session(self, chat_id: str, session_id: str | None, workspace: str | None = None):
        """(entry, session) of a chat that is not answering right now, with its lock held."""
        if not self.settings["workspace"]:
            raise HTTPException(409, "Open a folder first.")
        try:
            with self._sessions_lock:
                entry = self._folder_session(chat_id, [], session_id, workspace)
                acquired = entry["lock"].acquire(blocking=False)
        except Exception as exc:
            raise HTTPException(409, friendly_error(exc, self.settings["provider"])) from exc
        if not acquired and entry.get("stopping"):  # just stopped: its model call is still returning
            acquired = entry["lock"].acquire(timeout=STOP_WAIT_S)
        if not acquired:
            raise HTTPException(409, "This chat is still answering. Wait for it or stop it first.")
        entry["answering"] = False  # the lock is held for a git action or an undo: the app must not show it as working
        return entry, entry["session"]

    def undo_chat(self, chat_id: str, session_id: str | None = None) -> dict:
        """Put back the files the agent's latest edits changed: {"paths", "note", "undone": messages with nothing left to undo}."""
        entry, session = self._idle_session(chat_id, session_id)
        try:
            paths = session.undo()
            return {"paths": paths, "note": session.undo_note, "undone": session.undone()}
        except OSError as exc:
            raise HTTPException(500, f"Could not put the files back: {exc}") from exc
        finally:
            entry["lock"].release()

    # ----- git safety net -----
    def chat_workspace(self, chat_id: str):
        """The workspace of a chat that is open in this engine, or None. Starts nothing."""
        entry = self._sessions.get(chat_id)
        return entry["session"].workspace if entry else None

    def context(self, chat_id: str, session_id: str | None = None, folder: str = "") -> dict:
        """How full the context of a chat is for the model now chosen: an open chat, a saved one, or one
        that has not started. Starts nothing."""
        from vesper.coder import context_report
        from vesper.workspace import Workspace

        s, db = self.settings, self.history_db()
        with self._sessions_lock:
            entry = self._sessions.get(chat_id) or next(
                (e for e in self._sessions.values() if session_id and e["session"].id == session_id), None)
        if entry is not None:
            session = entry["session"]
            if entry["lock"].locked() or entry["key"] == self._llm_identity():
                return session.context()
            return context_report(session._sent_view(), session.workspace, s["provider"], s["model"], basis=session._basis)
        row = db.get_session(session_id) if db is not None and session_id else None
        place = Path(row["cwd"] if row else folder or s["workspace"] or Path.home()).expanduser()
        workspace = Workspace(place if place.is_dir() else Path.home(), mode=s["agent_mode"])
        return context_report(db.load_messages(row["id"]) if row else [], workspace, s["provider"], s["model"],
                              basis=(db.last_usage(row["id"]) or {}).get("basis") if row else None)

    def context_items(self, chat_id: str, folder: str = "") -> dict:
        """What the instructions, memory, skills and tools of a chat are made of, by name and size."""
        from vesper.coder import context_items
        from vesper.workspace import Workspace

        workspace = self.chat_workspace(chat_id)
        if workspace is None:
            place = Path(folder or self.settings["workspace"] or Path.home()).expanduser()
            workspace = Workspace(place if place.is_dir() else Path.home(), mode=self.settings["agent_mode"])
        return context_items(workspace)

    def stop_job(self, chat_id: str, number: int) -> bool:
        ws = self.chat_workspace(chat_id)
        if ws is None or number not in ws.jobs:
            return False
        ws.jobs[number].stop()
        return True

    def write_message(self, folder: Path, kind: str, files: list[str] | None) -> dict:
        """The words for a commit or a pull request, written by the small model or else the chat's own."""
        from langchain_core.messages import HumanMessage, SystemMessage

        from vesper import gitnet, surroundings
        from vesper.coder import _pieces, text_of
        from vesper.prompts import COMMIT_PROMPT, PULL_PROMPT

        repo = gitnet.repo_root(folder)
        if repo is None:
            raise HTTPException(409, "This folder is not in a git repository.")
        try:
            what = surroundings.for_message(repo, files) if kind == "commit" else surroundings.for_pull(repo, surroundings.default_branch(repo))
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        asked = [SystemMessage(COMMIT_PROMPT if kind == "commit" else PULL_PROMPT), HumanMessage(what)]
        got: dict = {}

        def ask() -> None:
            try:
                got["text"] = "".join(text_of(p.content) for p in _pieces(self.small_llm() or self.llm(), asked))
            except Exception as exc:  # noqa: BLE001 - the user can still write it
                got["error"] = exc
        worker = threading.Thread(target=ask, daemon=True)
        worker.start()
        provider = self.settings["small_provider"] or self.settings["provider"]
        worker.join(WRITE_WAIT_LOCAL_S if prov.PROVIDERS[provider].local else WRITE_WAIT_S)
        if not got:
            raise HTTPException(504, "The model took too long. Write it yourself, or try again.")
        if "error" in got:
            raise HTTPException(502, friendly_error(got["error"], provider)) from got["error"]
        title, body = surroundings.clean_message(got["text"])
        if not title:
            raise HTTPException(502, "The model gave no text. Write it yourself, or try again.")
        return {"title": title, "body": body}

    def git_action(self, chat_id: str, session_id: str | None, action: str, name: str = "", files: list[str] | None = None,
                   body: str = "", draft: bool = False, folder: str = "") -> dict:
        """auto_on / auto_off for the chat's folder; commit / push / branch / pull for its repository;
        worktree / merge / discard move the chat. `folder` is the one the user sees: nothing is done in another."""
        from vesper import gitnet

        entry, session = self._idle_session(chat_id, session_id, folder or None)
        try:
            ws = session.workspace
            if action in ("auto_on", "auto_off"):
                gitnet.set_enabled(ws.root, action == "auto_on")
                return {"message": "Auto-commit is on for this folder." if action == "auto_on" else "Auto-commit is off."}
            if action in ("commit", "push", "branch", "pull"):
                from vesper import surroundings

                if folder and Path(folder).expanduser().resolve() != Path(ws.root).resolve():
                    raise HTTPException(409, f"This chat works in another folder now: {ws.root}. Look at its changes, then try again.")
                repo = gitnet.repo_root(ws.root)
                if repo is None:
                    raise HTTPException(409, "This folder is not in a git repository.")
                if action in ("commit", "branch") and any(
                        e["lock"].locked() and not e.get("stopping") and Path(e["session"].workspace.root).resolve().is_relative_to(repo)
                        for e in list(self._sessions.values()) if e is not entry):
                    raise HTTPException(409, f"Another chat is working in this folder. Wait for it, then {'commit' if action == 'commit' else 'change the branch'}.")
                try:
                    if action == "pull":
                        return surroundings.open_pull(repo, name, body, draft)
                    return {"message": surroundings.commit_all(repo, name, files) if action == "commit" else
                            surroundings.new_branch(repo, name) if action == "branch" else surroundings.push(repo)}
                except ValueError as exc:
                    raise HTTPException(409, str(exc)) from None
            info = gitnet.worktree_of(ws.root)
            if action == "worktree":
                if info is not None:
                    raise HTTPException(409, "This chat already works in a separate copy.")
                path, branch, notes = gitnet.start_worktree(ws.root, name or session.title)
                if path is None:
                    raise HTTPException(409, notes[0] if notes else "Could not make a copy.")
                ws.change_directory(str(path))
                return {"message": f"This chat now works in its own copy, on branch {branch}.", "notes": notes,
                        "cwd": str(ws.root)}
            if info is None:
                raise HTTPException(409, "This chat is not in a separate copy.")
            if action == "merge":
                busy = [e for e in self._sessions.values() if e is not entry and e["lock"].locked() and not e.get("stopping")
                        and Path(e["session"].workspace.root).resolve().is_relative_to(info["main"])]
                if busy:
                    raise HTTPException(409, "Another chat is working in the main checkout. Wait for it, then merge.")
                merged, said = gitnet.merge_worktree(info, gitnet.subject(session.title or "Work from " + info["branch"]))
                if not merged:
                    raise HTTPException(409, said)
                ws.change_directory(str(info["main"]))
                return {"message": said, "cwd": str(ws.root)}
            if action == "discard":
                ws.change_directory(str(info["main"]))
                gitnet.remove_worktree(info, force=True)
                return {"message": f"The copy and branch {info['branch']} were deleted.", "cwd": str(ws.root)}
            raise HTTPException(400, "Unknown git action.")
        finally:
            entry["lock"].release()

    def _reader(self, chat_id: str, session_id: str | None = None):
        """The session to read a chat from: the open one, or a saved one opened just for this. None for a chat
        that has not started. It never keeps a session, because the first message chooses the chat's folder,
        and it never needs the model, which may take minutes to start."""
        from vesper.coder import Session
        from vesper.workspace import Workspace

        with self._sessions_lock:
            entry = self._sessions.get(chat_id) or next(
                (e for e in self._sessions.values() if session_id and e["session"].id == session_id), None)
        if entry is not None:
            return entry["session"]
        db = self.history_db()
        row = db.get_session(session_id) if db is not None and session_id else None
        return Session(None, Workspace(Path(row["cwd"])), db, session_id=row["id"], source="desktop") if row else None

    def chat_changes(self, chat_id: str, session_id: str | None = None) -> list[dict]:
        """Files a chat changed, with diffs. Read-only, so it also works while the chat answers."""
        try:
            session = self._reader(chat_id, session_id)
            return session.changes() if session else []
        except (OSError, ValueError):  # the folder was deleted or moved: nothing to compare
            return []

    def revert_chat_file(self, chat_id: str, path: str, session_id: str | None = None, block: str | None = None) -> dict | None:
        """{"note", "undone"} after putting back a file, or one block of it. None when the chat has no copy of that file."""
        entry, session = self._idle_session(chat_id, session_id)
        try:
            if block is not None:
                session.revert_block(path, block)
            elif not session.revert_file(path):
                return None
            return {"note": session.undo_note, "undone": session.undone()}
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, f"Could not put the file back: {exc}") from exc
        finally:
            entry["lock"].release()

    def chat_checkpoints(self, chat_id: str, session_id: str | None = None) -> list[dict]:
        """The turns that changed files (the checkpoint timeline). Read-only."""
        try:
            session = self._reader(chat_id, session_id)
            return session.checkpoints() if session else []
        except (OSError, ValueError):  # the folder was deleted or moved
            return []

    def restore_chat_checkpoint(self, chat_id: str, turn: str, session_id: str | None = None) -> dict:
        entry, session = self._idle_session(chat_id, session_id)
        try:
            return {"restored": session.restore_checkpoint(turn), "note": session.undo_note, "undone": session.undone()}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, f"Could not put the files back: {exc}") from exc
        finally:
            entry["lock"].release()

    def compact_chat(self, chat_id: str, session_id: str | None = None) -> dict:
        """Summarize the older turns of a chat to free context."""
        entry, session = self._idle_session(chat_id, session_id)
        try:
            before = session.context()["used"]
            session.small_llm = self.small_llm()
            done = session.compact()
            report = session.context()
            return {"compacted": done, "before": before, "context": report["used"], "context_report": report}
        finally:
            entry["lock"].release()

    def forget_chat(self, chat_id: str) -> None:
        with self._sessions_lock:
            entry = self._sessions.get(chat_id)
            if entry and entry["lock"].locked():
                raise HTTPException(409, "Stop this conversation and wait for it to finish first.")
            gone = self._sessions.pop(chat_id, None)
            if gone and not any(item is gone for item in self._sessions.values()):
                gone["session"].workspace.stop_jobs()

    # ----- saved sessions (the SQLite database the terminal app writes too) -----
    def saved_sessions(self, limit: int = 100, query: str | None = None) -> list[dict]:
        from vesper import gitnet

        db = self.history_db()
        rows = db.list_sessions(limit, query=query) if db is not None else []
        with self._sessions_lock:
            # A stopped answer whose model call has not returned yet is over for the user: the next message waits for it.
            working = {entry["session"].id for entry in self._sessions.values()
                       if entry["lock"].locked() and entry.get("answering") and not entry.get("stopping")}
            asking = {entry["session"].id for entry in self._sessions.values() if (turn := entry.get("turn")) and turn.asking}
        copies = str(gitnet.worktrees_home())
        return [{**row, "working": row["id"] in working, "asks": row["id"] in asking,
                 # A separate copy belongs to the project it was made from.
                 "project": str(gitnet.settings_folder(row["cwd"])) if row["cwd"].startswith(copies) else row["cwd"]}
                for row in rows]

    def saved_session(self, session_id: str) -> dict | None:
        """One saved conversation with its turns, ready for the app to draw."""
        from vesper.coder import mark_undone, transcript

        db = self.history_db()
        row = db.get_session(session_id) if db is not None else None
        if row is None:
            return None
        messages = db.load_messages(row["id"])
        report = self.context("", row["id"])
        with self._sessions_lock:
            mine = [e for e in self._sessions.values() if e["session"].id == row["id"]]
            running = any(e["lock"].locked() for e in mine)
            working = any(bool((turn := e.get("turn")) and not turn.done) for e in mine)
        done, held = db.undone_turns(row["id"])
        turns = mark_undone(transcript(messages), {f"vesper-turn-{t}": t not in {h[0] for h in held} for t in done})
        return {**row, "turns": turns, "working": working, "context_report": report, "last_usage": db.last_usage(row["id"]),
                "cut_off": not running and bool(messages) and db.cut_off(row["id"])}

    def _set_switcher(self, session) -> None:
        """Automatic switching on: give the chat a fallback order (kept across its turns)."""
        from vesper import fallback

        fb = fallback.settings()
        if not fb["enabled"] and not fb["routing"]:
            session.switcher = None
            return
        s = self.settings
        key = (s["provider"], s["model"], json.dumps(fb["chain"]))
        if session.switcher is None or getattr(session, "_switcher_key", None) != key:
            pid, model = s["provider"], s["model"] or prov.PROVIDERS[s["provider"]].chat_model
            session.switcher = fallback.Switcher(lambda: fallback.chain_for(pid, model))
            session._switcher_key = key
        session.switcher.switching, session.switcher.routing = fb["enabled"], fb["routing"]

    def busy_count(self) -> int:
        """How many answers are running right now (the desktop app asks before quitting)."""
        with self._sessions_lock:
            return len({id(e) for e in self._sessions.values() if e["lock"].locked() and not e.get("stopping")})

    def delete_saved_session(self, session_id: str) -> None:
        db = self.history_db()
        if db is None:
            raise HTTPException(503, "The session database cannot be opened.")
        row = db.get_session(session_id)
        if row is None:
            raise HTTPException(404, "That conversation is not in the history.")
        session_id = row["id"]
        with self._sessions_lock:
            matching = [(chat_id, entry) for chat_id, entry in self._sessions.items()
                        if entry["session"].id == session_id]
            if any(entry["lock"].locked() for _, entry in matching):
                raise HTTPException(409, "The stopped answer is still finishing. Try again in a moment." if any(
                    entry.get("stopping") for _, entry in matching) else "Stop this conversation and wait for it to finish first.")
            for chat_id, _ in matching:
                del self._sessions[chat_id]
            db.delete_session(session_id)

    # ----- view -----
    def state(self) -> dict:
        """Everything the UI shows. Never includes an API key, only whether one is set."""
        return {
            "providers": [
                {
                    "id": p.id, "label": p.label, "local": p.local, "key_url": p.key_url,
                    "needs_key": bool(p.key_env) and not p.local,
                    "has_key": bool(prov._key(p)), "key_count": len(prov.keys(p)), "chat_model": p.chat_model,
                    "suggestions": list(p.suggestions),
                }
                for p in prov.PROVIDERS.values()
            ],
            "custom_base_url": os.getenv("CUSTOM_BASE_URL", ""),
            "settings": dict(self.settings),
            "version": __version__,
            "home": str(Path.home()),
        }


def create_app(token: str, engine: Engine | None = None, allowed_hosts=None) -> FastAPI:
    """`allowed_hosts`: accepted Host headers, e.g. ["127.0.0.1:8123", "localhost:8123"].
    None skips the Host check (tests); the desktop app always passes the real ones."""
    engine = engine or Engine()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.engine = engine
    app.add_middleware(GuardMiddleware, allowed_hosts=allowed_hosts)
    expected = token.encode()

    def auth(x_token: str = Header(default="")):
        if not hmac.compare_digest(x_token.encode(), expected):
            raise HTTPException(401, "bad token")

    async def json_body(request: Request):
        try:
            return json.loads(await read_capped(request, MAX_JSON_BYTES))
        except ValueError:
            raise HTTPException(400, "The request body must be JSON.") from None

    @app.get("/")
    def index():
        return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/api/state", dependencies=[Depends(auth)])
    def state():
        engine.sync_settings()
        return engine.state()

    @app.post("/api/settings", dependencies=[Depends(auth)])
    async def settings(request: Request):
        engine.update(await json_body(request))
        return engine.state()

    @app.get("/api/models", dependencies=[Depends(auth)])
    def models(provider: str):  # sync: FastAPI runs it in a worker thread
        if provider not in prov.PROVIDERS:
            raise HTTPException(404, "unknown provider")
        return prov.model_catalog(provider)

    @app.get("/api/dictation/progress", dependencies=[Depends(auth)])
    async def dictation_progress():
        from vesper.dictation import progress

        return await run_in_threadpool(progress)

    @app.post("/api/dictation", dependencies=[Depends(auth)])
    async def dictation(request: Request):
        audio = await read_capped(request, MAX_AUDIO_BYTES)
        if not audio:
            raise HTTPException(400, "The recording is empty.")
        from vesper.dictation import transcribe

        try:
            text = await run_in_threadpool(transcribe, audio)
        except ImportError:
            raise HTTPException(503, 'Dictation is not installed. Install Vesper with the "dictation" extra.') from None
        except Exception:
            raise HTTPException(503, "Dictation failed. Check your recording and internet connection for the first model download.") from None
        return {"text": text}

    def answer_stream(answer) -> StreamingResponse:
        import anyio

        async def events():
            # Every open answer waits in a thread of its own. The shared ones (40) must stay free for Stop and Allow.
            own = anyio.CapacityLimiter(1)
            while (item := await anyio.to_thread.run_sync(next, answer, None, limiter=own)) is not None:
                event, data = item
                yield ": ping\n\n" if event == "ping" else f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.post("/api/chat", dependencies=[Depends(auth)])
    async def chat(request: Request):
        try:
            body = json.loads(await read_capped(request, MAX_CHAT_BYTES))
        except ValueError:
            raise HTTPException(400, "The request body must be JSON.") from None
        question = body.get("question") if isinstance(body, dict) else None
        if question is not None and not isinstance(question, str):
            raise HTTPException(400, "question must be text.")
        question = (question or "").strip()
        if not question:
            raise HTTPException(400, "empty question")
        if len(question) > MAX_QUESTION_CHARS:
            raise HTTPException(400, f"The question is longer than {MAX_QUESTION_CHARS} characters.")
        chat_id = body.get("chat_id") or "default"
        if not isinstance(chat_id, str) or not CHAT_ID.match(chat_id):
            raise HTTPException(400, "chat_id must be 1-64 letters, digits, - or _.")
        history = body.get("history") or []
        if not isinstance(history, list):
            raise HTTPException(400, "history must be a list.")
        session_id = body.get("session_id")
        if session_id is not None and not (isinstance(session_id, str) and SESSION_ID.match(session_id)):
            raise HTTPException(400, "session_id is not a session id.")

        attachments, images = body.get("attachments") or [], body.get("images") or []
        if not isinstance(attachments, list) or not isinstance(images, list):
            raise HTTPException(400, "attachments and images must be lists.")
        retry = body.get("retry") is True
        workspace = _check_field("workspace", body["workspace"]) if "workspace" in body else None

        return answer_stream(engine.stream_answer(question, chat_id, history, session_id, attachments, images, retry, workspace))

    @app.post("/api/approve", dependencies=[Depends(auth)])
    async def approve(request: Request):
        body = await json_body(request)
        aid = body.get("id") if isinstance(body, dict) else None
        answer = body.get("answer") if isinstance(body, dict) else None
        if not isinstance(aid, str) or not isinstance(answer, str) or len(answer) > 4000:
            raise HTTPException(400, "Send an id and an answer of at most 4000 characters.")
        if answer not in ("yes", "always", "no") and not engine.asks(aid):
            raise HTTPException(400, "Send an id and an answer: yes, always or no.")
        if not engine.answer_approval(aid, answer):
            raise HTTPException(404, "That request is no longer waiting.")
        return {"ok": True}

    async def chat_ref(request: Request, chat_id: str) -> str | None:
        """Checks a chat id from the path; returns the saved-session id from the body, if any."""
        if not CHAT_ID.match(chat_id):
            raise HTTPException(400, "chat_id must be 1-64 letters, digits, - or _.")
        body = await json_body(request)
        session_id = body.get("session_id") if isinstance(body, dict) else None
        if session_id is not None and not (isinstance(session_id, str) and SESSION_ID.match(session_id)):
            raise HTTPException(400, "session_id is not a session id.")
        return session_id

    @app.post("/api/chats/{chat_id}/follow", dependencies=[Depends(auth)])
    async def follow(request: Request, chat_id: str):
        return answer_stream(engine.follow_answer(chat_id, await chat_ref(request, chat_id)))

    @app.post("/api/chats/{chat_id}/undo", dependencies=[Depends(auth)])
    async def undo(request: Request, chat_id: str):
        session_id = await chat_ref(request, chat_id)
        return await run_in_threadpool(engine.undo_chat, chat_id, session_id)

    @app.get("/api/environment", dependencies=[Depends(auth)])
    def get_environment(folder: str = "", chat_id: str = ""):
        from vesper import surroundings

        path = Path(folder or engine.settings["workspace"] or Path.home()).expanduser()
        ws = engine.chat_workspace(chat_id) if CHAT_ID.match(chat_id) else None
        return {**surroundings.describe(path), "running": surroundings.running(ws) if ws is not None else []}

    @app.get("/api/context", dependencies=[Depends(auth)])
    def get_context(chat_id: str = "", session_id: str = "", folder: str = ""):
        return engine.context(chat_id if CHAT_ID.match(chat_id) else "", session_id if SESSION_ID.match(session_id) else None, folder)

    @app.get("/api/context/items", dependencies=[Depends(auth)])
    def get_context_items(chat_id: str = "", folder: str = ""):
        return engine.context_items(chat_id if CHAT_ID.match(chat_id) else "", folder)

    @app.get("/api/pull-request", dependencies=[Depends(auth)])
    def get_pull_request(folder: str = ""):
        from vesper import surroundings

        return surroundings.pull_request(check_folder(folder))

    @app.post("/api/chats/{chat_id}/jobs/{number}/stop", dependencies=[Depends(auth)])
    async def stop_job(chat_id: str, number: int):
        if not CHAT_ID.match(chat_id) or not await run_in_threadpool(engine.stop_job, chat_id, number):
            raise HTTPException(404, "That command is not running any more.")
        return {"ok": True}

    @app.post("/api/chats/{chat_id}/git", dependencies=[Depends(auth)])
    async def chat_git(request: Request, chat_id: str):
        if not CHAT_ID.match(chat_id):
            raise HTTPException(400, "chat_id must be 1-64 letters, digits, - or _.")
        body = await json_body(request)  # read once: the body is a stream
        session_id = body.get("session_id") if isinstance(body, dict) else None
        if session_id is not None and not (isinstance(session_id, str) and SESSION_ID.match(session_id)):
            raise HTTPException(400, "session_id is not a session id.")
        action = body.get("action") if isinstance(body, dict) else None
        if action not in ("auto_on", "auto_off", "worktree", "merge", "discard", "commit", "push", "branch", "pull"):
            raise HTTPException(400, 'Send {"action": "auto_on" | "auto_off" | "worktree" | "merge" | "discard" | "commit" | "push" | "branch" | "pull"}.')
        files = check_paths(body.get("files"))
        name = body.get("name") if isinstance(body.get("name"), str) else ""  # body is a dict: action was checked
        return await run_in_threadpool(engine.git_action, chat_id, session_id, action, name[:{"commit": 5000, "pull": 250, "branch": 200}.get(action, 60)],
                                       files, text[:60_000] if isinstance(text := body.get("body"), str) else "", body.get("draft") is True,
                                       str(check_folder(where)) if isinstance(where := body.get("folder"), str) and where else "")

    def check_paths(files) -> list[str] | None:
        if files is not None and not (isinstance(files, list) and len(files) <= 2000 and all(isinstance(f, str) and 0 < len(f) <= 4096 for f in files)):
            raise HTTPException(400, "files must be a list of paths.")
        return files

    @app.get("/api/git-diff", dependencies=[Depends(auth)])
    def get_git_diff(folder: str = ""):
        """Every uncommitted change of the folder's repository, whoever made it, with its text. In a separate
        copy, everything since the branch it started on."""
        from vesper import gitnet, surroundings

        root = check_folder(folder)
        repo, copy = gitnet.repo_root(root), gitnet.worktree_of(root)
        return surroundings.diffs(repo, copy["base"] if copy else "") if repo is not None else {"files": [], "failed": False}

    @app.post("/api/git-message", dependencies=[Depends(auth)])
    async def write_git_message(request: Request):
        body = await json_body(request)
        if not isinstance(body, dict) or body.get("kind") not in ("commit", "pull"):
            raise HTTPException(400, 'Send {"folder": path, "kind": "commit" | "pull", "files": [paths]}.')
        return await run_in_threadpool(engine.write_message, check_folder(body.get("folder")), body["kind"], check_paths(body.get("files")))

    @app.get("/api/chats/{chat_id}/changes", dependencies=[Depends(auth)])
    def chat_changes(chat_id: str, session_id: str = ""):
        if not CHAT_ID.match(chat_id) or (session_id and not SESSION_ID.match(session_id)):
            raise HTTPException(400, "Bad chat or session id.")
        if not engine.settings["workspace"]:
            return {"files": []}
        return {"files": engine.chat_changes(chat_id, session_id or None)}

    @app.post("/api/chats/{chat_id}/changes/revert", dependencies=[Depends(auth)])
    async def revert_file(request: Request, chat_id: str):
        body = await json_body(request)
        session_id = body.get("session_id") if isinstance(body, dict) else None
        path = body.get("path") if isinstance(body, dict) else None
        if not CHAT_ID.match(chat_id) or (session_id is not None and not (isinstance(session_id, str) and SESSION_ID.match(session_id))):
            raise HTTPException(400, "Bad chat or session id.")
        if not isinstance(path, str) or not path:
            raise HTTPException(400, "Send the path of the file to put back.")
        block = body.get("block")
        if block is not None and not isinstance(block, str):
            raise HTTPException(400, "Send the block as it was shown.")
        done = await run_in_threadpool(engine.revert_chat_file, chat_id, path, session_id, block)
        if done is None:
            raise HTTPException(404, "Vesper has no copy of that file from this conversation.")
        return {"ok": True, **done}

    @app.get("/api/chats/{chat_id}/checkpoints", dependencies=[Depends(auth)])
    def chat_checkpoints(chat_id: str, session_id: str = ""):
        if not CHAT_ID.match(chat_id) or (session_id and not SESSION_ID.match(session_id)):
            raise HTTPException(400, "Bad chat or session id.")
        if not engine.settings["workspace"]:
            return {"checkpoints": []}
        return {"checkpoints": engine.chat_checkpoints(chat_id, session_id or None)}

    @app.post("/api/chats/{chat_id}/checkpoints/restore", dependencies=[Depends(auth)])
    async def restore_checkpoint(request: Request, chat_id: str):
        body = await json_body(request)
        session_id = body.get("session_id") if isinstance(body, dict) else None
        turn = body.get("turn") if isinstance(body, dict) else None
        if not CHAT_ID.match(chat_id) or (session_id is not None and not (isinstance(session_id, str) and SESSION_ID.match(session_id))):
            raise HTTPException(400, "Bad chat or session id.")
        if not isinstance(turn, str) or not turn:
            raise HTTPException(400, "Send the turn to go back to.")
        return await run_in_threadpool(engine.restore_chat_checkpoint, chat_id, turn, session_id)

    @app.post("/api/chats/{chat_id}/compact", dependencies=[Depends(auth)])
    async def compact(request: Request, chat_id: str):
        session_id = await chat_ref(request, chat_id)
        return await run_in_threadpool(engine.compact_chat, chat_id, session_id)

    @app.get("/api/permissions", dependencies=[Depends(auth)])
    def get_permissions():
        from vesper import permissions

        return {"commands": permissions.load_rules("allow_commands"), "hosts": permissions.load_rules("allow_hosts"),
                "safe": list(permissions.SAFE_COMMANDS), "deny": permissions.guards("deny"), "ask": permissions.guards("ask")}

    def mcp_state():
        from vesper import mcp

        root = engine.settings["workspace"] or str(Path.home())
        path = mcp.user_config_path()
        try:
            text = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
        except OSError:
            text = ""
        return {"servers": mcp.status(root), "problems": mcp.problems(root), "config_path": str(path),
                "config": text, "folder": root}

    @app.get("/api/commands", dependencies=[Depends(auth)])
    def get_commands():
        from vesper.commands import find_skills, menu

        root = engine.settings["workspace"] or str(Path.home())
        return {"commands": [{k: c[k] for k in ("name", "description", "hint", "scope")} for c in menu(root).values()],
                "skills": [{k: s[k] for k in ("name", "description", "scope")} for s in find_skills(root)]}

    def agents_of(root: Path) -> dict:
        from vesper import agents

        keys = ("name", "description", "scope", "path", "tools", "commands", "changes", "ignored", "on")
        return {"folder": str(root), "agents": [{**{k: a[k] for k in keys}, "text": agents.text_of(a)} for a in agents.find(root)]}

    @app.get("/api/agents", dependencies=[Depends(auth)])
    def get_agents(folder: str = ""):
        return agents_of(check_folder(folder))

    @app.post("/api/agents", dependencies=[Depends(auth)])
    async def change_agents(request: Request):
        """{"folder", "name", "action": "switch" with "on" | "save" with "text" | "create" with "description", "body", "can", "scope"}"""
        from vesper import agents

        body = await json_body(request)
        if not isinstance(body, dict) or any(not isinstance(v, bool if k == "on" else str) for k, v in body.items()):
            raise HTTPException(400, "Send an action and the agent's name.")
        root, action, name = check_folder(body.get("folder")), body.get("action"), body.get("name", "")
        try:
            if action == "create":
                agents.create(root, name, *(body.get(k, "") for k in ("description", "body", "can", "scope")))
            elif action == "save":
                agents.save(root, name, body.get("text", ""))
            elif action == "switch" and any(a["name"] == name for a in agents.find(root)):
                agents.switch(name, body.get("on", True))
            else:
                raise ValueError("There is no such agent." if action == "switch" else "Unknown action.")
        except (OSError, ValueError) as exc:
            raise HTTPException(400, getattr(exc, "strerror", None) or str(exc)) from None
        return agents_of(root)

    def check_folder(folder) -> Path:
        path = Path(folder if isinstance(folder, str) and folder else engine.settings["workspace"] or Path.home()).expanduser()
        if not path.is_dir():
            raise HTTPException(400, "That folder does not exist.")
        return path

    @app.get("/api/files", dependencies=[Depends(auth)])
    def get_files(q: str = "", folder: str = ""):
        """Files and folders that could complete an `@path` in a message."""
        from vesper import attachments
        from vesper.workspace import Workspace

        return {"files": attachments.suggest(Workspace(check_folder(folder)), q[:300])}

    @app.get("/api/check", dependencies=[Depends(auth)])
    def get_check(folder: str = ""):
        from vesper import checks

        path = check_folder(folder)
        return {"folder": str(path), "command": checks.command_for(path), "suggestion": checks.suggest(path)}

    @app.post("/api/check", dependencies=[Depends(auth)])
    async def set_check(request: Request):
        from vesper import checks

        body = await json_body(request)
        if not isinstance(body, dict) or not isinstance(body.get("command", ""), str):
            raise HTTPException(400, 'Send {"folder": "...", "command": "..."}; an empty command turns checks off.')
        path = check_folder(body.get("folder"))
        try:
            command = checks.set_command(path, body.get("command", ""))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        return {"folder": str(path), "command": command, "suggestion": checks.suggest(path)}

    @app.get("/api/mcp", dependencies=[Depends(auth)])
    def get_mcp():
        return mcp_state()

    @app.post("/api/mcp/{action}", dependencies=[Depends(auth)])
    async def change_mcp(action: str, request: Request):
        from vesper import mcp

        body = await json_body(request)
        body = body if isinstance(body, dict) else {}
        name = body.get("name")
        if name is not None and (not isinstance(name, str) or not mcp.NAME.match(name)):
            raise HTTPException(400, "Bad server name.")
        root = engine.settings["workspace"] or str(Path.home())
        if action == "approve":
            await run_in_threadpool(mcp.approve, root, name)
            await run_in_threadpool(mcp.manager().for_root, root)
        elif action == "restart":
            await run_in_threadpool(mcp.manager().restart, root, name)
        elif action == "config":
            text = body.get("text")
            if not isinstance(text, str) or len(text) > 200_000:
                raise HTTPException(400, "Send the file's text.")
            try:
                data = json.loads(text) if text.strip() else {"mcpServers": {}}
            except ValueError as exc:
                raise HTTPException(400, f"Not valid JSON: {exc}") from None
            if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
                raise HTTPException(400, 'The file must be an object with "mcpServers": {name: {...}}.')
            path = mcp.user_config_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            await run_in_threadpool(mcp.manager().restart, root, None)
        else:
            raise HTTPException(404, "Unknown action.")
        return mcp_state()

    @app.post("/api/permissions/remove", dependencies=[Depends(auth)])
    async def remove_permission(request: Request):
        from vesper import permissions

        body = await json_body(request)
        kind = body.get("kind") if isinstance(body, dict) else None
        rule = body.get("rule") if isinstance(body, dict) else None
        if kind not in ("commands", "hosts", "deny", "ask") or not isinstance(rule, str) or len(rule) > 500:
            raise HTTPException(400, "Send kind (commands, hosts, deny or ask) and the rule to remove.")
        if kind in permissions.GUARDS:
            permissions.remove_guard(kind, rule)
        else:
            permissions.remove_rule(rule, "allow_commands" if kind == "commands" else "allow_hosts")
        return get_permissions()

    @app.post("/api/permissions/add", dependencies=[Depends(auth)])
    async def add_permission(request: Request):
        from vesper import permissions

        body = await json_body(request)
        kind = body.get("kind") if isinstance(body, dict) else None
        rule = body.get("rule") if isinstance(body, dict) else None
        if kind not in permissions.GUARDS or not isinstance(rule, str):
            raise HTTPException(400, "Send kind (deny or ask) and a rule.")
        try:
            permissions.add_guard(kind, rule)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except OSError as exc:
            raise HTTPException(500, f"The rule was not saved: {exc.strerror or exc}") from None
        return get_permissions()

    @app.get("/api/fallback", dependencies=[Depends(auth)])
    def fallback_state(order: int = 0):
        from vesper import fallback

        fb = fallback.settings()
        s = engine.settings
        out = {**fb, "order": None}
        if order:  # reads every provider's model list: a few seconds the first time
            out["order"] = fallback.chain_for(s["provider"], s["model"] or prov.PROVIDERS[s["provider"]].chat_model)
        return out

    @app.post("/api/fallback", dependencies=[Depends(auth)])
    async def fallback_save(request: Request):
        from vesper import fallback

        body = await json_body(request)
        if not isinstance(body, dict):
            raise HTTPException(400, "Send a JSON object.")
        try:
            saved = fallback.save(enabled=body["enabled"] if isinstance(body.get("enabled"), bool) else None,
                                  chain=body["chain"] if "chain" in body else False,
                                  routing=body["routing"] if isinstance(body.get("routing"), bool) else None)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {**saved, "order": None}

    @app.get("/api/update", dependencies=[Depends(auth)])
    def update_state(check: int = 0):
        """The newest release and the automatic-update setting. check=1 asks GitHub (at most
        once a day; the answer is kept). The desktop app installs it; the page shows it."""
        from vesper import updates

        info = updates.check(fetch=bool(check)) or {}
        return {"auto": updates.auto_on(), "current": updates.current(), "latest": info.get("latest"),
                "available": bool(info.get("available"))}

    @app.post("/api/update", dependencies=[Depends(auth)])
    async def update_save(request: Request):
        body = await json_body(request)
        if not isinstance(body, dict) or not isinstance(body.get("auto"), bool):
            raise HTTPException(400, 'Send {"auto": true} or {"auto": false}.')
        from vesper import onboarding

        onboarding.save_config({"auto_update": body["auto"]})
        return {"auto": body["auto"]}

    @app.get("/api/announcements", dependencies=[Depends(auth)])
    def announcements_state():
        from vesper import announcements

        return {"messages": announcements.messages()}

    @app.post("/api/announcements", dependencies=[Depends(auth)])
    async def announcements_close(request: Request):
        body = await json_body(request)
        if not isinstance(body, dict) or not isinstance(body.get("close"), str) or not 0 < len(body["close"]) <= 64:
            raise HTTPException(400, 'Send {"close": "<id of the message>"}.')
        from vesper import announcements

        announcements.close(body["close"])
        return {"ok": True}

    def plugin_call(fn, *args):
        from vesper import plugins

        try:
            return fn(*args)
        except plugins.PluginError as exc:
            raise HTTPException(400, str(exc)) from None

    def schedule_rows(note: str | None = None) -> dict:
        from vesper import schedules

        now = time.time()
        return {"schedules": [schedules.describe(r, now) for r in schedules.load()], "background": schedules.job_installed(), "note": note}

    @app.get("/api/schedules", dependencies=[Depends(auth)])
    def schedules_list():
        return schedule_rows()

    @app.post("/api/schedules", dependencies=[Depends(auth)])
    async def schedules_change(request: Request):
        """{"action": "add" | "change", "name", "prompt", "folder", "when", "mode", "model"?} |
        {"action": "run" | "pause" | "resume" | "remove", "name"}"""
        from vesper import schedules

        body = await json_body(request)
        body = body if isinstance(body, dict) else {}
        action, name = body.get("action"), body.get("name")
        fields = {k: body[k] for k in ("prompt", "folder", "when", "mode", "model") if body.get(k) is not None}
        if not isinstance(name, str) or not all(isinstance(v, str) and len(v) <= 20_000 for v in fields.values()):
            raise HTTPException(400, "A schedule needs a name, a prompt, a folder and a time.")

        def act() -> dict:
            note = None
            if action == "add":
                schedules.add(name, fields.get("prompt", ""), fields.get("folder", ""), fields.get("when", ""),
                              fields.get("mode", "ask"), fields.get("model"))
                note = None if schedules.job_installed() else schedules.install_job()
            elif action == "change":
                schedules.change(name, **fields)
            elif action in ("pause", "resume"):
                schedules.pause(name, action == "pause")
            elif action == "run":
                schedules.start(name)
            elif action == "remove":
                schedules.remove(name)
                if not schedules.load():
                    schedules.remove_job()
            else:
                raise HTTPException(400, "Unknown action.")
            return schedule_rows(note)

        try:
            return await run_in_threadpool(act)
        except (schedules.ScheduleError, OSError) as exc:
            raise HTTPException(400, str(exc)) from None

    @app.get("/api/plugins", dependencies=[Depends(auth)])
    def plugins_list():
        from vesper import plugins

        return {"plugins": plugins.overview()}

    @app.get("/api/plugins/search", dependencies=[Depends(auth)])
    def plugins_search(q: str = ""):
        from vesper import plugins

        return plugin_call(plugins.offers, q[:200])

    @app.post("/api/plugins", dependencies=[Depends(auth)])
    async def plugins_change(request: Request):
        """{"action": "install", "name", "digest"?} | {"action": "enable" | "disable" | "remove", "name"}"""
        from vesper import plugins

        body = await json_body(request)
        name, action = (body.get("name"), body.get("action")) if isinstance(body, dict) else (None, None)
        if not isinstance(name, str) or not name.strip() or len(name) > 500:
            raise HTTPException(400, "Name a plugin.")
        if action == "install":
            digest = body.get("digest")
            return await run_in_threadpool(plugin_call, plugins.install_reviewed, name.strip(),
                                           digest if isinstance(digest, str) else None)
        if action in ("enable", "disable"):
            plugin_call(plugins.set_enabled, name, action == "enable")
        elif action == "remove":
            plugin_call(plugins.remove, name)
        else:
            raise HTTPException(400, "Unknown action.")
        return {"plugins": plugins.overview()}

    @app.get("/api/labs", dependencies=[Depends(auth)])
    def labs_list():
        from vesper import labs

        return {"labs": [{**m, "status": labs.status(m["id"])} for m in labs.available()]}

    @app.post("/api/labs/{lab_id}/install", dependencies=[Depends(auth)])
    def labs_install(lab_id: str, docker: int = 0, large: int = 1):
        from vesper import labs

        if not LAB_ID.match(lab_id) or labs.manifest(lab_id) is None:
            raise HTTPException(404, "no such lab")

        def events():
            for event, data in labs.install(lab_id, include_large=bool(large), want_docker=bool(docker)):
                yield f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.post("/api/labs/{lab_id}/uninstall", dependencies=[Depends(auth)])
    def labs_uninstall(lab_id: str):
        from vesper import labs

        if not LAB_ID.match(lab_id):
            raise HTTPException(404, "no such lab")
        return labs.uninstall(lab_id)

    @app.get("/api/local-models", dependencies=[Depends(auth)])
    def local_models():
        from vesper import localmodels

        return {"machine": localmodels.machine(), "models": localmodels.catalog()}

    @app.post("/api/local-models/{model_id}/install", dependencies=[Depends(auth)])
    def local_model_install(model_id: str):
        from vesper import localmodels

        if not LAB_ID.match(model_id) or not any(m["id"] == model_id for m in localmodels.CATALOG):
            raise HTTPException(404, "no such model")

        def events():
            for event, data in localmodels.install(model_id):
                yield f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.post("/api/local-engine/install", dependencies=[Depends(auth)])
    def local_engine_install():
        from vesper import localmodels

        def events():
            for event, data in localmodels.install_engine():
                yield f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/api/busy", dependencies=[Depends(auth)])
    def busy():
        return {"working": engine.busy_count()}

    @app.get("/api/notices", dependencies=[Depends(auth)])
    def notices():
        return answer_stream(engine.notices())

    @app.get("/api/sessions", dependencies=[Depends(auth)])
    def sessions(limit: int = 100, q: str = ""):
        if len(q) > 200:
            raise HTTPException(400, "Search must be at most 200 characters.")
        return {"sessions": engine.saved_sessions(max(1, min(int(limit), 500)), query=q)}

    @app.get("/api/sessions/{session_id}", dependencies=[Depends(auth)])
    def session(session_id: str):
        found = engine.saved_session(session_id) if SESSION_ID.match(session_id) else None
        if found is None:
            raise HTTPException(404, "That conversation is not in the history.")
        return found

    @app.get("/api/sessions/{session_id}/export", dependencies=[Depends(auth)])
    def export_session(session_id: str, format: str = "md", thinking: bool = False):
        from vesper import export

        if format not in export.FORMATS:
            raise HTTPException(400, "The format must be md or html.")
        db = engine.history_db()
        row = db.get_session(session_id) if db is not None and SESSION_ID.match(session_id) else None
        if row is None:
            raise HTTPException(404, "That conversation is not in the history.")
        text = export.render(row, db.load_messages(row["id"]), format, thinking)
        return {"name": export.file_name(row, format), "text": text}

    @app.delete("/api/sessions/{session_id}", dependencies=[Depends(auth)])
    def delete_session(session_id: str):
        if not SESSION_ID.match(session_id):
            raise HTTPException(400, "That is not a session id.")
        engine.delete_saved_session(session_id)
        return {"ok": True}

    @app.post("/api/sessions/{session_id}/sidebar", dependencies=[Depends(auth)])
    async def sidebar_session(request: Request, session_id: str):
        body = await json_body(request)
        db = engine.history_db()
        row = db.get_session(session_id) if db is not None and SESSION_ID.match(session_id) else None
        if row is None:
            raise HTTPException(404, "That conversation is not in the history.")
        if not isinstance(body, dict) or not body or set(body) - {"pinned", "archived", "unread", "completed", "section", "position"}:
            raise HTTPException(400, "Send valid sidebar settings.")
        for key, value in body.items():
            if key in ("pinned", "archived", "unread", "completed") and type(value) is not bool:
                raise HTTPException(400, f"{key} must be true or false.")
            if key == "section" and (not isinstance(value, str) or len(value) > 80 or any(ord(c) < 32 for c in value)):
                raise HTTPException(400, "Section must be a short single-line name.")
            if key == "position" and (type(value) is not int or not 0 <= value <= 1_000_000):
                raise HTTPException(400, "Invalid position.")
        db.update_sidebar(row["id"], body)
        return {"ok": True}

    @app.post("/api/sessions/{session_id}/fork", dependencies=[Depends(auth)])
    def fork_session(session_id: str):
        db = engine.history_db()
        row = db.get_session(session_id) if db is not None and SESSION_ID.match(session_id) else None
        if row is None:
            raise HTTPException(404, "That conversation is not in the history.")
        with engine._sessions_lock:
            if any(entry["session"].id == row["id"] and entry["lock"].locked() for entry in engine._sessions.values()):
                raise HTTPException(409, "Wait for the conversation to finish before forking it.")
            sid = db.fork_session(row["id"])
        return {"id": sid}

    @app.post("/api/sessions/{session_id}/rename", dependencies=[Depends(auth)])
    async def rename_session(request: Request, session_id: str):
        body = await json_body(request)
        title = body.get("title") if isinstance(body, dict) else None
        if not SESSION_ID.match(session_id) or not isinstance(title, str) or not title.strip():
            raise HTTPException(400, "Send a title.")
        engine.rename_chat(session_id, " ".join(title.split())[:80])
        return {"ok": True}

    @app.post("/api/chats/{chat_id}/rewind", dependencies=[Depends(auth)])
    async def rewind_chat(request: Request, chat_id: str):
        body = await json_body(request)
        if not CHAT_ID.match(chat_id) or not isinstance(body, dict):
            raise HTTPException(400, "chat_id must be 1-64 letters, digits, - or _.")
        sid, n, expect, turn = body.get("session_id"), body.get("from_end"), body.get("text"), body.get("turn")
        if turn is not None and (not isinstance(turn, str) or not re.fullmatch(r"vesper-turn-\d{1,20}", turn)):
            raise HTTPException(400, "Bad turn id.")
        if sid is not None and (not isinstance(sid, str) or not SESSION_ID.match(sid)):
            raise HTTPException(400, "Bad session id.")
        if not isinstance(n, int) or isinstance(n, bool) or n < 0:
            raise HTTPException(400, "from_end must be a number from 0.")
        if expect is not None and not isinstance(expect, str):
            raise HTTPException(400, "text must be a string.")
        return await run_in_threadpool(engine.rewind_chat, chat_id, sid, n, expect, bool(body.get("files")), turn)

    @app.post("/api/chats/{chat_id}/steer", dependencies=[Depends(auth)])
    async def steer_chat(request: Request, chat_id: str):
        body = await json_body(request)
        text = body.get("text") if isinstance(body, dict) else None
        if not CHAT_ID.match(chat_id) or not isinstance(text, str) or not text.strip() or len(text) > MAX_QUESTION_CHARS:
            raise HTTPException(400, "Send {\"text\": \"...\"} for a chat id of 1-64 letters, digits, - or _.")
        return {"accepted": engine.steer_chat(chat_id, text)}

    @app.post("/api/chats/{chat_id}/stop", dependencies=[Depends(auth)])
    def stop_chat(chat_id: str):
        if not CHAT_ID.match(chat_id):
            raise HTTPException(400, "chat_id must be 1-64 letters, digits, - or _.")
        return {"stopped": engine.stop_chat(chat_id)}

    @app.delete("/api/chats/{chat_id}", dependencies=[Depends(auth)])
    def forget_chat(chat_id: str):
        if CHAT_ID.match(chat_id):
            engine.forget_chat(chat_id)
        return {"ok": True}

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    if (WEB_DIR / "assets").is_dir():  # Vite/React build output
        app.mount("/assets", StaticFiles(directory=WEB_DIR / "assets"), name="assets")
    return app
