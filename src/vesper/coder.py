"""The coding agent: a LangGraph `create_agent` loop over the tools in `workspace.py`.

`Session` is one conversation. It keeps the history, saves it to the SQLite store, logs
what happens, and turns each agent step into simple events that both front ends draw: the
terminal UI (`tui.py`) and the desktop app (`server.py`).

Events from `Session.ask()`:
    ("retract", {"text"})                            the model starts this step again: drop this text, already streamed
    ("token", {"text"})                              streamed answer text
    ("reasoning", {"text"})                          streamed thinking, for models that show it
    ("tool_draft", {"name", "chars"})                the model is writing a tool call (its arguments so far)
    ("tool_start", {"id", "name", "args"})           the model called a tool
    ("tool_end", {"id", "name", "output", "ok", "ms"})
    ("cwd", {"path"})                                the working directory changed
    ("tasks", {"items": [{"text", "status"}]})       the agent's task list changed
    ("notice", {"text"})                             something the user should know (context trimmed)
    ("commit", {"sha", "message", "files", "skipped", "error"})  auto-commit after the turn (gitnet)
    ("usage", {"input", "output", "cached", "context", "seconds", "tools"})   once, at the end of the turn
    ("done", {})
"""

from __future__ import annotations

import ast
import json
import os
import logging
import math
import re
import sys
import threading
from dataclasses import dataclass
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from langchain.agents import create_agent
from langchain.agents.middleware import after_model, before_model, wrap_model_call, wrap_tool_call
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)

from vesper.attachments import for_blind_model, human_content, without_images
from vesper.prompts import ASIDE_PROMPT, COMPACT_PROMPT, TITLE_PROMPT, agent_system_prompt
from vesper.store import Store, new_id, note_undo
from vesper.workspace import STEP, Workspace, as_lines
from vesper.providers import hide_keys

MCP_WAIT_S = 10.0              # how long an answer waits for MCP servers that are still starting
GOAL = re.compile(r"/goal(?:\s+(.*))?", re.S)
GOAL_ROUNDS = 15                 # times the agent is sent back to work toward a /goal
RECURSION_LIMIT = 240            # finite safeguard on model and tool steps per question
DEFAULT_CONTEXT_TOKENS = 120_000  # assumed context window when the provider does not say
MAX_HELPERS = 4                  # helpers of one chat running at once; more wait for a free slot
HISTORY_SHARE = 0.6              # part of the window the history may fill; the rest is prompt, tools and the answer
CHARS_PER_TOKEN = 3.5            # rough, on the safe side for code
LOWEST_COUNT, HIGHEST_COUNT = 0.4, 5  # a provider's count this far from our estimate left something out, or is not a count
OLD_OUTPUT_CHARS = 1_200         # tool output from earlier turns is cut to this when space runs out
RECENT_OUTPUTS = 3               # tool results of the current turn that are never shortened
MIN_HISTORY = 8_000              # tokens a conversation can always use, however low the user's limit is
KEEP_TURNS = 2                   # latest turns kept word for word when older ones are summarized
CLEAR_AT = 0.8                   # share of the history budget at which older tool output is cleared
CLEAR_TO = 0.5                   # ... and how far down it goes when it does
CLEAR_MIN_CHARS = 300            # tool output shorter than this is kept when clearing
FILE_TEXT_TOOLS = ("write_file", "edit_file")  # their calls hold text that is in the file afterwards
WRITTEN = re.compile(r"(Created|Wrote|Edited) .+ \(\d+ (lines|change)")  # how the results of those calls start
CLEARED = "[Older tool output cleared to save context. Run the tool again if you need it.]"
TIDY_TOKENS = 200_000            # older tool output is cleared from here on however large the window is: many providers
                                 # charge double for longer requests, and every step sends all of it again
UNUSED_MIN_CHARS = 14_000        # text left out between messages (`_drop_unused`) must be at least this much
MAX_SUMMARY_INPUT_CHARS = 60_000
MAX_CHECKPOINT_BYTES = 5_000_000  # larger files are changed without an undo copy
INTERRUPTED = "Interrupted by the user before this finished."
SUMMARY_OPEN, SUMMARY_ACK = "<summary>", "Understood. I will continue from this summary."
TURN_ID_PREFIX = "vesper-turn-"  # id of the user's message in a turn, so a rewind finds that turn's file copies
SUPERSEDED = "[This file was read again later in the conversation; use the newer result.]"
# The last sentences of a reply that announce a step instead of taking it.
ANNOUNCED = re.compile(r"\b(let'?s|let me(?! know)|i'?ll|i will|i'm going to|we'?ll|we will|we need to|"
                       r"next,? i|now,? i|first,? i)\b(?![^.!\n]*\b(if you|when you|once you)\b)", re.IGNORECASE)
FOLLOW_THROUGH_HINT = ("You described a step but did not take it. If the user asked for that work, do it now "
                       "with your tools. If it is done, or you need the user's answer first, say so in one line.")

RETRY_HINT = ("Your last reply was empty or was a tool call whose arguments were not valid JSON. "
              "Reply again: either call the tool with valid JSON arguments or answer in text.")


def text_of(content) -> str:
    """Anthropic and others may return content blocks instead of a string."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(b.get("text", "") if isinstance(b, dict) and b.get("type", "text") == "text" else ""
                       for b in content)
    return str(content or "")


def reasoning_of(msg: BaseMessage) -> str:
    """The thinking a model sent next to its answer, whatever shape the provider gives it."""
    out = []
    if isinstance(msg.content, list):
        for block in msg.content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "thinking":                      # Anthropic
                out.append(str(block.get("thinking") or ""))
            elif block.get("type") in ("reasoning", "reasoning_content"):
                value = block.get("reasoning") or block.get("reasoning_content") or block.get("text") or ""
                if not value and isinstance(block.get("summary"), list):  # OpenAI reasoning summaries
                    value = "".join(str(part.get("text", "")) for part in block["summary"] if isinstance(part, dict))
                out.append(value if isinstance(value, str) else str(value.get("text", "")) if isinstance(value, dict) else "")
    extra = (msg.additional_kwargs or {}).get("reasoning_content")  # Ollama, DeepSeek
    if isinstance(extra, str):
        out.append(extra)
    return "".join(out)


class Halted(Exception):
    """The turn was stopped while it waited to try a failed model call again."""


class CutOnStop(BaseCallbackHandler):
    """Ends a model call at its next piece once the turn is stopped. Without it the model writes on to the
    end of its answer unseen: it costs tokens, and the chat stays locked until then."""

    raise_error = True

    def __init__(self, workspace: Workspace) -> None:
        self.workspace = workspace

    def on_llm_new_token(self, token, **kwargs) -> None:
        if self.workspace.halted:
            raise Halted


# LangChain warns about every callback that raises. Here that is the point, and the line would land in the terminal.
logging.getLogger("langchain_core.callbacks.manager").addFilter(lambda record: "CutOnStop" not in record.getMessage())


class ThinkSplitter:
    """Separates `<think>...</think>` from the answer in a stream of text pieces.

    Local reasoning models write their thinking inline between these tags. A tag can be cut
    in two by the stream, so a possible half tag at the end of a piece is held back.
    """

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self) -> None:
        self.inside = False
        self.held = ""

    def feed(self, text: str) -> list[tuple[str, str]]:
        """[("reasoning" | "token", text), ...] for one more piece of the stream."""
        out: list[tuple[str, str]] = []
        buf, self.held = self.held + text, ""
        while buf:
            kind = "reasoning" if self.inside else "token"
            tag = self.CLOSE if self.inside else self.OPEN
            at = buf.find(tag)
            if at >= 0:
                if buf[:at]:
                    out.append((kind, buf[:at]))
                buf = buf[at + len(tag):]
                self.inside = not self.inside
                continue
            keep = next((n for n in range(min(len(tag) - 1, len(buf)), 0, -1) if tag.startswith(buf[-n:])), 0)
            if buf[:len(buf) - keep]:
                out.append((kind, buf[:len(buf) - keep]))
            self.held = buf[len(buf) - keep:]
            break
        return out

    def flush(self) -> list[tuple[str, str]]:
        held, self.held = self.held, ""
        return [("reasoning" if self.inside else "token", held)] if held else []


def split_thinking(text: str) -> tuple[str, str]:
    """(thinking, answer) of a finished message that may hold `<think>` blocks."""
    splitter = ThinkSplitter()
    parts = splitter.feed(text) + splitter.flush()
    return ("".join(t for k, t in parts if k == "reasoning").strip(),
            "".join(t for k, t in parts if k == "token").strip())


CHECK_KEY = "vesper_check"  # on the message that hands a failed check back to the agent (vesper.checks)
IMAGES_KEY = "vesper_images"  # on the message that shows the model images its tools produced
STEER_KEY = "vesper_steer"  # on a message the user sent while the agent was working (Session.steer)
MAX_STEER_CHARS = 20_000
SHOWN_KEY = "vesper_typed"  # on a message sent by a custom command: the "/name args" the user typed
PLAN_KEY = "vesper_plan"  # on a message sent in plan mode: its answer is a plan the user can run


def user_text(m: BaseMessage) -> str:
    """What the user typed in a message, without the files and notes Vesper added to it."""
    typed = (getattr(m, "additional_kwargs", None) or {}).get(SHOWN_KEY)
    if isinstance(typed, str) and typed:
        return typed
    return re.split(r"\n\n<(?:file path=|folder path=|note>)|\n\[image ", text_of(m.content))[0].strip()


def transcript(messages: list[BaseMessage]) -> list[dict]:
    """A saved conversation as turns the front ends can draw.

    [{"role": "user", "text"}, {"role": "assistant", "parts": [...]}] where a part is
    {"type": "reasoning" | "text", "text"} or {"type": "tool", "id", "name", "args", "output", "ok"}.
    """
    turns: list[dict] = []
    tools: dict[str, dict] = {}
    plans: list[int] = []  # where the answers to messages sent in plan mode start
    for m in messages:
        if isinstance(m, HumanMessage) and isinstance(m.additional_kwargs.get(CHECK_KEY), dict):
            check = m.additional_kwargs[CHECK_KEY]  # a failed check handed back: drawn as a step
            if not turns or turns[-1]["role"] != "assistant":
                turns.append({"role": "assistant", "parts": []})
            turns[-1]["parts"].append({"type": "tool", "id": m.id or "", "name": "run_check",
                                       "args": {"command": check.get("command", "")},
                                       "output": check.get("output", ""), "ok": check.get("code") == 0})
            continue
        if isinstance(m, HumanMessage) and m.additional_kwargs.get(IMAGES_KEY):
            continue  # images a tool produced: the tool step already shows them
        if isinstance(m, HumanMessage):
            text = text_of(m.content)
            if text.startswith(SUMMARY_OPEN):  # older turns, replaced by a summary (Session.compact)
                body = text.removeprefix(SUMMARY_OPEN).split("</summary>")[0].strip()
                turns.append({"role": "assistant", "parts": [
                    {"type": "text", "text": "**Summary of the earlier conversation**\n\n" + body}]})
            else:
                names = re.findall(r'<(?:file|folder) path="([^"]+)">', text)
                names += re.findall(r"\[image (.+?) was shown to you in this message\]", text)
                turn = {"role": "user", "text": user_text(m)}
                if str(m.id or "").startswith(TURN_ID_PREFIX):
                    turn["turn"] = m.id
                if names:
                    turn["attachments"] = names
                turns.append(turn)
                if m.additional_kwargs.get(PLAN_KEY):
                    plans.append(len(turns))
            continue
        if not turns or turns[-1]["role"] != "assistant":
            turns.append({"role": "assistant", "parts": []})
        parts = turns[-1]["parts"]
        if isinstance(m, AIMessage):
            inline, answer = split_thinking(text_of(m.content))
            if answer == SUMMARY_ACK:
                continue
            thought = (reasoning_of(m) + ("\n" if reasoning_of(m) and inline else "") + inline).strip()
            if thought:
                parts.append({"type": "reasoning", "text": thought})
            if answer:
                parts.append({"type": "text", "text": answer})
            for call in m.tool_calls or []:
                args = call.get("args", {})
                if call["name"] == "update_tasks":  # the app draws the list from this, one task per line
                    args = {**args, "tasks": as_lines(args.get("tasks") or "")}
                part = {"type": "tool", "id": call.get("id") or "", "name": call["name"],
                        "args": args, "output": None, "ok": None}
                tools[part["id"]] = part
                parts.append(part)
        elif isinstance(m, ToolMessage):
            part = tools.get(m.tool_call_id or "")
            if part is not None:
                out = text_of(m.content)
                part["output"] = out
                part["ok"] = m.status != "error" and not out.startswith("Error:") and not out.startswith(INTERRUPTED)
    for i in plans:
        last = turns[i]["parts"][-1:] if i < len(turns) and turns[i]["role"] == "assistant" else []
        if last and last[0]["type"] == "text" and not last[0]["text"].endswith(("[stopped]", "[cut off by an error]")):
            turns[i]["plan"] = True  # a finished plan: the app offers to run it
    return turns


def mark_undone(turns: list[dict], undone: dict[str, bool]) -> list[dict]:
    """Marks the answers in a transcript with nothing left to undo (`Session.undone`): True, or "partly"."""
    asked = ""
    for turn in turns:
        if turn["role"] == "user":
            asked = turn.get("turn", "")
        elif asked and asked in undone:
            turn["undone"] = undone[asked] or "partly"
    return turns


def _block_span(old: str, new: str, block: str) -> tuple[int, int] | None:
    """Which lines of `old` one block of the diff, as the review pane shows it, takes the place of."""
    import difflib

    a, b = old.splitlines(), new.splitlines()
    texts: list[list[str]] = []
    for line in list(difflib.unified_diff(a, b, lineterm="", n=3))[2:]:
        if line.startswith("@@"):
            texts.append([])
        texts[-1].append(line)
    for text, ops in zip(texts, difflib.SequenceMatcher(None, a, b).get_grouped_opcodes(3), strict=True):
        if "\n".join(text) == block:
            changed = [op for op in ops if op[0] != "equal"]
            return changed[0][1], changed[-1][2]
    return None


def _turn_back(old: str, new: str, span: tuple[int, int], exact: bool = False) -> tuple[str, bool]:
    """`new` with its changes to the lines `span` of `old` taken back. (the text, whether a change goes beyond the span)

    Such a change stays as it is. `exact`: once no line differs, line endings go back to those of `old` too.
    """
    import difflib

    def text(line: str) -> str:
        return line.splitlines()[0]

    a, b = old.splitlines(keepends=True), new.splitlines(keepends=True)
    ends = {line[len(line.rstrip("\r\n")):] for line in b} - {""}
    end = ends.pop() if len(ends) == 1 else ""  # the line ending the file has now, when it has one kind

    def fit(line: str) -> str:
        bare = line.rstrip("\r\n")
        return bare + end if end and bare != line else line

    out: list[str] = []
    beyond = last = found = False
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old.splitlines(), new.splitlines()).get_opcodes():
        last = tag != "equal" and span[0] <= i1 and i2 <= span[1]
        found |= last
        beyond |= tag != "equal" and not last and i1 <= span[1] and i2 >= span[0]
        out += [fit(line) for line in a[i1:i2]] if last else b[j1:j2]
    if not found:
        return new, beyond
    if exact and [text(line) for line in out] == [text(line) for line in a]:
        return old, beyond
    if last and a and out and text(out[-1]) == text(a[-1]):
        out[-1] = fit(a[-1])  # with or without a newline at the end, as before
    for i, line in enumerate(out[:-1]):
        if text(line) == line:  # it was the last line of its file, without a newline
            out[i] = line + (end or "\n")
    return "".join(out), beyond


def build_coder(llm, workspace: Workspace, middleware=(), extra_tools=()):
    plan = workspace.mode == "plan"
    return create_agent(llm, tools=[*workspace.tools(), *extra_tools], system_prompt=agent_system_prompt(workspace.root, plan, workspace.confined),
                        middleware=list(middleware))


def _size(m: BaseMessage) -> int:
    return len(text_of(m.content)) + sum(len(str(c.get("args", ""))) + 40 for c in (getattr(m, "tool_calls", None) or []))


FIXED_PARTS = ("system", "instructions", "memory", "skills", "agents", "repo_map", "tools", "mcp_tools")  # sent with every call
HISTORY_PARTS = ("conversation", "tool_results", "summary")


def fixed_sizes(workspace: Workspace) -> dict[str, int]:
    """Characters of what is sent with every model call: the system prompt by source, and the tools."""
    from langchain_core.utils.function_calling import convert_to_openai_tool

    from vesper.prompts import prompt_parts
    from vesper.subagents import make_tool

    parts = prompt_parts(workspace.root, workspace.confined)
    whole = agent_system_prompt(workspace.root, workspace.mode == "plan", workspace.confined, parts)
    sizes = {k: len(v) for k, v in parts.items()}
    sizes["system"] = len(whole) - sum(sizes.values())
    sizes["tools"] = sizes["mcp_tools"] = 0
    for t in [*workspace.tools(), make_tool(None)]:  # the helper tool joins the others in every session
        key = "mcp_tools" if t.name.startswith("mcp__") else "tools"
        sizes[key] += len(json.dumps(convert_to_openai_tool(t), ensure_ascii=False)) + 2
    return {k: sizes[k] for k in FIXED_PARTS}


def context_items(workspace: Workspace) -> dict[str, list[dict]]:
    """What the fixed parts are made of: names and lengths in characters, never the text."""
    from langchain_core.utils.function_calling import convert_to_openai_tool

    from vesper import agents, commands, instructions, memory
    from vesper.subagents import make_tool

    root = workspace.root
    items = {"instructions": [{"name": name, "chars": len(text)} for name, text in instructions.collect(root, workspace.confined)],
             "memory": [{"name": text, "chars": len(text)} for _scope, text in memory.listing(root)],
             "skills": [] if workspace.confined else [{"name": name, "chars": len(row)} for name, row, _folder in commands.skill_rows(root)],
             "agents": [] if workspace.confined else [{"name": a["name"], "chars": len(line)} for a, line in agents.listed(root)],
             "mcp_tools": [], "tools": []}
    for t in [*workspace.tools(), make_tool(None)]:
        items["mcp_tools" if t.name.startswith("mcp__") else "tools"].append(
            {"name": t.name, "chars": len(json.dumps(convert_to_openai_tool(t), ensure_ascii=False))})
    return items


def compact_limit() -> int:
    """The total size in tokens at which the user wants older turns summarized. 0: when the model's window asks for it."""
    from vesper import onboarding

    limit = onboarding.load_config().get("compact_at")
    return limit if type(limit) is int and limit > 0 else 0


def compact_chars(window: int, limit: int, fixed: int, basis: dict | None) -> int:
    """Characters of conversation at which older turns are summarized. `limit` counts the whole
    request, so the `fixed` characters of prompt and tools come off it. `basis` (`_basis_for`) says
    how many tokens the provider makes of a character."""
    safe = int(window * HISTORY_SHARE * CHARS_PER_TOKEN)
    if not limit:
        return safe
    per_token = basis["chars"] / basis["tokens"] if basis and basis["tokens"] else CHARS_PER_TOKEN
    return min(safe, max(int(MIN_HISTORY * CHARS_PER_TOKEN), int(limit * per_token) - fixed))


def _basis_for(basis, provider: str, model: str) -> dict | None:
    """What was measured at the last answer, when it is sound and about this model."""
    if not isinstance(basis, dict) or (basis.get("provider"), basis.get("model")) != (provider, model):
        return None
    fixed, tokens, chars = basis.get("fixed"), basis.get("tokens"), basis.get("chars")
    if not isinstance(fixed, dict) or set(fixed) != set(FIXED_PARTS) or not all(type(n) is int and n >= 0 for n in fixed.values()) or not any(fixed.values()):
        return None
    sound = type(tokens) is int and type(chars) is int and chars > 0 and LOWEST_COUNT <= tokens * CHARS_PER_TOKEN / chars <= HIGHEST_COUNT
    return {"fixed": fixed, "tokens": tokens if sound else None, "chars": chars if sound else 0}


def context_report(messages: list[BaseMessage], workspace: Workspace, provider: str = "", model: str = "",
                   window: int | None = None, *, source: str | None = None, fixed: dict[str, int] | None = None,
                   basis: dict | None = None, limit: int | None = None) -> dict:
    """How full the model's window is, and with what.

    Measured is what the next call would send: a chat too long for the window is cut to fit first.
    `basis` is what the provider counted at the last answer next to the length of the same text
    (`Session._count`). Nothing changed since: its count is the answer (`exact`). Otherwise the estimate
    is corrected by how far off it was then. Without a count it stays an estimate from the text.
    `free` is what the conversation can still take before older turns are summarized, `reserved` the
    part kept for the answer. `compact_at` is the total at which that happens, and `limited` says that
    the user chose it (`compact_limit`); `compact_auto` is that total without a choice. Only sizes leave the engine, never instructions or schemas.
    """
    from vesper import providers as prov

    if window is None or source is None:
        known_window, known_source = prov.context_window(provider, model, quick=True)
        source = source or (known_source if window in (None, known_window) else "assumed")
        window = window if window is not None else known_window
    basis = _basis_for(basis, provider, model)
    fixed = fixed or (basis or {}).get("fixed") or fixed_sizes(workspace)
    room = compact_chars(window, compact_limit() if limit is None else limit, sum(fixed.values()), basis)
    limited = room < compact_chars(window, 0, 0, None)
    chars = {**fixed, **dict.fromkeys(HISTORY_PARTS, 0)}
    messages, cut = fit_history(messages, int(window * HISTORY_SHARE * CHARS_PER_TOKEN))
    for message in messages:
        if isinstance(message, HumanMessage) and text_of(message.content).startswith(SUMMARY_OPEN):
            key = "summary"
        elif isinstance(message, ToolMessage):
            key = "tool_results"
        else:
            key = "conversation"
        chars[key] += _size(message)
    parts = {key: math.ceil(value / CHARS_PER_TOKEN) for key, value in chars.items()}
    estimate, budget = sum(parts.values()), int(room / CHARS_PER_TOKEN)
    left = 0 if cut else max(0, budget - sum(parts[k] for k in HISTORY_PARTS))  # cut: the next message starts with a summary
    exact, whole = False, sum(chars.values())
    per_char = 1 / CHARS_PER_TOKEN
    if basis and basis["tokens"] is not None:
        exact = whole == basis["chars"]
        used = basis["tokens"] if exact else round(whole * basis["tokens"] / basis["chars"])
        ratio = used / estimate
        per_char = basis["tokens"] / basis["chars"]
        parts = {k: int(n * used / estimate) for k, n in parts.items()}
        parts[max(parts, key=parts.get)] += used - sum(parts.values())  # what rounding down lost
        left = int(left * ratio)
    used = sum(parts.values())
    compact_at, auto = (min(window, round((sum(fixed.values()) + n) * per_char)) for n in (room, compact_chars(window, 0, 0, None)))
    free = max(0, compact_at - used) if limited else min(left, max(0, window - used))
    return {"used": used, "window": window, "window_source": source, "exact": exact,
            "provider": provider, "model": model or (prov.PROVIDERS[provider].chat_model if provider in prov.PROVIDERS else ""),
            "history": sum(parts[k] for k in HISTORY_PARTS), "history_budget": budget,
            "compact_at": compact_at, "compact_auto": auto, "limited": limited,
            "free": free, "reserved": max(0, window - used - free), "breakdown": parts}


def _pieces(llm, prompt: list[BaseMessage], tries: int = 3) -> Iterator[BaseMessage]:
    """A streamed answer outside a turn. A model that refuses one of Vesper's optional settings is asked again without it."""
    began = False
    try:
        for piece in llm.stream(prompt):
            began = True
            yield piece
    except Exception as exc:  # noqa: BLE001 - perhaps only a setting it does not take
        from vesper import providers as prov

        fixed = prov.adapt(llm, exc) if tries and not began else None
        if fixed is None:
            raise
        yield from _pieces(fixed, prompt, tries - 1)


def _shorter(m: ToolMessage, body: str) -> ToolMessage:
    return ToolMessage(content=body, tool_call_id=m.tool_call_id, name=m.name, id=m.id, status=m.status)


def left_out(text: str, in_file: bool = True) -> str:
    """Stands for a long text in an old call; the file tools refuse it (`workspace.LEFT_OUT`)."""
    return f"[{len(text):,} characters left out to save tokens{'; read the file to see them' if in_file else ''}.]"


def without_file_text(m: AIMessage, ids: set[str]) -> AIMessage:
    """A copy of an old reply whose calls `ids` no longer carry the text they wrote to files. Providers keep
    the same call in different places, so every place is changed."""
    def slim(args) -> dict:
        return {k: left_out(v, k != "old_string") if isinstance(v, str) and len(v) > CLEAR_MIN_CHARS else v for k, v in args.items()}

    calls = {c["id"]: slim(c["args"]) for c in m.tool_calls if c.get("id") in ids and c["name"] in FILE_TEXT_TOOLS}
    if not calls:
        return m
    content = m.content
    if isinstance(content, list):
        content = [b if not isinstance(b, dict) else
                   {**b, "arguments": json.dumps(calls[b["call_id"]], ensure_ascii=False)} if b.get("type") == "function_call" and b.get("call_id") in calls else
                   {**b, "input": calls[b["id"]]} if b.get("type") == "tool_use" and b.get("id") in calls else b for b in content]
        content = [{k: v for k, v in b.items() if k != "partial_json"} if isinstance(b, dict) and b.get("id") in calls else b for b in content]
    extra = {k: v for k, v in m.additional_kwargs.items() if k != "tool_calls"}  # a second copy of `tool_calls`
    return m.model_copy(update={"content": content, "additional_kwargs": extra, "tool_calls": [
        {**c, "args": calls[c["id"]]} if c.get("id") in calls else c for c in m.tool_calls]})


def _clearable(messages: list[BaseMessage], undone: set[str] = frozenset()) -> dict[str, int]:
    """Tool calls whose output or file text can be left out, with the characters that saves. The text of a
    call that failed or was declined is nowhere else, nor is that of a change the user undid (`undone`: file names)."""
    out: dict[str, int] = {}
    written = {m.tool_call_id for m in messages if isinstance(m, ToolMessage) and WRITTEN.match(text_of(m.content))}
    for m in messages:
        if isinstance(m, ToolMessage):
            sizes = [(m.tool_call_id, len(text_of(m.content)))]
        else:
            sizes = [(c.get("id"), len(v)) for c in getattr(m, "tool_calls", None) or []
                     if c["name"] in FILE_TEXT_TOOLS and c.get("id") in written and Path(str(c["args"].get("path", ""))).name not in undone
                     for v in c["args"].values() if isinstance(v, str)]
        for call, size in sizes:
            if call and size > CLEAR_MIN_CHARS:
                out[call] = out.get(call, 0) + size
    return out


def _clip_output(m: BaseMessage, limit: int = OLD_OUTPUT_CHARS) -> BaseMessage:
    body = text_of(m.content) if isinstance(m, ToolMessage) else ""
    if len(body) <= limit:
        return m
    return _shorter(m, body[:limit] + f"\n[... {len(body) - limit} characters of this output trimmed to save context]")


def _drop_repeated_reads(messages: list[BaseMessage]) -> list[BaseMessage]:
    """When the same part of a file was read more than once, only the last result is kept."""
    calls = {c.get("id"): (c["name"], json.dumps(c.get("args", {}), sort_keys=True, default=str))
             for m in messages if isinstance(m, AIMessage) for c in (m.tool_calls or [])}
    out, newer = list(messages), set()
    for i in range(len(out) - 1, -1, -1):
        m = out[i]
        call = calls.get(m.tool_call_id) if isinstance(m, ToolMessage) else None
        if call is None or call[0] != "read_file" or text_of(m.content).startswith(("Error:", "You already")):
            continue
        if call in newer:
            out[i] = _shorter(m, SUPERSEDED)
        newer.add(call)
    return out


def fit_history(messages: list[BaseMessage], budget_chars: int) -> tuple[list[BaseMessage], bool]:
    """Make a conversation fit the model's context window, cheapest cut first.

    1. a file read several times keeps only its last result
    2. bulky tool output of earlier turns is shortened
    3. whole oldest turns are dropped (`Session` summarizes them first when it can); a summary
       at the start of the conversation is never dropped
    4. tool output of the current turn is shortened: first all but the most recent results,
       then all but the last one, then the last one too

    Returns (messages, whether anything was cut).
    """
    def total(msgs) -> int:
        return sum(map(_size, msgs))

    if total(messages) <= budget_chars:
        return messages, False
    out = _drop_repeated_reads(messages)
    if total(out) <= budget_chars:
        return out, True
    starts = [i for i, m in enumerate(out) if isinstance(m, HumanMessage)]
    last_turn = starts[-1] if starts else len(out)
    out = [_clip_output(m) if i < last_turn else m for i, m in enumerate(out)]
    summary = 2 if len(out) > 1 and text_of(out[0].content).startswith(SUMMARY_OPEN) else 0
    head, out = out[:summary], out[summary:]
    while total(head) + total(out) > budget_chars:
        starts = [i for i, m in enumerate(out) if isinstance(m, HumanMessage)]
        if len(starts) < 2:
            break
        out = out[starts[1]:]
    out = head + out
    results = [i for i, m in enumerate(out) if isinstance(m, ToolMessage)]
    for keep in (RECENT_OUTPUTS, 1):
        if total(out) <= budget_chars:
            break
        for i in results[:-keep]:
            out[i] = _clip_output(out[i])
    if results and total(out) > budget_chars:
        out[results[-1]] = _clip_output(out[results[-1]], max(OLD_OUTPUT_CHARS, budget_chars // 2))
    return out, True


def _loose_json(text):
    """JSON the way small models write it: single quotes, True/None, a trailing comma."""
    if not isinstance(text, str):
        return text
    text = text.strip()
    for load in (json.loads, ast.literal_eval, lambda t: json.loads(re.sub(r",\s*([}\]])", r"\1", t))):
        try:
            return load(text)
        except (ValueError, SyntaxError, MemoryError, RecursionError):
            continue
    return None


def _call_from(data, names: set[str]) -> dict | None:
    """{"name", "args"} when `data` is a tool call in one of the shapes models use for it."""
    if not isinstance(data, dict):
        return None
    inner = data.get("function") if isinstance(data.get("function"), dict) else data
    name = inner.get("name") or inner.get("tool") or inner.get("tool_name")
    args = next((inner[k] for k in ("arguments", "parameters", "args", "input") if k in inner), None)
    args = _loose_json(args)
    if name in names and isinstance(args, dict):
        return {"name": name, "args": args}
    return None


def repair_tool_calls(msg: AIMessage, names: set[str]) -> AIMessage | None:
    """A reply that was meant as a tool call but did not arrive as one, made into one.

    Small local models do two things: they send arguments that are almost JSON, and they write
    the call as text (`{"name": "read_file", "arguments": {...}}`, sometimes inside
    <tool_call> tags or a code fence) instead of using the tool-call channel. Without this the
    turn would simply end. Returns None when there is nothing to repair.
    """
    if msg.tool_calls:
        return None
    found = []
    for bad in msg.invalid_tool_calls or []:
        call = _call_from({"name": bad.get("name"), "args": bad.get("args") or "{}"}, names)
        if call:
            found.append({**call, "id": bad.get("id")})
    if not found:
        _, text = split_thinking(text_of(msg.content))
        text = text.strip()
        blobs = re.findall(r"<tool_call>(.*?)</tool_call>", text, re.S)
        if not blobs:
            fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.S)
            blobs = [fenced.group(1)] if fenced else [text] if text.startswith("{") and text.endswith("}") else []
        for blob in blobs:
            data = _loose_json(blob)
            for item in data if isinstance(data, list) else [data]:
                call = _call_from(item, names)
                if call:
                    found.append({**call, "id": None})
    if not found:
        return None
    calls = [{"name": c["name"], "args": c["args"], "id": c["id"] or f"call_{new_id()}", "type": "tool_call"}
             for c in found]
    return AIMessage(content="", tool_calls=calls, id=msg.id, usage_metadata=msg.usage_metadata,
                     response_metadata=msg.response_metadata)


def embedded_tool_example(msg: AIMessage, names: set[str]) -> bool:
    """Detect a tool-shaped JSON example in prose without executing it."""
    if msg.tool_calls:
        return False
    _, text = split_thinking(text_of(msg.content))
    for blob in re.findall(r"```(?:json)?\s*(.*?)\s*```", text, re.S | re.I):
        data = _loose_json(blob)
        if any(_call_from(item, names) for item in (data if isinstance(data, list) else [data])):
            return True
    return False


def _render(messages: list[BaseMessage]) -> str:
    """A conversation as plain text for the summarizer, with long parts cut."""
    lines = []
    for m in messages:
        body = text_of(m.content).strip()
        if isinstance(m, HumanMessage):
            lines.append("USER: " + body[:3000])
        elif isinstance(m, AIMessage):
            if body:
                lines.append("ASSISTANT: " + split_thinking(body)[1][:3000])
            lines += [f"TOOL CALL: {c['name']} {json.dumps(c.get('args', {}), default=str)[:300]}" for c in m.tool_calls or []]
        elif isinstance(m, ToolMessage):
            lines.append("RESULT: " + body[:500])
    return "\n".join(lines)[-MAX_SUMMARY_INPUT_CHARS:]


def repair_history(messages: list[BaseMessage]) -> list[BaseMessage]:
    """A stopped turn can end on tool calls that never got an answer; providers reject that.

    Every unanswered call gets a short "interrupted" result, and the conversation is made
    to start at a user message.
    """
    out: list[BaseMessage] = []
    answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    for m in messages:
        out.append(m)
        if isinstance(m, AIMessage):
            for call in m.tool_calls or []:
                if call.get("id") and call["id"] not in answered:
                    out.append(ToolMessage(content=INTERRUPTED, tool_call_id=call["id"], name=call.get("name")))
                    answered.add(call["id"])
    while out and not isinstance(out[0], HumanMessage):
        out.pop(0)
    return out


@dataclass
class Limits:
    turns: int | None = None      # calls of the model for one message
    seconds: float | None = None
    cost: float | None = None     # dollars, at list prices


class Spent:
    """What one turn has used so far, held against its limits."""

    def __init__(self, limits: Limits | None, session: Session, before: Spent | None = None) -> None:
        """`before`: this turn goes on with the work of that one, under the same limits."""
        self.limits, self.session = limits or Limits(), session
        self.turns, self.cost, self.late, self.unpriced = (before.turns, before.cost, before.late, before.unpriced) if before else (0, 0.0, False, False)
        self.began = before.began if before else time.monotonic()
        self._timer = None
        if self.limits.seconds:
            self._timer = threading.Timer(max(0.01, self.limits.seconds - (time.monotonic() - self.began)), self._time_is_up)
            self._timer.daemon = True
            self._timer.start()

    def _time_is_up(self) -> None:
        self.late = True
        self.session.workspace.cancel()  # a running command ends now, the turn at its next step

    def end(self) -> None:
        if self._timer is not None:
            self._timer.cancel()

    def add(self, reply: AIMessage, sent: list[BaseMessage]) -> None:
        self.turns += 1
        if self.limits.cost is None:
            return
        from vesper import providers as prov

        provider = prov.PROVIDERS.get(self.session.provider)
        price = prov.known_price(self.session.provider, self.session.model or (provider.chat_model if provider else ""))
        if price is None:
            self.unpriced = True
            return
        used = reply.usage_metadata or {}
        read = used.get("input_tokens") or sum(map(_size, sent)) / CHARS_PER_TOKEN
        wrote = used.get("output_tokens") or _size(reply) / CHARS_PER_TOKEN
        with self.session._helper_lock:  # helpers are added to the turn's total when it ends
            read, wrote = read + self._helped("input"), wrote + self._helped("output")
            cached = ((used.get("input_token_details") or {}).get("cache_read") or 0) + self._helped("cached")
        self.cost += prov.cost_of(price, read, wrote, cached)

    def _helped(self, kind: str) -> int:
        """Tokens helpers used since the last look."""
        now, before = self.session._helper_tokens[kind], getattr(self, "_" + kind, 0)
        setattr(self, "_" + kind, now)
        return max(0, now - before)

    def reason(self) -> str:
        """Why the turn must end here, or ""."""
        limit = self.limits
        if self.late:
            return f"Stopped: the time limit of {limit.seconds:g} s is reached."
        if limit.turns and self.turns >= limit.turns:
            return f"Stopped: the limit of {limit.turns} model calls is reached."
        if limit.cost is not None and self.unpriced:
            return "Stopped: the price of this model is not known, so the cost limit cannot be kept."
        if limit.cost is not None and self.cost >= limit.cost:
            return f"Stopped: this cost about ${self.cost:.4f}, and the limit is ${limit.cost:g}."
        if self.session.workspace.in_circles():
            return "Stopped: the agent went in circles, with the same calls and the same results. Give it a hint, or try another model."
        return ""


class Session:
    """One conversation with the agent. Starts in `workspace.root`; the agent may move from there."""

    def __init__(self, llm, workspace: Workspace, store: Store | None = None, session_id: str | None = None,
                 source: str = "terminal", provider: str = "", model: str = "",
                 context_tokens: int = DEFAULT_CONTEXT_TOKENS):
        self.workspace = workspace
        self.store = store
        self.source = source
        self.provider, self.model = provider, model
        self.context_tokens = context_tokens
        self.history: list[BaseMessage] = []
        self.id = session_id or new_id()
        self.title = ""
        from vesper import hooks

        if workspace.hooks is None or type(workspace.hooks) is hooks.Runner:  # this conversation's notices
            workspace.hooks = hooks.Runner(notice=lambda text: self._pending.append(("notice", {"text": text})),
                                           session_id=lambda: self.id)
        self._stop_rounds = 0
        self._saved = False                     # a row exists in the store
        self.tokens = {"input": 0, "output": 0, "cached": 0, "context": 0}
        self._llm = llm
        self.max_wait_s = 6 * 3600.0                # how long one turn may wait for limits to reset
        self._waited_s, self._resets_waited = 0.0, 0
        self.limits: Limits | None = None           # for runs nobody watches (`--max-turns` and friends)
        self.small_llm = None                       # cheaper model for summaries and titles (None: use the main one)
        self.switcher = None                        # fallback.Switcher when automatic switching is on
        self.key_index = 0                          # which of the provider's keys is in use (rotation)
        self._agent = None
        self._agent_key = None
        self._basis: dict | None = None             # what the provider counted at the last answer (`_count`)
        self._sent: int | None = None               # characters of conversation in the latest model call
        self._pictures = False                      # this turn shows pictures, which later turns do not send again
        self._fixed: tuple | None = None            # (agent key, sizes) of what every call carries
        self._source_of: tuple | None = None        # (provider, model, window) and where that window came from
        self._pending: list[tuple[str, dict]] = []  # events raised by tools while the agent runs
        self._turn_id = 0                           # groups the file copies kept for undo
        self._copies: list[tuple[int, str, bytes | None]] = []  # (turn, path, old bytes), newest last
        self._commits: list[dict] = []  # auto-commits this session made (gitnet), oldest first
        self.undo_note = ""
        self.helper_slots = threading.BoundedSemaphore(MAX_HELPERS)  # helpers of this chat that work at once
        self._helper_tool = None                    # the subagent tool (subagents.py), made once
        self._helper_tokens = {"input": 0, "output": 0, "cached": 0}  # spent by helpers this turn
        self._helper_lock = threading.Lock()
        self._helper_changes: dict = {}             # this turn: {tool call: what the user's agent changed} (subagents.py)
        self._by_command: dict[tuple[int, str], tuple[str, int]] = {}  # copies kept for a command: what it left, old mode
        self._gone: tuple[set, set] = set(), set()  # what `store.note_undo` collects, for a chat that is not saved
        self._held: set[str] = set()                # files the last undo left as they are
        self._undone: list[str] = []                # files put back by undo, to tell the model next turn
        self.extra_mcp: list[dict] = []             # MCP servers a client handed over ({"name", "spec"}), see acp.py
        self._told_trimmed = False                  # the "shortened copy" notice is shown once per session
        self._cleared: set[str] = set()             # tool call ids whose output and file text the model no longer sees
        self._undone_files: set[str] = set()            # names of files whose changes were ever undone
        self._last_used = 0.0                       # when the model was last called, to know what the provider still has cached
        self._no_cache_key = False                  # the provider refused `cache_settings`
        self._told_mcp: set[str] = set()            # MCP problems already shown in this session
        self._steer: list[str] = []                 # messages sent during a turn, joined at its next step
        self._steer_lock = threading.Lock()
        self._running = False                       # a turn is streaming (steering is possible)
        self._edited = False                        # a file changed since the last check
        self._check_rounds = 0                      # failed checks handed back in this turn
        self._review_due = False                    # files changed this turn and no review ran yet
        self._blind: set[tuple[str, str]] = set()   # models that refused a picture: they get a line of text instead
        self._stand_in_hops = 0                     # stand-in models dropped this turn for an unknown error
        self._goal, self._goal_rounds, self._goal_seen = "", 0, 0  # this turn's /goal, tries so far, tool results at the last look
        self._idle_rounds = 0
        self.spent: Spent | None = None             # what the last turn used of its limits
        self._nudged = False                        # sent back once this turn for announcing a step without taking it
        self._start_source: str | None = "startup"  # SessionStart hooks still to run, and why
        self._injected: set[str] = set()            # skills pulled into a turn already, so each lands only once
        self.emit = None                            # front ends that can show events at once set this
        workspace.on_cwd = self._on_cwd
        workspace.on_change = self._on_change
        workspace.on_command = self._on_command
        workspace.on_tasks = lambda items: self._pending.append(("tasks", {"items": [dict(t) for t in items]}))
        if store is not None and session_id:
            row = store.get_session(session_id)
            if row:
                self.id, self.title, self._saved = row["id"], row["title"], True
                self.history = repair_history(store.load_messages(self.id))
                self._basis = (store.last_usage(self.id) or {}).get("basis")
                self._last_used, self._cleared, self._undone_files = store.token_state(self.id)

    # ---------------------------------------------------------------- setup
    def set_llm(self, llm, provider: str = "", model: str = "", context_tokens: int | None = None) -> None:
        self._llm, self._agent = llm, None
        self.provider, self.model = provider or self.provider, model or self.model
        if context_tokens:
            self.context_tokens = context_tokens
        if self.store is not None and self._saved:
            self.store.update_session(self.id, provider=self.provider, model=self.model)

    def clear(self) -> None:
        """Start a new conversation (a new session id); the old one stays in the store."""
        self.history, self.title, self._saved = [], "", False
        self._start_source = "startup"
        self.id = new_id()
        self.tokens = {"input": 0, "output": 0, "cached": 0, "context": 0}
        self._copies, self._undone, self.workspace.tasks = [], [], []
        self._by_command, self._gone = {}, (set(), set())
        self._basis = None

    def _mcp_servers(self) -> list:
        """Start this folder's MCP servers (once per process) and give their tools to the agent.

        Waits a little for servers that are still starting, so the first answer can use them;
        a slow one joins on a later turn.
        """
        if self.workspace.confined:
            return []
        from vesper import mcp

        try:
            servers = mcp.manager().for_root(str(self.workspace.root), self.extra_mcp)
        except Exception as exc:  # noqa: BLE001 - a broken config must never stop the agent
            self._mcp_notice(f"MCP: {exc}")
            return []
        mcp.Manager.wait(servers, MCP_WAIT_S)
        for server in servers:
            if server.status == "failed":
                self._mcp_notice(f"MCP server {server.name} did not start: {server.error}")
        try:
            waiting = [c["name"] for c in mcp.configured(self.workspace.root) if not c["trusted"]]
            for problem in mcp.problems(self.workspace.root):
                self._mcp_notice(f"MCP: {problem}")
        except Exception:  # noqa: BLE001
            waiting = []
        if waiting:
            self._mcp_notice(f"This project's .mcp.json has servers that are not approved yet: {', '.join(waiting)}. "
                             "Type /mcp to review and approve them.")
        return servers

    def _mcp_notice(self, text: str) -> None:
        if text not in self._told_mcp:
            self._told_mcp.add(text)
            self._pending.append(("notice", {"text": text}))

    def _agent_for_cwd(self):
        # The system prompt names the working directory, the project's instruction file and
        # whether plan mode is on, so the agent is rebuilt when one of them changes; so do the
        # MCP tools when a server starts, stops or changes its list.
        from vesper import mcp

        self.workspace.mcp_servers = self._mcp_servers()
        ready = tuple((s.name, len(s.tools)) for s in self.workspace.mcp_servers if s.status == "ready")
        from vesper import agents, memory

        key = (self.workspace.root, self.workspace.mode == "plan", ready, mcp.manager().version if ready else 0,
               memory.version(self.workspace.root), "" if self.workspace.confined else agents.prompt(self.workspace.root))
        if self._agent is None or self._agent_key != key:
            if self._helper_tool is None:
                from vesper import subagents

                self._helper_tool = subagents.make_tool(self)
            self._agent = build_coder(self._llm, self.workspace, self._middleware(), [self._helper_tool])
            self._agent_key = key
        return self._agent

    def _budget(self) -> int:
        """Characters of conversation the model's window has room for."""
        return int(self.context_tokens * HISTORY_SHARE * CHARS_PER_TOKEN)

    def _compact_chars(self) -> int:
        """Characters of conversation at which older tool output is cleared and older turns are summarized."""
        limit = compact_limit()
        if not limit:
            return self._budget()
        return compact_chars(self.context_tokens, limit, sum(self._sizes().values()), _basis_for(self._basis, self.provider, self.model))

    def _tidy_chars(self) -> int:
        """Characters of conversation at which older tool output is cleared: before the window or the user's limit asks for it when both are huge."""
        return min(self._compact_chars(), compact_chars(self.context_tokens, TIDY_TOKENS, sum(self._sizes().values()),
                                                        _basis_for(self._basis, self.provider, self.model)))

    def _middleware(self) -> list:
        """What happens around every model call inside a turn."""
        from vesper import fallback
        from vesper import providers as prov

        session = self
        names = {t.name for t in self.workspace.tools()} | {"subagent"}

        def tell(request, what: str) -> None:
            """Wakes the turn's loop. "again": the next try starts, what the last one streamed is void."""
            if (runtime := getattr(request, "runtime", None)) is not None:
                runtime.stream_writer(what)

        @wrap_model_call
        def guard(request, handler):
            # A long turn can outgrow the window on its own (many files read in one go).
            messages, cut = fit_history(request.messages, session._budget())
            if cut:
                session.workspace.forget_reads()  # trimmed results may need to be read again
                request = request.override(messages=messages)
            healed = switched = tries = 0
            asked = None  # the messages with their pictures, once these were left out
            while True:
                if request.model is not session._llm:  # a setting was dropped, or the model switched
                    request = request.override(model=session._llm)
                keyed = {} if session._no_cache_key else prov.cache_settings(session.provider, session.model, session.id)
                if keyed != (getattr(request, "model_settings", None) or {}):
                    request = request.override(model_settings=keyed)
                if (asked is None and (session.provider, session.model) in session._blind
                        and any(for_blind_model(m.content) is not m.content for m in request.messages)):
                    asked = request.messages
                    request = request.override(messages=[m if for_blind_model(m.content) is m.content else
                                                         m.model_copy(update={"content": for_blind_model(m.content)}) for m in asked])
                    if not session._told_blind:
                        session._told_blind = True
                        session._event("notice", {"text": f"{session.model or 'This model'} cannot see pictures, so the answer goes on without "
                                                          "them. Pick a model that can see to use them.", "about": "model"})
                try:
                    response = handler(request)
                    break
                except Exception as exc:  # noqa: BLE001 - re-raised unless a refused setting or a switch explains it
                    if session.workspace.stopped:
                        raise Halted from exc  # nobody waits for this answer: ask no other model
                    if keyed and prov.refuses_cache_settings(exc):
                        session._no_cache_key = True
                        tell(request, "again")
                        continue
                    if (asked is None and fallback.no_pictures(exc)
                            and any(for_blind_model(m.content) is not m.content for m in request.messages)):
                        session._blind.add((session.provider, session.model))
                        tell(request, "again")
                        continue
                    fixed = prov.adapt(session._llm, exc) if healed < 3 else None
                    if fixed is not None:
                        healed += 1
                        session._llm, session._agent = fixed, None
                        tell(request, "again")
                        continue
                    passing = session._may_pass(exc) and not session.workspace.stopped
                    # while one failure is waited out, the other models were already found unable to take over
                    if not (tries and passing) and switched < 40 and session._switch_after(exc, lambda: tell(request, "notice")):
                        switched += 1
                        tell(request, "again")
                        # The stand-in may have a smaller window: fit the history to it again.
                        messages, cut = fit_history(asked or request.messages, session._budget())
                        if cut:
                            session.workspace.forget_reads()
                        if cut or asked:
                            request, asked = request.override(messages=messages), None
                        continue
                    if passing and tries < len(fallback.WAITS):
                        what = "The model did not answer" if fallback.silent(exc) else "The connection to the model dropped" if fallback.offline(exc) else "The model's provider has a problem"
                        session._event("notice", {"text": f"{what}. Trying again in {fallback.WAITS[tries]:g} s "
                                                          f"({tries + 1} of {len(fallback.WAITS)})."})
                        tell(request, "notice")  # shown now, not after the wait
                        tries += 1
                        if fallback.wait(tries - 1, lambda: session.workspace.stopped):
                            tell(request, "again")
                            continue
                        raise Halted from exc
                    raise
            session._last_used = time.time()
            session._sent = sum(map(_size, request.messages))  # once answered, so it belongs to the count that came with it
            example_retry = False
            for _attempt in range(2):
                msg = response if isinstance(response, AIMessage) else next(
                    (m for m in reversed(getattr(response, "result", [])) if isinstance(m, AIMessage)), None)
                if msg is None:
                    return response
                if example_retry:
                    # Never turn the second response's text into a tool call: it might be an example.
                    if not msg.tool_calls:
                        session._pending.append(("notice", {"text": "The model showed a tool call as text; it was not executed."}))
                    return response
                fixed = repair_tool_calls(msg, names)
                if fixed is not None:
                    return fixed
                if not _attempt and embedded_tool_example(msg, names):
                    example_retry = True
                    hint = ("Your previous reply displayed a tool call as text. If the user requested actual work, "
                            "invoke the appropriate tool using the tool-calling interface. If they requested only "
                            "an example or explanation, answer in text and do not execute it.")
                    response = handler(request.override(messages=[*request.messages, HumanMessage(hint)]))
                    continue
                broken = bool(msg.invalid_tool_calls) or not (msg.tool_calls or text_of(msg.content).strip() or reasoning_of(msg))
                if not broken or _attempt:
                    return response
                response = handler(request.override(messages=[*request.messages, HumanMessage(RETRY_HINT)]))
            return response

        @before_model
        def steering(state, runtime):
            # Messages the user sent while the agent worked join the turn before the next model call.
            texts = session._take_steer()
            shots, session.workspace.images = session.workspace.images, []
            if shots:  # images a tool produced (read_file on an image, a browser screenshot)
                from vesper.attachments import human_content

                names = ", ".join(str(b.get("id", "")).removeprefix("attachment:") for b in shots)
                session._pictures = True
                shown = HumanMessage(human_content(f"[Images from your tool calls: {names}]", shots),
                                     additional_kwargs={IMAGES_KEY: True})
                if not texts:
                    return {"messages": [shown]}
            if not texts:
                return None
            session._turn_id = max(int(time.time() * 1000), session._turn_id + 1)
            return {"messages": [*([shown] if shots else []),
                                 HumanMessage("\n\n".join(texts), id=f"{TURN_ID_PREFIX}{session._turn_id}",
                                              additional_kwargs={STEER_KEY: texts})]}

        @after_model(can_jump_to=["model"])
        def check(state, runtime):
            # The agent says it is done: run the project's checks if it changed files.
            last = state["messages"][-1] if state["messages"] else None
            if not isinstance(last, AIMessage) or last.tool_calls:
                return None
            return (session._run_check() or session._run_review(last) or session._follow_through(last)
                    or session._run_goal(state["messages"]) or session._run_stop_hooks(last))

        @wrap_tool_call
        def named(request, handler):
            STEP.set(request.tool_call.get("id") or "")
            return handler(request)

        return [guard, steering, check, named, *prov.agent_middleware(self._llm)]

    def _interrupted(self, call: str) -> str:
        """The result of an agent that was stopped half way: undo and the app look there for what it changed."""
        from vesper.subagents import with_changes

        return with_changes(INTERRUPTED, self._helper_changes[call].listed())

    def left_by_helpers(self) -> list[dict]:
        """`tool_end` events for the agents the last turn stopped after they had changed files."""
        return [{"id": m.tool_call_id, "name": m.name, "output": m.content, "ok": False, "ms": None} for m in self.history
                if isinstance(m, ToolMessage) and m.tool_call_id in self._helper_changes and str(m.content).startswith(INTERRUPTED)]

    def _add_helper_usage(self, messages: list) -> None:
        """Tokens a helper (subagents.py) spent, added to this turn's usage."""
        inp = out = cached = 0
        for m in messages:
            if isinstance(m, AIMessage):
                usage = m.usage_metadata or {}
                inp += usage.get("input_tokens", 0) or 0
                out += usage.get("output_tokens", 0) or math.ceil(_size(m) / CHARS_PER_TOKEN)
                cached += ((usage.get("input_token_details") or {}).get("cache_read", 0) or 0)
        with self._helper_lock:
            self._helper_tokens["input"] += inp
            self._helper_tokens["output"] += out
            self._helper_tokens["cached"] += cached

    # ---------------------------------------------------------------- checks
    def _event(self, kind: str, data: dict) -> None:
        if self.emit is not None:
            self.emit(kind, data)
        else:
            self._pending.append((kind, data))

    def _run_check(self) -> dict | None:
        """Run the check command after edits; on failure, hand its output back to the agent."""
        from vesper import checks
        from vesper.workspace import _middle

        ws = self.workspace
        if not self._edited or ws.stopped or ws.mode == "plan" or self._check_rounds >= checks.MAX_ROUNDS:
            return None
        command = checks.command_for(ws.root)
        if not command:
            return None
        self._edited = False
        call_id = f"check-{self._turn_id}-{self._check_rounds}"
        self._event("tool_start", {"id": call_id, "name": "run_check", "args": {"command": command}})
        began = time.monotonic()
        try:
            code, out = ws._run(command, checks.TIMEOUT_S)
        except OSError as exc:
            code, out = -1, f"Could not start the check: {exc}"
        ms = int((time.monotonic() - began) * 1000)
        if ws.stopped:
            self._event("tool_end", {"id": call_id, "name": "run_check", "output": "Stopped.", "ok": False, "ms": ms})
            return None
        ok = code == 0
        tail = _middle(out, 6000).strip()
        shown = f"exit code {code}\n{tail}".strip() if code is not None else f"timed out after {checks.TIMEOUT_S} s\n{tail}"
        self._event("tool_end", {"id": call_id, "name": "run_check", "output": shown, "ok": ok, "ms": ms})
        self._log("check", "run_check", {"command": command, "output": tail}, ok, ms)
        if ok:
            return None
        self._check_rounds += 1
        if self._check_rounds >= checks.MAX_ROUNDS:
            self._event("notice", {"text": f"The checks still fail after {checks.MAX_ROUNDS} tries, so Vesper stopped fixing. "
                                            "Look at the last check's output."})
            return None
        self._turn_id = max(int(time.time() * 1000), self._turn_id + 1)
        note = HumanMessage(checks.failure_prompt(command, code, tail), id=f"vesper-check-{self._turn_id}",
                            additional_kwargs={CHECK_KEY: {"command": command, "code": code, "output": shown}})
        return {"messages": [note], "jump_to": "model"}

    def _run_review(self, last: AIMessage) -> dict | None:
        """Config "review": before finishing a turn that changed files, a read-only helper checks the
        changes against the request once; what it finds missing goes back to the agent."""
        from vesper import subagents
        from vesper.onboarding import load_config
        from vesper.prompts import REVIEW_TASK

        ws = self.workspace
        if self._goal or self._review_due is not True or ws.stopped or ws.mode == "plan" or not load_config().get("review"):
            return None
        self._review_due = None  # once per turn: later edits do not ask for another review
        diff = "\n".join(c["diff"] for c in self.changes() if c["diff"])[:20_000]
        if not diff:
            return None
        request = next((user_text(m) for m in reversed(self.history) if isinstance(m, HumanMessage)
                        and str(m.id or "").startswith(TURN_ID_PREFIX)), "")
        call_id = f"review-{self._turn_id}"
        self._event("tool_start", {"id": call_id, "name": "run_check", "args": {"command": "Review"}})
        began = time.monotonic()
        reply = subagents.run(self, REVIEW_TASK.format(request=request[:4000], diff=diff,
                                                       answer=text_of(last.content)[:2000]), 0).strip()
        ok = reply.upper().startswith("DONE") or reply.startswith("Error:")
        ms = int((time.monotonic() - began) * 1000)
        self._event("tool_end", {"id": call_id, "name": "run_check", "output": reply[:4000], "ok": ok, "ms": ms})
        if ok:
            return None
        self._turn_id = max(int(time.time() * 1000), self._turn_id + 1)
        note = HumanMessage("A reviewer checked your changes against the request and found this. Fix what is "
                            f"right, ignore what is wrong, then finish:\n\n{reply[:4000]}",
                            id=f"vesper-check-{self._turn_id}",
                            additional_kwargs={CHECK_KEY: {"command": "Review", "code": 1, "output": reply[:4000]}})
        return {"messages": [note], "jump_to": "model"}

    def _follow_through(self, last: AIMessage) -> dict | None:
        """Small models often end a turn by saying what they will do ("Let's add the flag") without
        calling a tool. Send them back once per turn to do it."""
        ws = self.workspace
        if self._nudged or ws.stopped or ws.mode == "plan":
            return None
        tail = text_of(last.content).strip()[-300:]
        if not ANNOUNCED.search(tail) or tail.endswith("?"):
            return None
        self._nudged = True
        self._turn_id = max(int(time.time() * 1000), self._turn_id + 1)
        call_id, said = f"check-{self._turn_id}", "The model said what it would do and stopped. Vesper asked it to go on."
        self._event("tool_start", {"id": call_id, "name": "run_check", "args": {"command": "Follow-through"}})
        self._event("tool_end", {"id": call_id, "name": "run_check", "output": said, "ok": True, "ms": 0})
        note = HumanMessage(FOLLOW_THROUGH_HINT, id=f"vesper-check-{self._turn_id}",
                            additional_kwargs={CHECK_KEY: {"command": "Follow-through", "code": 0, "output": said}})
        return {"messages": [note], "jump_to": "model"}

    def _run_goal(self, messages: list[BaseMessage]) -> dict | None:
        """The agent wants to stop: a read-only helper checks the project against the /goal, and what is
        missing goes back to the agent."""
        from vesper import subagents
        from vesper.prompts import GOAL_TASK

        ws = self.workspace
        if not self._goal or ws.stopped or ws.mode == "plan":
            return None
        results = sum(isinstance(m, ToolMessage) for m in messages)
        self._idle_rounds = 0 if results > self._goal_seen else self._idle_rounds + 1
        self._goal_seen = results
        diff = "\n".join(c["diff"] for c in self.changes() if c["diff"])[:20_000]
        call_id = f"goal-{self._turn_id}"
        self._event("tool_start", {"id": call_id, "name": "run_check", "args": {"command": "Goal"}})
        began = time.monotonic()
        reply = subagents.run(self, GOAL_TASK.format(goal=self._goal, log=_render(messages)[-15_000:], diff=diff or "(none)"), 0)
        reply = re.sub(r"\s*\(helper 0: [^)]*\)\s*$", "", reply).strip()
        word, why = next(((w, reply[len(w):].strip(" :*\n")) for w in ("REACHED", "IMPOSSIBLE", "NOT YET")
                          if reply.lstrip("*# ").upper().startswith(w)), ("", reply))
        self._event("tool_end", {"id": call_id, "name": "run_check", "output": reply[:4000], "ok": word == "REACHED",
                                 "ms": int((time.monotonic() - began) * 1000)})
        if ws.stopped:
            return None
        if word == "REACHED":
            self._event("notice", {"text": "Goal reached. " + why[:300]})
            return None
        end = ""
        if word == "IMPOSSIBLE":
            end = f"The goal cannot be reached: {why[:600]}"
        elif not reply or reply.startswith("Error:"):
            end = f"The goal could not be checked, so Vesper stopped. {reply[:300]}".strip()
        elif self._idle_rounds >= 2:
            end = f"Vesper stopped twice without a step toward the goal. Still missing: {why[:600]}"
        elif self._goal_rounds >= GOAL_ROUNDS:
            end = f"The goal is not reached after {GOAL_ROUNDS} more tries. Still missing: {why[:600]}"
        if end:
            self._event("notice", {"text": end, "limit": True})
            return None
        self._goal_rounds += 1
        self._turn_id = max(int(time.time() * 1000), self._turn_id + 1)
        note = HumanMessage(f"The goal is not reached yet. Someone checked the project and found this:\n\n{why[:4000]}\n\n"
                            f"Go on with the work. The goal: {self._goal}", id=f"vesper-check-{self._turn_id}",
                            additional_kwargs={CHECK_KEY: {"command": "Goal", "code": 1, "output": why[:4000]}})
        return {"messages": [note], "jump_to": "model"}

    def _run_stop_hooks(self, last: AIMessage) -> dict | None:
        """The agent is about to finish: a Stop hook may send it back with feedback."""
        from vesper import hooks

        ws = self.workspace
        if ws.hooks is None or ws.stopped or self._stop_rounds >= hooks.MAX_STOP_ROUNDS:
            return None
        feedback = ws.hooks.stop(ws.root, text_of(last.content), self._stop_rounds > 0)
        if not feedback:
            return None
        feedback = hide_keys(feedback)
        self._stop_rounds += 1
        self._event("notice", {"text": "A Stop hook sent the agent back to work."})
        self._turn_id = max(int(time.time() * 1000), self._turn_id + 1)
        note = HumanMessage(f"A Stop hook did not let you finish yet. Its feedback:\n{feedback}",
                            id=f"vesper-check-{self._turn_id}",
                            additional_kwargs={CHECK_KEY: {"command": "Stop hook", "code": 2, "output": feedback}})
        return {"messages": [note], "jump_to": "model"}

    # ---------------------------------------------------------------- steering
    def steer(self, text: str) -> bool:
        """Add a message to the running turn; the model sees it before its next step.

        Returns False when no turn is running (send it as a new message instead)."""
        text = text.strip()[:MAX_STEER_CHARS]
        with self._steer_lock:
            if not text or not self._running:
                return False
            self._steer.append(text)
            return True

    def _take_steer(self) -> list[str]:
        with self._steer_lock:
            texts, self._steer = self._steer, []
            return texts

    def _end_steering(self) -> list[str]:
        """The turn is over: steering closes, and what the model never saw goes back to the caller."""
        with self._steer_lock:
            self._running = False
            texts, self._steer = self._steer, []
            return texts

    # ---------------------------------------------------------------- context
    def _sent_view(self) -> list[BaseMessage]:
        """The history as the model gets it: cleared tool output, and the text older calls wrote to
        files, replaced by a fixed note. The saved history keeps every word."""
        if not self._cleared:
            return list(self.history)

        def view(m: BaseMessage) -> BaseMessage:
            if isinstance(m, ToolMessage) and m.tool_call_id in self._cleared and len(text_of(m.content)) > CLEAR_MIN_CHARS:
                return _shorter(m, CLEARED)
            return without_file_text(m, self._cleared) if isinstance(m, AIMessage) and m.tool_calls else m

        return [view(m) for m in self.history]

    def _sizes(self) -> dict[str, int]:
        """What every call carries, measured once per agent: its prompt and tools are fixed when it is built."""
        if self._agent is None:
            return fixed_sizes(self.workspace)
        if self._fixed is None or self._fixed[0] is not self._agent:
            self._fixed = (self._agent, fixed_sizes(self.workspace))
        return self._fixed[1]

    def _count(self) -> None:
        """Remember what the provider counted for the latest answer, next to the length of the same text."""
        view, fixed = self._sent_view(), self._sizes()
        new = {"provider": self.provider, "model": self.model, "tokens": None, "chars": 0, "fixed": fixed}
        at = next((i for i in range(len(view) - 1, -1, -1) if isinstance(view[i], (AIMessage, HumanMessage))), 0)
        used = getattr(view[at], "usage_metadata", None) if view else None
        if used and used.get("input_tokens") and not self._pictures:
            hidden = (used.get("output_token_details") or {}).get("reasoning") or 0  # not sent back
            sent = self._sent if self._sent is not None else sum(map(_size, view[:at]))
            new["tokens"] = used["input_tokens"] + max(0, (used.get("output_tokens") or 0) - hidden)
            new["chars"] = sum(fixed.values()) + sent + _size(view[at])
        if (_basis_for(new, self.provider, self.model) or {}).get("tokens") is None:
            old = _basis_for(self._basis, self.provider, self.model)
            if old is not None and old["tokens"] is not None:
                return  # an earlier count still says how far off the estimate is
        self._basis = new

    def context(self) -> dict:
        """How full the window is now (`context_report`)."""
        from vesper import providers as prov

        about = (self.provider, self.model, self.context_tokens)
        if self._source_of is None or self._source_of[0] != about:  # asked once: the saved list can change under a chat
            window, source = prov.context_window(self.provider, self.model, quick=True)
            self._source_of = (about, source if window == self.context_tokens else "assumed")
        fixed = None if self._agent is None and _basis_for(self._basis, self.provider, self.model) else self._sizes()
        report = context_report(self._sent_view(), self.workspace, self.provider, self.model, self.context_tokens,
                                source=self._source_of[1], fixed=fixed, basis=self._basis)
        self.tokens["context"] = report["used"]
        return report

    def _clear_old(self) -> bool:
        """Stop sending older tool output: that of turns before the latest KEEP_TURNS, and of more
        recent ones too until what is sent is at most CLEAR_TO of the budget, so one clearing
        leaves room for several turns. Returns whether any output was cleared.

        Below the window's own limit this only saves money, so the latest turn stays, and nothing is
        cleared when that would not be enough: the next message would have to clear again."""
        starts = [i for i, m in enumerate(self.history) if isinstance(m, HumanMessage)]
        before = set(self._cleared)
        full = sum(map(_size, self._sent_view())) > CLEAR_AT * self._compact_chars()
        for keep in range(min(KEEP_TURNS, len(starts)), -1 if full else 0, -1):
            cut = starts[-keep] if keep else len(self.history)
            self._cleared |= set(_clearable(self.history[:cut], self._undone_files))
            if sum(map(_size, self._sent_view())) <= CLEAR_TO * self._tidy_chars():
                break
        if not full and sum(map(_size, self._sent_view())) > CLEAR_AT * self._tidy_chars():
            self._cleared = before
        return self._note_cleared(before)

    def _note_cleared(self, before: set[str]) -> bool:
        """Remembers what was cleared for when the chat is opened again. Whether that was anything."""
        new = sorted(self._cleared - before)
        if new:
            self._log("clear", detail={"calls": new})
            self.workspace.forget_reads()  # what a folder's AGENTS.md said may be gone with the output it came in
        return bool(new)

    def _cache_is_gone(self) -> bool:
        """Whether the provider has to read this chat from the start anyway: it was left too long, another
        model takes over, or this provider keeps no cache."""
        from vesper import providers as prov

        keeps = prov.cache_seconds(self.provider, self.model)
        if keeps is None:
            return False
        about = self._basis or {}
        if about and (about.get("provider"), about.get("model")) != (self.provider, self.model):
            return True
        if self._last_used and time.time() - self._last_used > keeps:
            return True
        start = (self.user_turns() or [0])[-1]
        used = [m.usage_metadata for m in self.history[start:] if isinstance(m, AIMessage) and m.usage_metadata]
        return len(used) > 1 and not any((u.get("input_token_details") or {}).get("cache_read") for u in used)

    def _drop_unused(self) -> bool:
        """Between two messages, when nothing cached is lost by it: stop sending the tool output and file
        text of every answer but the latest. What was said, and which files were read or changed, stays."""
        starts = [i for i in self.user_turns() if STEER_KEY not in self.history[i].additional_kwargs]
        if len(starts) < 2 or not self._cache_is_gone():
            return False
        unused = {k: n for k, n in _clearable(self.history[:starts[-1]], self._undone_files).items() if k not in self._cleared}
        if sum(unused.values()) < UNUSED_MIN_CHARS:
            return False
        before = set(self._cleared)
        self._cleared |= set(unused)
        return self._note_cleared(before)

    @staticmethod
    def _turns_to_keep(view: list[BaseMessage], room: int) -> int:
        """How many of the latest turns stay word for word: fewer when they would soon fill the room again,
        but always the last one, because a summary shortens long messages."""
        starts = [i for i, m in enumerate(view) if isinstance(m, HumanMessage)]
        return next((n for n in range(KEEP_TURNS, 1, -1) if len(starts) >= n and sum(map(_size, view[starts[-n]:])) <= CLEAR_TO * room), 1)

    def compact(self, keep_turns: int = KEEP_TURNS, note: str = "") -> bool:
        """Replace older turns with a summary written by the model. Returns whether it did.

        Unlike dropping turns, the model keeps what was decided, which files were touched and
        what is still open. The latest `keep_turns` turns stay word for word. `note` says what
        the user wants kept.
        """
        starts = [i for i, m in enumerate(self.history) if isinstance(m, HumanMessage)]
        keep_turns = min(keep_turns, len(starts) - 1) if len(starts) > 1 else 0
        cut = starts[len(starts) - keep_turns] if keep_turns else len(self.history)
        older = self.history[:cut]
        if not older or (len(older) == 2 and text_of(older[0].content).startswith(SUMMARY_OPEN)):
            return False
        asked = f"\nThe user wants this kept above all: {note}" if note else ""
        prompt = [SystemMessage(COMPACT_PROMPT + asked), HumanMessage(_render(older))]
        reply = None
        for llm in [m for m in (self.small_llm, self._llm) if m is not None]:
            try:
                reply = None  # streamed: some providers refuse a long non-streaming request
                for piece in _pieces(llm, prompt):
                    reply = piece if reply is None else reply + piece
                if reply is not None and split_thinking(text_of(reply.content))[1].strip():
                    break
            except Exception as exc:  # noqa: BLE001 - try the main model, then the caller trims
                self._log("error", detail={"error": f"compact: {type(exc).__name__}: {exc}"[:2000]})
                reply = None
        if reply is None:
            return False
        summary = split_thinking(text_of(reply.content))[1].strip() if reply is not None else ""
        if not summary:
            return False
        before = self.context()["used"]
        self.history = [HumanMessage(f"{SUMMARY_OPEN}\n{summary}\n</summary>"), AIMessage(SUMMARY_ACK), *self.history[cut:]]
        used = getattr(reply, "usage_metadata", None) or {}
        self.tokens["input"] += used.get("input_tokens", 0)
        self.tokens["output"] += used.get("output_tokens", 0)
        self._log("compact", detail={"before": before, "after": self.context()["used"]})
        self.workspace.forget_reads()
        self._start_source = "compact"  # what a SessionStart hook gave was summarized away
        self._save()
        return True

    def aside(self, question: str) -> Iterator[str]:
        """Answer a side question from the conversation, without adding to it: "" while the model
        thinks, then the pieces of the answer."""
        prompt = [SystemMessage(ASIDE_PROMPT),
                  HumanMessage(f"<conversation>\n{_render(self.history)}\n</conversation>\n\nQuestion: {hide_keys(question)}")]
        whole, sent = None, ""
        for piece in _pieces(self._llm, prompt):
            whole = piece if whole is None else whole + piece
            answer = split_thinking(text_of(whole.content))[1].lstrip()
            yield answer[len(sent):] if answer.startswith(sent) else ""
            sent = answer if answer.startswith(sent) else sent
        used = getattr(whole, "usage_metadata", None) or {}
        self.tokens["input"] += used.get("input_tokens", 0)
        self.tokens["output"] += used.get("output_tokens", 0)

    def _save(self) -> None:
        if self.store is not None and self._saved:
            try:
                self.store.save_messages(self.id, self.history)
            except Exception as exc:  # noqa: BLE001 - never end a turn over it, but say so
                if self.store.get_session(self.id) is None:  # deleted in another window or from Telegram
                    self._saved, self._deleted = False, True
                    self._event("notice", {"text": "This conversation was deleted elsewhere, so it is no longer "
                                                   "saved. /new starts a fresh one."})
                    return
                print(f"vesper: could not save session {self.id}: {type(exc).__name__}: {exc}", file=sys.stderr)

    # ---------------------------------------------------------------- git safety net
    def _commit_turn(self, repo: Path, turn_start: int, pre_dirty: set[str], asked: str) -> dict | None:
        """Commits the files this turn wrote (gitnet). Returns the `commit` event, or None when
        the turn changed nothing."""
        from vesper import gitnet

        by_command = self._command_files()  # a test run's leftovers are not part of the work
        files = sorted({p for turn, p, _ in self._copies if turn >= turn_start and (turn, p) not in by_command})
        inside = [f for f in files if Path(f).resolve().is_relative_to(repo)]
        if not inside:
            return None
        skipped = [f for f in inside if str(Path(f).resolve()) in pre_dirty]
        ours = [f for f in inside if f not in skipped]
        event = {"sha": "", "message": "", "files": ours, "skipped": skipped, "error": ""}
        if not ours:
            event["error"] = "every changed file already had changes of yours, so nothing was committed"
            return event
        if (why := gitnet.blocked(repo)) is not None:
            event["error"] = f"not committed: {why}"
            return event
        message = gitnet.subject(asked)
        sha, error = gitnet.commit(repo, ours, message)
        if sha is None:
            event["error"] = f"not committed: {error.splitlines()[-1] if error else 'git refused'}"
            return event
        event.update(sha=sha, message=message)
        self._commits.append({"turn": turn_start, "sha": sha, "files": ours, "repo": str(repo)})
        self._log("commit", detail={k: event[k] for k in ("sha", "message", "files", "skipped")})
        return event

    # ---------------------------------------------------------------- undo
    def _on_change(self, path: Path, before: bytes | None) -> None:
        """A tool is about to write `path`: keep what was there (once per turn and file)."""
        self._edited = True
        if self._review_due is False:
            self._review_due = True
        key = (self._turn_id, str(path))
        if any((turn, p) == key for turn, p, _ in self._copies):
            if key in self._by_command:
                self._edited_after_command(key, before)
            return
        self._keep(path, before)

    def _edited_after_command(self, key: tuple[int, str], before: bytes | None) -> None:
        """The agent edits what a command changed earlier in this turn: its own work now, unless the user
        worked on the file in between."""
        from vesper import shellwatch

        after, mode = self._by_command[key]
        mine = shellwatch.mark(before) == after
        if mine:
            del self._by_command[key]
        else:
            self._by_command[key] = (shellwatch.MIXED, mode)
        if self.store is not None and self._saved:
            try:
                if mine:
                    self.store.unmark_command(self.id, *key)
                else:
                    self.store.mark_command(self.id, *key, *self._by_command[key])
            except Exception:  # noqa: BLE001 - a missing undo mark must not stop the edit
                pass

    def _keep(self, path: Path, before: bytes | None) -> bool:
        if before is not None and len(before) > MAX_CHECKPOINT_BYTES:
            return False
        self._copies.append((self._turn_id, str(path), before))
        if self.store is not None and self._saved:
            try:
                self.store.add_checkpoint(self.id, self._turn_id, path, before)
            except Exception:  # noqa: BLE001 - a missing undo copy must not stop the edit
                pass
        return True

    def _on_command(self, changes: list | None, missed: list[str]) -> None:
        """A command changed these files (shellwatch.Change). They count for undo, not as edits: no checks, no commit."""
        from vesper import shellwatch

        if changes is None:
            self._pending.append(("notice", {"text": "That command changed too many files to keep copies: undo does not cover it."}))
            return
        for c in changes:
            key = (self._turn_id, str(c.path))
            if not any((turn, p) == key for turn, p, _ in self._copies):
                if not self._keep(c.path, c.before):
                    missed = [*missed, c.path.name]
                    continue
                self._by_command[key] = (c.after, c.mode)
            elif key in self._by_command:
                after, mode = self._by_command[key]
                # Not what the last command left: the user worked on it in between, so undo must not decide.
                self._by_command[key] = (c.after if shellwatch.mark(c.before) == after else shellwatch.MIXED, mode)
            else:
                continue  # the agent edited it earlier in this turn, and that copy is older
            if self.store is not None and self._saved:
                try:
                    self.store.mark_command(self.id, *key, *self._by_command[key])
                except Exception:  # noqa: BLE001
                    pass
        if missed:
            more = f" and {len(missed) - 5} more" if len(missed) > 5 else ""
            self._pending.append(("notice", {"text": f"That command also changed files that undo does not cover: {', '.join(missed[:5])}{more}."}))

    def _command_files(self) -> dict[tuple[int, str], tuple[str, int]]:
        if self.store is not None and self._saved:
            return self.store.command_files(self.id)
        return dict(self._by_command)

    def _put_back(self, rows: list[tuple[int, str, bytes | None]], force: bool = False) -> tuple[list[str], str]:
        """Writes the oldest copy of every file in `rows`. (paths, what the user should know)

        Nothing is lost: what is replaced or removed, and old versions that could not go back, are kept by
        `shellwatch.Rescue`. `force`: also a file that changed again after a command (the user chose this file).
        """
        from vesper import shellwatch

        by_command, first, last = self._command_files(), {}, {}
        for turn, path, before in sorted(rows, key=lambda r: r[0]):
            first.setdefault(path, (turn, before))
            last[path] = turn
        rescue, self._held = shellwatch.Rescue(), set()
        paths, new, old, changed, blocked, failed, removed, replaced = [], [], [], [], [], [], [], []
        # New files first: where case does not count, a new `Notes.txt` can be the old `notes.txt`.
        for path, (turn, before) in sorted(first.items(), key=lambda item: item[1][1] is not None):
            target, after = Path(path), by_command.get((last[path], path))
            now = "" if any(shellwatch.same(target, p) for p, _ in new) else shellwatch.digest(target)
            if not shellwatch.replaceable(target):
                blocked.append(target.name)
            elif now == shellwatch.mark(before):
                paths.append(path)  # it is back already
                continue
            elif after is not None and not force and now != after[0]:
                changed.append(target.name)
            elif before is None:
                new.append((target, (turn, path) in by_command))
                continue
            else:
                old.append((target, before, by_command.get((turn, path), ("", 0))[1]))
                if after is not None and now not in ("", after[0]):
                    replaced.append(target.name)
                continue
            self._held.add(path)
            if before is not None:
                rescue.write(target.name, before)
        for target, _, _ in old:  # every copy first: when one fails, nothing has changed yet
            if os.path.lexists(target):
                rescue.copy(target)
        for target, by_a_command in new:
            try:
                rescue.take(target)
            except OSError as exc:
                failed.append(f"{target.name} ({exc.strerror or exc})")
                self._held.add(str(target))
                continue
            paths.append(str(target))
            if by_a_command:
                removed.append(target.name)
        for target, before, mode in old:
            gone = not target.exists()
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                if not gone and mode and os.name != "nt" and not os.access(target, os.W_OK):
                    target.chmod(mode)  # the command took the right to write
                target.write_bytes(before)
                if gone and mode and os.name != "nt":
                    target.chmod(mode)
            except OSError as exc:
                failed.append(f"{target.name} ({exc.strerror or exc})")
                self._held.add(str(target))
                rescue.write(target.name, before)
                continue
            paths.append(str(target))

        def some(names: list[str]) -> str:
            return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
        said = []
        if changed:
            said.append(f"Left alone, because it changed again after the command: {some(changed)}.")
        if blocked:
            said.append(f"Left alone, because a link or a folder is in its place now: {some(blocked)}.")
        if failed:
            said.append(f"Could not be put back: {some(failed)}.")
        if (changed or blocked or failed) and rescue.folder is not None and (rescue.folder / "before").exists():
            said.append(f"The old version is in {rescue}/before.")
        if replaced:
            said.append(f"What was there before is in {rescue}/replaced: {some(replaced)}.")
        if removed:
            said.append(f"Moved to {rescue}/removed: {some(removed)}.")
        return paths, " ".join(said)

    def undo(self) -> list[str]:
        """Put files back to how they were before the latest turn that changed any.

        Returns the paths restored (empty when there is nothing to undo). Files that commands changed
        in a git repository are part of it (`shellwatch`); what else a command did stays done. The model
        is told about it with the next message.
        """
        rows = self._copies
        if self.store is not None and self._saved:
            rows = self.store.checkpoints(self.id)
        self.undo_note = ""
        if not rows:
            return []
        turn = max(r[0] for r in rows)
        rows = [r for r in rows if r[0] == turn]
        paths, self.undo_note = self._put_back(rows)
        self._copies = [r for r in self._copies if r[0] != turn]
        if self.store is not None and self._saved:
            self.store.delete_checkpoints(self.id, turn)
        self.workspace.forget_reads()
        self._undone += paths
        made = [c for c in self._commits if c["turn"] <= turn]  # the commit of the turn just undone
        if made and any(p in paths for p in made[-1]["files"]):
            from vesper import gitnet

            last = made[-1]
            said = gitnet.undo_commit(Path(last["repo"]), last["sha"], last["files"])
            self.undo_note = f"{said} {self.undo_note}".strip()
            self._commits.remove(last)
        self._log_undo(paths, rows, commit=self.undo_note)
        return paths

    def _baselines(self) -> dict[str, bytes | None]:
        """{path: what it held before this chat first changed it}, as far as undo copies go back."""
        rows = self._copies
        if self.store is not None and self._saved:
            rows = self.store.checkpoints_since(self.id, 0)
        first: dict[str, tuple[int, bytes | None]] = {}
        for turn, path, before in rows:
            if path not in first or turn < first[path][0]:
                first[path] = (turn, before)
        return {path: before for path, (_turn, before) in first.items()}

    def changes(self, max_diff: int = 200_000) -> list[dict]:
        """Files this chat changed, each compared with what it held before: for the review pane.

        [{"path", "status": "added" | "modified" | "deleted", "add", "del", "diff", "binary"}]
        """
        import difflib

        out = []
        for path, before in sorted(self._baselines().items()):
            target = Path(path)
            try:
                now = target.read_bytes() if target.is_file() else None
            except OSError:
                continue
            if now == before:
                continue
            status = "added" if before is None else "deleted" if now is None else "modified"
            item = {"path": path, "status": status, "add": 0, "del": 0, "diff": "", "binary": False}
            try:
                old = (before or b"").decode("utf-8")
                new = (now or b"").decode("utf-8")
                if "\x00" in old or "\x00" in new:
                    raise UnicodeDecodeError("utf-8", b"", 0, 1, "binary")
            except UnicodeDecodeError:
                item["binary"] = True
                out.append(item)
                continue
            lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(), f"a/{target.name}", f"b/{target.name}",
                                              lineterm="", n=3))
            item["add"] = sum(ln.startswith("+") for ln in lines[2:])  # after the two header lines
            item["del"] = sum(ln.startswith("-") for ln in lines[2:])
            diff = "\n".join(lines)
            item["diff"] = diff if len(diff) <= max_diff else diff[:max_diff] + "\n... (diff cut: the file changed a lot)"
            out.append(item)
        return out

    def revert_file(self, path: str) -> bool:
        """Put one file back to how it was before this chat changed it. False when it is not one of them."""
        baselines = self._baselines()
        if path not in baselines:
            return False
        rows = [r for r in self._checkpoint_rows() if r[1] == path]
        paths, self.undo_note = self._put_back(rows, force=True)
        if not paths:
            raise OSError(self.undo_note)
        self._copies = [r for r in self._copies if r[1] != path]
        if self.store is not None and self._saved:
            self.store.delete_checkpoints_for_path(self.id, path)
        self.workspace.forget_reads()
        self._undone.append(path)
        self._log_undo([path], rows, file=True)
        return True

    def revert_block(self, path: str, block: str) -> None:
        """Turn one block of a file's diff (`changes`) back, and keep the others. ValueError when it is not there."""
        from vesper import shellwatch

        baselines, target = self._baselines(), Path(path)
        if path not in baselines:
            raise ValueError("Vesper has no copy of that file from this conversation.")
        before = baselines[path]
        if not shellwatch.replaceable(target):
            raise ValueError(f"A link or a folder is in the place of {target.name} now.")
        now = target.read_bytes() if target.exists() else None
        try:
            old, new = (before or b"").decode("utf-8"), (now or b"").decode("utf-8")
            span = _block_span(old, new, block)
        except UnicodeDecodeError:
            span = None
        if span is None:
            raise ValueError(f"{target.name} changed since this was shown. Look at it again.")
        after = _turn_back(old, new, span, exact=True)[0].encode("utf-8")
        if after == (before or b""):
            self.revert_file(path)  # that was the last block
            return
        self.undo_note = ""
        if now is not None:
            rescue = shellwatch.Rescue()
            rescue.copy(target)
            self.undo_note = f"The file as it was is in {rescue}/replaced."
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(after)
        # Undoing a later message must not bring the block back, so the copies kept for that lose it too.
        # `states`: what the file held when a turn began, before and after this.
        states, beyond = {float("inf"): (now, after)}, False
        for turn, name, data in self._checkpoint_rows():
            if name != path:
                continue
            kept = data
            if data is not None and data != before:
                try:
                    text, crossed = _turn_back(old, data.decode("utf-8"), span)
                    kept, beyond = text.encode("utf-8"), beyond or crossed
                except UnicodeDecodeError:
                    beyond = True
            states[turn] = (data, kept)
            if kept != data:
                self._replace_copy(turn, path, kept)
        if beyond:
            self.undo_note = f"{self.undo_note} Undoing a later message can bring a part of the block back.".strip()
        for (turn, name), (left, mode) in self._command_files().items():
            if name == path:  # a command's change stays undoable: the file it left is the one the next turn began with
                was, is_now = states[min(t for t in states if t > turn)]
                if left == shellwatch.mark(was) != shellwatch.mark(is_now):
                    self._by_command[(turn, path)] = (shellwatch.mark(is_now), mode)
                    if self.store is not None and self._saved:
                        self.store.mark_command(self.id, turn, path, shellwatch.mark(is_now), mode)
        self.workspace.forget_reads()
        line = block.partition("+")[2].partition(",")[0].partition(" ")[0]
        self._undone.append(f"{path} (only one block of your changes, near line {line})")
        self._log_undo([path], [], block=block[:200])

    def _replace_copy(self, turn: int, path: str, data: bytes) -> None:
        self._copies = [(t, p, data if (t, p) == (turn, path) else old) for t, p, old in self._copies]
        if self.store is not None and self._saved:
            self.store.replace_checkpoint(self.id, turn, path, data)

    def _log_undo(self, paths: list[str], rows: list[tuple], **detail) -> None:
        """`rows`: the copies this undo used up. Notes which messages have nothing left to undo now, for `undone`.

        A check round has a turn of its own, and belongs to the user's message before it.
        """
        import bisect

        edits: dict[int, bool] = {}  # user message: whether its answer changed files
        for m in self.history:
            number = str(m.id or "").removeprefix(TURN_ID_PREFIX)
            if isinstance(m, HumanMessage) and str(m.id or "").startswith(TURN_ID_PREFIX) and number.isdigit():
                edits[int(number)] = False
            elif edits and isinstance(m, ToolMessage) and m.status != "error" and (m.name in ("edit_file", "write_file") or (
                    m.name in ("run_command", "subagent") and "[changed: " in text_of(m.content).partition("\n")[0])):
                edits[max(edits)] = True
        starts = sorted(edits)

        def owner(turn: int) -> int:  # 0 for a message without edits: the one that made them was rewound
            i = bisect.bisect_right(starts, turn)
            return starts[i - 1] if i and edits[starts[i - 1]] else 0

        done = {owner(r[0]) for r in rows} - {owner(r[0]) for r in self._checkpoint_rows()} - {0}
        held = {(owner(r[0]), r[1]) for r in rows if r[1] in self._held}
        detail = {"paths": paths, "turns": sorted(done), "held": sorted(held),
                  "since": min((owner(r[0]) or r[0] for r in rows), default=0), **detail}
        note_undo(self._gone, detail)
        self._undone_files |= {Path(p).name for p in paths}
        self._log("undo", detail=detail)

    def undone(self) -> dict[str, bool]:
        """The user's messages with nothing left to undo: whether all their file changes were put back."""
        done, held = self.store.undone_turns(self.id) if self.store is not None and self._saved else self._gone
        known = {str(m.id) for m in self.history if isinstance(m, HumanMessage)}
        partly = {t for t, _ in held}
        return {turn: t not in partly for t in sorted(done) if (turn := f"{TURN_ID_PREFIX}{t}") in known}

    def _on_cwd(self, path) -> None:
        self._pending.append(("cwd", {"path": str(path)}))
        self._log("cwd", detail={"path": str(path)})
        if self.store is not None and self._saved:
            self.store.update_session(self.id, cwd=path)

    def _log(self, kind: str, name: str = "", detail: dict | None = None, ok: bool | None = None,
             ms: int | None = None) -> None:
        if self.store is not None and self._saved:
            try:
                self.store.add_event(self.id, kind, name, detail, ok, ms)
            except Exception:  # noqa: BLE001 - logging must never break a turn
                pass

    def _ensure_saved(self, first_text: str) -> None:
        if self.store is None or getattr(self, "_deleted", False):  # deleted elsewhere: do not bring it back
            return
        if not self._saved:
            self.title = " ".join(first_text.split())[:80]
            self.store.create_session(self.workspace.root, self.provider, self.model, self.source,
                                      session_id=self.id, title=self.title)
            self._saved = True
        elif not self.title:
            self.title = " ".join(first_text.split())[:80]
            self.store.update_session(self.id, title=self.title)

    # ---------------------------------------------------------------- automatic switching
    def _use_model(self, entry: dict, key_index: int | None = None) -> bool:
        """Switch this conversation to `entry` ({provider, model}). False when it cannot be built.
        With several keys for the provider, uses `key_index`, else the first key not waiting out a limit."""
        from vesper import providers as prov

        p = prov.PROVIDERS.get(entry["provider"])
        found = prov.keys(p) if p is not None else []
        if key_index is None or key_index >= len(found):
            ok = [i for i, k in enumerate(found) if self.switcher is None or self.switcher.key_usable(entry["provider"], k)]
            key_index = ok[0] if ok else 0
        try:
            llm = prov.get_llm(entry["provider"], entry["model"], key_index=key_index)
        except Exception as exc:  # noqa: BLE001 - a missing package or key: skip this one
            self._log("error", detail={"error": f"switch to {entry['provider']}/{entry['model']}: {exc}"[:500]})
            return False
        self._llm, self._agent = llm, None
        self.key_index = key_index
        self.provider, self.model = entry["provider"], entry["model"]
        self.context_tokens = prov.context_tokens(entry["provider"], entry["model"])
        if self.store is not None and self._saved:
            self.store.update_session(self.id, provider=self.provider, model=self.model)
        return True

    def _may_pass(self, exc: BaseException) -> bool:
        """The same call may work a little later. Not for a model on this computer: its server is down
        or slow, and waiting does not change that."""
        from vesper import fallback
        from vesper import providers as prov

        p = prov.PROVIDERS.get(self.provider)
        return fallback.passing(exc) and not (p is not None and p.local)

    def _await_reset(self, exc: BaseException, show: Callable[[], None]) -> bool:
        """No model can take over: wait until the first limit ends, when a provider said when that is.
        False when nobody said, or when it takes longer than this run may wait."""
        from vesper import fallback

        if fallback.classify(exc) not in ("rate", "credits"):
            return False  # another model's limit says nothing about this error
        if self.switcher is not None and self.switcher.switching:
            entry, seconds = self.switcher.first_reset() or (None, None)
        else:
            entry, seconds = {"provider": self.provider, "model": self.model}, fallback.resets_in(exc)
        if seconds is None:
            return False
        self._resets_waited += 1
        seconds += min(60.0, 2.0 ** self._resets_waited)  # a little later, and later again when that was too early
        left = self.max_wait_s - self._waited_s
        if self.limits is not None and self.limits.seconds and self.spent is not None:
            left = min(left, self.limits.seconds - (time.monotonic() - self.spent.began))
        name = f"{entry['provider']}/{entry['model']}"
        if seconds > left:
            self._event("notice", {"text": f"The limit of {name} ends in {fallback.in_words(seconds)}, which is longer than this run may wait."})
            return False
        at = time.localtime(time.time() + seconds)
        self._event("notice", {"text": f"{name} is at its limit. Vesper goes on by itself in {fallback.in_words(seconds)}, "
                                       f"at {time.strftime('%H:%M', at)}. Stop the turn if you do not want to wait."})
        self._log("limit_wait", detail={"model": name, "seconds": round(seconds)})
        show()
        self._waited_s += seconds
        if not fallback.pause(seconds, lambda: self.workspace.stopped):
            raise Halted from exc
        if self.switcher is not None:
            self.switcher.forgive(entry["provider"], entry["model"])
        if (entry["provider"], entry["model"]) != (self.provider, self.model):
            if not self._use_model(entry):
                return False
            self._event("model", {"provider": self.provider, "model": self.model, "why": "limit"})
        return True

    def _switch_after(self, exc: BaseException, show: Callable[[], None] = lambda: None) -> bool:
        """After a failed model call: move to the next model in the fallback order when the
        error is about credits, quota, rate limits, the key or a missing model."""
        from vesper import fallback
        from vesper import providers as prov

        reason = fallback.classify(exc)
        p = prov.PROVIDERS.get(self.provider)
        # a local model that is merely slow is not broken: never send the prompt elsewhere for a timeout
        if (reason is None and p is not None and p.local and fallback.offline(exc)
                and not re.search(r"timed? ?out|timeout", f"{type(exc).__name__}: {exc}", re.I)):
            # A local model whose server is down or crashed: a hosted model is not affected.
            reason = "broken"
        if reason is None and fallback.silent(exc) and not (p is not None and p.local):
            reason = "silent"
        if (reason is None and self.switcher is not None and self.switcher.failed and self._stand_in_hops < 3
                and not fallback.too_long(exc) and not fallback.offline(exc)):
            # Already on a stand-in model: another failure (a model that cannot chat, a refused
            # request) means it cannot take over, so try the next one. Not for a dropped
            # connection, which every model would hit, and at most three times a turn.
            self._stand_in_hops += 1
            reason = "broken"
        if self.switcher is None or reason is None or not self.switcher.switching:
            return self._await_reset(exc, show)
        before = f"{self.provider}/{self.model}"
        why = fallback.REASONS[reason]
        # Several keys for this provider: the next key with the same model comes first.
        found = prov.keys(p) if p is not None and reason in ("rate", "credits", "auth") else []
        n = len(found)
        if n > 1:
            old = min(self.key_index, n - 1)
            self.switcher.mark_key(self.provider, found[old], reason)
            for step in range(1, n):
                idx = (old + step) % n
                if self.switcher.key_usable(self.provider, found[idx]) and self._use_model(
                        {"provider": self.provider, "model": self.model}, key_index=idx):
                    self._log("switch", detail={"from": f"{before} key {old + 1}", "to": f"key {idx + 1}", "reason": reason})
                    self._event("notice", {"text": f"{before} {why} on key {old + 1}, so Vesper moved to key {idx + 1} "
                                                   "with the same model and kept going.", "about": "model"})
                    return True
        self.switcher.mark(self.provider, self.model, reason, fallback.resets_in(exc))
        while (nxt := self.switcher.next_after(self.provider, self.model)) is not None:
            if self._use_model(nxt):
                self._log("switch", detail={"from": before, "to": f"{nxt['provider']}/{nxt['model']}", "reason": reason})
                self._event("notice", {"text": f"{before} {why}, so Vesper switched to {nxt['label']} {nxt['model']} and kept going.", "about": "model"})
                self._event("model", {"provider": self.provider, "model": self.model, "why": "limit"})
                return True
            self.switcher.mark(nxt["provider"], nxt["model"], "auth")
        if reason in ("rate", "credits") and self._await_reset(exc, show):
            return True
        if reason == "silent":
            return False  # nobody can take over: the same model is asked again
        self._event("notice", {"text": f"{before} {why}, and no other model in the fallback list "
                                       "can take over right now. Add a key or wait for the limits to reset."})
        return False

    def start_with_preferred(self, text: str = "") -> None:
        """At the start of a turn: with routing on, the model that fits this request; otherwise go
        back to the best model whose wait is over."""
        from vesper import router
        from vesper.onboarding import load_config

        sw = self.switcher
        if sw is None:
            return
        level = ""
        if sw.routing and text:
            cfg = load_config()
            small = {"provider": cfg.get("small_provider"), "model": cfg.get("small_model")}
            turns = sum(isinstance(m, HumanMessage) for m in self.history)
            best, level = router.pick(text, sw, turns=turns, small=small)
        else:
            best = sw.preferred()
        if best is not None and (best["provider"], best["model"]) != (self.provider, self.model):
            if self._use_model(best):
                if level:
                    label = best.get("label") or best["provider"]
                    self._event("notice", {"text": f"Routing: a {level} request, so this one runs on {label} {best['model']}."})
                self._event("model", {"provider": self.provider, "model": self.model, "why": "route" if level else "limit"})

    def name_with_small_model(self, first_text: str) -> str:
        """Ask the small model for a short title of a new conversation. Returns it ("" when none)."""
        if self.small_llm is None or self.store is None or not self._saved:
            return ""
        from vesper import providers as prov

        asked = [SystemMessage(TITLE_PROMPT), HumanMessage(first_text[:2000])]
        try:
            try:
                reply = self.small_llm.invoke(asked)
            except Exception as exc:  # noqa: BLE001 - perhaps only a setting it does not take
                fixed = prov.adapt(self.small_llm, exc)
                if fixed is None:
                    raise
                self.small_llm = fixed
                reply = fixed.invoke(asked)
        except Exception as exc:  # noqa: BLE001 - the first words of the message stay the title
            self._log("error", detail={"error": f"title: {type(exc).__name__}: {exc}"[:2000]})
            return ""
        title = " ".join(split_thinking(text_of(reply.content))[1].split()).strip(" \"'.`*#")[:80]
        if not title or len(title.split()) > 12:
            return ""
        self.rename(title)
        return title

    def rename(self, title: str) -> None:
        self.title = " ".join(title.split())[:80]
        if self.store is not None and self._saved:
            self.store.update_session(self.id, title=self.title)

    def user_turns(self) -> list[int]:
        """Positions in the history of the user's own messages (not the summary of older turns)."""
        return [i for i, m in enumerate(self.history)
                if isinstance(m, HumanMessage) and not text_of(m.content).startswith(SUMMARY_OPEN)
                and CHECK_KEY not in m.additional_kwargs and IMAGES_KEY not in m.additional_kwargs]

    def rewind(self, from_end: int, expect: str | None = None, files: bool = False, turn: str | None = None) -> dict:
        """Go back to before one of the user's messages: it and everything after it are forgotten.

        `from_end` counts the user's messages from the newest (0 = the last one), because the
        oldest ones may have been folded into a summary. `expect` is the start of that message's
        text, a check that both sides mean the same one. With `files`, files the agent changed
        from that message on are put back as they were (as far as undo copies go back).
        `turn` (the message's id, "vesper-turn-N") names it exactly; the position is the fallback for
        messages saved before ids were kept.
        Returns {"text": the message, "restored": [paths], "files_known": bool, "note": files left alone}.
        """
        starts = self.user_turns()
        if turn:
            found = [i for i in starts if self.history[i].id == turn]
            if not found:
                raise ValueError("That message is not in this conversation any more.")
            i = found[0]
        elif 0 <= from_end < len(starts):
            i = starts[len(starts) - 1 - from_end]
        else:
            raise ValueError("That message is not in this conversation any more.")
        msg = self.history[i]
        text = user_text(msg)
        if expect is not None and not text.startswith(expect.strip()[:200]):
            raise ValueError("The conversation changed since it was shown. Open it again and retry.")
        restored: list[str] = []
        turn_id = str(msg.id or "")
        files_known = turn_id.startswith(TURN_ID_PREFIX)
        self.undo_note = ""
        if files and files_known:
            restored = self._restore_since(int(turn_id.removeprefix(TURN_ID_PREFIX)))
        self.history = self.history[:i]
        self._undone = []
        self._save()
        self._log("rewind", detail={"text": text[:200], "restored": restored})
        return {"text": text, "restored": restored, "files_known": files_known, "note": self.undo_note}

    def _checkpoint_rows(self) -> list[tuple[int, str, bytes | None]]:
        if self.store is not None and self._saved:
            return self.store.checkpoints_since(self.id, 0)
        return list(self._copies)

    def _restore_since(self, turn: int) -> list[str]:
        """Put every file changed from user turn `turn` on back as it was before it. Returns the paths."""
        paths, self.undo_note = self._put_back([r for r in self._checkpoint_rows() if r[0] >= turn])
        self._copies = [r for r in self._copies if r[0] < turn]
        if self.store is not None and self._saved:
            self.store.delete_checkpoints_since(self.id, turn)
        self.workspace.forget_reads()
        return paths

    def checkpoints(self) -> list[dict]:
        """The turns that changed files, newest first: the checkpoint timeline.

        [{"turn": "vesper-turn-N", "text": the user's message, "time": ms, "files": [{"path", "status", "add", "del"}]}]
        Copies kept during a check round count for the user's message before them. A file's
        state after a turn is the copy a later turn kept of it, or the file on disk now.
        """
        import bisect
        import difflib

        rows = sorted(self._checkpoint_rows(), key=lambda r: r[0])
        texts = {int(str(m.id).removeprefix(TURN_ID_PREFIX)): user_text(m) for m in self.history
                 if isinstance(m, HumanMessage) and str(m.id or "").removeprefix(TURN_ID_PREFIX).isdigit()
                 and str(m.id).startswith(TURN_ID_PREFIX)}
        starts = sorted(texts)
        by_turn: dict[int, dict[str, bytes | None]] = {}
        for turn, path, before in rows:
            i = bisect.bisect_right(starts, turn)
            owner = starts[i - 1] if i else turn
            by_turn.setdefault(owner, {}).setdefault(path, before)  # the oldest copy within the turn
        out = []
        for turn in sorted(by_turn, reverse=True):
            files = []
            ends = [s for s in starts if s > turn]
            nxt = ends[0] if ends else None
            for path, before in by_turn[turn].items():
                later = next((b for t, p, b in rows if nxt is not None and t >= nxt and p == path), ...)
                if later is ...:
                    try:
                        after = Path(path).read_bytes() if Path(path).is_file() else None
                    except OSError:
                        after = None
                else:
                    after = later
                status = "added" if before is None else "deleted" if after is None else "modified"
                add = rem = 0
                try:
                    old, new = (before or b"").decode("utf-8"), (after or b"").decode("utf-8")
                    for line in list(difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0))[2:]:
                        add += line.startswith("+")
                        rem += line.startswith("-")
                except UnicodeDecodeError:
                    pass
                files.append({"path": path, "status": status, "add": add, "del": rem})
            out.append({"turn": f"{TURN_ID_PREFIX}{turn}", "text": texts.get(turn, ""), "time": turn, "files": files})
        return out

    def restore_checkpoint(self, turn_id: str) -> list[str]:
        """Put files back as they were before one of the user's messages, keeping the conversation.

        The model is told with the next message. Raises ValueError for an unknown turn.
        """
        if not str(turn_id).startswith(TURN_ID_PREFIX) or not turn_id.removeprefix(TURN_ID_PREFIX).isdigit():
            raise ValueError("That is not a checkpoint of this conversation.")
        turn = int(turn_id.removeprefix(TURN_ID_PREFIX))
        if not any(r[0] >= turn for r in self._checkpoint_rows()):
            raise ValueError("Nothing changed since that message, so there is nothing to put back.")
        gone = [r for r in self._checkpoint_rows() if r[0] >= turn]
        paths = self._restore_since(turn)
        self._undone += paths
        self._commits = [c for c in self._commits if c["turn"] < turn]
        self._log_undo(paths, gone, checkpoint=turn_id)
        return paths

    def drop_last_turn(self) -> str | None:
        """Forget the last question and everything after it (to ask it again). Returns its text."""
        starts = [i for i, m in enumerate(self.history) if isinstance(m, HumanMessage)]
        if not starts:
            return None
        last = self.history[starts[-1]]
        self.history = self.history[:starts[-1]]
        self._save()
        return text_of(last.content)

    def note_stopped(self, shown: str) -> str:
        """Keep a message that was stopped before `ask` could begin. Returns its id."""
        shown = hide_keys(shown)
        self._ensure_saved(shown)
        self._log("prompt", detail={"text": shown})
        self._turn_id = max(int(time.time() * 1000), self._turn_id + 1)
        question = HumanMessage(shown, id=f"{TURN_ID_PREFIX}{self._turn_id}")
        self.history = [*self.history, question, AIMessage("[stopped]")]
        self._save()
        return question.id

    # ---------------------------------------------------------------- one turn
    def ask(self, text: str, shown: str | None = None, images: list[dict] | None = None,
            more: bool = False) -> Iterator[tuple[str, dict]]:
        """`more`: the message goes on with the last one, so what that one used counts toward the limits.
        `shown` is what the user typed when `text` also carries attached files (for titles and logs).
        `images` are image content blocks (`attachments.image_block`), sent with this message only."""
        self.workspace.stopped = False
        self._goal, self._goal_rounds, self._goal_seen, self._idle_rounds = "", 0, 0, 0
        if (goal := GOAL.fullmatch(text)) is not None:
            from vesper.prompts import GOAL_START

            if not (goal[1] or "").strip():
                yield "notice", {"text": "Say what must be true at the end: /goal all tests pass and the README is up to date", "limit": True}
                yield "done", {}
                return
            if self.workspace.mode == "plan":
                yield "notice", {"text": "Plan mode only reads, so no goal can be reached in it. Leave plan mode first.", "limit": True}
                yield "done", {}
                return
            shown, self._goal = shown or text, hide_keys(goal[1].strip())[:4000]
            text = GOAL_START.format(goal=goal[1].strip())
        self.start_with_preferred(shown or text)  # routing, or a model that ran out earlier may be usable again
        self._edited, self._check_rounds, self._stop_rounds, self._review_due = False, 0, 0, False
        self._stand_in_hops, self._nudged = 0, False
        self.workspace._seen.clear()
        self.workspace._recent.clear()
        if self.workspace.hooks is not None:  # UserPromptSubmit hooks may block the message or add context
            blocked, context = self.workspace.hooks.prompt(self.workspace.root, shown or text)
            yield from self._drain()
            if blocked:
                yield "notice", {"text": f"A hook blocked this message: {blocked}"}
                yield "done", {}
                return
            source, self._start_source = self._start_source, None
            if source:  # the first message, and the first one after a summary
                started_with = self.workspace.hooks.session_start(
                    self.workspace.root, "resume" if source == "startup" and self._saved else source)
                yield from self._drain()
                context = "\n\n".join(filter(None, (started_with, context)))
            if context:
                text += f"\n\n<note>Context from a hook:\n{context}</note>"
        text, shown = hide_keys(text), hide_keys(shown) if shown else shown  # an attached file can hold one
        new_chat = not self._saved
        self._ensure_saved(shown or text)
        self._log("prompt", detail={"text": shown or text})
        started = time.monotonic()
        self._turn_id = max(int(time.time() * 1000), self._turn_id + 1)
        turn_start, repo, pre_dirty = self._turn_id, None, set()
        if self.workspace.mode != "plan":
            from vesper import gitnet

            if gitnet.enabled(self.workspace.root) and (repo := gitnet.repo_root(self.workspace.root)):
                pre_dirty = gitnet.dirty(repo)  # the user's own unfinished work stays out of the commit
        if self._undone:  # the model still remembers its edits; tell it they are gone
            text += ("\n\n<note>The user undid your changes to these files; they are back to how they were "
                     "before: " + ", ".join(self._undone) + "</note>")
            self._undone = []
        # Pull a matching skill's body straight into the turn, so a weaker model uses the skill and the
        # tools it names instead of having to decide to open the file. Once per skill per session.
        try:
            from vesper.commands import skill_note

            matched = None if self.workspace.confined else skill_note(self.workspace.root, shown or text, self._injected)
        except Exception:  # noqa: BLE001 - a skill folder problem must never stop the turn
            matched = None
        if matched is not None:
            name, note = matched
            self._injected.add(name)
            text += f"\n\n{note}"
        # Clear older tool output in one batch before it fills the window, and summarize only if that is
        # not enough. Done once, it keeps the start of what the model sees the same for many turns,
        # so the provider's prompt cache (or Ollama's) still holds it.
        view = self._sent_view()
        room = self._compact_chars()
        if self._drop_unused():
            view = self._sent_view()
        if sum(map(_size, view)) > CLEAR_AT * self._tidy_chars() and self._clear_old():
            view = self._sent_view()
        # A single long turn stays as it is while the window has room for it: a summary would shorten it.
        full = self._budget() if sum(isinstance(m, HumanMessage) for m in view) < 2 else room
        if sum(map(_size, view)) > full and self.compact(self._turns_to_keep(view, room)):
            yield "notice", {"text": "The conversation is long, so older turns were summarized to save context."}
            view = self._sent_view()
        history, cut = fit_history(view, self._budget())
        if cut and not self._told_trimmed:
            self._told_trimmed = True
            yield "notice", {"text": "The conversation is long, so the model now sees a shortened copy: older tool output "
                                     "and turns are trimmed. The full conversation stays saved."}
        # The id carries the turn, so rewinding to this message knows which file copies came after it.
        typed = {SHOWN_KEY: shown} if shown and shown.startswith("/") and shown != text else {}  # a custom command
        if self.workspace.mode == "plan":
            typed[PLAN_KEY] = True
        messages = [*history, HumanMessage(human_content(text, images or []), id=f"{TURN_ID_PREFIX}{self._turn_id}",
                                           additional_kwargs=typed)]
        # What is saved: the whole conversation (not the copy trimmed to fit the model) plus this turn.
        before, sent = list(self.history), len(history)
        self._pictures, self._sent, self._told_blind = bool(images), None, False
        self._helper_changes = {}

        def keep(msgs: list[BaseMessage], partial: str = "", failed: bool = False, ended: bool = False) -> None:
            turn = list(msgs[sent:])
            if partial.strip():  # an answer cut off while it was being written
                why = "\n\n[cut off by an error]" if failed else "" if partial == reached else "\n\n[stopped]"
                turn.append(AIMessage(content=partial + why))  # a reached limit says itself that it stopped
            elif ended and not failed and self.workspace.stopped and turn and isinstance(turn[-1], HumanMessage):
                turn.append(AIMessage(content="[stopped]"))  # before its first word: the question is not left hanging
            self.history = [HumanMessage(without_images(m.content), id=m.id, additional_kwargs=m.additional_kwargs)
                            if isinstance(m, HumanMessage) else m
                            for m in repair_history(before + turn)]
            for m in self.history[len(before):] if ended and self._helper_changes else []:
                if isinstance(m, ToolMessage) and m.content == INTERRUPTED and m.tool_call_id in self._helper_changes:
                    m.content = self._interrupted(m.tool_call_id)
            self._save()

        keep(messages)  # the question is on disk before the model answers
        yield "turn", {"id": messages[-1].id}
        with self._steer_lock:
            self._steer, self._running = [], True
        partial, void, failed = "", "", False  # void: what a failed try of this step had streamed
        final: list[BaseMessage] | None = None
        streamed_ids: set[str] = set()
        streamed_model: set[str] = set()  # chunk IDs can differ from the final model message ID
        tool_started: dict[str, float] = {}
        waited_before = self.workspace.waited
        tools = 0
        splitter = ThinkSplitter()
        drafts: dict[int, dict] = {}  # tool calls the model is still writing, by position
        if not more:
            self._waited_s, self._resets_waited = 0.0, 0
        spent = self.spent = Spent(self.limits, self, self.spent if more else None)
        reached = ""
        steps = None
        try:
            steps = self._agent_for_cwd().stream(
                {"messages": messages},
                {"recursion_limit": RECURSION_LIMIT * (8 if self._goal else 1), "callbacks": [CutOnStop(self.workspace)]},
                stream_mode=["messages", "updates", "values", "custom"],
            )
            for mode, chunk in steps:
                yield from self._drain()
                if spent.late:
                    reached = spent.reason()
                    break
                if mode == "custom" and chunk == "again":
                    splitter = ThinkSplitter()
                    drafts.clear()
                    streamed_model.clear()
                    if partial:
                        yield "retract", {"text": partial}
                        void, partial = partial, ""
                if mode == "messages":
                    msg, meta = chunk
                    if meta.get("langgraph_node") == "model" and isinstance(msg, AIMessageChunk):
                        thought = reasoning_of(msg)
                        if thought:
                            streamed_ids.add(msg.id or "")
                            streamed_model.add("reasoning")
                            yield "reasoning", {"text": thought}
                        piece = text_of(msg.content)
                        if piece:
                            streamed_ids.add(msg.id or "")
                            for kind, part in splitter.feed(piece):
                                streamed_model.add(kind)
                                if kind == "token":
                                    partial += part
                                yield kind, {"text": part}
                        for part in msg.tool_call_chunks or []:
                            draft = drafts.setdefault(part.get("index") or 0, {"name": "", "chars": 0, "told": -1})
                            draft["name"] = part.get("name") or draft["name"]
                            draft["chars"] += len(part.get("args") or "")
                            if draft["name"] and draft["chars"] - draft["told"] >= 120:
                                draft["told"] = draft["chars"]
                                yield "tool_draft", {"name": draft["name"], "chars": draft["chars"]}
                elif mode == "updates":
                    for node, update in (chunk or {}).items():
                        for m in (update.get("messages", []) if isinstance(update, dict) else []):
                            if isinstance(m, AIMessage):
                                for kind, part in splitter.flush():
                                    streamed_model.add(kind)
                                    yield kind, {"text": part}
                                drafts.clear()
                                if node == "model" or (m.id or "") not in streamed_ids:
                                    thought, answer = split_thinking(text_of(m.content))
                                    thought = reasoning_of(m) + thought
                                    if thought and (node != "model" or "reasoning" not in streamed_model):
                                        yield "reasoning", {"text": thought}
                                    if answer and (node != "model" or "token" not in streamed_model):
                                        yield "token", {"text": answer}
                                if node == "model":
                                    spent.add(m, final or messages)
                                    streamed_model.clear()
                                    partial = void = ""
                                for call in m.tool_calls or []:
                                    tools += 1
                                    # Time spent waiting for the user's approval is not the tool's time.
                                    tool_started[call.get("id") or ""] = time.monotonic() - self.workspace.waited
                                    yield "tool_start", {"id": call.get("id"), "name": call["name"],
                                                         "args": call.get("args", {})}
                            elif isinstance(m, HumanMessage) and STEER_KEY in m.additional_kwargs:
                                for kind, part in splitter.flush():
                                    yield kind, {"text": part}
                                partial = ""
                                self._log("prompt", detail={"text": text_of(m.content), "steer": True})
                                yield "steer", {"id": m.id, "texts": list(m.additional_kwargs[STEER_KEY])}
                            elif isinstance(m, ToolMessage):
                                out = text_of(m.content)
                                ok = m.status != "error" and not out.startswith("Error:")
                                began = tool_started.pop(m.tool_call_id or "", None)
                                ms = None
                                if began is not None:
                                    ms = max(0, int((time.monotonic() - self.workspace.waited - began) * 1000))
                                name = m.name or node
                                call_args = self._args_of(final, messages, m.tool_call_id)
                                self._log("tool", name, {"args": call_args, "output": out}, ok, ms)
                                yield "tool_end", {"id": m.tool_call_id, "name": name, "output": out, "ok": ok, "ms": ms}
                elif mode == "values":
                    final = chunk.get("messages")
                    if final:
                        keep(final)  # every finished step is saved, so a crash or force quit loses little
                        if isinstance(final[-1], AIMessage):
                            self._count()
                            yield "context", self.context()
                        if isinstance(final[-1], ToolMessage) and (reached := spent.reason()):
                            break
            yield from self._drain()
        except Halted:  # stopped while waiting: a limit is told below, a stop by the user is known to them
            partial = partial or void
            reached = spent.reason() if spent.late else ""
            self._log("interrupt")
        except BaseException as exc:
            failed = isinstance(exc, Exception)
            if failed:
                if void and not partial:  # no later try got further: the half answer is still worth having
                    partial = void
                    yield "token", {"text": void}
                self._log("error", detail={"error": f"{type(exc).__name__}: {exc}"[:2000]})
                for stop in list(self.workspace._running):  # helpers that worked beside the step that failed
                    stop()
            else:  # Ctrl+C, or the front end stopped listening: the helpers may not know yet
                self._log("interrupt")
                self.workspace.cancel()
            raise
        finally:
            spent.end()
            try:
                if steps is not None:
                    steps.close()  # waits for the helpers that still work: what they changed belongs to this turn
            finally:
                # Keep what happened even if the turn was stopped or failed half way.
                unused = self._end_steering()
                keep(final or messages, partial or reached, failed, ended=True)
        if reached:
            self.workspace.stopped = False  # the clock may have ended a command; the work so far still counts
            self._log("interrupt", detail={"reason": reached})
            for left in self.left_by_helpers():
                yield "tool_end", left
            yield "notice", {"text": reached, "limit": True}
        if repo is not None and not self.workspace.stopped:
            event = self._commit_turn(repo, turn_start, pre_dirty, shown or text)
            if event is not None:
                yield "commit", event
        usage = self._usage(final or [], len(messages), started + (self.workspace.waited - waited_before), tools)
        self._log("usage", detail=usage, ms=int(usage["seconds"] * 1000))
        yield "usage", usage
        if unused:  # sent too late for this turn: the front end sends them as new messages
            yield "unsteered", {"texts": unused}
        if new_chat and not self.workspace.stopped and (title := self.name_with_small_model(shown or text)):
            yield "title", {"title": title}
        yield "done", {}

    def _drain(self):
        while self._pending:
            yield self._pending.pop(0)

    @staticmethod
    def _args_of(final, messages, call_id) -> dict:
        for m in reversed(final or messages):
            for call in (getattr(m, "tool_calls", None) or []):
                if call.get("id") == call_id:
                    return call.get("args", {})
        return {}

    def _usage(self, final: list[BaseMessage], sent: int, started: float, tools: int) -> dict:
        """Sum each model call, estimating only the fields a provider did not report."""
        # What the model gets: cleared output counts as its short note, not as the saved text.
        self._count()
        report = self.context()
        # The graph may have trimmed messages; a stale positional offset can miss model calls.
        start = next((i + 1 for i in range(len(final) - 1, -1, -1) if isinstance(final[i], HumanMessage)), sent)
        inp = out = cached = 0
        estimated = False
        last_call = None
        overhead = math.ceil(sum(self._sizes().values()) / CHARS_PER_TOKEN)
        for i in range(start, len(final)):
            m = final[i]
            if not isinstance(m, AIMessage):
                continue
            usage = m.usage_metadata or {}
            if "input_tokens" in usage:
                call_input = usage["input_tokens"] or 0
            else:
                call_input = overhead + math.ceil(sum(map(_size, final[:i])) / CHARS_PER_TOKEN)
                estimated = True
            if "output_tokens" in usage:
                call_output = usage["output_tokens"] or 0
            else:
                call_output = math.ceil(_size(m) / CHARS_PER_TOKEN)
                estimated = True
            inp += call_input
            out += call_output
            cached += ((usage.get("input_token_details") or {}).get("cache_read", 0) or 0)
            last_call = {"input": call_input, "output": call_output,
                         "estimated": "input_tokens" not in usage or "output_tokens" not in usage}
        with self._helper_lock:  # what helpers spent on this turn
            inp += self._helper_tokens["input"]
            out += self._helper_tokens["output"]
            cached += self._helper_tokens["cached"]
            self._helper_tokens = {"input": 0, "output": 0, "cached": 0}
        self.tokens["input"] += inp
        self.tokens["output"] += out
        self.tokens["cached"] += cached
        cost = None
        try:
            from vesper import providers as prov

            price = prov.known_price(self.provider, self.model)
            cost = None if price is None else round(prov.cost_of(price, inp, out, cached), 6)
        except Exception:  # noqa: BLE001 - a cost is a nicety
            cost = None
        if cost is not None:  # list prices; where the price of cached input is not known, this errs high
            self.tokens["cost"] = round(self.tokens.get("cost", 0.0) + cost, 6)
        return {"input": inp, "output": out, "cached": cached, "context": report["used"], "estimated": estimated,
                "cost": cost, "total_cost": self.tokens.get("cost") if cost is not None else None,
                "context_report": report, "basis": self._basis, "last_call": last_call,
                "seconds": round(time.monotonic() - started, 1), "tools": tools}
