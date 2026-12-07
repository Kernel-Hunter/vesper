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

import json
import os
import platform
import shutil
import subprocess
import urllib.request
from pathlib import Path

HF = "https://huggingface.co"
MODELS_DIR = Path.home() / "colibri-models"
ENGINE_DIR = Path.home() / ".vesper" / "colibri"  # where "Install engine" clones Colibri
COLIBRI_REPO = "https://github.com/JustVugg/colibri"

# Curated uncensored models for the Colibri (local) provider. Verified GGUF repos.
CATALOG: list[dict] = [
    {
        "id": "huihui-35b", "provider": "colibri",
        "name": "Huihui Qwen3.6-35B-A3B (abliterated)",
        "repo": "", "file": "Huihui-Qwen3.6-35B-A3B-abliterated-ggml-model-Q4_K.gguf",
        "download_gb": 20, "ram_min_gb": 16, "ram_good_gb": 24, "ctx": 32768, "moe": True,
        "summary": "Uncensored 35B mixture-of-experts (3B active), Q4_K. Fast for its size; the default lab model.",
    },
    {
        "id": "qwen3-14b-abliterated", "provider": "colibri",
        "name": "Qwen3-14B (abliterated)",
        "repo": "mradermacher/Qwen3-14B-abliterated-GGUF", "file": "Qwen3-14B-abliterated.Q4_K_M.gguf",
        "download_gb": 9, "ram_min_gb": 12, "ram_good_gb": 16, "ctx": 32768, "moe": False,
        "summary": "Uncensored dense 14B, Q4_K_M. All params active — steadier reasoning than the 35B-A3B, and lighter.",
    },
    {
        "id": "qwen3-32b-abliterated", "provider": "colibri",
        "name": "Qwen3-32B (abliterated)",
        "repo": "mradermacher/Qwen3-32B-abliterated-GGUF", "file": "Qwen3-32B-abliterated.Q4_K_M.gguf",
        "download_gb": 20, "ram_min_gb": 24, "ram_good_gb": 32, "ctx": 32768, "moe": False,
        "summary": "Uncensored dense 32B, Q4_K_M. The strongest of these; wants a big machine or GPU offload.",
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
    ram = mach.get("ram_gb", 0)
    if ram <= 0:
        return {"status": "unknown", "fits": None, "reason": "Could not read this machine's memory."}
    if ram >= model["ram_good_gb"]:
        return {"status": "good", "fits": True, "reason": f"Fits comfortably ({ram} GB RAM)."}
    if ram >= model["ram_min_gb"]:
        note = " MoE, so this is workable." if model.get("moe") else " Expect swapping and slower output."
        vram = mach.get("vram_gb", 0)
        gpu = f" GPU offload ({vram} GB VRAM) helps." if vram >= 8 else ""
        return {"status": "tight", "fits": True, "reason": f"Runs but tight ({ram} GB RAM).{note}{gpu}"}
    return {"status": "no", "fits": False, "reason": f"Needs about {model['ram_min_gb']} GB RAM; this machine has {ram} GB."}


# ------------------------------------------------------------------ installed
def _config_path() -> Path:
    from vesper.providers import HOME  # the one place that resolves VESPER_HOME; onboarding/localserver use it too
    return HOME / "config.json"


def _local_servers() -> dict:
    try:
        cfg = json.loads(_config_path().read_text())
        servers = cfg.get("local_servers")
        return servers if isinstance(servers, dict) else {}
    except (OSError, ValueError):
        return {}


def installed_ids() -> set[str]:
    out = {k.split("/", 1)[1] for k in _local_servers() if k.startswith("colibri/")}
    for m in CATALOG:  # also count a model whose file is already on disk
        if (MODELS_DIR / m["id"] / m["file"]).is_file():
            out.add(m["id"])
    return out


def catalog() -> list[dict]:
    """Every catalog model with its machine fit and whether it is installed."""
    mach = machine()
    done = installed_ids()
    return [{**m, "compat": compat(m, mach), "installed": m["id"] in done} for m in CATALOG]


# ------------------------------------------------------------------- install
def _ev(kind: str, message: str, **extra) -> tuple[str, dict]:
    return kind, {"message": message, **extra}


def _download(url: str, dest: Path, on_progress) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "vesper"})
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 (fixed huggingface https URL)
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        pct = -1
        with open(tmp, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
                done += len(chunk)
                if total:
                    now = done * 100 // total
                    if now != pct and now % 5 == 0:
                        pct = now
                        on_progress(f"Downloading… {now}% ({done // 1024**2} of {total // 1024**2} MB)")
    tmp.replace(dest)


def _register(model: dict, script: Path) -> None:
    from vesper import onboarding
    servers = _local_servers()
    servers[f"colibri/{model['id']}"] = str(script)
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
                           capture_output=True, text=True, timeout=1800)
    except (OSError, subprocess.SubprocessError) as exc:
        yield _ev("error", f"git clone failed: {str(exc)[:160]}")
        return
    if r.returncode != 0 and not (ENGINE_DIR / "c").is_dir():
        yield _ev("error", f"git clone failed: {(r.stderr or r.stdout or '').strip()[:200]}")
        return
    yield _ev("step", "Colibri downloaded")


def _write_start_script(model: dict, coli: str, served: Path) -> Path:
    """Write the per-model start script localserver runs (shell=True). .cmd on Windows, .sh elsewhere."""
    mid = model["id"]
    serve = f'"{coli}" serve --model "{served}" --model-id {mid} --port 8000 --ctx {model["ctx"]}'
    if _win():
        script = MODELS_DIR / f"start-{mid}.cmd"
        script.write_text(f'@rem Start {model["name"]} on Colibri. Then: vesper --model colibri/{mid}\r\n{serve}\r\n')
        return script
    script = MODELS_DIR / f"start-{mid}.sh"
    script.write_text(f'#!/bin/sh\n# Start {model["name"]} on Colibri. Then: vesper --model colibri/{mid}\nexec {serve}\n')
    script.chmod(0o755)
    return script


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

    folder = MODELS_DIR / model_id
    folder.mkdir(parents=True, exist_ok=True)
    gguf = folder / model["file"]

    if gguf.is_file() and gguf.stat().st_size > 0:
        yield _ev("step", "GGUF already downloaded")
    else:
        url = f"{HF}/{model['repo']}/resolve/main/{model['file']}"
        yield _ev("phase", f"Downloading {model['download_gb']} GB — this takes a while")
        msgs: list[str] = []
        try:
            _download(url, gguf, lambda m: msgs.append(m))
        except Exception as exc:  # noqa: BLE001
            yield _ev("error", f"Download failed: {str(exc)[:160]}")
            return
        for m in msgs[-1:]:
            yield _ev("step", m)
        yield _ev("step", "Download complete")

    yield _ev("phase", "Converting for Colibri (coli import)")
    converted = folder / "config.json"  # import writes config.json + a GGUF pointer into --out
    if converted.is_file():
        yield _ev("step", "Already converted")
    else:
        try:
            r = subprocess.run([coli, "import", str(gguf), "--out", str(folder), "--mode", "link", "--auto-tier"],
                               capture_output=True, text=True, timeout=3600)
            if r.returncode != 0 and not converted.is_file():
                yield _ev("error", f"coli import failed: {(r.stderr or r.stdout or '').strip()[:200]}")
                return
        except (OSError, subprocess.SubprocessError) as exc:
            yield _ev("error", f"coli import failed: {str(exc)[:160]}")
            return
        yield _ev("step", "Converted")

    # Build or fetch the engine for THIS model's family (--backend auto: CUDA, then Vulkan, then CPU).
    yield _ev("phase", "Setting up the engine for this model (coli setup; builds or fetches, with a CPU fallback)")
    try:
        r = subprocess.run([coli, "setup", "--model-dir", str(folder), "--backend", "auto",
                            "--no-start", "--no-browser", "--yes"],
                           capture_output=True, text=True, timeout=5400)
        if r.returncode != 0:
            yield _ev("error", f"Engine setup failed: {(r.stderr or r.stdout or '').strip()[-200:]}")
            return
    except subprocess.TimeoutExpired:
        yield _ev("error", "Engine setup timed out (90 min). Build it by hand: see github.com/JustVugg/colibri.")
        return
    except (OSError, subprocess.SubprocessError) as exc:
        yield _ev("error", f"Engine setup failed: {str(exc)[:160]}")
        return
    yield _ev("step", "Engine ready")

    # import --out <folder> makes <folder> itself the colibri model dir (config.json + pointer inside);
    # coli serve takes that directory.
    served = folder
    script = _write_start_script(model, coli, served)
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
        ok = subprocess.run([coli, "--version"], capture_output=True, text=True, timeout=120).returncode == 0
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

    if sub in ("list", "ls"):
        mach = machine()
        console.print(f"[dim]This machine: {mach['ram_gb']} GB RAM"
                      + (f", {mach['vram_gb']} GB VRAM" if mach["vram_gb"] else "")
                      + f", {mach['os']}/{mach['arch']}"
                      + ("" if mach["has_engine"] else "  (Colibri not installed)") + "[/dim]")
        for m in catalog():
            tag = "installed" if m["installed"] else m["compat"]["status"]
            console.print(f"[bold]{m['id']}[/bold] — {m['name']}  ({tag}) — {m['compat']['reason']}")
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
