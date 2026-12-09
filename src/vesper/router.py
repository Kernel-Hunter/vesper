"""Pick the model for each request: the strongest one for hard work, a fast one for quick asks.

On with `/route on` or in Settings (config `fallback.routing`). It reads the request with a few
plain rules, so it costs no extra model call and no time. It chooses from the same ranked order
as automatic switching (your model, paid models, free models best first, local) and skips models
that are waiting out a limit:

- heavy (build, implement, refactor, debug, review, long or code-filled requests): the strongest model;
- normal: the model you chose;
- light (a greeting, a short question, a rename): your small model, else the best fast free one.

A local model you chose stays: it was picked for privacy or because it is uncensored.
"""

from __future__ import annotations

import re

from vesper import fallback

_HEAVY = re.compile(
    r"\b(implement|refactor|re-?architect|architecture|design|debug|bug|crash|traceback|stack ?trace|exception|"
    r"failing|broken|migrat\w*|optimi[sz]\w*|rewrite|build|scaffold|create (an?|the) (app|project|feature|api|service|"
    r"website|game|tool)|add (an? |the )?(feature|endpoint|page|screen)|write (the |some )?tests?|tests? for|security|"
    r"vulnerab\w*|exploit|pentest|review|audit|plan (out|the)|across (the|all)|multiple files|whole (repo|project|"
    r"codebase)|performance|concurren\w*|race condition|algorithm|deadlock|memory leak)\b", re.I)
_LIGHT = re.compile(
    r"^\s*(hi|hello|hey|thanks|thank you|ok(ay)?|yes|no|sure|what('s| is| are| does)|who|when|where|define|translate|"
    r"rename|typo|spell|format|summari[sz]e|tl;?dr|explain (this|that) (line|word|term))\b", re.I)
_FAST = re.compile(r"flash|mini|haiku|instant|lite|nano|small|turbo|\b8b\b|-8b|speed|fast", re.I)


def difficulty(text: str, turns: int = 0) -> str:
    """"light", "normal" or "heavy" for this request. `turns` is how many requests came before."""
    t = (text or "").strip()
    if len(t) > 800 or t.count("\n") > 12 or "```" in t or _HEAVY.search(t):
        return "heavy"
    if len(t) < 160 and (_LIGHT.search(t) or (t.endswith("?") and turns <= 4)):
        return "light"
    return "normal"


def _strongest(entries: list[dict]) -> dict | None:
    return min(entries, key=lambda e: (fallback.rank(e["model"]), fallback._variant_penalty(e["model"])), default=None)


def pick(text: str, switcher: fallback.Switcher, turns: int = 0, small: dict | None = None) -> tuple[dict | None, str]:
    """(the entry to use for this request, its difficulty). None keeps the model in use."""
    level = difficulty(text, turns)
    if level == "normal" and not switcher.failed:
        return None, level  # your model; skips reading every provider's model list
    chain = switcher.chain
    if not chain:
        return None, level
    from vesper import providers as prov

    def ready(e: dict) -> bool:  # a model Vesper can build now: a key, or a local server
        p = prov.PROVIDERS.get(e.get("provider", ""))
        return p is not None and (p.local or p.id == "custom" or bool(prov.keys(p)))

    main = chain[0]  # the order always starts with the model you chose
    usable = [e for e in chain if switcher.usable(e) and (e is main or ready(e))]
    if not usable:
        return None, level
    p = prov.PROVIDERS.get(main["provider"])
    if p is not None and p.local:  # chosen for privacy or because it is uncensored: keep it
        return (main if switcher.usable(main) else usable[0]), level
    if level == "heavy":
        return _strongest(usable), level
    if level == "light":
        if (small and small.get("provider") in prov.PROVIDERS and small.get("model") and ready(small)
                and switcher.usable(small)):
            return {"provider": small["provider"], "model": small["model"],
                    "label": prov.PROVIDERS[small["provider"]].label}, level
        fast = [e for e in usable if _FAST.search(e["model"]) and (e.get("free") or e.get("why") in ("free", "local"))]
        if fast:
            return _strongest(fast), level
    return (main if switcher.usable(main) else usable[0]), level
