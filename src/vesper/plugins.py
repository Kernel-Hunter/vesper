"""Plugins in Claude Code's format: a folder that brings commands, skills, hooks and MCP servers.

    vesper plugin install superpowers            from the official marketplace
    vesper plugin add owner/repo                 another marketplace
    vesper plugin install ./folder               or a git address: one plugin, no marketplace

Everything lives in `~/.vesper/plugins/`: `installed/NAME-xxxxxxxx/` holds a plugin's files as its author wrote
them, `marketplaces/NAME/` a marketplace's, and `plugins.json` says what is installed and on. The
loaders (`commands.py`, `hooks.py`, `mcp.py`) read the installed folders next to the user's own files.

A plugin can run programs: its hooks and MCP servers. Nothing of it is used before `commit`, and the
command shows every such program and asks first. A marketplace is somebody else's file, so names,
addresses and paths in it are checked, and links that point out of a plugin are dropped.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath

from vesper.providers import child_env

OFFICIAL = "anthropics/claude-plugins-official"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
GITHUB = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+")
REMOTE = re.compile(r"(https://|ssh://|git@)[^\s-][^\s]*")
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./+@-]*")
GIT_TIMEOUT = 300
ROOT_VARS = ("${CLAUDE_PLUGIN_ROOT}", "$CLAUDE_PLUGIN_ROOT")

USAGE = """Plugins in Claude Code's format: commands, skills, hooks and MCP servers.

  vesper plugin search [WORDS]         what the marketplaces offer
  vesper plugin install NAME           from a marketplace (NAME@MARKETPLACE if two have it)
  vesper plugin install FOLDER|REPO    a plugin's own folder, owner/repo or git address
  vesper plugin list                   what is installed and what it brings
  vesper plugin update [NAME]          get the newest version
  vesper plugin disable|enable|remove NAME
  vesper plugin add FOLDER|REPO        add a marketplace (the official one is used if you add none)
  vesper plugin marketplace list|update|remove [NAME]

Hooks and MCP servers are programs. Install shows them and asks before anything is used (--yes skips that)."""


class PluginError(Exception):
    """Something to tell the user."""


def folder() -> Path:
    return Path(os.environ.get("VESPER_HOME") or Path.home() / ".vesper") / "plugins"


# ------------------------------------------------------------ the registry
def _load() -> dict:
    try:
        data = json.loads((folder() / "plugins.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    for key in ("marketplaces", "plugins"):
        table = data.get(key)
        data[key] = {k: v for k, v in table.items() if NAME.fullmatch(k) and isinstance(v, dict)} \
            if isinstance(table, dict) else {}
    return data


def _save(data: dict) -> None:
    folder().mkdir(parents=True, exist_ok=True)
    try:
        json.loads((folder() / "plugins.json").read_text(encoding="utf-8"))
    except OSError:
        pass
    except ValueError:  # somebody's edit went wrong: keep what they had
        os.replace(folder() / "plugins.json", folder() / "plugins.json.broken")
    tmp = folder() / f"plugins.json.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, folder() / "plugins.json")


@contextlib.contextmanager
def _changing() -> Iterator[dict]:
    """The registry, saved at the end unless something failed. One change at a time, whichever
    Vesper makes it: the app and a terminal must not write over each other's."""
    from vesper.telegram import _lock

    folder().mkdir(parents=True, exist_ok=True)
    with open(folder() / "lock", "a+b") as f:  # closing it lets go
        _lock(f)
        data = _load()
        yield data
        _save(data)


def _place(name: str, info: dict) -> Path:
    return folder() / "installed" / Path(str(info.get("folder") or name)).name


def _record(name: str, info: dict) -> dict:
    manifest = info.get("manifest") if isinstance(info.get("manifest"), dict) else {}
    return {"name": name, "root": str(_place(name, info)), "manifest": manifest,
            "enabled": info.get("enabled") is not False, "version": str(manifest.get("version") or ""),
            "origin": str(info.get("origin") or ""), "digest": info.get("digest")}


def installed() -> list[dict]:
    """[{"name", "root", "enabled", "manifest", "version", "origin", "digest"}], by name."""
    return [_record(name, info) for name, info in sorted(_load()["plugins"].items())]


def active() -> list[dict]:
    return [p for p in installed() if p["enabled"] and Path(p["root"]).is_dir()]


# ------------------------------------------------------------ what a plugin brings
def _inside(root: Path, value) -> Path | None:
    """`value` as a path in `root`, or None when it leaves it."""
    if not isinstance(value, str):
        return None
    root = root.resolve()
    try:
        path = (root / value).resolve()
    except (OSError, ValueError):
        return None
    return path if path == root or root in path.parents else None


def _paths(root: Path, manifest: dict, key: str, default: str) -> list[Path]:
    """The default folder, then the ones the manifest names.

    `..` and absolute paths never count, even when they lead back in: `../p/x` is nothing while the
    plugin is looked at in a temporary folder, and a file of it once the folder is called `p`."""
    named = manifest.get(key)
    values = [default, *(named if isinstance(named, list) else [named])]
    found = [p for v in values if isinstance(v, str) and ".." not in re.split(r"[\\/]", v) and not PurePosixPath(v).anchor
             and not PureWindowsPath(v).anchor and (p := _inside(root, v)) is not None and p.exists()]
    return list(dict.fromkeys(found))


def command_files(plugin: dict) -> list[tuple[str, Path]]:
    """[("plugin:name", file)]"""
    out = {}
    for base in _paths(Path(plugin["root"]), plugin["manifest"], "commands", "commands"):
        files = [base] if base.is_file() else sorted(base.rglob("*.md"))
        for path in files:
            parts = [path.stem] if base.is_file() else path.relative_to(base).with_suffix("").parts
            out.setdefault(":".join((plugin["name"], *parts)), path)
    return list(out.items())


def skill_files(plugin: dict) -> list[Path]:
    out = []
    for base in _paths(Path(plugin["root"]), plugin["manifest"], "skills", "skills"):
        own = base / "SKILL.md"
        out += [own] if own.is_file() else sorted(base.glob("*/SKILL.md"))
    return list(dict.fromkeys(out))


def agent_files(plugin: dict) -> list[Path]:
    out = []
    for base in _paths(Path(plugin["root"]), plugin["manifest"], "agents", "agents"):
        out += [base] if base.is_file() else sorted(base.rglob("*.md"))
    return list(dict.fromkeys(out))


def _tables(plugin: dict, key: str, default: str, strict: bool = False) -> list[dict]:
    """JSON objects for `key`: from the default file, and from files or objects in the manifest."""
    root, named = Path(plugin["root"]), plugin["manifest"].get(key)
    inline = [v for v in (named if isinstance(named, list) else [named]) if isinstance(v, dict)]
    out = []
    for path in _paths(root, plugin["manifest"], key, default):
        try:
            out.append(json.loads(path.read_text(encoding="utf-8-sig")))
        except (OSError, ValueError, RecursionError) as exc:
            if strict:
                raise PluginError(f"The plugin's {_clean(path.name)} cannot be read, so Vesper cannot tell what it "
                                  f"runs: {_clean(exc)[:200]}") from None
    return [t.get(key, t) for t in [*out, *inline] if isinstance(t, dict) and isinstance(t.get(key, t), dict)]


def hook_tables(plugin: dict) -> list[dict]:
    return _tables(plugin, "hooks", "hooks/hooks.json")


def fill(value, root: str):
    """`${CLAUDE_PLUGIN_ROOT}` replaced in every string of `value`."""
    if isinstance(value, str):
        for var in ROOT_VARS:
            value = value.replace(var, root)
        return value
    if isinstance(value, list):
        return [fill(v, root) for v in value]
    if isinstance(value, dict):
        return {k: fill(v, root) for k, v in value.items()}
    return value


def _server(spec) -> dict | None:
    """`spec` with only the fields `mcp.py` uses, each of its type, so that what is shown is what runs."""
    if not isinstance(spec, dict) or "\\u0000" in json.dumps(spec):
        return None
    kinds = {"type": str, "command": str, "args": list, "env": dict, "cwd": str, "url": str, "headers": dict}
    good = {k: spec[k] for k in kinds if spec.get(k) is not None}
    if any(not isinstance(v, kinds[k]) for k, v in good.items()) or not ("command" in good or "url" in good):
        return None
    if "args" in good:
        good["args"] = [str(a) for a in good["args"]]
    return good | {k: spec[k] for k in ("timeout", "startup_timeout", "disabled")
                   if isinstance(spec.get(k), (int, float))}


def mcp_servers(plugin: dict, filled: bool = True) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for table in _tables(plugin, "mcpServers", ".mcp.json"):
        for name, spec in table.items():
            if (spec := _server(spec)) is not None:
                out.setdefault(name, fill(spec, plugin["root"]) if filled else spec)
    return out


def quoted(words: list[str]) -> str:
    return subprocess.list2cmdline(words) if os.name == "nt" else shlex.join(words)


def _clean(text) -> str:
    """One line where every character shows: a line break or an escape code must not hide what runs."""
    return "".join(c if c.isprintable() else c.encode("unicode_escape", "surrogatepass").decode() for c in str(text))


def _about(text) -> str:
    return _clean(" ".join(str(text or "").split()))


def _runs(plugin: dict) -> list[str]:
    """Every program the plugin would run, and every server it would connect to.

    The plugin's folder stays `${CLAUDE_PLUGIN_ROOT}`, so the lines are the same wherever it lies."""
    from vesper import hooks

    out = []
    for table in hook_tables(plugin):
        out += [f"hook, {h.event}{f' ({h.condition or h.matcher})' if h.condition or h.matcher else ''}: {h.command}"
                for h in hooks.parse_table(table, "plugin", "")]
    for name, spec in mcp_servers(plugin, filled=False).items():
        what = [spec["url"]] if "url" in spec else []
        what += [quoted([spec["command"], *spec.get("args", [])])] if "command" in spec else []
        what += [f"{label} {k}={v}" for label, key in (("with", "env"), ("sends", "headers")) for k, v in spec.get(key, {}).items()]
        what += [f"in {spec['cwd']}"] if "cwd" in spec else []
        out.append(f"MCP server {name}: {', '.join(what)}")
    return [_clean(line) for line in out]


def _skipped(plugin: dict) -> list[str]:
    """Parts Vesper has no use for yet."""
    from vesper.hooks import EVENTS

    root, manifest = Path(plugin["root"]), plugin["manifest"]
    out = [label for label, key, default in (("language servers", "lspServers", ".lsp.json"),
                                             ("output styles", "outputStyles", "output-styles"))
           if manifest.get(key) or (root / default).exists()]
    events = {e for table in hook_tables(plugin) for e in table} - set(EVENTS)
    return out + [f"{_clean(e)} hooks" for e in sorted(events)]


# ------------------------------------------------------------ fetching
def git_url(text: str) -> str | None:
    """The address for `owner/repo` or a git address, or None."""
    if GITHUB.fullmatch(text):
        return f"https://github.com/{text.removesuffix('.git')}.git"
    return text if REMOTE.fullmatch(text) else None


def _local(text: str) -> Path | None:
    """The folder `text` names. Only a path that looks like one counts: a project may hold a folder
    called `owner/repo`, and must not pass for the repository."""
    if not text.startswith((".", "/", "~", "\\")) and not re.match(r"[A-Za-z]:[\\/]", text):
        return None
    path = Path(text).expanduser()
    return path if path.is_dir() else None


def _git(url: str, dest: Path, ref: str = "", sha: str = "") -> None:
    """One commit of a repository, without its history."""
    env = child_env(GIT_TERMINAL_PROMPT="0", GIT_SSH_COMMAND=os.environ.get("GIT_SSH_COMMAND", "ssh -oBatchMode=yes"))
    base = ["git", "-c", "core.autocrlf=false", "-c", "core.longpaths=true", "-c", "protocol.ext.allow=never",
            "-c", f"core.hooksPath={os.devnull}"]
    flags = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}
    steps = [["init", "-q", str(dest)],
             ["-C", str(dest), "fetch", "-q", "--depth", "1", "--no-tags", "--", url, sha or ref or "HEAD"],
             ["-C", str(dest), "checkout", "-q", "FETCH_HEAD"]]
    for step in steps:
        try:
            done = subprocess.run([*base, *step], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT, **flags)
        except FileNotFoundError:
            raise PluginError("Plugins are downloaded with git, and git is not installed.") from None
        except subprocess.TimeoutExpired:
            raise PluginError(f"{url} did not finish downloading in {GIT_TIMEOUT} s.") from None
        if done.returncode:
            why = (done.stderr.strip().splitlines() or ["git failed"])[-1]
            raise PluginError(f"Could not download {url}: {_clean(why)[:300]}")


def _copy(src: Path, dst: Path) -> None:
    """Copy a plugin without links: one could point out of it, or somewhere else once it is moved.
    A link to a file of the plugin becomes a copy of that file; other links are left out."""
    root = src.resolve()

    def ignore(where: str, names: list[str]) -> list[str]:
        return [n for n in names if n == ".git" or (p := Path(where, n)).is_symlink()
                and not (p.is_file() and root in p.resolve().parents and ".git" not in p.resolve().relative_to(root).parts)]

    shutil.copytree(src, dst, ignore=ignore)
    for path in (dst, *(p for p in dst.rglob("*") if p.is_dir())):  # so that it can be removed again
        path.chmod(path.stat().st_mode | 0o700)


def _digest(root: Path, manifest: dict) -> str:
    out = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode())
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        out.update(path.relative_to(root).as_posix().encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return out.hexdigest()


MAX_DEPTH = 50


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as exc:
        raise PluginError(f"{path.name} cannot be read: {exc}") from None
    level = [data]
    for _ in range(MAX_DEPTH):
        level = [v for x in level if isinstance(x, (dict, list)) for v in (x.values() if isinstance(x, dict) else x)]
    if level:  # parts of it go into plugins.json, which every Python must be able to read back
        raise PluginError(f"{path.name} cannot be read: it is nested too deeply")
    return data if isinstance(data, dict) else {}


def _name(value, what: str) -> str:
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise PluginError(f"{_clean(value)!r} is not a usable {what} name.")
    return value


@dataclass
class Staged:
    """A plugin on disk, checked, but not in use."""

    name: str
    path: Path
    manifest: dict
    origin: str
    runs: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    digest: str = ""

    def plugin(self) -> dict:
        return {"name": self.name, "root": str(self.path), "manifest": self.manifest}


def _download(source, market: Path, tmp: Path) -> Path:
    """The folder a marketplace entry's `source` stands for. The entry is untrusted."""
    if isinstance(source, str):
        path = _inside(market, source)
        if path is None or not path.is_dir():
            raise PluginError(f"The marketplace points to a folder it does not have: {_clean(source)}")
        return path
    kind = source.get("source") if isinstance(source, dict) else None
    if kind not in ("url", "git-subdir", "github"):
        raise PluginError(f"Vesper cannot install from this kind of source: {_clean(kind)}")
    url = git_url(str(source.get("repo" if kind == "github" else "url") or ""))
    ref, sha = str(source.get("ref") or ""), str(source.get("sha") or "")
    if url is None or (ref and not REF.fullmatch(ref)) or (sha and not re.fullmatch(r"[0-9a-f]{40,64}", sha)):
        raise PluginError("The marketplace gives an address Vesper does not accept.")
    clone = tmp / "clone"
    sub = _inside(clone, source.get("path") or ".")
    if sub is None:
        raise PluginError("The marketplace points outside the plugin's repository.")
    _git(url, clone, ref, sha)
    sub = _inside(clone, source.get("path") or ".")  # again: the clone may hold links
    if sub is None or not sub.is_dir():
        raise PluginError("The plugin's folder is not in its repository.")
    return sub


@contextlib.contextmanager
def fetch(spec: str) -> Iterator[Staged]:
    """The plugin `spec` names, ready to look at. It is gone afterwards unless `commit` took it."""
    tmp = Path(tempfile.mkdtemp(prefix="vesper-plugin-"))
    try:
        entry: dict = {}
        if local := _local(spec):
            source, origin = local, str(local.resolve())
        elif url := git_url(spec):
            _git(url, tmp / "clone")
            source, origin = tmp / "clone", spec
        else:
            entry, market, market_name = _find(spec)
            source, origin = _download(entry.get("source"), market, tmp), f"{entry['name']}@{market_name}"
        _copy(source, tmp / "plugin")
        manifest = _json(tmp / "plugin/.claude-plugin/plugin.json")
        if not entry and not manifest:
            if (source / ".claude-plugin/marketplace.json").is_file():
                raise PluginError(f"This is a marketplace. Add it with: vesper plugin add {spec}")
            raise PluginError("There is no .claude-plugin/plugin.json there, so this is not a plugin.")
        about = {k: v for k, v in entry.items() if k not in ("name", "source", "strict")}
        manifest = {**about, **manifest}
        name = _name(entry.get("name") or manifest.get("name"), "plugin")
        staged = Staged(name, tmp / "plugin", manifest, origin)
        for key, default in (("hooks", "hooks/hooks.json"), ("mcpServers", ".mcp.json")):
            _tables(staged.plugin(), key, default, strict=True)
        staged.runs, staged.skipped = _runs(staged.plugin()), _skipped(staged.plugin())
        staged.digest = _digest(staged.path, manifest)
        yield staged
    except OSError as exc:
        raise PluginError(f"Could not read or copy the plugin: {exc}") from None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def commit(staged: Staged) -> dict:
    """Install a fetched plugin, in place of an older copy. The caller has shown what it runs."""
    # Every install gets a folder of its own, and the one write of the registry switches to it. Until
    # then the old copy is untouched, so nothing that fails here can leave new files under an old yes.
    place = folder() / "installed" / f"{staged.name}-{secrets.token_hex(4)}"
    try:
        with _changing() as data:
            for other in data["plugins"]:
                if other != staged.name and other.lower() == staged.name.lower():
                    raise PluginError(f"{other} is installed, and {staged.name} is too much like it. Remove {other} first.")
            before = data["plugins"].get(staged.name)
            used = {_place(name, info) for name, info in data["plugins"].items()}
            place.parent.mkdir(parents=True, exist_ok=True)
            for left in place.parent.iterdir():  # of an install that was killed
                if left not in used and re.search(r"-[0-9a-f]{8}$", left.name):
                    shutil.rmtree(left, ignore_errors=True)
            data["plugins"][staged.name] = {"origin": staged.origin, "enabled": (before or {}).get("enabled") is not False,
                                            "digest": staged.digest, "folder": place.name, "manifest": staged.manifest}
            shutil.move(staged.path, place)
            if _runs({**staged.plugin(), "root": str(place)}) != staged.runs:
                raise PluginError(f"{staged.name} would run something else than what was shown, so it was not installed.")
    except BaseException as exc:
        if _load()["plugins"].get(staged.name, {}).get("folder") != place.name:
            shutil.rmtree(place, ignore_errors=True)
        if isinstance(exc, OSError):
            raise PluginError(f"Could not install {staged.name}: {exc}") from None
        if isinstance(exc, (RecursionError, ValueError, TypeError)):
            raise PluginError(f"The manifest of {staged.name} cannot be saved, so it was not installed.") from None
        raise
    if before is not None:
        shutil.rmtree(_place(staged.name, before), ignore_errors=True)
    return _record(staged.name, data["plugins"][staged.name])


def _known(name: str, data: dict) -> None:
    if name not in data["plugins"]:
        raise PluginError(f"No plugin called {name!r} is installed.")


def set_enabled(name: str, on: bool) -> None:
    with _changing() as data:
        _known(name, data)
        data["plugins"][name]["enabled"] = on


def remove(name: str) -> None:
    with _changing() as data:
        _known(name, data)
        info = data["plugins"].pop(name)
    shutil.rmtree(_place(name, info), ignore_errors=True)


# ------------------------------------------------------------ marketplaces
def _market_root(name: str, info: dict) -> Path:
    return Path(info["folder"]) if info.get("folder") else folder() / "marketplaces" / name


def add_marketplace(text: str) -> tuple[str, int]:
    """(its name, how many plugins it has)"""
    if local := _local(text):
        market = _json(local / ".claude-plugin/marketplace.json")
        name = _market_name(market)
        with _changing() as data:
            data["marketplaces"][name] = {"source": text, "folder": str(local.resolve())}
    elif url := git_url(text):
        place = folder() / "marketplaces"
        place.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=".new-", dir=place))
        try:
            _git(url, tmp / "m")
            market = _json(tmp / "m/.claude-plugin/marketplace.json")
            name = _market_name(market)
            with _changing() as data:
                old = place / name
                if old.exists():
                    old.rename(tmp / "old")
                (tmp / "m").rename(old)
                data["marketplaces"][name] = {"source": text}
        except OSError as exc:
            raise PluginError(f"Could not save the marketplace: {exc}") from None
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        raise PluginError(f"{text!r} is not a folder, an owner/repo or an https or ssh git address.")
    return name, len(market["plugins"])


def _market_name(market: dict) -> str:
    if not isinstance(market.get("plugins"), list):
        raise PluginError("There is no .claude-plugin/marketplace.json with plugins there.")
    return _name(market.get("name"), "marketplace")


def remove_marketplace(name: str) -> None:
    with _changing() as data:
        if name not in data["marketplaces"]:
            raise PluginError(f"No marketplace called {name!r}.")
        del data["marketplaces"][name]
    shutil.rmtree(folder() / "marketplaces" / name, ignore_errors=True)


def catalog() -> list[tuple[dict, Path, str, dict]]:
    """[(entry, marketplace folder, marketplace name, renames)] of every plugin on offer."""
    if not _load()["marketplaces"]:
        add_marketplace(OFFICIAL)
    out = []
    for name, info in _load()["marketplaces"].items():
        root = _market_root(name, info)
        with contextlib.suppress(PluginError):
            market = _json(root / ".claude-plugin/marketplace.json")
            entries = market.get("plugins") if isinstance(market.get("plugins"), list) else []
            renames = market.get("renames") if isinstance(market.get("renames"), dict) else {}
            out += [(e, root, name, renames) for e in entries if isinstance(e, dict) and isinstance(e.get("name"), str)]
    return out


def _matching(words: list[str]) -> list[tuple[dict, str]]:
    """Plugins on offer with every word, those with one in the name first."""
    low = [w.lower() for w in words]
    hits = [(e, m) for e, _, m, _ in catalog()
            if all(w in f"{e['name']} {e.get('description')} {e.get('category')}".lower() for w in low)]
    return sorted(hits, key=lambda h: not any(w in h[0]["name"].lower() for w in low))


def _find(spec: str) -> tuple[dict, Path, str]:
    want, _, market = spec.partition("@")
    hits = [(e, root, name) for e, root, name, renames in catalog()
            if e["name"] == renames.get(want, want) and market in ("", name)]
    if len(hits) == 1:
        return hits[0]
    if hits:
        raise PluginError("More than one marketplace has it. Use one of: " + ", ".join(f"{want}@{h[2]}" for h in hits))
    raise PluginError(f"No marketplace you added has a plugin called {spec!r}. Try `vesper plugin search`"
                      + ("." if any(i.get("source") == OFFICIAL for i in _load()["marketplaces"].values())
                         else f", or add the official one: vesper plugin add {OFFICIAL}"))


# ------------------------------------------------------------ the desktop app
def overview() -> list[dict]:
    """What Settings, Plugins shows."""
    from vesper.commands import front_matter

    def named(plugin: dict, path: Path) -> str:
        meta, _ = front_matter(path.read_text(encoding="utf-8-sig", errors="replace"))
        return f"{plugin['name']}:{'-'.join((meta.get('name') or path.stem).split())}"

    return [{"name": p["name"], "version": _clean(p["version"])[:40], "enabled": p["enabled"], "origin": p["origin"],
             "description": _about(p["manifest"].get("description"))[:300],
             "commands": ["/" + n for n, _ in command_files(p)],
             "skills": [f"/{p['name']}:{f.parent.name}" for f in skill_files(p)],
             "agents": [_clean(named(p, f)) for f in agent_files(p)], "runs": _runs(p)} for p in installed()]


def offers(query: str) -> dict:
    hits = _matching(query.split())
    have = {p["name"] for p in installed()}
    return {"total": len(hits), "plugins": [
        {"id": f"{e['name']}@{m}", "name": _clean(e["name"]), "description": _about(e.get("description"))[:300],
         "installed": e["name"] in have} for e, m in hits[:40]]}


def install_reviewed(spec: str, digest: str | None) -> dict:
    """Install `spec` when it runs nothing, or when `digest` says the user saw this very content.

    Otherwise returns what it would run, for the app to show; a second call with the digest installs it."""
    with fetch(spec) as staged:
        done = not staged.runs or digest == staged.digest
        if done:
            commit(staged)
        return {"installed": done, "name": staged.name, "version": _clean(staged.manifest.get("version") or "")[:40],
                "runs": staged.runs, "skipped": staged.skipped, "digest": staged.digest}


# ------------------------------------------------------------ `vesper plugin` and `/plugin`
def _confirm() -> bool:
    import sys

    from vesper.ui import console

    if not sys.stdin.isatty():
        console.print("Not installed: there is nobody to ask here. Add --yes if you trust it.")
        return False
    try:
        return console.input("Install it? [y/N] ", markup=False).strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        return False


def _brings(plugin: dict) -> str:
    names = [f"/{n}" for n, _ in command_files(plugin)]
    skills = [f"/{plugin['name']}:{p.parent.name}" for p in skill_files(plugin)]
    parts = [f"commands: {', '.join(names)}" if names else "", f"skills: {', '.join(skills)}" if skills else ""]
    return "\n".join(f"    {_clean(p)}" for p in parts if p)


def _install(spec: str, yes: bool, say) -> bool:
    with fetch(spec) as staged:
        title = f"{staged.name} {_clean(staged.manifest.get('version') or '')}".strip()
        if any(p["name"] == staged.name and p["digest"] == staged.digest for p in installed()):
            say(f"{title} is already the newest version.")
            return True
        say(f"{title}  {_about(staged.manifest.get('description'))[:200]}")
        if staged.runs:
            say("  It runs these programs with your rights, or connects to these servers:")
            for line in staged.runs:
                say(f"    {line}")
        if staged.runs and not yes and not _confirm():
            say("Nothing was installed.")
            return False
        plugin = commit(staged)
        say(f"Installed {title}." + ("" if plugin["enabled"] else f" It is off: vesper plugin enable {staged.name}"))
        if brings := _brings(plugin):
            say(brings)
        if staged.skipped:
            say(f"    Vesper does not use these parts yet: {', '.join(staged.skipped)}")
        return True


def _update(names: list[str], yes: bool, say) -> bool:
    for name, info in _load()["marketplaces"].items():
        if not info.get("folder"):
            say(f"Updating {name}...")
            add_marketplace(info["source"])
    found = [p for p in installed() if not names or p["name"] in names]
    if missing := set(names) - {p["name"] for p in found}:
        raise PluginError(f"Not installed: {', '.join(sorted(missing))}")
    good = True
    for plugin in found:
        try:
            good &= _install(plugin["origin"], yes, say)
        except PluginError as exc:  # one plugin that moved must not stop the rest
            say(f"{plugin['name']}: {exc}")
            good = False
    return good


def _list(say) -> None:
    found = installed()
    for p in found:
        say(f"{p['name']} {_clean(p['version'])}".rstrip() + ("" if p["enabled"] else "  (off)") + f"  from {p['origin']}")
        if brings := _brings(p):
            say(brings)
        for line in _runs(p):
            say(f"    {line}")
    if not found:
        say("No plugins yet. Find one with `vesper plugin search`, then `vesper plugin install NAME`.")


def _search(words: list[str], say) -> None:
    have = {p["name"] for p in installed()}
    hits = _matching(words)
    for entry, market in hits[:40]:
        mark = " (installed)" if entry["name"] in have else ""
        say(f"{_clean(entry['name'])}@{market}{mark}  {_about(entry.get('description'))[:140]}")
    say(f"{len(hits)} plugins" + (", first 40 shown. Add a word to narrow it down." if len(hits) > 40 else "."))


def command(argv: list[str]) -> int:
    from vesper.ui import console

    def say(text: str) -> None:
        console.print(text, markup=False, highlight=False)

    yes = any(a in ("--yes", "-y") for a in argv)
    words = [a for a in argv if a not in ("--yes", "-y")]
    markets = bool(words) and words[0] in ("marketplace", "marketplaces")
    action, rest = (words[1:] if markets else words)[:1], (words[2:] if markets else words[1:])
    action = action[0] if action else ("list" if markets else "help")
    if os.environ.get("VESPER_AGENT") and action not in ("list", "search", "help"):
        say("Only the user changes plugins. Ask them to type: /plugin " + " ".join(argv))
        return 1
    try:
        if action == "add" and len(rest) == 1:
            name, count = add_marketplace(rest[0])
            say(f"Added {name}: {count} plugins. Install one with: vesper plugin install NAME@{name}")
        elif markets and action == "list":
            for name, info in _load()["marketplaces"].items():
                say(f"{name}  {info.get('source')}")
        elif markets and action in ("remove", "rm") and len(rest) == 1:
            remove_marketplace(rest[0])
            say(f"Removed {rest[0]}. Plugins installed from it stay.")
        elif markets and action == "update":
            for name, info in _load()["marketplaces"].items():
                if not info.get("folder") and (not rest or name in rest):
                    say(f"{name}: {add_marketplace(info['source'])[1]} plugins")
        elif action == "install" and len(rest) == 1:
            return 0 if _install(rest[0], yes, say) else 1
        elif action == "list":
            _list(say)
        elif action == "search":
            _search(rest, say)
        elif action == "update":
            return 0 if _update(rest, yes, say) else 1
        elif action in ("enable", "disable") and len(rest) == 1:
            set_enabled(rest[0], action == "enable")
            say(f"{rest[0]} is {'on' if action == 'enable' else 'off'}.")
        elif action in ("remove", "uninstall", "rm") and len(rest) == 1:
            remove(rest[0])
            say(f"Removed {rest[0]}.")
        else:
            say(USAGE)
            return 0 if action in ("help", "-h", "--help") else 2
    except PluginError as exc:
        say(str(exc))
        return 1
    return 0
