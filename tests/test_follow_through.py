"""Small models that say what they will do and stop, or escape newlines twice in an edit."""

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from vesper.coder import ANNOUNCED, Session, transcript
from vesper.store import Store
from vesper.workspace import Workspace


class ToolFake(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def call(name, call_id, **args):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": call_id}])


def run(tmp_path, *replies, text="add a flag"):
    proj = tmp_path / "proj"
    proj.mkdir(exist_ok=True)
    (proj / "greet.py").write_text('def greeting(name):\n    return f"Hello, {name}!"\n')
    s = Session(ToolFake(disable_streaming=True, messages=iter(replies)), Workspace(proj, mode="yolo"),
                Store(tmp_path / "db" / "v.db"))
    events = list(s.ask(text))
    return proj, events


def test_an_announced_step_is_sent_back_once_and_then_taken(tmp_path):
    proj, events = run(
        tmp_path,
        AIMessage("We need a --shout flag. Let's start by adding it to greet.py."),
        call("edit_file", "e1", path="greet.py", old_string="Hello", new_string="Hi"),
        AIMessage("I'll also add a test."),  # second announcement in the same turn: no second nudge
    )
    assert "Hi, {name}" in (proj / "greet.py").read_text()
    # A row of its own, so the text after it does not run on from the text before; the same after a reload.
    rows = [d["output"] for k, d in events if k == "tool_end" and d["name"] == "run_check"]
    assert len(rows) == 1 and "asked it to go on" in rows[0]
    kinds = [k if k != "tool_end" else d["name"] for k, d in events if k in ("token", "tool_end")]
    assert kinds == ["token", "run_check", "edit_file", "token"]
    store = Store(tmp_path / "db" / "v.db")
    parts = transcript(store.load_messages(store.list_sessions(1)[0]["id"]))[-1]["parts"]
    store.close()
    assert [(p["output"], p["ok"]) for p in parts if p.get("name") == "run_check"] == [(rows[0], True)]


def test_a_finished_answer_or_a_question_is_left_alone():
    for done in ("The flag is added and the tests pass.", "Let me know if you want more.",
                 "Should I also add a test?", "I'll explain once you share the log, if you want."):
        assert not ANNOUNCED.search(done) or done.endswith("?"), done
    assert ANNOUNCED.search("First, I'll edit greet.py to add the flag.")


def test_edit_with_newlines_escaped_twice_still_applies(tmp_path):
    proj, _ = run(
        tmp_path,
        call("edit_file", "e1", path="greet.py",
             old_string='def greeting(name):\\n    return f\\"Hello, {name}!\\"',
             new_string='def greeting(name, shout=False):\\n    text = f\\"Hello, {name}!\\"\\n    return text.upper() if shout else text'),
        AIMessage("Done."),
    )
    assert (proj / "greet.py").read_text() == (
        'def greeting(name, shout=False):\n    text = f"Hello, {name}!"\n    return text.upper() if shout else text\n')
