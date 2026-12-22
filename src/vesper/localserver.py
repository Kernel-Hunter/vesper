"""Start a local model server when its model is picked, and stop it when the model changes or Vesper quits.

`config.json` maps a model to the command that serves it:

    "local_servers": {"colibri/huihui-35b": "~/colibri-models/start-35b.sh"}

Only a server Vesper started is stopped. One that was already running is left alone.
"""

from __future__ import annotations

import atexit
import json
import os
import signal
import subprocess
import threading
import time
import urllib.request

from vesper import providers as prov
from vesper.providers import child_env

READY_TIMEOUT = 600  # seconds; a big model loads from disk on its first start

_lock = threading.Lock()
_state: dict = {"proc": None, "key": None}


def _commands() -> dict:
    try:
        saved = json.loads((prov.HOME / "config.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    servers = saved.get("local_servers") if isinstance(saved, dict) else None
    return servers if isinstance(servers, dict) else {}


def models_for(provider: str) -> list[str]:
    """The models of `provider` that have a start command."""
    return [k.split("/", 1)[1] for k in _commands() if isinstance(k, str) and k.startswith(provider + "/")]


def _serving(base_url: str, model: str) -> bool:
    try:
        with urllib.request.urlopen(base_url.rstrip("/") + "/models", timeout=2) as r:
            data = json.load(r)
    except Exception:  # noqa: BLE001 - not up yet
        return False
    return any(m.get("id") == model for m in data.get("data", []) if isinstance(m, dict))


def use(provider: str | None, model: str | None, notify=None) -> None:
    """Make sure the server for provider/model runs, and stop the one Vesper started for another model."""
    key = f"{provider}/{model}"
    with _lock:
        proc = _state["proc"]
        if _state["key"] == key and proc is not None and proc.poll() is None:
            return
        _stop()
        command = _commands().get(key)
        p = prov.PROVIDERS.get(provider or "")
        if not command or p is None or not p.local:
            return
        base = prov._base_url(p) or ""
        if _serving(base, model or ""):
            return
        if notify:
            notify(f"Starting the local server for {key}…")
        logs = prov.HOME / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        log_path = logs / f"server-{(model or 'model').replace('/', '_')}.log"
        group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} if os.name == "nt"
                 else {"start_new_session": True})  # Ctrl+C in the terminal stops an answer, not the server
        command = os.path.expanduser(command)
        if os.name == "nt" and os.path.isfile(command):
            command = f'"{command}"'  # a script in a folder with a space in its name (C:\Users\Jo Smith\...)
        with open(log_path, "ab") as log:
            proc = subprocess.Popen(command, shell=True, stdout=log, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, env=child_env(), **group)
        _state.update(proc=proc, key=key)
        deadline = time.monotonic() + READY_TIMEOUT
        while not _serving(base, model or ""):
            if proc.poll() is not None or time.monotonic() > deadline:
                _stop()
                raise RuntimeError(f"The local server for {key} did not start. See {log_path}.")
            time.sleep(1)


def _stop() -> None:
    proc, _state["proc"], _state["key"] = _state["proc"], None, None
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":  # the shell and the server it started
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
        proc.wait(10)
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)  # the whole group: a shell script and the server it runs
        proc.wait(10)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(5)
    except ProcessLookupError:
        pass


def stop() -> None:
    """Stop the server Vesper started, if any."""
    with _lock:
        _stop()


atexit.register(stop)
