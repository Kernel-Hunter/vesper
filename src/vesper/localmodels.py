"""Install local models from inside Vesper.

When a local provider is picked and no model is set up, the model picker shows a
catalog of recommended (uncensored) models, each with how it fits this machine and
an Install button. Installing downloads the GGUF, converts it for the Colibri engine
(`coli import`), writes a start script, and registers it under `local_servers` in
config.json, so `localserver` can start it on selection.

Colibri is the engine here (Metal/CUDA/Vulkan/CPU, picked by `coli`). The `coli`
binary is the user's Colibri install; without it, install reports how to get it.

Public API: `machine()`, `catalog()`, `compat()`, `installed_ids()`, `install(id)`
(a generator of `(event, data)` to stream), and `command(argv)` for `vesper model`.
"""

from __future__ import annotations

import http.client
import json
import shlex
import os
import platform
import queue
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from vesper.providers import child_env

HF = "https://huggingface.co"
MODELS_DIR = Path.home() / "colibri-models"
ENGINE_DIR = Path.home() / ".vesper" / "colibri"  # where "Set up Colibri" clones Colibri
SETUP_HOME = Path.home() / ".vesper" / "colibri-setup"  # COLI_SETUP_HOME for our installs (not the user's own)
COLIBRI_REPO = "https://github.com/JustVugg/colibri"

# Curated uncensored models for the Colibri (local) provider, ordered by the memory they need. Every repo and
# file was checked on Hugging Face; download_gb is the real file size, rounded up.
CATALOG: list[dict] = [
    {
        "id": "qwen3-4b-abliterated", "provider": "colibri",
        "name": "Qwen3-4B (abliterated)",
        "repo": "mradermacher/Qwen3-4B-abliterated-GGUF", "file": "Qwen3-4B-abliterated.Q4_K_M.gguf",
        "download_gb": 3, "ram_min_gb": 6, "ram_good_gb": 8, "ctx": 32768, "moe": False,
        "summary": "Uncensored dense 4B, Q4_K_M. Runs on almost any machine; good for quick tasks.",
    },
    {
        "id": "qwen3-8b-abliterated", "provider": "colibri",
        "name": "Qwen3-8B (abliterated)",
        "repo": "mradermacher/Qwen3-8B-abliterated-GGUF", "file": "Qwen3-8B-abliterated.Q4_K_M.gguf",
        "download_gb": 6, "ram_min_gb": 8, "ram_good_gb": 12, "ctx": 32768, "moe": False,
        "summary": "Uncensored dense 8B, Q4_K_M. The sweet spot for 8 to 16 GB machines.",
    },
    {
        "id": "qwen3-14b-abliterated", "provider": "colibri",
        "name": "Qwen3-14B (abliterated)",
        "repo": "mradermacher/Qwen3-14B-abliterated-GGUF", "file": "Qwen3-14B-abliterated.Q4_K_M.gguf",
        "download_gb": 9, "ram_min_gb": 12, "ram_good_gb": 16, "ctx": 32768, "moe": False,
        "summary": "Uncensored dense 14B, Q4_K_M. Steadier multi-step reasoning than the smaller ones.",
    },
    {
        "id": "huihui-35b", "provider": "colibri",
        "name": "Huihui Qwen3.6-35B-A3B (abliterated)",
        "repo": "huihui-ai/Huihui-Qwen3.6-35B-A3B-abliterated-MTP-GGUF",
        "file": "Huihui-Qwen3.6-35B-A3B-abliterated-ggml-model-Q4_K.gguf",
        "download_gb": 22, "ram_min_gb": 16, "ram_good_gb": 24, "ctx": 32768, "moe": True,
        "summary": "Uncensored 35B mixture-of-experts (3B active per token), Q4_K. Fast for its size.",
    },
    {
        "id": "qwen3-32b-abliterated", "provider": "colibri",
        "name": "Qwen3-32B (abliterated)",
        "repo": "mradermacher/Qwen3-32B-abliterated-GGUF", "file": "Qwen3-32B-abliterated.Q4_K_M.gguf",
        "download_gb": 20, "ram_min_gb": 24, "ram_good_gb": 32, "ctx": 32768, "moe": False,
        "summary": "Uncensored dense 32B, Q4_K_M. The strongest here; wants a big machine or a GPU.",
    },
]


# ------------------------------------------------------------------- machine
def _ram_gb() -> int:
    try:
        if platform.system() == "Darwin":
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5)
            return round(int(out.stdout.strip()) / 1024**3)
        if hasattr(os, "sysconf") and "SC_PHYS_PAGES" in os.sysconf_names:
            return round(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1024**3)
        if platform.system() == "Windows":
            import ctypes
            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("m", ctypes.c_ulong), ("t", ctypes.c_ulonglong),
                            ("a", ctypes.c_ulonglong), *[(c, ctypes.c_ulonglong) for c in "bcdef"]]
            s = MS(); s.l = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
            return round(s.t / 1024**3)
    except Exception:  # noqa: BLE001
        pass
    return 0


def _vram_gb() -> int:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5)
        if out.returncode == 0 and out.stdout.strip():
            return round(max(int(x) for x in out.stdout.split()) / 1024)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return 0


def _coli() -> str | None:
    """The Colibri launcher: $COLIBRI_HOME, on PATH, or in the engine we cloned."""
    from vesper.providers import refresh_keys
    refresh_keys()  # pick up COLIBRI_HOME from ~/.vesper/.env if set there
    names = ("coli.cmd", "coli") if platform.system() == "Windows" else ("coli",)
    home = os.getenv("COLIBRI_HOME")  # a checkout already on this machine (set by the user)
    bases = ([Path(home) / "c", Path(home)] if home else []) + [ENGINE_DIR / "c", ENGINE_DIR]
    hit = shutil.which("coli")
    if hit:
        return hit
    for base in bases:
        for name in names:
            p = base / name
            if p.is_file():
                return str(p)
    return None


def machine() -> dict:
    sysname = {"Darwin": "mac", "Windows": "windows", "Linux": "linux"}.get(platform.system(), "linux")
    return {"ram_gb": _ram_gb(), "vram_gb": _vram_gb(), "os": sysname, "arch": platform.machine(),
            "has_engine": _coli() is not None}


# -------------------------------------------------------------------- compat
def compat(model: dict, mach: dict) -> dict:
    """How a model fits this machine. Colibri splits layers across GPU and RAM, so an NVIDIA
    card's VRAM counts toward the budget."""
    ram = mach.get("ram_gb", 0)
    vram = mach.get("vram_gb", 0)
    if ram <= 0:
        return {"status": "unknown", "fits": None, "reason": "Could not read this machine's memory."}
    have = ram + vram
    mem = f"{ram} GB RAM" + (f" + {vram} GB VRAM" if vram else "")
    if have >= model["ram_good_gb"]:
        return {"status": "good", "fits": True, "reason": f"Fits comfortably ({mem})."}
    if have >= model["ram_min_gb"]:
        note = " Mixture-of-experts, so this is workable." if model.get("moe") else " Expect slower output."
        return {"status": "tight", "fits": True, "reason": f"Runs, but tight ({mem}).{note}"}
    return {"status": "no", "fits": False,
            "reason": f"Needs about {model['ram_min_gb']} GB of memory; this machine has {mem}."}


def best_fit(models: list[dict]) -> str | None:
    """The strongest model that fits comfortably, else the strongest that runs at all.
    CATALOG is ordered by the memory each model needs, so the last match is the most capable one that fits."""
    for status in ("good", "tight"):
        hits = [m for m in models if m["compat"]["status"] == status]
        if hits:
            return hits[-1]["id"]
    return None


# ------------------------------------------------------------------ where models go
def _free_gb(path: Path) -> float:
    probe = Path(path)
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        return shutil.disk_usage(probe).free / 1024**3
    except OSError:
        return 0.0


def _fixed_drives() -> list[Path]:
    """The local hard disks (Windows drive letters); empty elsewhere."""
    if not _win():
        return []
    import ctypes
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    out = []
    for i in range(26):
        root = f"{chr(65 + i)}:\\"
        if mask & (1 << i) and ctypes.windll.kernel32.GetDriveTypeW(root) == 3:  # DRIVE_FIXED
            out.append(Path(root))
    return out


def configured_models_dir() -> Path | None:
    """A folder the user chose: VESPER_MODELS_DIR, or `models_dir` in config.json."""
    from vesper import onboarding
    chosen = os.getenv("VESPER_MODELS_DIR") or onboarding.load_config().get("models_dir")
    return Path(os.path.expanduser(str(chosen))) if chosen else None


_KINDS: dict[str, str] = {}


def drive_kind(path: Path) -> str:
    """"ssd", "hdd" or "unknown" for the disk holding `path` (Windows only). A model reads its experts
    from disk for every prompt, so on a spinning disk (about 30 MB/s) it takes minutes to answer."""
    if not _win():
        return "unknown"
    letter = (os.path.splitdrive(str(path))[0] or "")[:1].upper()
    if not letter:
        return "unknown"
    if not _KINDS:
        try:
            script = ("Get-Partition | Where-Object DriveLetter | ForEach-Object { $d = Get-PhysicalDisk | "
                      "Where-Object DeviceId -eq $_.DiskNumber; \"$($_.DriveLetter)=$($d.MediaType)\" }")
            out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                                 text=True, encoding="utf-8", errors="replace", timeout=30, stdin=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            for line in out.splitlines():
                key, _, media = line.strip().partition("=")
                if len(key) == 1:
                    _KINDS[key.upper()] = {"SSD": "ssd", "HDD": "hdd"}.get(media.strip().upper(), "unknown")
        except (OSError, subprocess.SubprocessError):
            pass
        _KINDS.setdefault("?", "unknown")
    return _KINDS.get(letter, "unknown")


def models_dir(need_gb: float = 0) -> Path:
    """Where a model of about `need_gb` goes: the folder the user chose, else ~/colibri-models, else
    (on Windows, where C: is often nearly full) another disk with room. Solid-state disks come first:
    a model on a hard drive is far too slow to use."""
    chosen = configured_models_dir()
    if chosen is not None:
        return chosen
    if not need_gb:
        return MODELS_DIR
    rank = {"ssd": 0, "unknown": 1, "hdd": 2}
    options = [(MODELS_DIR, MODELS_DIR)] + [(d / "colibri-models", d) for d in _fixed_drives()]
    fits = [(rank[drive_kind(drive)], -(_free_gb(drive)), i, folder) for i, (folder, drive) in enumerate(options)
            if _free_gb(folder) >= need_gb]
    if not fits:
        return MODELS_DIR
    # the home folder's disk keeps the lead among disks of the same kind
    best = min(fits, key=lambda f: (f[0], 0 if f[3] == MODELS_DIR else 1, f[1], f[2]))[3]
    if best != MODELS_DIR:
        from vesper import onboarding
        onboarding.save_config({"models_dir": str(best)})  # later models and the installed check use it too
    return best


def _model_dirs() -> list[Path]:
    """Every folder a model might be in."""
    out = [MODELS_DIR]
    chosen = configured_models_dir()
    if chosen is not None and chosen not in out:
        out.append(chosen)
    return out


# ------------------------------------------------------------------ installed
def _config_path() -> Path:
    from vesper.providers import HOME  # the one place that resolves VESPER_HOME; onboarding/localserver use it too
    return HOME / "config.json"


def _local_servers() -> dict:
    try:
        cfg = json.loads(_config_path().read_text(encoding="utf-8-sig"))
        servers = cfg.get("local_servers")
        return servers if isinstance(servers, dict) else {}
    except (OSError, ValueError):
        return {}


def installed_ids() -> set[str]:
    out = {k.split("/", 1)[1] for k in _local_servers() if k.startswith("colibri/")}
    for m in CATALOG:  # also count a model whose file is already on disk
        if any((d / m["id"] / m["file"]).is_file() and not (d / m["id"] / m["file"]).with_name(m["file"] + ".part").exists()
               for d in _model_dirs()):
            out.add(m["id"])
    return out


def catalog() -> list[dict]:
    """Every catalog model with its machine fit and whether it is installed."""
    mach = machine()
    done = installed_ids()
    models = [{**m, "compat": compat(m, mach), "installed": m["id"] in done} for m in CATALOG]
    best = best_fit(models)
    return [{**m, "recommended": m["id"] == best} for m in models]


# ------------------------------------------------------------------- install
def _ev(kind: str, message: str, **extra) -> tuple[str, dict]:
    return kind, {"message": message, **extra}


_DOWNLOADING: set[Path] = set()
_DOWNLOADING_LOCK = threading.Lock()


def _download(url: str, dest: Path, on_progress) -> None:
    """One download per file at a time: two writers would interleave in the same `.part`."""
    with _DOWNLOADING_LOCK:
        if dest in _DOWNLOADING:
            raise OSError(f"{dest.name} is already downloading. Wait for it to finish.")
        _DOWNLOADING.add(dest)
    try:
        _fetch_file(url, dest, on_progress)
    finally:
        with _DOWNLOADING_LOCK:
            _DOWNLOADING.discard(dest)


def _fetch_file(url: str, dest: Path, on_progress) -> None:
    """Download `url` to `dest`, resuming a partial file and retrying when the connection drops
    (a 20 GB model on a home connection will drop at least once)."""
    from vesper.webtools import _tls  # certifi's list: the packaged app has no usable system one

    tmp = dest.with_suffix(dest.suffix + ".part")
    headers = {"User-Agent": "vesper"}
    token = os.getenv("HF_TOKEN") or os.getenv("HUGGING_FACE_HUB_TOKEN")
    last = None
    for attempt in range(1, 13):
        have = tmp.stat().st_size if tmp.is_file() else 0
        req = urllib.request.Request(url, headers={**headers, **({"Range": f"bytes={have}-"} if have else {})})
        if token:  # not repeated to the CDN host Hugging Face redirects to
            req.add_unredirected_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=60, context=_tls()) as r:  # noqa: S310 (fixed huggingface https URL)
                resumed = have > 0 and r.status == 206
                if have and not resumed:
                    have = 0  # the server sent the whole file again
                total = have + int(r.headers.get("Content-Length") or 0)
                done, pct = have, -1
                with open(tmp, "ab" if resumed else "wb") as f:
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
                        done += len(chunk)
                        if total and done * 100 // total != pct:
                            pct = done * 100 // total
                            on_progress(f"Downloading… {pct}% ({done // 1024**2} of {total // 1024**2} MB)")
                if total and done < total:
                    raise http.client.IncompleteRead(b"")
            tmp.replace(dest)
            return
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and have:  # asked for bytes past the end
                if (exc.headers or {}).get("Content-Range", f"bytes */{have}") == f"bytes */{have}":
                    tmp.replace(dest)  # the file is already whole
                    return
                tmp.unlink()  # longer than the real file: start over
            if exc.code in (401, 403, 404):
                raise OSError(f"Hugging Face answered {exc.code} for {url}") from exc
            last = exc
        except (OSError, http.client.HTTPException) as exc:
            last = exc
        on_progress(f"Connection lost ({str(last)[:80]}); resuming in a moment ({attempt} of 12)…")
        time.sleep(min(30, 2 * attempt))
    raise OSError(f"The download kept failing: {last}")


def _register(model: dict, script: Path) -> None:
    from vesper import onboarding
    servers = _local_servers()
    # localserver runs this string through the shell
    command = subprocess.list2cmdline([str(script)]) if _win() else shlex.quote(str(script))
    servers[f"colibri/{model['id']}"] = command
    onboarding.save_config({"local_servers": servers})


def _win() -> bool:
    return platform.system() == "Windows"


def _clone_colibri():
    """Clone COLIBRI_REPO into ENGINE_DIR. Yields (event, data); ends with a step or an error."""
    git = shutil.which("git")
    if git is None:
        yield _ev("error", "git is required to download Colibri. Install git, then try again.")
        return
    yield _ev("phase", "Downloading Colibri (git clone)")
    ENGINE_DIR.parent.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run([git, "clone", "--depth", "1", COLIBRI_REPO, str(ENGINE_DIR)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800, env=child_env())
    except (OSError, subprocess.SubprocessError) as exc:
        yield _ev("error", f"git clone failed: {str(exc)[:160]}")
        return
    if r.returncode != 0 and not (ENGINE_DIR / "c").is_dir():
        yield _ev("error", f"git clone failed: {(r.stderr or r.stdout or '').strip()[:200]}")
        return
    yield _ev("step", "Colibri downloaded")


def _setup_config(folder: Path) -> dict | None:
    """What `coli setup` recorded for `folder`: the launcher, engine, env and args `coli start` runs.

    The launcher is not always our checkout's: on a machine with no compiler, setup fetches a
    prebuilt engine into SETUP_HOME/runtime, with its own launcher next to it."""
    try:
        cfg = json.loads((SETUP_HOME / "setup.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(cfg, dict) or not cfg.get("launcher") or not isinstance(cfg.get("args"), list):
        return None
    try:  # never reuse a configuration left by another model's install
        def same(a: Path, b: Path) -> bool:  # Windows: case, short names and \\?\ prefixes differ
            try:
                return a.samefile(b)
            except OSError:
                return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))

        if not cfg.get("model_dir") or not same(Path(cfg["model_dir"]), folder):
            return None
    except OSError:
        return None
    return cfg


def _serve_argv(model: dict, cfg: dict) -> list[str]:
    """`coli start`'s command, as a plain API server on Vesper's port with Vesper's model id."""
    launcher = str(cfg["launcher"])
    if _win():  # the launcher is a Python script; coli.cmd beside it finds Python on Windows
        cmd = Path(launcher).with_name("coli.cmd")
        launcher = str(cmd) if cmd.is_file() else launcher
    args = [str(a) for a in cfg["args"]]
    if args and args[0] == "web":  # web = serve + chat UI; Vesper is the UI
        args[0] = "serve"
    for flag, value in (("--host", "127.0.0.1"), ("--port", "8000"), ("--model-id", model["id"])):
        if flag in args and args.index(flag) + 1 < len(args):
            args[args.index(flag) + 1] = value
        else:
            args += [flag, value]
    return [launcher, *args]


def _write_start_script(model: dict, argv: list[str], env: dict, base: Path | None = None) -> Path:
    """Write the per-model start script localserver runs (shell=True). .cmd on Windows, .sh elsewhere."""
    base = base or MODELS_DIR
    base.mkdir(parents=True, exist_ok=True)
    mid = model["id"]
    note = f'Start {model["name"]} on Colibri. Then: vesper --model colibri/{mid}'
    if _win():
        lines = ["@echo off", "chcp 65001 >nul", f"rem {note}"] + [f'set "{k}={v}"' for k, v in env.items()]
        launcher = argv[0]
        # A .cmd launcher must be `call`ed, or this script ends where the launcher does and cmd asks "Terminate batch job?"
        lines.append(("call " if launcher.lower().endswith((".cmd", ".bat")) else "") + subprocess.list2cmdline(argv))
        script = base / f"start-{mid}.cmd"
        script.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
        return script
    exports = [f"export {k}={shlex.quote(str(v))}" for k, v in env.items()]
    script = base / f"start-{mid}.sh"
    script.write_text("\n".join(["#!/bin/sh", f"# {note}", *exports, "exec " + shlex.join(argv)]) + "\n",
                      encoding="utf-8")
    script.chmod(0o755)
    return script


def _stream(cmd: list[str], timeout: int, env: dict | None = None):
    """Run `cmd`, yielding ("progress", ...) events with its latest output line (at most one every
    two seconds). Returns (exit code or None after a timeout, last lines of output)."""
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", env=env or child_env(),
                                **({"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if _win() else {}))
    except OSError as exc:
        return 127, str(exc)
    lines: queue.Queue = queue.Queue()

    def pump() -> None:
        for line in proc.stdout:
            lines.put(line.rstrip())
        lines.put(None)

    threading.Thread(target=pump, daemon=True).start()
    tail: list[str] = []
    deadline = time.monotonic() + timeout
    last_shown = 0.0
    while True:
        if time.monotonic() > deadline:  # checked every line, so constant output cannot outrun it
            if _win():
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
            else:
                proc.kill()
            return None, "\n".join(tail)
        try:
            line = lines.get(timeout=1)
        except queue.Empty:
            continue
        if line is None:
            break
        if line.strip():
            tail = (tail + [line])[-15:]
            if time.monotonic() - last_shown > 2:
                last_shown = time.monotonic()
                yield _ev("progress", line.strip()[:160])
    return proc.wait(), "\n".join(tail)


def install(model_id: str):
    """Install a catalog model. Ensure Colibri, download GGUF, import, build its engine, register.

    The engine is per model family, so after import we run `coli setup --model-dir <folder>
    --backend auto`, which builds or fetches the engine this model needs with a CPU fallback."""
    model = next((m for m in CATALOG if m["id"] == model_id), None)
    if model is None:
        yield _ev("error", f"No model named {model_id!r}.")
        return
    if not model.get("repo"):
        yield _ev("error", f"{model['name']} has no download source configured; set it up with `coli setup`.")
        return

    yield _ev("start", model["name"], id=model_id)

    coli = _coli()
    if coli is None:  # one click: fetch Colibri first
        for ev in _clone_colibri():
            yield ev
            if ev[0] == "error":
                return
        coli = _coli()
        if coli is None:
            yield _ev("error", "Colibri was downloaded but the coli launcher was not found.")
            return

    base = models_dir(model["download_gb"] + 4)
    folder = base / model_id
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        yield _ev("error", f"Cannot create {folder}: {exc.strerror or exc}")
        return
    gguf = folder / model["file"]
    part = gguf.with_name(gguf.name + ".part")
    have_gb = (part.stat().st_size if part.is_file() else 0) / 1024**3
    if not (gguf.is_file() and gguf.stat().st_size > 0) and _free_gb(folder) + have_gb < model["download_gb"] + 3:
        yield _ev("error", f"Not enough disk space in {folder.anchor or folder}: this model needs about "
                           f"{model['download_gb'] + 3} GB free and {_free_gb(folder):.0f} GB is free. Free some space, or set "
                           "VESPER_MODELS_DIR to a folder on a bigger disk.")
        return
    yield _ev("step", f"Model folder: {folder}")
    if drive_kind(folder) == "hdd":
        yield _ev("warn", f"{folder.anchor} is a hard drive: this model will answer very slowly from it. "
                          "Use a solid-state disk (set VESPER_MODELS_DIR to a folder on one).")

    if gguf.is_file() and gguf.stat().st_size > 0:
        yield _ev("step", "GGUF already downloaded")
    else:
        url = f"{HF}/{model['repo']}/resolve/main/{model['file']}"
        yield _ev("phase", f"Downloading {model['download_gb']} GB — this takes a while (it resumes if interrupted)")
        updates: queue.Queue = queue.Queue()

        def work() -> None:
            try:
                _download(url, gguf, lambda m: updates.put(("progress", m)))
                updates.put(("done", None))
            except Exception as exc:  # noqa: BLE001
                updates.put(("error", exc))

        threading.Thread(target=work, daemon=True).start()
        while True:
            kind, value = updates.get()
            if kind == "progress":
                yield _ev("progress", value)
            elif kind == "error":
                yield _ev("error", f"Download failed: {str(value)[:200]}")
                return
            else:
                break
        yield _ev("step", "Download complete")

    yield _ev("phase", "Converting for Colibri (coli import)")
    converted = folder / "config.json"  # import writes config.json + a GGUF pointer into --out
    if converted.is_file():
        yield _ev("step", "Already converted")
    else:
        code, tail = yield from _stream([coli, "import", str(gguf), "--out", str(folder), "--mode", "link", "--auto-tier"], 3600)
        if code != 0 and not converted.is_file():
            yield _ev("error", "coli import timed out." if code is None else f"coli import failed: {tail[-300:]}")
            return
        yield _ev("step", "Converted")

    # Build or fetch the engine for THIS model's family (--backend auto: CUDA, then Vulkan, then CPU).
    yield _ev("phase", "Setting up the engine for this model (coli setup; builds or fetches, with a CPU fallback)")
    # Our own COLI_SETUP_HOME: the user's `coli start` choice stays theirs, and a prebuilt engine
    # fetched for one model is shared by the next.
    setup_env = {"COLI_SETUP_HOME": str(SETUP_HOME)}
    code, tail = yield from _stream(
        [coli, "setup", "--model-dir", str(folder), "--backend", "auto",
         "--host", "127.0.0.1", "--port", "8000", "--no-start", "--no-browser", "--yes"],
        5400, env={**os.environ, **setup_env, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    if code is None:
        yield _ev("error", "Engine setup timed out (90 min). Build it by hand: see github.com/JustVugg/colibri.")
        return
    if code != 0:
        yield _ev("error", f"Engine setup failed: {tail[-300:]}")
        return
    cfg = _setup_config(folder)
    if cfg is None:
        yield _ev("error", f"Engine setup finished but recorded no configuration in {SETUP_HOME}.")
        return
    yield _ev("step", f"Engine ready ({cfg.get('backend') or 'cpu'}, {cfg.get('engine_source') or 'local'})")

    env = {**{str(k): str(v) for k, v in (cfg.get("env") or {}).items()}, **setup_env}
    script = _write_start_script(model, _serve_argv(model, cfg), env, base)
    _register(model, script)
    yield _ev("done", f"{model['name']} is installed. Pick colibri/{model_id} in the model picker to use it.",
              model_id=model_id)


# -------------------------------------------------------------- engine install
def engine_installed() -> bool:
    return _coli() is not None


def install_engine():
    """Download Colibri (clone into ENGINE_DIR) and verify its launcher runs.

    The native engine is per model family, so the actual engine build/fetch happens on the
    first model install (`coli setup --model-dir`), not here. Yields (event, data) to stream."""
    existing = _coli()
    if existing:
        yield _ev("done", "Colibri is already installed.", path=existing)
        return

    yield _ev("start", "Colibri")
    if (ENGINE_DIR / ".git").is_dir() or (ENGINE_DIR / "c").is_dir():
        yield _ev("step", "Already downloaded")
    else:
        for ev in _clone_colibri():
            yield ev
            if ev[0] == "error":
                return

    coli = _coli()
    if coli is None:
        yield _ev("error", "Downloaded, but the coli launcher was not found. Install by hand: github.com/JustVugg/colibri.")
        return
    try:  # the launcher is a Python 3.10+ script; confirm it runs before we call it an install
        ok = subprocess.run([coli, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                            timeout=120, env=child_env()).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    if not ok:
        yield _ev("error", "Colibri is downloaded but could not run. It needs Python 3.10+ on PATH; install Python, then retry.")
        return
    yield _ev("done", "Colibri is installed. Install a model and its engine is set up on first install.", path=coli)


# ---------------------------------------------------------------------- CLI
def command(argv: list[str]) -> int:
    from vesper.ui import console, err_console

    args = list(argv)
    sub = args[0] if args else "list"
    if sub in ("-h", "--help", "help"):
        console.print("Usage: vesper model list | install <id> | engine")
        return 0

    if sub in ("list", "ls"):
        mach = machine()
        console.print(f"[dim]This machine: {mach['ram_gb']} GB RAM"
                      + (f", {mach['vram_gb']} GB VRAM" if mach["vram_gb"] else "")
                      + f", {mach['os']}/{mach['arch']}"
                      + ("" if mach["has_engine"] else "  (Colibri not installed)") + "[/dim]")
        for m in catalog():
            tag = "installed" if m["installed"] else m["compat"]["status"]
            best = "  [green]best fit[/green]" if m.get("recommended") else ""
            console.print(f"[bold]{m['id']}[/bold] — {m['name']}  ({tag}){best} — {m['compat']['reason']}")
        return 0

    if sub == "install":
        if len(args) < 2:
            err_console.print("Usage: vesper model install <id>  (see: vesper model list)")
            return 2
        for event, data in install(args[1]):
            tag = {"error": "[red]x", "phase": "[bold]#", "done": "[green]ok"}.get(event, " ")
            console.print(f"{tag} {data['message']}")
            if event == "error":
                return 1
        return 0

    if sub == "engine":
        for event, data in install_engine():
            tag = {"error": "[red]x", "phase": "[bold]#", "done": "[green]ok"}.get(event, " ")
            console.print(f"{tag} {data['message']}")
            if event == "error":
                return 1
        return 0

    err_console.print(f"Unknown: vesper model {sub}. Use list | install <id> | engine.")
    return 2
