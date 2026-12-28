"""What a tool tells the app while it runs names the call it belongs to: one reply may hold two calls of the same tool."""

import sys

from langchain_core.messages import AIMessage
from test_reopen import Scripted

from vesper.coder import Session
from vesper.store import Store
from vesper.workspace import Workspace


def reply(*calls):
    return AIMessage(content="", tool_calls=[{"name": n, "args": a, "id": i, "type": "tool_call"} for i, n, a in calls])


def session(tmp_path, *messages):
    return Session(llm=Scripted(messages=iter([*messages, AIMessage(content="Done.")]), disable_streaming=True), store=Store(tmp_path / "v.db"), workspace=Workspace(tmp_path))


def test_two_edits_in_one_reply_each_ask_for_their_own_call(tmp_path):
    (tmp_path / "a.py").write_text("one = 1\ntwo = 2\n")
    s = session(tmp_path, reply(("e1", "edit_file", {"path": "a.py", "old_string": "one = 1", "new_string": "one = 11"}),
                                ("e2", "edit_file", {"path": "a.py", "old_string": "two = 2", "new_string": "two = 22"})))
    asked = []
    s.workspace.approve = lambda action: asked.append((action["step"], action["diff"])) or "yes"
    list(s.ask("go"))
    assert sorted(step for step, _ in asked) == ["e1", "e2"]
    assert all(("+one = 11" in diff) == (step == "e1") for step, diff in asked)


def test_output_and_unasked_steps_name_their_call(tmp_path):
    s = session(tmp_path, reply(("r1", "run_command", {"command": f'"{sys.executable}" -c "print(1111)"'}),
                                ("r2", "run_command", {"command": f'"{sys.executable}" -c "print(2222)"'})))
    s.workspace.mode = "yolo"
    lines, unasked = [], []
    s.workspace.on_output = lambda line: lines.append((s.workspace.step, line))
    s.workspace.on_auto = lambda action: unasked.append((action["step"], action["command"]))
    list(s.ask("go"))
    assert ("r1", "1111") in lines and ("r2", "2222") in lines
    assert {step: "1111" in command for step, command in unasked} == {"r1": True, "r2": False}
