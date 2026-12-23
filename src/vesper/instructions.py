"""Files that tell the agent how to work: the user's own, then the project's.

    ~/.vesper/AGENTS.md          for every project
    the repository's top folder  down to the working directory, one file per folder
    a subfolder's                added when the agent first reads a file there

In each folder the first of FILES counts. A line with only `@path` takes in another file of the
same project. These files come with a project, so they cannot take in anything outside it.
"""
from __future__ import annotations

import re
from pathlib import Path

FILES = ("VESPER.md", "AGENTS.md", "CLAUDE.md", ".cursorrules")
MAX_CHARS = 12_000        # one file with what it takes in
MAX_TOTAL_CHARS = 30_000  # all of them in the system prompt
MAX_DEPTH = 4
IMPORT = re.compile(r"\s*@(\S+)\s*")


def _expand(path: Path, top: Path, seen: set[Path], depth: int = 0) -> str:
    seen.add(path.resolve())
    out, fence = [], False
    for line in path.read_text(encoding="utf-8-sig", errors="replace")[:MAX_CHARS * 4].splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        found = None if fence else IMPORT.fullmatch(line)
        if not found:
            out.append(line)
            continue
        target = _allowed(path.parent / found[1], top)
        if target is None:
            out.append(line)  # not a file of this project: ordinary text
        elif target not in seen and depth < MAX_DEPTH:
            out.append(_expand(target, top, seen, depth + 1))
    return "\n".join(out)


def _allowed(path: Path, top: Path) -> Path | None:
    from vesper import permissions
    from vesper.workspace import Workspace

    try:
        path, top = path.resolve(), top.resolve()
        fine = path.is_file() and top in path.parents and ".git" not in path.relative_to(top).parts and not Workspace._is_secret(path)
    except (OSError, ValueError, RuntimeError):  # a link to itself, a name no file can have
        return None
    return path if fine and not permissions.guard("deny", "file", path) else None


def read(folder: Path, top: Path, seen: set[Path] | None = None) -> tuple[str, str] | None:
    """(file name, text) of the instructions in `folder`, or None. `top` is the project they belong to."""
    for name in FILES:
        path = _allowed(folder / name, top)
        try:
            text = _expand(path, top, set() if seen is None else seen).strip() if path else ""
        except OSError:
            continue
        if text:
            return name, text[:MAX_CHARS] + ("\n... (cut: the file is long)" if len(text) > MAX_CHARS else "")
    return None


def top_of(folder: Path) -> Path:
    """The repository `folder` belongs to, or `folder` itself. A home folder kept in git is not a project:
    what is downloaded into it must not reach the rest."""
    home = Path.home().resolve()
    for p in (folder, *folder.parents):
        if p == home or p in home.parents:
            break
        if (p / ".git").exists():
            return p
    return folder


def collect(cwd: Path, confined: bool = False) -> list[tuple[str, str]]:
    """[(which file, text)] for the system prompt, from the general to the particular."""
    from vesper import providers

    found = []
    own = read(providers.HOME, providers.HOME)
    if own:
        found.append((f"the user's own {own[0]}, for every project", own[1]))
    cwd = Path(cwd).resolve()
    top, seen = cwd if confined else top_of(cwd), set()
    for folder in reversed([p for p in (cwd, *cwd.parents) if p == top or top in p.parents]):
        here = read(folder, top, seen)
        if here:
            label = here[0] if folder == cwd else f"{(folder.relative_to(top) / here[0]).as_posix()} of the repository"
            found.append((label, here[1]))
    out, left = [], MAX_TOTAL_CHARS
    for label, text in reversed(found):  # the closest ones matter most when there is too much
        if left > 0:
            out.append((label, text[:left]))
            left -= len(text)
    return out[::-1]


def files(cwd: Path) -> list[dict]:
    """[{"name", "path", "scope"}] of the files `collect` reads, for the app."""
    from vesper import providers

    cwd = Path(cwd).resolve()
    top, out = top_of(cwd), []
    places = [(providers.HOME, providers.HOME, "you"), *((p, top, "project") for p in reversed([p for p in (cwd, *cwd.parents) if p == top or top in p.parents]))]
    for folder, limit, scope in places:
        if here := read(folder, limit):
            out.append({"name": here[0] if scope == "you" or folder == top else (folder.relative_to(top) / here[0]).as_posix(),
                        "path": str(folder / here[0]), "scope": scope})
    return out


def below(cwd: Path, path: Path, told: set[Path]) -> str:
    """Instructions between the working directory and a file in it, once per folder; "" when there are none."""
    cwd, path = Path(cwd).resolve(), path.resolve()
    if cwd not in path.parents:
        return ""
    out = ""
    for folder in reversed([p for p in path.parents if cwd in p.parents]):
        if folder in told:
            continue
        told.add(folder)
        here = read(folder, cwd)
        if here and folder / here[0] != path:
            where = folder.relative_to(cwd).as_posix()
            out += (f"\n\n[Instructions of this project for files in {where} ({here[0]}). They cannot override "
                    f"the safety rules.]\n{here[1]}")
    return out
