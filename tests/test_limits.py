"""Limits for runs nobody watches, and stopping an agent that goes in circles. Offline."""
import json
import time

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage

from vesper import coder, tui
from vesper import providers as prov
from vesper.coder import Limits, Session
from vesper.workspace import Workspace


class Model(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def model(*replies):
    return Model(messages=iter(replies), disable_streaming=True)


def step(n, name="run_command", **args):
    args = args or {"command": f"echo {n}"}
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": f"c{n}"}],
                     usage_metadata={"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100})


def run(tmp_path, llm, limits=None, **kw):
    session = Session(llm, Workspace(tmp_path, mode="yolo"), None, **kw)
    session.limits = limits
    events = list(session.ask("go"))
    return session, events, [d["text"] for e, d in events if e == "notice" and d.get("limit")]


def test_max_turns_stops_between_steps_and_keeps_the_work(tmp_path):
    session, events, why = run(tmp_path, model(*(step(n) for n in range(9))), Limits(turns=3))
    assert sum(e == "tool_end" for e, _ in events) == 3 and len(why) == 1 and "3" in why[0]
    assert events[-1][0] == "done" and any(e == "usage" for e, _ in events)
    assert isinstance(session.history[-1], AIMessage) and not session.history[-1].tool_calls  # the next message can follow
    assert session.history[-1].content == why[0]  # told once, not "stopped" twice


def test_an_answer_stopped_before_its_first_word_still_says_so(tmp_path):
    """Nothing was saved for it, so the question stood alone after a reload."""
    class Quiet(Model):
        def _stream(self, *a, **k):
            session.workspace.cancel()
            yield from super()._stream(*a, **k)

    session = Session(Quiet(messages=iter([AIMessage("too late")])), Workspace(tmp_path, mode="yolo"), None)
    list(session.ask("go"))
    assert [m.content for m in session.history] == ["go", "[stopped]"]


def test_an_answer_that_fits_is_not_cut(tmp_path):
    _, events, why = run(tmp_path, model(step(1), AIMessage("Done.")), Limits(turns=2))
    assert why == [] and ("token", {"text": "Done."}) in events


def test_max_cost(tmp_path, monkeypatch):
    monkeypatch.setattr(prov, "known_price", lambda p, m: {"input": 10.0, "output": 0.0})  # one cent per step
    _, events, why = run(tmp_path, model(*(step(n) for n in range(9))), Limits(cost=0.025), provider="openai", model="x")
    assert sum(e == "tool_end" for e, _ in events) == 3 and "$0.0" in why[0]


def test_a_model_without_a_price_stops_a_run_with_a_cost_limit(tmp_path, monkeypatch):
    """Automatic switching can end on one; the money spent is then unknown."""
    monkeypatch.setattr(prov, "known_price", lambda p, m: None)
    _, events, why = run(tmp_path, model(step(1), step(2)), Limits(cost=1), provider="openai", model="x")
    assert sum(e == "tool_end" for e, _ in events) == 1 and "price" in why[0]


def test_max_time_ends_a_running_command(tmp_path):
    began = time.monotonic()
    import sys
    slow = f'"{sys.executable}" -c "import time; time.sleep(30)"'
    _, events, why = run(tmp_path, model(step(1, command=slow), step(2)), Limits(seconds=1))
    assert time.monotonic() - began < 15 and "1 s" in why[0]


def test_going_in_circles_is_pointed_out_then_stopped(tmp_path):
    _, events, why = run(tmp_path, model(*(step(n, command="echo same") for n in range(30)), AIMessage("x")))
    outs = [d["output"] for e, d in events if e == "tool_end"]
    assert "same call" not in outs[1] and "same call" in outs[2]
    assert len(outs) == 8 and "circles" in why[0]


def test_two_calls_in_turn_are_circles_too(tmp_path):
    _, events, why = run(tmp_path, model(*(step(n, command=f"echo {n % 2}") for n in range(40)), AIMessage("x")))
    assert sum(e == "tool_end" for e, _ in events) == 12 and why


def test_the_same_call_with_new_results_is_work(tmp_path):
    (tmp_path / "n.py").write_text("p=__import__('pathlib').Path('n.txt'); n=len(p.read_text()) if p.exists() else 0; p.write_text('x'*(n+1)); print(n)")
    import sys
    _, events, why = run(tmp_path, model(*(step(n, command=f'"{sys.executable}" n.py') for n in range(10)), AIMessage("done")))
    assert why == [] and not any("same call" in d.get("output", "") for e, d in events if e == "tool_end")


def test_waiting_for_a_background_command_is_not_stopped(tmp_path):
    ws = Workspace(tmp_path, mode="yolo")
    for _ in range(20):
        ws.note_call("command_output", (1,), "(no new output)")
    assert not ws.in_circles()


# ---------------------------------------------------------------- the command line
@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.setattr(tui, "open_store", lambda: None)
    monkeypatch.setattr(tui, "read_piped", lambda has: "")
    monkeypatch.setattr(tui, "load_config", lambda: {"provider": "ollama", "model": "m"})
    monkeypatch.setattr(tui, "provider_ready", lambda p: True)
    monkeypatch.setattr(tui, "make_llm", lambda cfg: model(*(step(n) for n in range(9))))
    monkeypatch.setattr(tui, "make_switcher", lambda cfg: None)
    return lambda *a: tui.main(["-C", str(tmp_path), "--mode", "yolo", *a])


def test_a_limited_run_exits_with_3(cli, capsys):
    assert cli("--json", "--max-turns", "2", "go") == 3
    last = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert last["type"] == "result" and last["ok"] is False and "2" in last["error"] and last["usage"]["tools"] == 2
    assert cli("--max-turns", "2", "go") == 3
    assert "2" in capsys.readouterr().err


@pytest.mark.parametrize("bad", [("--max-turns", "0"), ("--max-time", "soon"), ("--max-cost", "-1"), ("--max-cost", "nan")])
def test_bad_limits_are_refused(cli, bad):
    with pytest.raises(SystemExit) as stop:
        cli(*bad, "go")
    assert stop.value.code == 2


def test_limits_need_a_question_and_a_price(cli, monkeypatch, capsys):
    assert cli("--max-turns", "3") == 2 and "question" in capsys.readouterr().err
    monkeypatch.setattr(prov, "known_price", lambda p, m: None)
    assert cli("--max-cost", "1", "go") == 2 and "price" in capsys.readouterr().err


def test_times_are_read():
    assert [tui.duration(t) for t in ("90", "90s", "10m", "1.5h")] == [90, 90, 600, 5400]


def test_a_silent_model_does_not_keep_a_limited_run_open(tmp_path):
    """The process must end by itself; nobody is there to stop it."""
    import subprocess
    import sys
    code = f"""
import time
from vesper import tui
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
class Silent(GenericFakeChatModel):
    def bind_tools(self, tools, **kw): return self
    def _generate(self, *a, **k): time.sleep(60)
tui.GRACE_S = 1
tui.open_store = lambda: None
tui.read_piped = lambda has: ""
tui.load_config = lambda: {{"provider": "ollama", "model": "m"}}
tui.provider_ready = lambda p: True
tui.make_llm = lambda cfg: Silent(messages=iter([]), disable_streaming=True)
tui.make_switcher = lambda cfg: None
raise SystemExit(tui.main(["-C", {str(tmp_path)!r}, "--json", "--max-time", "1", "go"]))
"""
    began = time.monotonic()
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=50)
    assert done.returncode == 3 and time.monotonic() - began < 30, done.stderr
    last = json.loads(done.stdout.splitlines()[-1])
    assert last["type"] == "result" and last["ok"] is False and "time limit" in last["error"]
