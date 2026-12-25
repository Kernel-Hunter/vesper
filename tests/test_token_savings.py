"""Fewer tokens for the same answer: provider caches are asked for and kept, and what a chat no longer
needs is left out when doing so costs nothing. The saved conversation always keeps everything."""

import json
import time

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from test_cache_prefix import Recorder

from vesper import coder, providers
from vesper.coder import CLEARED, Session
from vesper.store import Store
from vesper.workspace import LEFT_OUT, Workspace

BIG = "x = 1  # a line of a long file\n" * 700  # about 21,000 characters


def usage(cached=0, tokens=9000):
    return {"input_tokens": tokens, "output_tokens": 10, "total_tokens": tokens + 10, "input_token_details": {"cache_read": cached}}


def work(n, cached):
    """One answer that writes a long file, reads another one and says so."""
    return [AIMessage("", tool_calls=[{"name": "write_file", "args": {"path": f"w{n}.py", "content": BIG}, "id": f"w{n}"}], usage_metadata=usage(cached)),
            AIMessage("", tool_calls=[{"name": "read_file", "args": {"path": "long.py"}, "id": f"r{n}"}], usage_metadata=usage(cached)),
            AIMessage(f"Done {n}.", usage_metadata=usage(cached))]


def chat(tmp_path, turns, cached=8000, provider="openai", model="gpt-6.1-terra", window=400_000):
    proj = tmp_path / "proj"
    proj.mkdir(exist_ok=True)
    (proj / "long.py").write_text(BIG)
    llm = Recorder(disable_streaming=True, messages=iter([m for n in range(turns) for m in work(n, cached)]), calls=[])
    s = Session(llm, Workspace(proj, mode="yolo"), Store(tmp_path / "db" / "v.db"), provider=provider, model=model, context_tokens=window)
    return s, llm


def ask(s, text):
    return list(s.ask(text))


def first_call_of(llm, turn):
    """What the first model call of that answer was sent (every answer here makes three)."""
    return [json.loads(m) for m in llm.calls[turn * 3]]


def outputs(sent):
    return {m["tool_call_id"]: m["content"] for m in sent if m["type"] == "tool"}


def contents(sent):
    return {c["id"]: c["args"]["content"] for m in sent if m["type"] == "ai" for c in m["tool_calls"] if c["name"] == "write_file"}


def test_nothing_changes_while_the_provider_still_has_the_chat_cached(tmp_path):
    s, llm = chat(tmp_path, 4)
    for n in range(4):
        ask(s, f"job {n}")
    for before, after in zip(llm.calls, llm.calls[1:]):
        assert after[:len(before)] == before


def test_after_a_pause_old_output_and_old_file_text_are_left_out(tmp_path):
    s, llm = chat(tmp_path, 4)
    for n in range(3):
        ask(s, f"job {n}")
    s._last_used -= 3 * 3600
    ask(s, "job 3")
    sent = first_call_of(llm, 3)
    assert outputs(sent)["r0"] == outputs(sent)["r1"] == CLEARED
    assert outputs(sent)["r2"].startswith("1\tx = 1")  # the latest answer's work stays
    texts = contents(sent)
    assert LEFT_OUT.fullmatch(texts["w0"]) and LEFT_OUT.fullmatch(texts["w1"]) and texts["w2"] == BIG
    assert "wrote" in outputs(sent)["w0"].lower() or len(outputs(sent)["w0"]) < 300  # its short result is still there
    # the saved chat keeps every word, and the rest of the answer only adds to what was sent
    assert [c["args"]["content"] for m in s.history if isinstance(m, AIMessage) for c in m.tool_calls if c["name"] == "write_file"] == [BIG] * 4
    assert all("x = 1" in m.content for m in s.history if isinstance(m, ToolMessage) and m.tool_call_id.startswith("r"))
    assert llm.calls[10][:len(llm.calls[9])] == llm.calls[9]


def test_a_provider_without_a_cache_never_gets_the_old_text_again(tmp_path):
    s, llm = chat(tmp_path, 3, cached=0, provider="groq", model="llama-3.3-70b-versatile")
    for n in range(3):
        ask(s, f"job {n}")
    assert outputs(first_call_of(llm, 2))["r0"] == CLEARED


@pytest.mark.parametrize("provider", ["ollama", "custom"])
def test_a_local_model_keeps_its_start(tmp_path, provider):
    # it reads the whole chat again when the start changes, which takes seconds and saves no money
    s, llm = chat(tmp_path, 3, cached=0, provider=provider, model="m")
    for n in range(3):
        ask(s, f"job {n}")
        s._last_used -= 3 * 3600
    assert CLEARED not in outputs(first_call_of(llm, 2)).values()


def test_another_model_has_nothing_cached(tmp_path):
    s, llm = chat(tmp_path, 4)
    for n in range(3):
        ask(s, f"job {n}")
    s.set_llm(llm, "openai", "gpt-6.3-astra")
    ask(s, "job 3")
    assert outputs(first_call_of(llm, 3))["r0"] == CLEARED


def test_a_small_chat_is_left_alone(tmp_path):
    s, llm = chat(tmp_path, 3)
    ask(s, "job 0")
    ask(s, "job 1")
    s.history = [m if not isinstance(m, ToolMessage) else m.model_copy(update={"content": "short"}) for m in s.history if not getattr(m, "tool_calls", None) or m.tool_calls[0]["name"] != "write_file"]
    s.history = [m for m in s.history if not isinstance(m, ToolMessage) or m.tool_call_id.startswith("r")]
    s._last_used -= 3 * 3600
    ask(s, "job 2")
    assert CLEARED not in outputs(first_call_of(llm, 2)).values()


def test_a_message_sent_while_it_worked_does_not_end_the_latest_answer(tmp_path):
    s, llm = chat(tmp_path, 3)
    ask(s, "job 0")
    ask(s, "job 1")
    at = max(i for i, m in enumerate(s.history) if isinstance(m, ToolMessage)) + 1
    s.history.insert(at, HumanMessage("also this", additional_kwargs={coder.STEER_KEY: ["also this"]}))
    s._last_used -= 3 * 3600
    ask(s, "job 2")
    assert outputs(first_call_of(llm, 2))["r1"].startswith("1\tx = 1")


def test_a_reopened_chat_knows_how_long_it_was_left(tmp_path):
    s, llm = chat(tmp_path, 3)
    ask(s, "job 0")
    again = Session(llm, s.workspace, s.store, session_id=s.id, provider="openai", model="gpt-6.1-terra", context_tokens=400_000)
    assert abs(again._last_used - time.time()) < 60
    s.store._db.execute("UPDATE events SET ts = ts - 90000")
    again = Session(llm, s.workspace, s.store, session_id=s.id, provider="openai", model="gpt-6.1-terra", context_tokens=400_000)
    assert again._cache_is_gone()


@pytest.mark.parametrize("provider, model, minutes, gone", [
    ("anthropic", "claude-sonnet-5-6", 4, False), ("anthropic", "claude-sonnet-5-6", 7, True),
    ("openrouter", "anthropic/claude-sonnet-5.6", 7, True), ("openrouter", "openai/gpt-6-luna", 7, False),
    ("openai", "gpt-6.1-terra", 45, False), ("openai", "gpt-6.1-terra", 75, True),
    ("deepseek", "deepseek-chat", 600, False), ("openrouter", "deepseek/deepseek-chat", 600, False), ("ollama", "m", 6000, False),
])
def test_how_long_a_cache_is_trusted(provider, model, minutes, gone):
    ttl = providers.cache_seconds(provider, model)
    assert (ttl is not None and minutes * 60 > ttl) is gone


def test_the_note_can_never_be_written_into_a_file(tmp_path):
    ws = Workspace(tmp_path, mode="yolo")
    (tmp_path / "a.py").write_text("a = 1\n")
    note = coder.left_out("x" * 900)
    assert LEFT_OUT.fullmatch(note)
    tools = {t.name: t for t in ws.tools()}
    assert tools["write_file"].invoke({"path": "a.py", "content": note}).startswith("Error:")
    assert tools["edit_file"].invoke({"path": "a.py", "old_string": "a = 1", "new_string": note}).startswith("Error:")
    assert (tmp_path / "a.py").read_text() == "a = 1\n"


def payloads():
    """The same old answer as each kind of provider stores it, with the client that sends it."""
    from langchain_anthropic import ChatAnthropic
    from langchain_openai import ChatOpenAI

    args = {"path": "w.py", "content": BIG}
    calls = [{"name": "write_file", "args": args, "id": "w0"}]
    yield ChatOpenAI(model="gpt-6.1-terra", api_key="k", use_responses_api=True), AIMessage(
        [{"type": "reasoning", "id": "rs_1", "summary": []},
         {"type": "function_call", "name": "write_file", "arguments": json.dumps(args), "call_id": "w0", "id": "fc_1"}],
        tool_calls=calls, response_metadata={"model_provider": "openai"})
    yield ChatOpenAI(model="m", api_key="k", base_url="https://openrouter.ai/api/v1"), AIMessage("", tool_calls=calls, additional_kwargs={
        "tool_calls": [{"id": "w0", "type": "function", "function": {"name": "write_file", "arguments": json.dumps(args)}}]})
    yield ChatAnthropic(model="claude-sonnet-5-6", api_key="k"), AIMessage(
        [{"type": "thinking", "thinking": "hm", "signature": "s"}, {"type": "tool_use", "id": "w0", "name": "write_file", "input": args}], tool_calls=calls)


@pytest.mark.parametrize("kind", range(3))
def test_old_file_text_is_gone_from_what_really_goes_out(kind):
    llm, answer = list(payloads())[kind]
    msgs = [HumanMessage("write it"), answer, ToolMessage("Wrote w.py", tool_call_id="w0", name="write_file"), HumanMessage("next")]
    full = json.dumps(llm._get_request_payload(msgs), default=str)
    slim = json.dumps(llm._get_request_payload([msgs[0], coder.without_file_text(answer, {"w0"}), *msgs[2:]]), default=str)
    assert "a line of a long file" in full and "a line of a long file" not in slim
    assert "w.py" in slim and "characters left out" in slim
    for kept in ("rs_1", "fc_1", "signature"):
        assert (kept in full) == (kept in slim)
    assert answer.tool_calls[0]["args"]["content"] == BIG  # the saved message is untouched


def test_a_huge_window_is_tidied_before_prices_double(tmp_path):
    s, _ = chat(tmp_path, 0, window=1_000_000)
    assert s._tidy_chars() <= coder.TIDY_TOKENS * coder.CHARS_PER_TOKEN < s._compact_chars()
    small, _ = chat(tmp_path, 0, window=128_000)
    assert small._tidy_chars() == small._compact_chars()


def settings_sent(tmp_path, monkeypatch, provider, model, fail=""):
    seen = []

    class Model(Recorder):
        def bind_tools(self, tools, **kwargs):
            return self.bind(**kwargs)

        def _generate(self, messages, *args, **kwargs):
            seen.append({k: v for k, v in kwargs.items() if k in ("prompt_cache_key", "extra_body")})
            if fail and seen[-1]:
                raise ValueError(fail)
            return super()._generate(messages, *args, **kwargs)

    s = Session(Model(disable_streaming=True, messages=iter([AIMessage("hi"), AIMessage("hi")]), calls=[]), Workspace(tmp_path, mode="yolo"),
                provider=provider, model=model)
    ask(s, "hello")
    ask(s, "again")
    return s, seen


def test_openai_gets_one_cache_key_per_chat(tmp_path, monkeypatch):
    s, seen = settings_sent(tmp_path, monkeypatch, "openai", "gpt-6.1-terra")
    assert seen == [{"prompt_cache_key": s.id}] * 2


def test_claude_through_openrouter_is_cached(tmp_path, monkeypatch):
    s, seen = settings_sent(tmp_path, monkeypatch, "openrouter", "anthropic/claude-sonnet-5.6")
    assert seen == [{"extra_body": {"session_id": s.id, "cache_control": {"type": "ephemeral"}}}] * 2


@pytest.mark.parametrize("provider, model, expected", [
    ("openrouter", "openai/gpt-6-luna", {"extra_body": {"session_id": "s"}}),
    ("openrouter", "~anthropic/claude-sonnet-latest", {"extra_body": {"session_id": "s", "cache_control": {"type": "ephemeral"}}}),
    ("groq", "llama", {}), ("ollama", "m", {}), ("anthropic", "claude-sonnet-5-6", {}), ("custom", "m", {}), ("", "", {}),
])
def test_other_providers_get_only_what_they_know(provider, model, expected):
    assert providers.cache_settings(provider, model, "s") == expected


def test_a_refused_cache_key_is_dropped_and_the_answer_goes_on(tmp_path, monkeypatch):
    s, seen = settings_sent(tmp_path, monkeypatch, "openai", "m", fail="Error code: 400 - Unknown parameter: 'prompt_cache_key'")
    assert seen == [{"prompt_cache_key": s.id}, {}, {}]
    assert [m.content for m in s.history if isinstance(m, AIMessage)] == ["hi", "hi"]


def test_cached_tokens_cost_their_own_price(tmp_path, monkeypatch):
    entry = providers._from_openrouter({"id": "openai/gpt-x", "pricing": {"prompt": "0.000002", "completion": "0.000008", "input_cache_read": "0.0000002"}})
    assert entry["cached"] == pytest.approx(0.2)
    price = {"input": 2.0, "output": 8.0, "cached": 0.2}
    assert providers.cost_of(price, 1_000_000, 0, 900_000) == pytest.approx(0.38)
    assert providers.cost_of({"input": 2.0, "output": 8.0}, 1_000_000, 100_000, 900_000) == pytest.approx(2.8)  # unknown: the full price
    monkeypatch.setattr(providers, "known_price", lambda p, m: price)
    s, _ = chat(tmp_path, 1)
    done = [d for k, d in ask(s, "job 0") if k == "usage"][0]
    assert done["cost"] == pytest.approx((3 * 1000 * 2 + 3 * 8000 * 0.2 + 30 * 8) / 1e6, abs=2e-6)


def test_the_task_list_does_not_cost_a_step_of_its_own(tmp_path):
    from vesper.prompts import AGENT_PROMPT

    tasks = next(t for t in Workspace(tmp_path).tools() if t.name == "update_tasks")
    assert "same step" in tasks.description and "same step" in AGENT_PROMPT


def test_helpers_share_a_cache_key_that_is_not_the_chats(tmp_path):
    from test_subagents import Scripted

    seen = []

    class Model(Scripted):
        def bind_tools(self, tools, **kwargs):
            return self.bind(**kwargs)

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            seen.append(("You are a helper" in str(messages[0].content), kwargs.get("prompt_cache_key")))
            return super()._generate(messages, stop, run_manager, **kwargs)

    (tmp_path / "a.py").write_text("alpha = 1\nbeta = 2\n")
    s = Session(Model(disable_streaming=True), Workspace(tmp_path, mode="yolo"), provider="openai", model="m")
    ask(s, "find both")
    assert {key for helper, key in seen if helper} == {f"{s.id}-helper"}
    assert {key for helper, key in seen if not helper} == {s.id}


def skill(folder, name, description):
    (folder / name).mkdir(parents=True)
    (folder / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {description}\n---\nbody\n", encoding="utf-8")


def test_many_skills_stay_within_a_budget_and_can_all_be_opened(tmp_path):
    from vesper import commands

    home = tmp_path / ".vesper" / "skills"
    for n in range(30):
        skill(home, f"skill-{n}", f"Topic number {n} explained at length. " + "Use it for many kinds of work like this. " * 6)
    text = commands.skills_prompt(tmp_path)
    assert len(text) < commands.SKILLS_CHARS + 1200
    rows = [line for line in text.splitlines() if line.startswith("- skill-")]
    assert len(rows) == 30 and all("Topic number" in r for r in rows)
    assert text.count(str(home)) == 1  # the folder is said once, not on every line
    assert commands.matching_skill(tmp_path, "topic number explained at length please")  # matching reads the full text


def test_a_few_skills_keep_their_whole_description(tmp_path):
    from vesper import commands

    long = "Checks an invoice against the order. " * 7
    skill(tmp_path / ".vesper" / "skills", "invoices", long)
    assert long.strip() in commands.skills_prompt(tmp_path)


def long_reads(tmp_path, turns, lines=2000, window=1_000_000):
    """Answers that each read one 60,000-character file, in a chat whose provider has it cached."""
    proj = tmp_path / "proj"
    proj.mkdir(exist_ok=True)
    (proj / "long.py").write_text("x = 1  # a line of a long file\n" * lines)
    llm = Recorder(disable_streaming=True, calls=[], messages=iter([m for n in range(turns) for m in (
        AIMessage("", tool_calls=[{"name": "read_file", "args": {"path": "long.py", "limit": 2000, "offset": 1}, "id": f"r{n}"}], usage_metadata=usage(8000)),
        AIMessage("Read.", usage_metadata=usage(8000)))]))
    return Session(llm, Workspace(proj, mode="yolo"), Store(tmp_path / "db" / "v.db"), provider="openai", model="gpt-6.1-terra", context_tokens=window), llm


def test_tidying_a_huge_window_never_takes_the_answer_just_given(tmp_path, monkeypatch):
    monkeypatch.setattr(coder, "TIDY_TOKENS", 30_000)
    s, llm = long_reads(tmp_path, 3)
    ask(s, "look at it")
    ask(s, "what is in it?")
    assert outputs([json.loads(m) for m in llm.calls[2]])["r0"] != CLEARED


def test_tidying_that_cannot_help_leaves_the_cache_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(coder, "TIDY_TOKENS", 30_000)
    s, llm = long_reads(tmp_path, 4)
    for n in range(4):
        ask(s, f"{n} " + "a long document the user pasted " * 4000)
    for before, after in zip(llm.calls, llm.calls[1:]):
        assert after[:len(before)] == before


def test_a_folders_instructions_come_back_with_the_next_read(tmp_path):
    s, llm = chat(tmp_path, 3)
    for n in range(2):
        ask(s, f"job {n}")
    s.workspace._instructed.add("sub")
    s._last_used -= 3 * 3600
    ask(s, "job 2")
    assert not s.workspace._instructed


def test_a_stopped_answer_counts_as_use(tmp_path):
    s, llm = chat(tmp_path, 3)
    ask(s, "job 0")
    ask(s, "job 1")
    s._last_used -= 3 * 3600
    s.store._db.execute("UPDATE events SET ts = ts - 10800")
    run = s.ask("job 2")
    for kind, _ in run:
        if kind == "tool_end":
            break
    run.close()
    assert time.time() - s._last_used < 60
    again = Session(llm, s.workspace, s.store, session_id=s.id, provider="openai", model="gpt-6.1-terra", context_tokens=400_000)
    assert time.time() - again._last_used < 60


def test_a_reopened_chat_sends_what_it_sent_before(tmp_path):
    s, llm = chat(tmp_path, 5)
    for n in range(3):
        ask(s, f"job {n}")
    s._last_used -= 3 * 3600
    ask(s, "job 3")
    again = Session(llm, s.workspace, s.store, session_id=s.id, provider="openai", model="gpt-6.1-terra", context_tokens=400_000)
    ask(again, "job 4")
    assert llm.calls[12][1:len(llm.calls[11])] == llm.calls[11][1:]  # all but the system prompt, which names what is remembered


@pytest.mark.parametrize("result", ["Error: The user declined this action. Do not retry it; ask what they want instead.",
                                    coder.INTERRUPTED])
def test_text_that_never_reached_the_file_stays(tmp_path, result):
    s, llm = chat(tmp_path, 4)
    ask(s, "job 0")
    ask(s, "job 1")
    ask(s, "job 2")
    s.history = [m.model_copy(update={"content": result}) if isinstance(m, ToolMessage) and m.tool_call_id == "w0" else m for m in s.history]
    s._last_used -= 3 * 3600
    ask(s, "write it now")
    assert contents(first_call_of(llm, 3))["w0"] == BIG and outputs(first_call_of(llm, 3))["r0"] == CLEARED


def test_text_of_a_change_the_user_undid_stays(tmp_path):
    s, llm = chat(tmp_path, 4)
    ask(s, "job 0")
    s.undo()
    ask(s, "job 1")
    again = Session(llm, s.workspace, s.store, session_id=s.id, provider="openai", model="gpt-6.1-terra", context_tokens=400_000)
    ask(again, "job 2")
    again._last_used -= 3 * 3600
    ask(again, "put w0 back in")
    assert contents(first_call_of(llm, 3))["w0"] == BIG and contents(first_call_of(llm, 3))["w1"] != BIG


def test_the_text_an_edit_replaced_is_not_said_to_be_in_the_file():
    call = AIMessage("", tool_calls=[{"name": "edit_file", "args": {"path": "a", "old_string": "o" * 900, "new_string": "n" * 900}, "id": "e"}])
    args = coder.without_file_text(call, {"e"}).tool_calls[0]["args"]
    assert "read the file" in args["new_string"] and "read the file" not in args["old_string"]
    assert LEFT_OUT.fullmatch(args["old_string"]) and LEFT_OUT.fullmatch(args["new_string"])


def test_new_input_costs_the_price_of_writing_the_cache(tmp_path, monkeypatch):
    entry = providers._from_openrouter({"id": "anthropic/c", "pricing": {"prompt": "0.000003", "completion": "0.000015",
                                                                        "input_cache_read": "0.0000003", "input_cache_write": "0.00000375"}})
    price = providers._price(entry)
    assert providers.cost_of(price, 100_000, 0, 80_000) == pytest.approx(0.024 + 0.075)
    assert providers.cost_of({**price, "write": 0.08}, 100_000, 0, 80_000) == pytest.approx(0.024 + 0.06)  # some charge the write per hour kept


def test_a_makers_own_model_list_knows_the_cached_price(tmp_path, monkeypatch):
    found = {"input": 2.0, "output": 8.0, "free": False, "context": 9, "cached": 0.2, "write": None}
    monkeypatch.setattr(providers, "_public_prices", lambda timeout: {"openai/gpt-x": found})
    models = [{"id": "gpt-x", "input": None, "output": None, "context": None}]
    providers._add_list_prices(providers.PROVIDERS["openai"], models, 1)
    assert providers._price(models[0]) == {"input": 2.0, "output": 8.0, "cached": 0.2}
    # a list saved before this version has no such price, the public one does
    monkeypatch.setattr(providers, "_read_json", lambda path: {"models": [{"id": "gpt-x", "input": 2.0, "output": 8.0}]} if "models-" in str(path)
                        else {"prices": {"openai/gpt-x": found}})
    assert providers.known_price("openai", "gpt-x")["cached"] == 0.2
