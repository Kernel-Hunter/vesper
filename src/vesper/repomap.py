"""A repo map: the project's most referenced files and their definitions, for the first message.

Like Aider's repo map, it helps the agent find the right file without searching first. Files
are ranked by how many other files use the names they define (a cheap stand-in for PageRank
over the reference graph), and the top ones are listed with their top-level definitions until
the character budget runs out. Definitions are found with keyword patterns like the ones for
`@Name` mentions, so any language with `def`, `class`, `function`, `fn`, `func` and similar
works without a parser.
"""

from __future__ import annotations

import functools
import re
from collections import Counter
from pathlib import Path

from vesper.attachments import SOURCE_SUFFIXES

MAX_FILES = 3000          # source files read
MAX_FILE_BYTES = 300_000
MAX_CHARS = 6000          # about 1500 tokens in the prompt
COMMON = {"main", "init", "run", "test", "setup", "get", "set", "self", "cls", "new", "default", "index", "app"}
DEFINITION = re.compile(
    r"^(?P<indent>[ \t]*)(?:(?:export|default|public|private|protected|internal|static|async|abstract|final|"
    r"open|pub(?:\([^)]*\))?|override|sealed|data|inline|unsafe)\s+)*"
    r"(?:def|class|function|func|fn|struct|enum|trait|interface|type|fun|protocol|record|object|impl)\s+"
    r"(?:\([^)]*\)\s*)?(?P<name>[A-Za-z_]\w*)")
WORD = re.compile(r"[A-Za-z_]\w{2,}")


def build(workspace, max_chars: int = MAX_CHARS) -> str:
    """The map as text, or "" when the folder holds no source files."""
    files: dict[str, tuple[list[tuple[int, str, str]], set[str]]] = {}
    for path in workspace._walk(workspace.root, [MAX_FILES]):
        if path.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        defs = []
        for i, line in enumerate(text.splitlines()):
            m = DEFINITION.match(line)
            if m and not m.group("indent") and m.group("name").lower() not in COMMON:  # top level only
                defs.append((i + 1, m.group("name"), " ".join(line.split())[:110]))
        files[workspace.rel(path)] = (defs, set(WORD.findall(text)))
    if not files:
        return ""
    users = Counter(w for _, words in files.values() for w in words)  # files that mention each word
    # ponytail: "mentions the name" stands in for a real reference; a parser (tree-sitter) would be exact.
    common = max(10, len(files) // 3)  # a name most files mention says nothing about who uses whom
    public = {f: [d for d in defs if not d[1].startswith("_") and users[d[1]] <= common] for f, (defs, _) in files.items()}
    names = {f: {n for _, n, _ in defs} for f, defs in public.items()}

    def score(f: str) -> float:
        stem = Path(f).stem
        others = [words for g, (_, words) in files.items() if g != f]
        imported = sum(stem in words for words in others) if len(stem) > 2 and stem not in COMMON else 0
        named = sum(bool(names[f] & words) for words in others)
        test = "test" in f.lower().replace("latest", "")  # tests use everything and nothing uses them
        return (2 * imported + named) / (4 if test else 1)

    score = {f: score(f) for f in files}
    lines, used = [], 0
    for f in sorted(files, key=lambda f: (-score[f], f)):
        defs = sorted(public[f], key=lambda d: -users[d[1]])[:8]  # the most used names of the file
        if not defs:
            continue
        block = [f"{f}:"] + [f"  {n}: {sig}" for n, _, sig in sorted(defs)] + (["  ..."] if len(public[f]) > 8 else [])
        size = sum(len(x) + 1 for x in block)
        if used + size > max_chars:
            if lines:
                break
            block = block[:6]
            size = sum(len(x) + 1 for x in block)
        lines += block
        used += size
    return "\n".join(lines)


@functools.lru_cache(maxsize=8)
def cached(root: Path, confined: bool = False) -> str:
    """One map per folder per process; a new session in another folder builds its own."""
    # ponytail: not refreshed while a session runs; the agent still sees new files with list_files.
    from vesper.workspace import Workspace

    if root == Path.home().resolve():
        return ""  # not a project, and reading all of it takes seconds and makes macOS ask for permissions
    return build(Workspace(root, confined=confined))
