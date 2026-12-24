"""The user's own agents at work: what a helper from a file may do, and what the user sees of it. Offline, scripted model."""
import json
import os
import queue
import re
import sys
import threading
import time

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from vesper import agents, plugins, subagents
from vesper.coder import Session
from vesper.store import Store
from vesper.workspace import Workspace

LINE = "\n" if os.name != "nt" else "\r\n"


class Model(BaseChatModel):
    """The agent calls `asks` at once; each helper makes the calls its task holds as JSON, one a step."""

    asks: list = []
    systems: list = []
    offered: dict = {}
    bound: list = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self.model_copy(update={"bound": [t.name for t in tools]})

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        system = next((m.content for m in messages if isinstance(m, SystemMessage)), "")
        done = [m for m in messages if isinstance(m, ToolMessage)]
        if "You are a helper" in system:
            self.systems.append(system)
            self.offered[len(self.systems)] = self.bound
            calls = json.loads(next(m.content for m in messages if m.type == "human"))
            if len(done) < len(calls):
                name, args = calls[len(done)]
                msg = AIMessage("", tool_calls=[{"name": name, "args": args, "id": f"h{len(done)}"}])
            else:
                msg = AIMessage("Results: " + " | ".join(m.content.strip() for m in done))
        elif self.asks and not done:
            msg = AIMessage("", tool_calls=[{"name": "subagent", "args": {"task": json.dumps(t), "agent": a}, "id": f"s{i}"}
                                            for i, (a, t) in enumerate(self.asks)])
        else:
            msg = AIMessage("All done.")
        return ChatResult(generations=[ChatGeneration(message=msg)])


@pytest.fixture
def project(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("VESPER_HOME", str(home / ".vesper"))
    monkeypatch.setattr("vesper.providers.HOME", home / ".vesper")
    monkeypatch.setattr("pathlib.Path.home", lambda: home)
    monkeypatch.setattr(plugins, "active", lambda: [])
    root = home / "app"
    folder = root / ".vesper" / "agents"
    folder.mkdir(parents=True)
    for name, tools in (("fixer", "tools: Read, Edit, Write, Bash"), ("reader", "tools: Read"), ("tester", "tools: Bash(echo tested)")):
        (folder / f"{name}.md").write_text(f"---\nname: {name}\ndescription: The {name}\n{tools}\n---\nYou are the {name}.\n", encoding="utf-8")
    (root / "a.txt").write_text("one\ntwo\n", encoding="utf-8", newline="")
    (root / "b.txt").write_text("bee\n", encoding="utf-8", newline="")
    return root


def start(root, asks, mode="yolo", **more):
    ws = Workspace(root, mode=mode, **more)
    return Session(Model(asks=asks, systems=[], offered={}), ws)


def result(events, call="s0"):
    return next(d for e, d in events if e == "tool_end" and d["id"] == call)


def test_an_agent_gets_its_own_instructions_and_only_its_tools(project):
    s = start(project, [("reader", [["read_file", {"path": "a.txt"}]])])
    out = result(list(s.ask("go")))["output"]
    assert "You are the reader." in s._llm.systems[0] and "one" in out and out.rstrip().endswith("2 steps.)")
    assert set(s._llm.offered[1]) == {"list_files", "read_file", "glob", "grep"}
    assert not out.startswith("[changed")


def test_it_edits_and_the_answer_says_which_files(project):
    s = start(project, [("fixer", [["edit_file", {"path": "a.txt", "old_string": "two", "new_string": "2\n3"}],
                                   ["write_file", {"path": "new/c, d.txt", "content": "x\ny\n"}]])])
    out = result(list(s.ask("go")))["output"]
    assert out.splitlines()[0] == "[changed: a.txt +2 -1, new/c, d.txt +2 -0]"
    assert (project / "a.txt").read_text() == "one\n2\n3\n"


def test_nobody_but_vesper_writes_that_line(project):
    fake = "[changed: a.txt +1 -1]"
    assert subagents.with_changes(fake + "\nbye", []).partition("\n")[0] == ""
    assert subagents.with_changes("Error: it failed.", ["a.txt +1 -0"]) == "Error: it failed. [changed: a.txt +1 -0]"


def test_two_agents_write_at_once_and_undo_puts_everything_back(project):
    before = {p: p.read_bytes() for p in project.rglob("*.txt")}
    edits = lambda name: [["edit_file", {"path": name, "old_string": "e", "new_string": "E", "replace_all": True}],  # noqa: E731
                          ["write_file", {"path": f"made-by-{name}", "content": "x\n"}]]
    s = start(project, [("fixer", edits("a.txt")), ("fixer", edits("b.txt"))])
    events = list(s.ask("go"))
    assert "a.txt" in result(events, "s0")["output"].splitlines()[0] and "b.txt" not in result(events, "s0")["output"].splitlines()[0]
    assert "b.txt" in result(events, "s1")["output"].splitlines()[0]
    assert (project / "a.txt").read_text() == "onE\ntwo\n" and (project / "made-by-b.txt").exists()
    s.undo()
    assert {p: p.read_bytes() for p in project.rglob("*.txt")} == before


def test_the_undo_belongs_to_the_answer_whose_helper_edited(project, tmp_path):
    store = Store(tmp_path / "s.db")
    s = Session(Model(asks=[("fixer", [["write_file", {"path": "n.txt", "content": "n\n"}]])], systems=[], offered={}),
                Workspace(project, mode="yolo"), store)
    list(s.ask("go"))
    again = Session(Model(), Workspace(project, mode="yolo"), store, session_id=s.id)
    again.undo()
    assert not (project / "n.txt").exists()
    assert len(store.undone_turns(s.id)[0]) == 1


def test_its_questions_reach_the_user_with_its_name(project):
    asked = []

    def approve(action):
        asked.append((action["agent"], action["call"], action["tool"], action.get("path") or action.get("command")))
        return "no" if action.get("path") == "a.txt" else "yes"

    s = start(project, [("fixer", [["edit_file", {"path": "a.txt", "old_string": "one", "new_string": "1"}],
                                   ["write_file", {"path": "n.txt", "content": "n"}], ["run_command", {"command": "touch made.txt" if os.name != "nt" else "copy NUL made.txt"}]])],
              mode="ask", approve=approve)
    out = result(list(s.ask("go")))["output"]
    assert [a[:3] for a in asked] == [("fixer", "s0", "edit_file"), ("fixer", "s0", "write_file"), ("fixer", "s0", "run_command")]
    assert "declined" in out and (project / "a.txt").read_text() == "one\ntwo\n" and (project / "n.txt").exists()


def test_always_and_a_changed_mode_count_for_it_too(project):
    asked = []
    s = start(project, [("fixer", [["write_file", {"path": "1.txt", "content": "n"}], ["write_file", {"path": "2.txt", "content": "n"}]])],
              mode="ask", approve=lambda a: asked.append(a) or "always")
    list(s.ask("go"))
    assert len(asked) == 1 and "edit" in s.workspace.always

    def to_plan(action):
        s2.workspace.mode = "plan"  # the user switches while it works
        return "yes"

    s2 = start(project, [("fixer", [["write_file", {"path": "3.txt", "content": "n"}], ["write_file", {"path": "4.txt", "content": "n"}]])],
               mode="ask", approve=to_plan)
    list(s2.ask("go"))
    assert (project / "3.txt").exists() and not (project / "4.txt").exists()


def test_plan_mode_and_read_only_runs_hold(project):
    calls = [["write_file", {"path": "n.txt", "content": "n"}], ["run_command", {"command": "touch m.txt"}]]
    list(start(project, [("fixer", calls)], mode="plan").ask("go"))
    s = start(project, [("fixer", calls)], confined=True)
    list(s.ask("go"))
    assert "You are the fixer" not in s._llm.systems[0]
    assert not (project / "n.txt").exists() and not (project / "m.txt").exists()


def test_it_keeps_to_the_commands_its_file_names(project):
    s = start(project, [("tester", [["run_command", {"command": "echo tested"}], ["run_command", {"command": "echo tested && touch x.txt"}]])])
    out = result(list(s.ask("go")))["output"]
    assert "exit code 0" in out and "may only run" in out and not (project / "x.txt").exists()


def test_it_leaves_no_command_running_and_does_not_move(project):
    s = start(project, [("fixer", [["run_command", {"command": "sleep 5", "background": True}], ["run_command", {"command": "cd .."}]])])
    out = result(list(s.ask("go")))["output"]
    assert out.count("Error:") == 2 and not s.workspace.jobs and s.workspace.root == project.resolve()


def test_stop_ends_a_command_it_runs(project):
    s = start(project, [("fixer", [["write_file", {"path": "n.txt", "content": "n\n"}],
                                   ["run_command", {"command": f'"{sys.executable}" -c "import time; time.sleep(30)"'}]])])
    events, began = [], time.monotonic()

    def stop():
        while len(s.workspace._running) < 2 and time.monotonic() - began < 15:
            time.sleep(0.02)
        s.workspace.cancel()

    threading.Thread(target=stop, daemon=True).start()
    steps = s.ask("go")
    for e in steps:
        events.append(e)
        if s.workspace.stopped:  # the app stops listening at once
            break
    steps.close()
    assert time.monotonic() - began < 15
    step = next(m for m in s.history if isinstance(m, ToolMessage))
    assert step.content == "Interrupted by the user before this finished. [changed: n.txt +1 -0]"
    assert [e["output"] for e in s.left_by_helpers()] == [step.content] and s.left_by_helpers()[0]["id"] == "s0"
    s.undo()
    assert not (project / "n.txt").exists()


def test_a_name_nobody_has(project, monkeypatch):
    s = start(project, [("nobody", [])])
    out = result(list(s.ask("go")))["output"]
    assert out.startswith("Error:") and "fixer" in out and "reader" in out
    for f in (project / ".vesper" / "agents").iterdir():
        f.unlink()
    s = start(project, [("search", [["glob", {"pattern": "*.txt"}]])])  # a small model fills in anything: without agents that is a plain helper
    assert "a.txt" in result(list(s.ask("go")))["output"]


def test_the_agents_are_a_part_of_the_context_numbers(project):
    from vesper.coder import context_items, fixed_sizes
    from vesper.prompts import agent_system_prompt

    ws = Workspace(project)
    sizes, whole = fixed_sizes(ws), agent_system_prompt(ws.root)
    assert sizes["agents"] == len(agents.prompt(ws.root)) > 0 and "- fixer (can change files): The fixer" in whole
    assert sum(v for k, v in sizes.items() if k not in ("tools", "mcp_tools")) == len(whole)
    assert [i["name"] for i in context_items(ws)["agents"]] == ["fixer", "reader", "tester"]
    assert fixed_sizes(Workspace(project, confined=True))["agents"] == 0 and context_items(Workspace(project, confined=True))["agents"] == []


def test_a_switched_off_agent_leaves_the_running_chat(project):
    s = start(project, [])
    list(s.ask("hi"))
    first = s._agent
    agents.switch("fixer", False)
    list(s.ask("hi"))
    assert s._agent is not first


# ---------------------------------------------------------------- what the user sees
def test_each_step_names_the_call_it_belongs_to(project):
    seen = []
    s = start(project, [("reader", [["glob", {"pattern": "*.txt"}]]), ("reader", [["read_file", {"path": "b.txt"}]])],
              on_helper=lambda line, call: seen.append((call, line.partition(": ")[2])))
    list(s.ask("go"))
    assert ("s0", "glob *.txt") in seen and ("s1", "read_file b.txt") in seen


def test_typing_an_at_sign_offers_the_agents(project):
    from vesper import attachments as att

    ws = Workspace(project)
    first = att.suggest(ws, "fix")[0]
    assert first == {"path": "fixer", "folder": False, "mention": "@fixer", "at": "The fixer", "agent": True}
    assert [h["path"] for h in att.suggest(ws, "")[:3]] == ["fixer", "reader", "tester"]
    assert not any(h.get("agent") for h in att.suggest(ws, "a.txt"))
    assert not any(h.get("agent") for h in att.suggest(Workspace(project, confined=True), "fix"))
    (project / "m.py").write_text("def fixer():\n    pass\n", encoding="utf-8")
    assert att.mentions(ws, "ask @fixer to do it").blocks == []  # the agent is meant, not the function
    (project / "fixer").mkdir()
    assert att.named_paths(ws, "ask @fixer to look at @a.txt") == ["a.txt"]
    assert att.named_paths(ws, 'look at @fixer/ and @"fixer"') == ["fixer/", "fixer"]


def test_the_terminal_says_who_asks_and_what_changed(project, capsys):
    from vesper import ui

    assert "fixer: do it" in ui.tool_start_line("subagent", {"task": "do it", "agent": "fixer"}).plain
    out = "[changed: a.txt +2 -1, b.txt +0 -4]\n\nDone.\n\n(helper 1: 3 steps.)"
    assert ui.summarize_output("subagent", out, True).plain == "changed 2 files in 3 steps"
    assert ui.asks({"agent": "fixer"}, "Edit a.txt") == "fixer: Edit a.txt" and ui.asks({}, "Edit a.txt") == "Edit a.txt"


def test_the_terminals_list_of_agents(project, capsys, monkeypatch):
    from vesper import tui

    monkeypatch.setenv("VESPER_FAKE_LLM", "1")
    app = tui.App(project, "yolo", {}, None)
    app.build()
    app.command("/agents")
    out = " ".join(capsys.readouterr().out.split())
    assert "fixer" in out and "The reader" in out and "only: echo tested" in out
    app.command("/agents off fixer")
    assert agents.named(project, "fixer") is None
    app.command("/agents on fixer")
    assert agents.named(project, "fixer")
    app.command("/agents off nobody")
    assert "no agent called nobody" in " ".join(capsys.readouterr().out.split())


def test_the_apps_page_of_agents(make_client, project, monkeypatch):
    monkeypatch.setattr("vesper.providers.HOME", project.parent / ".vesper")
    client = make_client()
    url = "/api/agents"
    listed = client.get(url, params={"folder": str(project)}).json()
    assert [a["name"] for a in listed["agents"]] == ["fixer", "reader", "tester"] and listed["folder"] == str(project)
    fixer = listed["agents"][0]
    assert fixer["on"] and fixer["changes"] and "You are the fixer." in fixer["text"]

    def post(**body):
        return client.post(url, json={"folder": str(project), **body})

    assert not post(action="switch", name="fixer", on=False).json()["agents"][0]["on"]
    assert post(action="switch", name="nobody", on=False).status_code == 400
    made = post(action="create", name="Doc Writer", description="Writes docs", body="Write.", can="edit", scope="user")
    assert "doc-writer" in [a["name"] for a in made.json()["agents"]]
    assert post(action="create", name="Doc Writer", description="x", body="y", can="edit", scope="user").status_code == 400
    text = fixer["text"].replace("The fixer", "Mends things")
    assert post(action="save", name="fixer", text=text).json()["agents"][0]["description"] == "Mends things"
    for bad in ("no front matter", "---\nname: other\n---\nx", ""):  # it would vanish from the list
        assert post(action="save", name="fixer", text=bad).status_code == 400
    assert "Mends things" in (project / ".vesper" / "agents" / "fixer.md").read_text(encoding="utf-8")
    assert post(action="explode", name="fixer").status_code == 400 and client.post(url, json=[1]).status_code == 400


def test_a_plugins_agent_cannot_be_edited(make_client, project, monkeypatch, tmp_path):
    folder = tmp_path / "pack" / "agents"
    folder.mkdir(parents=True)
    (folder / "x.md").write_text("---\nname: x\ndescription: d\n---\nb", encoding="utf-8")
    monkeypatch.setattr(plugins, "active", lambda: [{"name": "pack", "root": str(folder.parent), "manifest": {}}])
    r = make_client().post("/api/agents", json={"folder": str(project), "action": "save", "name": "pack:x", "text": "---\nname: x\ndescription: d\n---\nc"})
    assert r.status_code == 400 and (folder / "x.md").read_text(encoding="utf-8").endswith("b")


def test_the_editor_hangs_the_question_on_the_agents_step():
    from vesper.acp import AcpSession

    sent = []

    class Conn:
        def request(self, method, params, cancel=None):
            sent.append(params)
            return {"outcome": {"outcome": "selected", "optionId": "yes"}}

    acp = AcpSession.__new__(AcpSession)
    acp.cancelled, acp.conn, acp.open_tools = threading.Event(), Conn(), {"s1": "subagent", "m1": "edit_file"}
    acp.session = type("S", (), {"id": "x"})()
    assert acp.approve({"tool": "edit_file", "path": "a.txt", "diff": "-a\n+b", "agent": "fixer", "call": "s1"}) == "yes"
    call = sent[0]["toolCall"]
    assert call["toolCallId"] == "s1" and call["title"].startswith("fixer: ") and "+b" in call["content"][0]["content"]["text"]


def test_a_stopped_agent_does_not_wake_up_in_the_next_message(project):
    held, go = threading.Event(), threading.Event()

    class Slow(Model):
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            system = next((m.content for m in messages if isinstance(m, SystemMessage)), "")
            if "You are a helper" in system:
                held.set()
                go.wait(10)  # the provider answers late
            return super()._generate(messages, stop, run_manager, **kwargs)

    ws = Workspace(project, mode="yolo")
    s = Session(Slow(asks=[("fixer", [["write_file", {"path": "late.txt", "content": "x"}]])], systems=[], offered={}), ws)
    done = threading.Thread(target=lambda: subagents.run(s, json.dumps([["write_file", {"path": "late.txt", "content": "x"}]]), 1,
                                                         agents.named(project, "fixer"), "s0"), daemon=True)
    done.start()
    assert held.wait(10)
    ws.cancel()
    ws.stopped = False  # the next message begins
    go.set()
    done.join(10)
    assert not done.is_alive() and not (project / "late.txt").exists()
    assert not ws._running


def test_stop_waits_for_what_an_agent_is_changing(project):
    """Two helpers: the one that thinks returns first, the other one's command is still being looked at."""
    s = start(project, [("fixer", [["write_file", {"path": f"f{i}.txt", "content": "x\n"}] for i in range(40)]),
                        ("reader", [["glob", {"pattern": f"*{i}"}] for i in range(40)])])
    write = s.workspace.on_change

    def slow(path, before):
        write(path, before)
        if path.name == "f5.txt":  # Stop while this file is about to be written
            threading.Thread(target=s.workspace.cancel, daemon=True).start()
            time.sleep(0.7)

    s.workspace.on_change = slow
    steps = s.ask("go")
    for _ in steps:
        if s.workspace.stopped:
            break
    steps.close()
    made = sorted(p.name for p in project.glob("f*.txt"))
    step = next(m for m in s.history if isinstance(m, ToolMessage) and m.tool_call_id == "s0")
    assert made and sorted(re.findall(r"(f\d+\.txt) \+1", step.content)) == made
    from vesper.coder import transcript

    shown = [p for t in transcript(s.history) if t["role"] == "assistant" for p in t["parts"] if p.get("id") == "s0"]
    assert shown[0]["ok"] is False
    s.undo()
    assert not list(project.glob("f*.txt"))


def test_an_open_question_in_one_chat_leaves_other_chats_alone(project, monkeypatch):
    ask, answer = threading.Event(), threading.Event()

    def approve(action):
        ask.set()
        answer.wait(10)
        return "no"

    calls = [["write_file", {"path": "q.txt", "content": "x"}]]
    first = start(project, [("fixer", calls)] * 5, mode="ask", approve=approve)
    busy = threading.Thread(target=lambda: list(first.ask("go")), daemon=True)
    busy.start()
    assert ask.wait(10)
    began = time.monotonic()
    other = start(project, [("", [["glob", {"pattern": "*.txt"}]])])
    assert "a.txt" in result(list(other.ask("go")))["output"] and time.monotonic() - began < 5
    first.workspace.cancel()
    answer.set()
    busy.join(10)
    assert not busy.is_alive()


def test_a_turn_dropped_without_stop_ends_its_helpers(project):
    """The front end goes away (a closed window, Ctrl+C in a headless run) and nobody calls cancel()."""
    s = start(project, [("fixer", [["write_file", {"path": "n.txt", "content": "n\n"}],
                                   ["run_command", {"command": f'"{sys.executable}" -c "import time; time.sleep(30)"'}]]),
                        ("reader", [["glob", {"pattern": "*.txt"}]])])
    steps, began = s.ask("go"), time.monotonic()
    for event, _data in steps:
        if event == "tool_end":  # the reader is done, the fixer still works
            break
    while not (project / "n.txt").exists() and time.monotonic() - began < 10:
        time.sleep(0.02)
    time.sleep(0.5)
    steps.close()
    assert time.monotonic() - began < 15 and not s.workspace._running
    step = next(m for m in s.history if isinstance(m, ToolMessage) and m.tool_call_id == "s0")
    assert "[changed: n.txt" in step.content


def test_two_agents_never_ask_at_the_same_time(project):
    open_now, most, asked = [], [0], []

    def approve(action):
        open_now.append(1)
        most[0] = max(most[0], len(open_now))
        asked.append(action["host"])
        time.sleep(0.2)
        open_now.pop()
        if len(asked) == 1:
            s.workspace.cancel()  # Ctrl+C at the first question: the second one is never shown
        return "no"

    for name in ("web1", "web2"):
        (project / ".vesper" / "agents" / f"{name}.md").write_text(f"---\nname: {name}\ndescription: d\ntools: WebFetch\n---\nx\n", encoding="utf-8")
    s = start(project, [("web1", [["web_fetch", {"url": "https://one.test/"}]]), ("web2", [["web_fetch", {"url": "https://two.test/"}]])],
              mode="ask", approve=approve)
    list(s.ask("go"))
    assert most[0] == 1 and len(asked) == 1


def test_an_always_answer_counts_for_the_agent_that_waited_to_ask(project):
    asked = []

    def approve(action):
        asked.append(action["host"])
        time.sleep(0.3)
        return "always"

    for name in ("web1", "web2"):
        (project / ".vesper" / "agents" / f"{name}.md").write_text(f"---\nname: {name}\ndescription: d\ntools: WebFetch\n---\nx\n", encoding="utf-8")
    page = [["web_fetch", {"url": "http://localhost:9/"}]]
    s = start(project, [("web1", page), ("web2", page)], mode="ask", approve=approve)
    list(s.ask("go"))
    assert len(asked) == 1


def test_the_terminal_leaves_no_agent_waiting_for_an_answer_after_ctrl_c():
    """Two questions were on their way when Ctrl+C came: nobody draws the second one, so nobody answers it."""
    from vesper import tui

    app = tui.App.__new__(tui.App)
    app._stop, app._events, got = threading.Event(), queue.Queue(), []
    asks = threading.Thread(target=lambda: got.append(app._approve_from_tool({"kind": "web", "host": "one.test"})), daemon=True)
    asks.start()
    app._events.get(timeout=5)
    app._stop.set()
    asks.join(5)
    assert got and got[0] in ("", "no")
