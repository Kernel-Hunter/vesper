"""What the model is sent stays the same from call to call, so prompt caches keep hitting.

A long conversation clears older tool output in one batch instead of trimming a little more on
every call or summarizing it, and the saved conversation keeps every output.
"""

from langchain_core.language_models.fake_chat_models import FakeListChatModel, GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage

from vesper.coder import CLEARED, Session
from vesper.store import Store
from vesper.workspace import Workspace


class Recorder(GenericFakeChatModel):
    calls: list = []

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        self.calls.append([m.model_dump_json() for m in messages])
        return super()._generate(messages, *args, **kwargs)


class Summarizer(FakeListChatModel):
    used: int = 0

    def _stream(self, *args, **kwargs):
        self.used += 1
        yield from super()._stream(*args, **kwargs)


def replies(turns):
    for t in range(turns):
        yield AIMessage("", tool_calls=[{"name": "read_file", "args": {"path": f"f{t}.txt"}, "id": f"r{t}"}])
        yield AIMessage(f"Read file {t}.")


def run(tmp_path, turns, context_tokens):
    proj = tmp_path / "proj"
    proj.mkdir()
    for t in range(turns):
        (proj / f"f{t}.txt").write_text(f"line {t} of the test file\n" * 300)
    model = Recorder(disable_streaming=True, messages=replies(turns), calls=[])
    s = Session(model, Workspace(proj, mode="yolo"), Store(tmp_path / "db" / "v.db"), context_tokens=context_tokens)
    s.small_llm = Summarizer(responses=["Summary."] * 50)
    for t in range(turns):
        list(s.ask(f"read f{t}.txt"))
    agent_calls = [c for c in model.calls if "You are Vesper" in c[0]]
    breaks = sum(1 for a, b in zip(agent_calls, agent_calls[1:]) if b[:len(a)] != a)
    return s, agent_calls, breaks


def test_a_short_conversation_only_ever_appends(tmp_path):
    _, calls, breaks = run(tmp_path, 6, 200_000)
    assert breaks == 0
    assert len({c[0] for c in calls}) == 1  # the system prompt never changes


def test_a_long_one_clears_old_output_in_batches_and_never_summarizes(tmp_path):
    s, calls, breaks = run(tmp_path, 20, 16_384)
    assert s.small_llm.used == 0          # clearing was enough: no summary call
    assert 0 < breaks <= 10               # once every few turns, not on every call
    sent = calls[-1]
    assert any(CLEARED in m for m in sent)
    # The saved conversation still has every output word for word.
    outputs = [m for m in s.history if isinstance(m, ToolMessage)]
    assert len(outputs) == 20 and all("line" in m.content for m in outputs)
