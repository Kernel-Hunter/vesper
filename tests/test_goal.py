"""/goal: the agent works on until a second look at the project says the goal is reached. Offline."""
import pytest
from langchain_core.messages import AIMessage, HumanMessage

from tests.test_review import ToolFake, call
from tests.test_telegram import bot, cfg_home, finish_turn, message  # noqa: F401
from vesper import subagents
from vesper.coder import Session
from vesper.workspace import Workspace


def start(tmp_path, monkeypatch, replies, verdicts, mode="yolo", question="/goal a.txt says hi"):
    asked = []
    left = iter(verdicts)
    monkeypatch.setattr(subagents, "run", lambda session, task, number: asked.append(task) or next(left))
    s = Session(ToolFake(disable_streaming=True, messages=iter(replies)), Workspace(tmp_path, mode=mode), None)
    events = list(s.ask(question))
    return s, asked, [d for k, d in events if k == "notice"], events


def test_it_goes_on_until_the_goal_is_reached(tmp_path, monkeypatch):
    s, asked, notes, _ = start(tmp_path, monkeypatch, [
        AIMessage("I looked."), call("write_file", "w1", path="a.txt", content="hi\n"), AIMessage("Written."),
    ], ["NOT YET: a.txt does not exist", "REACHED: a.txt says hi\n\n(helper 0: 3 steps.)"])
    assert (tmp_path / "a.txt").read_text() == "hi\n" and s.history[-1].content == "Written."
    assert len(asked) == 2 and "a.txt says hi" in asked[0] and "Written." in asked[1] and "+hi" in asked[1]
    assert any("a.txt does not exist" in str(m.content) for m in s.history if isinstance(m, HumanMessage))
    assert notes[-1]["text"] == "Goal reached. a.txt says hi" and not notes[-1].get("limit")


def test_the_model_sees_the_goal_and_the_next_message_has_none(tmp_path, monkeypatch):
    s, asked, _, _ = start(tmp_path, monkeypatch, [AIMessage("ok"), AIMessage("later")], ["REACHED"])
    first = s.history[0].content
    assert "a.txt says hi" in first and not first.startswith("/goal")
    list(s.ask("and now?"))
    assert len(asked) == 1


@pytest.mark.parametrize("verdicts,word,replies", [
    (["IMPOSSIBLE: there is no network here"], "no network", 1), (["Error: the model failed"], "could not be checked", 1),
    (["NOT YET: x"] * 9, "without a step", 9), ([""], "could not be checked", 1),
])
def test_it_stops_when_going_on_makes_no_sense(tmp_path, monkeypatch, verdicts, word, replies):
    _, asked, notes, _ = start(tmp_path, monkeypatch, [AIMessage("I am done.") for _ in range(replies)], verdicts)
    assert word in notes[-1]["text"] and notes[-1]["limit"] is True and len(asked) <= 3


def test_there_is_a_last_round(tmp_path, monkeypatch):
    from vesper import coder
    monkeypatch.setattr(coder, "GOAL_ROUNDS", 3)
    replies = [m for i in range(9) for m in (call("write_file", f"w{i}", path="a.txt", content=str(i)), AIMessage("Done."))]
    _, asked, notes, _ = start(tmp_path, monkeypatch, replies, [f"NOT YET: {i}" for i in range(9)])
    assert len(asked) == 4 and "3 more tries" in notes[-1]["text"] and notes[-1]["limit"] is True


def test_plan_mode_has_no_judge_and_an_empty_goal_is_explained(tmp_path, monkeypatch):
    _, asked, notes, _ = start(tmp_path, monkeypatch, [], [], mode="plan")
    assert not asked and "Plan mode" in notes[0]["text"] and notes[0]["limit"]
    _, asked, notes, events = start(tmp_path, monkeypatch, [], [], question="/goal  ")
    assert not asked and "/goal" in notes[0]["text"] and events[-1][0] == "done"


def test_a_long_goal_has_room_for_many_steps(tmp_path, monkeypatch):
    replies = [*(call("write_file", f"w{i}", path="a.txt", content=str(i)) for i in range(150)), AIMessage("Done.")]
    s, _, notes, _ = start(tmp_path, monkeypatch, replies, ["REACHED"])
    assert s.history[-1].content == "Done."


def test_the_word_must_be_the_command(tmp_path, monkeypatch):
    s, asked, _, _ = start(tmp_path, monkeypatch, [AIMessage("ok")], [], question="/goals are good")
    assert not asked and s.history[0].content == "/goals are good"


def test_a_goal_from_telegram(bot, monkeypatch):  # noqa: F811
    asked = []
    monkeypatch.setattr(subagents, "run", lambda session, task, number: asked.append(task) or "REACHED: yes")
    bot.replies.append(AIMessage("ok"))
    bot.handle(message("/Goal@my_bot the sun shines"))
    finish_turn(bot)
    assert "the sun shines" in asked[0] and "Unknown command" not in "".join(bot.api.texts())


def test_a_goal_in_the_terminal(tmp_path, monkeypatch, capsys):
    from vesper import providers as prov
    from vesper import tui

    monkeypatch.setattr(prov, "HOME", tmp_path / "home")
    monkeypatch.setenv("VESPER_FAKE_LLM", "1")
    monkeypatch.setattr(subagents, "run", lambda session, task, number: "REACHED: it is so")
    app = tui.App(tmp_path, "yolo", {}, None)
    app.build()
    app.command("/goal the notes exist")
    assert "Goal reached. it is so" in capsys.readouterr().out
