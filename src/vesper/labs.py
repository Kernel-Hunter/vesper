"""Optional, opt-in environments ("labs") that specialize the general agent.

Vesper ships as a normal coding agent. A lab is off until the user turns it on;
installing one lays down a toolkit (OS package manager), wordlists, a skill the
agent follows automatically, and an optional Docker image. The first lab is
`pentest`, for authorized lab/CTF testing only.

Each lab is a folder under `src/vesper/labs/<id>/` with a `manifest.json` and a
`SKILL.md`, shipped in the wheel. Installed state and downloaded wordlists live
under `~/.vesper/labs/<id>/`; the skill is copied to `~/.vesper/skills/<skill>/`
so `commands.find_skills` picks it up.

Public API: `available()`, `manifest(id)`, `status(id)`, `install(id, ...)` (a
generator of `(event, data)` for the CLI and the server to stream), `uninstall(id)`,
and `command(argv)` for `vesper lab ...`.
"""

from __future__ import annotations

import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

from vesper.providers import child_env

HERE = Path(__file__).resolve().parent
LABS_DIR = HERE / "labs"  # bundled lab definitions (in the wheel)
DL_TIMEOUT = 600  # seconds per wordlist


def _home() -> Path:
    return Path(os.environ.get("VESPER_HOME") or Path.home() / ".vesper")


def lab_home(lab_id: str) -> Path:
    return _home() / "labs" / lab_id


def wordlist_dir(lab_id: str) -> Path:
    return lab_home(lab_id) / "wordlists"


def os_key() -> str:
    return {"Darwin": "mac", "Windows": "windows", "Linux": "linux"}.get(platform.system(), "linux")


# ------------------------------------------------------------------ manifests
def available() -> list[dict]:
    """Every bundled lab's manifest, each with its folder name as `id`."""
    out: list[dict] = []
    if not LABS_DIR.is_dir():
        return out
    for folder in sorted(LABS_DIR.iterdir()):
        meta = folder / "manifest.json"
        if not meta.is_file():
            continue
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        data["id"] = folder.name
        out.append(data)
    return out


def manifest(lab_id: str) -> dict | None:
    for m in available():
        if m["id"] == lab_id:
            return m
    return None


# -------------------------------------------------------------------- status
def _binary(name: str) -> str:
    """The program a package puts on PATH. A winget id like "Insecure.Nmap" is not a binary name."""
    known = {"netcat-traditional": "nc", "exploitdb": "searchsploit", "impacket-scripts": "impacket-ntlmrelayx",
             "httpie": "http"}
    if name in known:
        return known[name]
    return name.rsplit(".", 1)[-1].lower() if "." in name else name


def _refresh_path() -> None:
    """Windows: a program installed a moment ago is on the registry's PATH but not on this process's.
    Add what is missing so it is found without restarting Vesper."""
    if os.name != "nt":
        return
    try:
        import winreg

        found: list[str] = []
        for root, sub in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                          (winreg.HKEY_CURRENT_USER, "Environment")):
            try:
                with winreg.OpenKey(root, sub) as key:
                    found += os.path.expandvars(winreg.QueryValueEx(key, "Path")[0]).split(os.pathsep)
            except OSError:
                continue
        have = {os.path.normcase(x.rstrip("\\")) for x in os.environ.get("PATH", "").split(os.pathsep)}
        extra = [x for x in found if x and os.path.normcase(x.rstrip("\\")) not in have]
        if extra:
            os.environ["PATH"] = os.environ.get("PATH", "") + os.pathsep + os.pathsep.join(extra)
    except Exception:  # noqa: BLE001 - PATH refresh is a convenience
        pass


def _which(name: str) -> bool:
    _refresh_path()
    return shutil.which(_binary(name)) is not None


def _docker_image_present(image: str) -> bool:
    try:
        r = subprocess.run(["docker", "image", "inspect", image], capture_output=True, timeout=20, env=child_env())
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def status(lab_id: str) -> dict | None:
    """What of the lab is in place: installed flag, tools on PATH, wordlists, skill, docker image."""
    m = manifest(lab_id)
    if m is None:
        return None
    spec = m.get("tools", {}).get(os_key()) or {}
    tools = [*spec.get("packages", []), *spec.get("python", [])]
    tool_state = {t: _which(t) for t in tools}
    wl = wordlist_dir(lab_id)
    want_wl = [w["name"] for w in m.get("wordlists", [])]
    wl_state = {name: (wl / name).is_file() for name in want_wl}
    skill = _home() / "skills" / m.get("skill", lab_id) / "SKILL.md"
    docker = m.get("docker") or {}
    marker = lab_home(lab_id) / "installed.json"
    return {
        "id": lab_id,
        "name": m.get("name", lab_id),
        "installed": marker.is_file(),
        "skill": skill.is_file(),
        "tools": tool_state,
        "tools_ok": sum(tool_state.values()),
        "tools_total": len(tool_state),
        "wordlists": wl_state,
        "wordlists_ok": sum(wl_state.values()),
        "wordlists_total": len(wl_state),
        "docker_image": _docker_image_present(docker["built_image"]) if docker.get("built_image") else None,
        "os": os_key(),
    }


# ------------------------------------------------------------------- install
def _ev(kind: str, message: str, **extra) -> tuple[str, dict]:
    return kind, {"message": message, **extra}


def _run(cmd: list[str], timeout: int = 1800) -> tuple[bool, str]:
    try:
        # UTF-8 with replacement: winget and docker print characters the Windows code page cannot decode.
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           stdin=subprocess.DEVNULL, env=child_env(),
                           **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}))
        return r.returncode == 0, (r.stderr or r.stdout or "").strip()
    except FileNotFoundError:
        return False, f"{cmd[0]}: not found"
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def _install_tools(spec: dict):
    """Install the OS packages one at a time (tolerant), yielding progress events."""
    manager = spec.get("manager", "?")
    ok_check, _ = _run(spec["check"], timeout=30) if spec.get("check") else (True, "")
    if not ok_check:
        note = spec.get("note", "")
        yield _ev("warn", f"Package manager {manager!r} not found — skipping tools. {note}".strip())
        return
    base = spec.get("install", [])
    done = 0
    for pkg in spec.get("packages", []):
        if _which(pkg):
            done += 1
            yield _ev("step", f"{pkg} already installed")
            continue
        yield _ev("step", f"Installing {pkg} …")
        ok, err = _run([*base, pkg])
        if ok or _which(pkg):
            done += 1
        else:
            short = (err.splitlines() or [""])[-1][:160]
            yield _ev("warn", f"{pkg}: could not install ({short})")
    yield _ev("step", f"Tools: {done}/{len(spec.get('packages', []))} present")


def _install_python_tools(names: list[str]):
    """Python command-line tools (sqlmap, httpie...) as isolated uv tools, or pip --user without uv."""
    uv = shutil.which("uv") or next((str(p) for p in (Path.home() / ".local" / "bin" / "uv.exe", Path.home() / ".local" / "bin" / "uv")
                                      if p.is_file()), None)
    python = None if getattr(sys, "frozen", False) else sys.executable
    for pkg in names:
        if _which(pkg):
            yield _ev("step", f"{pkg} already installed")
            continue
        yield _ev("step", f"Installing {pkg} (Python) …")
        if uv:
            ok, err = _run([uv, "tool", "install", pkg], timeout=900)
        elif python:
            ok, err = _run([python, "-m", "pip", "install", "--user", pkg], timeout=900)
        else:
            ok, err = False, "uv or Python is needed (https://docs.astral.sh/uv/)"
        if uv and ok:
            _run([uv, "tool", "update-shell"], timeout=60)
        if ok or _which(pkg):
            continue
        yield _ev("warn", f"{pkg}: could not install ({(err.splitlines() or [''])[-1][:160]})")


def _download(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "vesper-lab"})
    from vesper.webtools import _tls  # certifi's list: the packaged app has no usable system one

    with urllib.request.urlopen(req, timeout=DL_TIMEOUT, context=_tls()) as r:  # noqa: S310 (fixed SecLists https URLs)
        return r.read()


def _install_wordlists(lab_id: str, lists: list[dict], include_large: bool):
    wl = wordlist_dir(lab_id)
    wl.mkdir(parents=True, exist_ok=True)
    for item in lists:
        name, url = item["name"], item["url"]
        dest = wl / name
        if dest.is_file() and dest.stat().st_size > 0:
            yield _ev("step", f"{name} already present")
            continue
        if item.get("large") and not include_large:
            yield _ev("step", f"{name} skipped (large; enable full install to fetch it)")
            continue
        yield _ev("step", f"Downloading {name} …")
        try:
            blob = _download(url)
            if item.get("archive") == "tar.gz":
                member = item.get("member", name)
                with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tf:
                    src = tf.extractfile(member)
                    if src is None:
                        yield _ev("warn", f"{name}: {member} not found in archive")
                        continue
                    dest.write_bytes(src.read())
            else:
                dest.write_bytes(blob)
            yield _ev("step", f"{name}: {dest.stat().st_size // 1024} KB")
        except Exception as exc:  # noqa: BLE001 (network/extract; keep going)
            yield _ev("warn", f"{name}: download failed ({str(exc)[:160]})")


def _install_skill(lab_id: str, skill: str):
    src = LABS_DIR / lab_id / "SKILL.md"
    if not src.is_file():
        yield _ev("warn", "no skill shipped with this lab")
        return
    dest_dir = _home() / "skills" / skill
    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest_dir / "SKILL.md")
    yield _ev("step", f"Skill '{skill}' installed → {dest_dir / 'SKILL.md'}")


def _keep_container_running(image: str, container: str):
    """`docker exec <container> <tool>` only works on a running container; the install one exits when
    its command ends, so run a long-lived one from the finished image."""
    ok, state = _run(["docker", "inspect", "-f", "{{.State.Running}} {{json .Config.Cmd}}", container], timeout=30)
    running, _, command = state.strip().partition(" ")
    if ok and running == "true":
        yield _ev("step", f"Kali container ready: docker exec {container} <tool>")
        return
    if ok and '"sleep"' not in command:  # left from an earlier install: starting it would only rerun apt
        _run(["docker", "rm", "-f", container], timeout=60)
        ok = False
    if ok:  # exists but stopped
        started, err = _run(["docker", "start", container], timeout=60)
    else:
        started, err = _run(["docker", "run", "-d", "--name", container, "--restart", "unless-stopped",
                             "--add-host", "host.docker.internal:host-gateway", image, "sleep", "infinity"], timeout=120)
    if started:
        yield _ev("step", f"Kali container ready: docker exec {container} <tool>")
    else:
        yield _ev("warn", f"Could not start the {container} container ({err[:160]})")


def _setup_docker(docker: dict):
    """Build the lab's Kali image if Docker is up. Best effort; never required."""
    if shutil.which("docker") is None:
        yield _ev("warn", f"Docker not found — skipping the {docker.get('container', 'kali')} container. {docker.get('note', '')}".strip())
        return
    up, _ = _run(["docker", "info"], timeout=30)
    if not up:
        yield _ev("warn", "Docker is installed but not running — start it (Docker Desktop, or `colima start` on macOS) and reinstall to set up Kali.")
        return
    built = docker.get("built_image", "vesper-kali")
    image, container = docker["image"], docker.get("container", "kali")
    if _docker_image_present(built):
        yield _ev("step", f"Kali image {built} already built")
        yield from _keep_container_running(built, container)
        return
    yield _ev("step", f"Pulling {image} (this is large) …")
    ok, err = _run(["docker", "pull", image], timeout=3600)
    if not ok:
        yield _ev("warn", f"docker pull failed ({err[:160]})")
        return
    _run(["docker", "rm", "-f", container], timeout=60)
    pkgs = " ".join(docker.get("packages", []))
    yield _ev("step", "Installing Linux-only tools in Kali …")
    ok, err = _run(["docker", "run", "--name", container, image, "bash", "-lc",
                    f"apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y {pkgs}"], timeout=3600)
    if not ok:
        yield _ev("warn", f"Kali tool install failed ({err[:160]})")
        return
    ok, err = _run(["docker", "commit", container, built], timeout=300)
    if not ok:  # keep the container: it holds the installed tools
        yield _ev("warn", f"Could not save the Kali image ({err[:160]})")
        return
    _run(["docker", "rm", "-f", container], timeout=60)
    yield from _keep_container_running(built, container)


def install(lab_id: str, include_large: bool = True, want_docker: bool = False):
    """Install a lab, yielding (event, {message,...}) for the CLI/server to stream.

    Events: 'start', 'phase', 'step', 'warn', 'error', 'done'. Tolerant throughout —
    a missing package manager or a failed download is a warning, not a stop.
    """
    m = manifest(lab_id)
    if m is None:
        yield _ev("error", f"No lab named {lab_id!r}.")
        return
    yield _ev("start", m.get("name", lab_id), id=lab_id)

    spec = m.get("tools", {}).get(os_key())
    if spec:
        yield _ev("phase", "Toolkit")
        yield from _install_tools(spec)
        if spec.get("python"):
            yield from _install_python_tools(spec["python"])
    else:
        yield _ev("warn", f"No toolkit defined for this OS ({os_key()}).")

    if m.get("wordlists"):
        yield _ev("phase", "Wordlists")
        yield from _install_wordlists(lab_id, m["wordlists"], include_large)

    if m.get("skill"):
        yield _ev("phase", "Skill")
        yield from _install_skill(lab_id, m["skill"])

    if want_docker and m.get("docker"):
        yield _ev("phase", "Kali in Docker")
        yield from _setup_docker(m["docker"])

    lab_home(lab_id).mkdir(parents=True, exist_ok=True)
    (lab_home(lab_id) / "installed.json").write_text(
        json.dumps({"at": time.time(), "os": os_key(), "version": m.get("version", 1)}), encoding="utf-8")
    st = status(lab_id)
    yield _ev("done", f"{m.get('name', lab_id)} ready: {st['tools_ok']}/{st['tools_total']} tools, "
                      f"{st['wordlists_ok']}/{st['wordlists_total']} wordlists, skill "
                      f"{'on' if st['skill'] else 'missing'}.", status=st)


def uninstall(lab_id: str) -> dict:
    """Remove the lab's skill, wordlists and marker. Leaves installed OS tools in place."""
    m = manifest(lab_id)
    if m is None:
        return {"ok": False, "message": f"No lab named {lab_id!r}."}
    skill = _home() / "skills" / m.get("skill", lab_id)
    if skill.is_dir():
        shutil.rmtree(skill, ignore_errors=True)
    home = lab_home(lab_id)
    if home.is_dir():
        shutil.rmtree(home, ignore_errors=True)
    if m.get("docker") and shutil.which("docker"):  # it restarts with Docker until removed
        _run(["docker", "rm", "-f", m["docker"].get("container", "kali")], timeout=60)
    return {"ok": True, "message": f"{m.get('name', lab_id)} removed (skill + wordlists). "
                                   "Installed CLI tools were left in place."}


# ---------------------------------------------------------------------- CLI
def command(argv: list[str]) -> int:
    from vesper.ui import console, err_console  # lazy: UI pulls heavy deps

    args = list(argv)
    sub = args[0] if args else "list"

    if sub in ("list", "ls"):
        for m in available():
            st = status(m["id"])
            mark = "installed" if st and st["installed"] else "available"
            console.print(f"[bold]{m['id']}[/bold] — {m.get('tagline', '')}  ({mark})")
        if not available():
            console.print("No labs are bundled.")
        return 0

    if sub == "status":
        if len(args) < 2:
            err_console.print("Usage: vesper lab status <id>")
            return 2
        st = status(args[1])
        if st is None:
            err_console.print(f"No lab named {args[1]!r}.")
            return 2
        if "--json" in args:
            console.print(json.dumps(st, indent=2))
            return 0
        missing = [t for t, ok in st["tools"].items() if not ok]
        console.print(f"[bold]{st['name']}[/bold]: {'installed' if st['installed'] else 'not installed'} ({st['os']})")
        console.print(f"  Tools      {st['tools_ok']}/{st['tools_total']}"
                      + (f"  missing: {', '.join(missing)}" if missing else ""))
        console.print(f"  Wordlists  {st['wordlists_ok']}/{st['wordlists_total']}")
        console.print(f"  Skill      {'on' if st['skill'] else 'missing'}")
        if st["docker_image"] is not None:
            console.print("  Kali image " + ("ready" if st["docker_image"]
                                             else f"not pulled (vesper lab install {st['id']} --docker)"))
        return 0

    if sub == "uninstall":
        if len(args) < 2:
            err_console.print("Usage: vesper lab uninstall <id>")
            return 2
        console.print(uninstall(args[1])["message"])
        return 0

    if sub == "install":
        if len(args) < 2:
            err_console.print("Usage: vesper lab install <id> [--docker] [--no-large] [--yes]")
            return 2
        lab_id = args[1]
        m = manifest(lab_id)
        if m is None:
            err_console.print(f"No lab named {lab_id!r}. See: vesper lab list")
            return 2
        want_docker = "--docker" in args
        include_large = "--no-large" not in args
        for event, data in install(lab_id, include_large=include_large, want_docker=want_docker):
            tag = {"warn": "[yellow]!", "error": "[red]x", "phase": "[bold]#", "done": "[green]ok"}.get(event, " ")
            console.print(f"{tag} {data['message']}")
            if event == "error":
                return 1
        return 0

    err_console.print(f"Unknown: vesper lab {sub}. Use list | install | status | uninstall.")
    return 2
