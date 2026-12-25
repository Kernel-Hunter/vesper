"""Helpers: child agents with their own context, for searches and research.

The agent's `subagent` tool hands one self-contained question to a helper. The helper gets a
fresh conversation, read-only tools (list, read, find, search, and the web) and the same
model, works until it can answer, and only its final reply goes back to the agent. A broad
search through fifty files then costs the agent a few hundred words of findings instead of
the files themselves, and several helpers can run at the same time.

Such a helper never edits, runs commands or starts helpers of its own, and never asks the user
anything: a page fetch that would need approval is refused with a note to report the address,
so the agent can fetch it itself. Stopping the turn stops every helper at its next step. What
helpers spend is added to the turn's tokens and cost.

One of the user's own agents (`agents.py`) works by the instructions and with the tools of its file. It may
change files and run commands: in the chat's mode, with the chat's rules, and with the same questions to the
user, which name the agent. Its changes belong to the turn, so undo, checks and commits cover them, and the
first line of its result lists them.
"""
from __future__ import annotations

import difflib
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from langchain.agents import create_agent
from langchain.agents.middleware import wrap_model_call
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.errors import GraphRecursionError

from vesper.workspace import ToolError, Workspace

if TYPE_CHECKING:
    from vesper.coder import Session

TOOLS = ("list_files", "read_file", "glob", "grep", "web_fetch", "web_search")
MAX_STEPS = 30          # model calls per helper
MAX_REPLY = 8000        # characters of a helper's reply that go back to the agent
MAX_CHANGED = 50        # changed files named in a result
MAX_COUNTED = 1_000_000  # bytes of a file whose changed lines are counted
HISTORY_SHARE = 0.6     # share of the model's window a helper's own conversation may use


def make_tool(session: Session):
    counter = {"n": 0}
    lock = threading.Lock()

    @tool
    def subagent(task: str, agent: str = "", tool_call_id: Annotated[str, InjectedToolCallId] = "") -> str:
        """Give a self-contained task to a helper with a fresh context; it returns its findings. It only reads, searches and browses, unless `agent` names one of the user's agents."""
        with lock:
            counter["n"] += 1
            number = counter["n"]
        own = None
        if agent.strip() and not session.workspace.confined:
            from vesper import agents

            own = agents.named(session.workspace.root, agent)
            on = [a["name"] for a in agents.find(session.workspace.root) if a["on"]]
            if own is None and on:  # without any agents the name is a small model's guess, and a plain helper does
                return f"Error: there is no agent called {agent!r}. Agents: {', '.join(on)}. Leave `agent` out for a plain helper."
        return run(session, task, number, own, tool_call_id)

    return subagent


def _label(name: str, args: dict) -> str:
    key = {"list_files": "path", "read_file": "path", "glob": "pattern", "grep": "pattern",
           "web_fetch": "url", "web_search": "query", "write_file": "path", "edit_file": "path", "run_command": "command"}.get(name, "")
    value = " ".join(str(args.get(key, "")).split())
    return f"{name} {value[:80]}".strip()


def _no_asking(action: dict) -> str:
    # The user sees the agent's steps, not a helper's, so a helper never waits for an answer.
    raise ToolError("This needs the user's approval, which a helper cannot ask for. Do not retry; "
                    "put the address in your answer so the agent can fetch it.")


def _helper_workspace(parent: Workspace) -> Workspace:
    return Workspace(parent.root, approve=_no_asking, mode=parent.mode, rules=list(parent.rules),
                     hosts=list(parent.hosts), always=set(parent.always), parent=parent, hooks=parent.hooks,
                     confined=parent.confined)


class _Changes:
    """The files one agent changed, each as it was before."""

    def __init__(self, parent: Workspace):
        self.parent, self.before = parent, {}

    def file(self, path: Path, before: bytes | None) -> None:
        self.before.setdefault(path, before)
        if self.parent.on_change is not None:
            self.parent.on_change(path, before)

    def command(self, changes: list | None, missed: list) -> None:
        for change in changes or []:
            self.before.setdefault(change.path, change.before)
        if self.parent.on_command is not None:
            self.parent.on_command(changes, missed)

    def listed(self) -> list[str]:
        """["src/a.py +3 -1"], without files that are as they were."""
        out = []
        for path, old in list(self.before.items()):
            try:
                new = path.read_bytes() if path.is_file() else None
            except OSError:
                new = None
            if new == old:
                continue
            add = gone = 0
            if max(len(old or b""), len(new or b"")) <= MAX_COUNTED and b"\0" not in (old or b"") + (new or b""):
                a, b = (old or b"").splitlines(), (new or b"").splitlines()
                for op, a1, a2, b1, b2 in difflib.SequenceMatcher(None, a, b, autojunk=len(a) + len(b) > 4000).get_opcodes():
                    if op != "equal":
                        gone, add = gone + a2 - a1, add + b2 - b1
            out.append(f"{' '.join(self.parent.rel(path).split())} +{add} -{gone}")
        return sorted(out)


def with_changes(reply: str, changed: list[str]) -> str:
    """`reply` with the changed files on its first line, where the app and undo look for them. Only Vesper writes there."""
    if not changed:
        return "\n" + reply if "[changed: " in reply.partition("\n")[0] else reply
    more = f" and {len(changed) - MAX_CHANGED} more" if len(changed) > MAX_CHANGED else ""
    line = f"[changed: {', '.join(changed[:MAX_CHANGED])}{more}]"
    if reply.startswith(("Error:", "Interrupted by the user")):
        first, _, rest = reply.partition("\n")
        return f"{first} {line}" + (f"\n{rest}" if rest else "")
    return f"{line}\n\n{reply}"


def _agent_workspace(parent: Workspace, agent: dict, call: str, changes: _Changes) -> Workspace:
    """Where one of the user's agents works: the chat's folder, rules and answers, and its Stop button."""
    def tell(action: dict) -> None:
        if parent.on_auto is not None:
            parent.on_auto({**action, "agent": agent["name"], "call": call})

    child = Workspace(parent.root, approve=lambda action: parent.approve({**action, "agent": agent["name"], "call": call}),
                      mode=parent.mode, rules=parent.rules, hosts=parent.hosts, always=parent.always, sandbox=parent.sandbox,
                      on_rule=parent.on_rule, on_auto=tell, on_change=changes.file,
                      on_command=changes.command if parent.on_command is not None else None,
                      parent=parent, hooks=parent.hooks, only=agent["commands"])
    child._asking = parent._asking
    child._running, child._unwatched = parent._running, parent._unwatched  # Stop ends what it runs
    return child


def build(session: Session, child: Workspace, agent: dict | None = None):
    from vesper import fallback
    from vesper import providers as prov
    from vesper.coder import CHARS_PER_TOKEN, fit_history, repair_tool_calls
    from vesper.prompts import HELPER_PROMPT, environment, own_agent_prompt

    tools = [t for t in child.tools() if t.name in (agent["tools"] if agent else TOOLS)]
    names = {t.name for t in tools}
    budget = int(session.context_tokens * HISTORY_SHARE * CHARS_PER_TOKEN)

    @wrap_model_call
    def guard(request, handler):
        messages, cut = fit_history(request.messages, budget)
        if cut:
            child._seen.clear()
            request = request.override(messages=messages)
        if request.model is not session._llm:
            request = request.override(model=session._llm)
        for tries in range(len(fallback.WAITS) + 1):
            keyed = {} if session._no_cache_key else prov.cache_settings(session.provider, session.model, f"{session.id}-helper")
            if keyed != (getattr(request, "model_settings", None) or {}):
                request = request.override(model_settings=keyed)
            try:
                response = handler(request)
                break
            except Exception as exc:  # noqa: BLE001 - re-raised unless it may pass by itself
                if keyed and tries < len(fallback.WAITS) and prov.refuses_cache_settings(exc):
                    session._no_cache_key = True
                    continue
                if (tries == len(fallback.WAITS) or not (session._may_pass(exc) or fallback.classify(exc) == "rate")
                        or not fallback.wait(tries, lambda: child.halted)):
                    raise
        msg = response if isinstance(response, AIMessage) else next(
            (m for m in reversed(getattr(response, "result", [])) if isinstance(m, AIMessage)), None)
        fixed = repair_tool_calls(msg, names) if msg is not None else None
        return fixed if fixed is not None else response

    prompt = own_agent_prompt(agent, child.root) if agent else HELPER_PROMPT.format(environment=environment(child.root))
    return create_agent(session._llm, tools=tools, system_prompt=prompt,
                        middleware=[guard, *prov.agent_middleware(session._llm)])


def run(session: Session, task: str, number: int, agent: dict | None = None, call: str = "") -> str:
    """One task for a helper: a plain one, or `agent` from the user's files. `call` is the tool call it answers."""
    changes = _Changes(session.workspace)
    if agent is not None and call:
        session._helper_changes[call] = changes  # also known when the turn is stopped before this returns
    reply = _run(session, task, number, agent, call, changes)
    return with_changes(reply, changes.listed())


@contextmanager
def _slot(session: Session):
    """One of the chat's places for helpers; False when the user stopped the chat first."""
    while not (free := not session.workspace.stopped and session.helper_slots.acquire(timeout=0.2)):
        if session.workspace.stopped:
            break
    try:
        yield free
    finally:
        if free:
            session.helper_slots.release()


def _run(session: Session, task: str, number: int, own: dict | None, call: str, changes: _Changes) -> str:
    from vesper.coder import CutOnStop, split_thinking, text_of

    parent = session.workspace
    if not task.strip():
        return "Error: the task is empty. Describe what the helper should find out."

    def say(line: str) -> None:
        if parent.on_helper is not None or parent.on_output is not None:
            try:
                if parent.on_helper is not None:
                    parent.on_helper(f"helper {number}: {line}", call)
                else:
                    parent.on_output(f"helper {number}: {line}")
            except Exception:  # noqa: BLE001 - showing progress must never break the helper
                pass

    with _slot(session) as free:
        if not free:
            return "Error: the user stopped this request."
        child = _agent_workspace(parent, own, call, changes) if own else _helper_workspace(parent)
        most = own["steps"] if own else MAX_STEPS
        cut = threading.Event()

        def halt() -> None:  # for good: the next message clears the chat's own `stopped`, and must not wake this helper
            cut.set()
            child.stopped = True

        parent._running.append(halt)
        if parent.stopped:  # Stop was pressed just before that
            halt()
        messages: list = []
        steps = 0
        out_of_steps = False
        try:
            agent = build(session, child, own)
            for update in agent.stream({"messages": [HumanMessage(task)]}, {"recursion_limit": 2 * most + 1, "callbacks": [CutOnStop(child)]},
                                       stream_mode="updates"):
                for data in (update or {}).values():
                    for m in (data.get("messages", []) if isinstance(data, dict) else []):
                        messages.append(m)
                        if isinstance(m, AIMessage):
                            steps += 1
                            for step in m.tool_calls or []:
                                say(_label(step["name"], step.get("args", {})))
                if child.halted:
                    break
        except GraphRecursionError:
            out_of_steps = True
        except Exception as exc:  # noqa: BLE001 - the agent gets the reason and can carry on alone
            session._add_helper_usage(messages)
            if parent.stopped or cut.is_set():
                return "Error: the user stopped this request."
            return f"Error: the helper failed: {str(exc)[:300]}"
        finally:
            child.stopped = True
            parent._running.remove(halt)
        session._add_helper_usage(messages)

    if parent.stopped or cut.is_set():
        return "Error: the user stopped this request."
    reply = ""
    for m in reversed(messages):
        if isinstance(m, AIMessage) and not m.tool_calls:
            reply = split_thinking(text_of(m.content))[1].strip()
            if reply:
                break
    if not reply:
        why = "ran out of steps" if out_of_steps else "gave no answer"
        return f"The helper {why} after {steps} steps. " + ("Look at what it left, and do the rest yourself." if changes.before else
                                                            "Ask a narrower question, or search yourself.")
    if len(reply) > MAX_REPLY:
        reply = reply[:MAX_REPLY] + "\n... (the rest of the helper's reply was cut)"
    note = " It ran out of steps, so this may be incomplete." if out_of_steps else ""
    return f"{reply}\n\n(helper {number}: {steps} steps.{note})"
