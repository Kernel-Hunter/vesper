"""`vesper doctor` and `/doctor`: is everything set up right, and what to do about what is not.

Each check looks at one area and returns findings; one that breaks is reported as a finding itself,
so it never hides the others. Nothing is changed, and no key is ever shown.
"""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

from vesper import updates

MCP_WAIT_S = 20.0
CATALOG_WAIT_S = 10.0


@dataclass
class Check:
    state: str  # "ok", "warn" (works, but less than it could) or "bad" (something will fail)
    area: str
    text: str
    fix: str = ""


def _version(_root: Path) -> list[Check]:
    found = updates.check(force=True)
    if found is None:
        return [Check("ok", "version", f"Vesper {updates.current()}. Could not ask GitHub for a newer one.")]
    if found["available"]:
        return [Check("warn", "version", f"Vesper {found['current']} is installed; {found['latest']} is out.", "vesper update")]
    return [Check("ok", "version", f"Vesper {found['current']}, the newest.")]


def _settings(_root: Path) -> list[Check]:
    from vesper import onboarding

    path = onboarding.home() / "config.json"
    try:
        if not isinstance(json.loads(path.read_text(encoding="utf-8-sig")), dict):
            raise ValueError("it is not an object")
    except FileNotFoundError:
        return [Check("ok", "settings", f"No {path} yet; the defaults are used.")]
    except (OSError, ValueError) as exc:
        return [Check("bad", "settings", f"{path} cannot be read, so your settings are ignored: {exc}",
                      "Correct the file. Changing a setting in Vesper would replace it.")]
    return [Check("ok", "settings", str(path))]


def _model(_root: Path) -> list[Check]:
    from vesper import localserver, onboarding
    from vesper import providers as prov

    cfg = onboarding.load_config()
    pid = cfg.get("provider") or "ollama"
    p = prov.PROVIDERS.get(pid)
    if prov.fake_llm_enabled():
        return [Check("ok", "model", "The fake model of the tests.")]
    if p is None:
        return [Check("bad", "model", f"There is no provider called {pid!r}.", "Pick one: /model")]
    model = cfg.get("model") or p.chat_model
    if not onboarding.provider_ready(pid) and not (p.local and model in localserver.models_for(pid)):
        if p.id == "ollama":
            return [Check("bad", "model", "Ollama is not running.", "Start it with: ollama serve, or pick another model: /model")]
        if p.id == "custom":
            return [Check("bad", "model", "Your own server has no address yet.", "Set it: /model")]
        return [Check("bad", "model", f"{p.label} has no API key.", f"Add one with /key. You get it at {p.key_url}")]
    found = prov.model_catalog(pid, timeout=CATALOG_WAIT_S)
    ids = {m["id"] for m in found["models"]}
    if p.local and not found["live"] and model in localserver.models_for(pid):
        return [Check("ok", "model", f"{p.label}, {model}. Vesper starts it when needed.")]
    if not found["live"]:
        return [Check("bad", "model", f"{p.label}: {found['error']}", "Try again, or pick another model: /model")]
    if model not in ids:
        return [Check("warn", "model", f"{p.label} answers, but does not list {model}.", "If answers fail, pick another: /model")]
    return [Check("ok", "model", f"{p.label} answers and lists {model}.")]


def _spares(_root: Path) -> list[Check]:
    from vesper import onboarding
    from vesper import providers as prov

    main = onboarding.load_config().get("provider") or "ollama"
    others = [p.label for p in prov.PROVIDERS.values() if p.id != main and not p.local and p.id != "custom" and prov.keys(p)]
    if others:
        return [Check("ok", "other models", f"Keys are set for {', '.join(others)}.")]
    return [Check("ok", "other models", "None set up. With a second key Vesper can go on when one runs out.")]


def _tools(root: Path) -> list[Check]:
    from vesper import browser, diagnostics

    out = []
    if shutil.which("git"):
        out.append(Check("ok", "git", "Found."))
    else:
        out.append(Check("warn", "git", "git is not installed: no worktrees, commits or plugins.", "Install it from https://git-scm.com"))
    found = browser.find_binary()
    out.append(Check("ok", "browser", found) if found else
               Check("warn", "browser", "No Chrome, Chromium, Edge or Brave: Vesper cannot open web apps to check them.", "Install one of them."))
    servers = diagnostics.status(root)
    out.append(Check("ok", "type errors", "; ".join(f"{name}: {state}" for name, state in servers) or "No language server is needed here."))
    return out


def _sandbox(_root: Path) -> list[Check]:
    from vesper import sandbox

    found = sandbox.problem()
    if found:
        return [Check("warn", "sandbox", *found)]
    return [Check("ok", "sandbox", sandbox.kind() if sandbox.wanted() and sandbox.kind() else "Turned off by you.")]


def _hooks(root: Path) -> list[Check]:
    from vesper import hooks

    out = [Check("bad", "hooks", p, "Correct the file; its hooks do not run until then.") for p in hooks.problems(root)]
    found, waiting = hooks.configured(root)
    if waiting:
        out.append(Check("warn", "hooks", f"{waiting} comes with this project and waits for your yes.", "/hooks approve"))
    return out or [Check("ok", "hooks", f"{len(found)} set up.")]


def _plugins(_root: Path) -> list[Check]:
    from vesper import plugins

    found = plugins.installed()
    gone = [p["name"] for p in found if not Path(p["root"]).is_dir()]
    if gone:
        return [Check("bad", "plugins", f"The files of {', '.join(gone)} are gone.", f"vesper plugin remove {gone[0]}, then install it again")]
    return [Check("ok", "plugins", f"{len(found)} installed.")]


def _keys(_root: Path) -> list[Check]:
    from vesper import keybindings

    problems = keybindings.load()[1]
    return [Check("warn", "keybindings", p, f"Correct {keybindings.path()}") for p in problems] or [Check("ok", "keybindings", "Fine.")]


def _mcp(root: Path) -> list[Check]:
    from vesper import mcp

    out = [Check("bad", "mcp", p, "Correct the file; its servers do not start until then.") for p in mcp.problems(root)]
    manager = mcp.manager()
    manager.wait(manager.for_root(str(root)), MCP_WAIT_S)
    for s in mcp.status(root):
        if s["status"] == "needs approval":
            out.append(Check("warn", "mcp", f"{s['name']} comes with this project and waits for your yes.", f"/mcp approve {s['name']}"))
        elif s["error"] or s["status"] in ("failed", "stopped"):
            out.append(Check("bad", "mcp", f"{s['name']} did not start: {s['error'] or s['status']}", f"Correct it in {s['file']}"))
        elif s["status"] == "starting":
            out.append(Check("warn", "mcp", f"{s['name']} is still starting after {MCP_WAIT_S:.0f} seconds."))
        else:
            out.append(Check("ok", "mcp", f"{s['name']}: {len(s['tools'])} tools."))
    return out or [Check("ok", "mcp", "No servers set up.")]


CHECKS: list[tuple[str, Callable[[Path], list[Check]]]] = [
    ("version", _version), ("settings", _settings), ("model", _model), ("other models", _spares), ("sandbox", _sandbox),
    ("tools", _tools), ("mcp", _mcp), ("hooks", _hooks), ("plugins", _plugins), ("keybindings", _keys),
]


def examine(root: str | Path) -> list[Check]:
    def one(item) -> list[Check]:
        area, look = item
        try:
            return look(Path(root))
        except Exception as exc:  # noqa: BLE001 - the check itself broke: say so and go on
            return [Check("bad", area, f"This check failed: {type(exc).__name__}: {exc}",
                          "Please report it: https://github.com/Kernel-Hunter/vesper/issues")]

    with ThreadPoolExecutor(len(CHECKS)) as pool:
        return [c for found in pool.map(one, CHECKS) for c in found]


def show(checks: list[Check]) -> None:
    from rich.table import Table
    from rich.text import Text

    from vesper.ui import ERR, MUTED, OK, WARN, console

    marks = {"ok": ("✓", OK), "warn": ("!", WARN), "bad": ("✗", ERR)}
    for c in checks:
        mark, color = marks[c.state]
        line = Table.grid(padding=(0, 1))
        line.add_column(width=3, justify="right")
        line.add_column(width=13)
        line.add_column(overflow="fold")
        line.add_row(Text(mark, style=color), Text(c.area, style="bold"), Text(c.text))
        console.print(line)
        for step in c.fix.splitlines():
            console.print(Text("      " + step, style=MUTED), soft_wrap=True)  # commands stay whole, to copy
    n = sum(c.state != "ok" for c in checks)
    console.print(Text("  Nothing needs fixing." if not n else f"  {n} thing{'s' if n > 1 else ''} to look at.", style="bold"))


def command(argv: list[str], root: str | Path | None = None) -> int:
    """0 when everything works, 1 when something is broken, 2 for wrong arguments."""
    if any(a not in ("--json",) for a in argv):
        print("usage: vesper doctor [--json]\n\nCheck the model, keys, sandbox, MCP servers, hooks and plugins, and say how to fix what is wrong.")
        return 0 if set(argv) & {"-h", "--help"} else 2
    checks = examine(root or Path.cwd())
    if argv:
        json.dump({"system": sys.platform, "checks": [asdict(c) for c in checks]}, sys.stdout, indent=2)
        print()
    else:
        show(checks)
    return int(any(c.state == "bad" for c in checks))
