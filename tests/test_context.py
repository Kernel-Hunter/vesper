"""Context estimates, provider-reported usage and model window provenance (offline)."""

import json
import time

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

from vesper import providers
from vesper.coder import SUMMARY_OPEN, Session, context_report
from vesper.ui import fmt_tokens
from vesper.workspace import Workspace


def test_documented_windows_are_model_and_provider_specific(monkeypatch):
    assert providers.context_window('openai', 'gpt-4.1-mini') == (1_047_576, 'documented')
    assert providers.context_window('openai', 'gpt-4o-mini-2024-07-18') == (128_000, 'documented')
    assert providers.context_window('anthropic', 'claude-sonnet-5-5') == (1_000_000, 'documented')
    assert providers.context_window('anthropic', 'claude-haiku-4-5-20251001') == (200_000, 'documented')
    assert providers.context_window('groq', 'llama-3.3-70b-versatile') == (131_072, 'documented')
    assert providers.context_window('openrouter', 'anthropic/claude-sonnet-5-5') == (120_000, 'assumed')
    assert providers.context_window('openai', 'gpt-4.1-custom') == (120_000, 'assumed')
    monkeypatch.setenv('VESPER_OLLAMA_CTX', '32768')
    assert providers.context_window('ollama', 'any') == (32768, 'requested')


def test_report_counts_prompt_tool_schemas_history_and_summary(tmp_path):
    ws = Workspace(tmp_path)
    messages = [HumanMessage(f'{SUMMARY_OPEN}\nprior decisions\n</summary>'),
                HumanMessage('question' * 20), AIMessage('answer'),
                ToolMessage('file content' * 20, tool_call_id='call')]
    report = context_report(messages, ws, 'openai', 'gpt-4.1')
    parts = report['breakdown']
    assert all(parts[k] > 0 for k in ('system', 'tools', 'conversation', 'tool_results', 'summary'))
    assert report['used'] == sum(parts.values())
    assert report['history'] == sum(parts[k] for k in ('conversation', 'tool_results', 'summary'))
    assert report['window'] == 1_047_576 and report['history_budget'] == 628_545
    assert 'prior decisions' not in str(report)
    assert context_report(messages, ws, 'openai', 'gpt-4.1', 1000)['window_source'] == 'assumed'


def test_usage_counts_each_call_even_after_trimming_and_keeps_partial_estimates(tmp_path):
    session = Session(None, Workspace(tmp_path))
    final = [HumanMessage('question'),
             AIMessage('', tool_calls=[{'name': 'read_file', 'args': {'path': 'a'}, 'id': 'x'}],
                       usage_metadata={'input_tokens': 100, 'output_tokens': 10, 'total_tokens': 110,
                                       'input_token_details': {'cache_read': 75}}),
             ToolMessage('result', tool_call_id='x'), AIMessage('answer')]
    session.history = final
    # The old positional offset referred to a longer pre-trim history.
    usage = session._usage(final, 999, time.monotonic(), 1)
    assert usage['cached'] == 75 and usage['input'] > 100 and usage['output'] > 10
    assert usage['estimated'] and usage['last_call']['estimated']
    assert usage['context'] == usage['context_report']['used']
    assert usage['input'] > usage['last_call']['input']


def test_compact_token_formatting():
    assert fmt_tokens(999) == '999'
    assert fmt_tokens(1200) == '1.2K'
    assert fmt_tokens(1_234_567) == '1.23M'
    assert fmt_tokens(2_500_000_000) == '2.5B'


# ----- the window comes from the provider's own list -----
def test_window_comes_from_the_saved_model_list(monkeypatch, tmp_path):
    monkeypatch.setattr(providers, '_cache_dir', lambda: tmp_path)
    (tmp_path / 'models-openrouter.json').write_text(json.dumps({'models': [
        {'id': 'deepseek/deepseek-chat', 'context': 163840}, {'id': 'odd/one', 'context': None}, {'id': 'odd/two', 'context': 0}]}))
    assert providers.context_window('openrouter', 'deepseek/deepseek-chat') == (163840, 'listed')
    assert providers.context_window('openrouter', 'odd/one') == (120_000, 'assumed')
    assert providers.context_window('openrouter', 'odd/two') == (120_000, 'assumed')
    # Another provider can serve the same model with less room: its list says nothing about this one.
    assert providers.context_window('nvidia', 'deepseek/deepseek-chat') == (120_000, 'assumed')
    (tmp_path / 'models-openrouter.json').write_text('[1, 2')
    assert providers.context_window('openrouter', 'deepseek/deepseek-chat') == (120_000, 'assumed')


def test_local_servers_are_asked_for_real_counts(monkeypatch):
    monkeypatch.delenv('VESPER_FAKE_LLM', raising=False)
    for provider in ('colibri', 'lmstudio', 'llamacpp'):
        if provider in providers.PROVIDERS:
            assert providers.get_llm(provider, 'any')._should_stream_usage() is True, provider


# ----- what is in the context -----
def test_parts_name_what_fills_the_context(tmp_path):
    (tmp_path / 'AGENTS.md').write_text('Use tabs. ' * 50)
    parts = context_report([], Workspace(tmp_path), 'openai', 'gpt-4.1')['breakdown']
    assert parts['instructions'] > 140 and parts['system'] > 1000 and parts['tools'] > 0
    (tmp_path / 'AGENTS.md').unlink()
    without = context_report([], Workspace(tmp_path), 'openai', 'gpt-4.1')['breakdown']
    assert without['instructions'] == 0 and without['system'] == parts['system']


def test_prompt_parts_join_to_the_prompt_that_is_sent(tmp_path):
    from vesper.prompts import agent_system_prompt, prompt_parts
    (tmp_path / 'AGENTS.md').write_text('Use tabs.')
    parts = prompt_parts(tmp_path)
    assert parts['instructions'] and parts['instructions'] in agent_system_prompt(tmp_path)
    assert ''.join(parts.values()) in agent_system_prompt(tmp_path)


def test_helper_tool_and_connected_tools_are_counted(tmp_path):
    from types import SimpleNamespace
    ws = Workspace(tmp_path)
    plain = context_report([], ws)['breakdown']
    assert plain['tools'] * 3.5 > len(json.dumps([convert_to_openai_tool(t) for t in ws.tools()])) + 100  # and `subagent`
    ws.mcp_servers = [SimpleNamespace(name='notes', status='ready', tools=[
        {'name': 'find', 'description': 'Find a note. ' * 30, 'inputSchema': {'type': 'object', 'properties': {}}}])]
    more = context_report([], ws)['breakdown']
    assert more['tools'] == plain['tools'] and more['mcp_tools'] > 100 and plain['mcp_tools'] == 0


def test_free_and_reserved_fill_the_window(tmp_path):
    report = context_report([HumanMessage('x' * 3500)], Workspace(tmp_path), window=50_000)
    assert report['used'] + report['free'] + report['reserved'] == 50_000
    assert report['free'] == int(50_000 * 0.6) - report['history']
    full = context_report([HumanMessage('x' * 700_000)], Workspace(tmp_path), window=50_000)
    assert full['free'] == full['reserved'] == 0 and full['used'] > 50_000


# ----- the provider's own count -----
def counted(text, tokens, out=10, **details):
    return AIMessage(text, usage_metadata={'input_tokens': tokens, 'output_tokens': out, 'total_tokens': tokens + out, **details})


def answered(tmp_path, *messages, **kw):
    session = Session(None, Workspace(tmp_path), provider='openrouter', model='m', **kw)
    session.history = list(messages)
    session._count()
    return session


def test_used_is_the_providers_count(tmp_path):
    report = answered(tmp_path, HumanMessage('question'), counted('answer', 9000, 100)).context()
    assert report['used'] == 9100 == sum(report['breakdown'].values()) and report['exact'] is True


def test_thinking_is_not_kept_in_the_context(tmp_path):
    answer = counted('answer', 9000, 700, output_token_details={'reasoning': 600})
    assert answered(tmp_path, HumanMessage('question'), answer).context()['used'] == 9100


def test_later_messages_are_added_to_the_count(tmp_path):
    session = answered(tmp_path, HumanMessage('question'), counted('answer', 9000))
    before = session.context()['used']
    session.history.append(HumanMessage('y' * 7000))
    report = session.context()
    assert before + 1000 < report['used'] < before + 8000 and report['exact'] is False


def test_a_summary_brings_the_count_down(tmp_path):
    long = [HumanMessage('z' * 200_000), counted('answer', 48_000)]
    session = answered(tmp_path, *long)
    session.history = [HumanMessage(f'{SUMMARY_OPEN}\nshort\n</summary>'), AIMessage('ok')]
    small = session.context()
    fresh = context_report(session.history, session.workspace, 'openrouter', 'm')
    assert 0.5 * fresh['used'] < small['used'] < 1.5 * fresh['used']


def test_another_model_does_not_inherit_the_count(tmp_path):
    session = answered(tmp_path, HumanMessage('question'), counted('answer', 9000))
    session.set_llm(None, 'openrouter', 'other', 50_000)
    report = session.context()
    assert report['exact'] is False and report['window'] == 50_000
    assert report['used'] == context_report(session.history, session.workspace, 'openrouter', 'other')['used']


def test_an_impossible_count_is_ignored(tmp_path):
    for tokens in (0, 12, 5_000_000):  # a server that counts only what its cache did not hold, or nothing
        assert answered(tmp_path, HumanMessage('question'), counted('answer', tokens)).context()['exact'] is False


def test_pictures_leave_with_their_turn(tmp_path):
    session = Session(None, Workspace(tmp_path), provider='openrouter', model='m')
    session.history = [HumanMessage('look'), counted('a cat', 15_000)]
    session._pictures = True
    session._count()
    assert session.context()['exact'] is False


def test_new_chat_forgets_the_count(tmp_path):
    session = answered(tmp_path, HumanMessage('question'), counted('answer', 9000))
    session.clear()
    assert session.context()['used'] < 9000 and session.context()['history'] == 0


def test_window_source_survives_a_refreshed_list(tmp_path, monkeypatch):
    monkeypatch.setattr(providers, '_cache_dir', lambda: tmp_path)
    listing = tmp_path / 'models-openrouter.json'
    listing.write_text(json.dumps({'models': [{'id': 'm', 'context': 64_000}]}))
    session = answered(tmp_path, HumanMessage('q'), context_tokens=64_000)
    assert session.context()['window_source'] == 'listed'
    listing.write_text(json.dumps({'models': [{'id': 'm', 'context': 70_000}]}))
    assert session.context()['window'] == 64_000 and session.context()['window_source'] == 'listed'


def test_the_panel_hears_after_every_model_call(tmp_path):
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel

    class Model(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    (tmp_path / 'a.txt').write_text('hello')
    said = iter([AIMessage('', tool_calls=[{'name': 'read_file', 'args': {'path': 'a.txt'}, 'id': 'x'}],
                           usage_metadata={'input_tokens': 8000, 'output_tokens': 20, 'total_tokens': 8020}),
                 counted('done', 8100, 5)])

    class Whole(Model):
        def _stream(self, *a, **k):
            raise NotImplementedError

        def _generate(self, messages, *a, **k):
            from langchain_core.outputs import ChatGeneration, ChatResult
            return ChatResult(generations=[ChatGeneration(message=next(self.messages))])

    session = Session(Whole(messages=said, disable_streaming=True), Workspace(tmp_path, mode='yolo'), provider='openrouter', model='m')
    events = list(session.ask('read a.txt'))
    live = [d['used'] for e, d in events if e == 'context']
    usage = next(d for e, d in events if e == 'usage')
    # While the tool runs, a note stands in for its output, so the first number is a little above the count.
    assert 8020 <= live[0] < 8100 and live[-1] == 8105 == usage['context']
    assert usage['context_report']['exact'] is True


def test_compact_reports_the_whole_context(tmp_path):
    from langchain_core.language_models.fake_chat_models import FakeListChatModel
    session = Session(FakeListChatModel(responses=['short summary']), Workspace(tmp_path), provider='openrouter', model='m')
    session.history = [HumanMessage('a' * 9000), AIMessage('b'), HumanMessage('c'), AIMessage('d'), HumanMessage('e'), AIMessage('f')]
    assert session.compact(keep_turns=1)
    assert session.tokens['context'] == session.context()['used'] > 1000  # prompt and tools too


# ----- found in review -----
def test_a_makers_documented_window_beats_a_borrowed_one(monkeypatch, tmp_path):
    monkeypatch.setattr(providers, '_cache_dir', lambda: tmp_path)
    # OpenRouter's figure for a Claude model is that of its long-context offer, which a plain key does not have.
    (tmp_path / 'models-anthropic.json').write_text(json.dumps({'models': [
        {'id': m, 'context': 1_000_000, 'price_source': 'openrouter'} for m in ('claude-sonnet-4-5', 'claude-sonnet-4-0')]}))
    assert providers.context_window('anthropic', 'claude-sonnet-4-5') == (200_000, 'documented')
    assert providers.context_window('anthropic', 'claude-sonnet-4-0') == (120_000, 'assumed')
    (tmp_path / 'models-openrouter.json').write_text(json.dumps({'models': [{'id': 'openrouter/auto', 'context': 2_000_000}]}))
    assert providers.context_window('openrouter', 'openrouter/auto') == (120_000, 'assumed')  # it may pick a small model


def test_openrouter_size_is_what_its_server_takes():
    def size(**kw):
        return providers._from_openrouter({'id': 'a/b', 'pricing': {}, **kw})['context']
    assert size(context_length=1_048_576, top_provider={'context_length': 262_144}) == 262_144
    assert size(context_length=64_000, top_provider={'context_length': 128_000}) == 64_000
    assert size(context_length=64_000, top_provider={'context_length': None}) == 64_000 == size(context_length=64_000)


def test_a_refused_count_request_is_dropped_whatever_the_wording(monkeypatch):
    monkeypatch.delenv('VESPER_FAKE_LLM', raising=False)
    llm = providers.get_llm('lmstudio', 'any')
    for text in ("extra fields not permitted: stream_options", "Unexpected field 'stream_options'", "stream_options is not permitted"):
        assert providers.adapt(llm, ValueError(text))._should_stream_usage() is False, text


def test_a_side_question_survives_a_refused_setting(tmp_path):
    class Llm:
        stream_usage = True

        def model_copy(self, update):
            new = Llm()
            new.stream_usage = update['stream_usage']
            return new

        def stream(self, prompt):
            if self.stream_usage:
                raise ValueError("Unexpected field 'stream_options'")
            yield AIMessage('42')
    assert ''.join(Session(Llm(), Workspace(tmp_path)).aside('what?')) == '42'


def test_a_shortened_copy_is_what_counts(tmp_path):
    """The provider counted the copy cut to fit, so the panel shows that and not the whole saved chat."""
    session = Session(None, Workspace(tmp_path), provider='openrouter', model='m', context_tokens=20_000)
    for i in range(12):
        session.history += [HumanMessage(f'{i}' * 9000), AIMessage('ok')]
    session.history += [HumanMessage('last'), counted('answer', 15_000, 10)]
    session._count()
    report = session.context()
    assert report['used'] <= 20_000 and report['history'] < sum(len(str(m.content)) for m in session.history) / 3.5 / 2


def test_a_bad_count_does_not_erase_a_good_one(tmp_path):
    session = answered(tmp_path, HumanMessage('question'), counted('answer', 9000))
    session.history += [HumanMessage('next'), counted('fine', 3)]
    session._count()
    assert session.context()['used'] > 8900


def test_damaged_saved_counts_are_ignored(tmp_path):
    ws, good = Workspace(tmp_path), answered(tmp_path, HumanMessage('q'), counted('a', 9000))._basis
    plain = context_report([], ws, 'openrouter', 'm')['used']
    zero = dict.fromkeys(good['fixed'], 0)
    for bad in (None, [], 'x', {}, {**good, 'fixed': zero}, {**good, 'fixed': None}, {**good, 'fixed': {**zero, 'system': True}},
                {**good, 'chars': 0}, {k: v for k, v in good.items() if k != 'tokens'}, {**good, 'tokens': 'many'}, {**good, 'tokens': float('nan')}):
        assert context_report([], ws, 'openrouter', 'm', basis=bad)['used'] in (plain, context_report([], ws, 'openrouter', 'm', fixed=good['fixed'])['used'])


def test_a_home_folder_is_not_mapped(tmp_path, monkeypatch):
    from vesper import repomap
    monkeypatch.setattr(repomap, 'build', lambda ws: 'a map')
    (tmp_path / 'project').mkdir()
    repomap.cached.cache_clear()
    monkeypatch.setattr('pathlib.Path.home', lambda: tmp_path)
    assert repomap.cached(tmp_path) == '' and repomap.cached(tmp_path / 'project') == 'a map'
    repomap.cached.cache_clear()


def test_a_hanging_local_server_is_asked_once_in_a_while(monkeypatch, tmp_path):
    monkeypatch.setattr(providers, '_cache_dir', lambda: tmp_path)
    asked, now = [], [100.0]

    def fetch(p, timeout):
        asked.append(p.id)
        now[0] += 2
        raise TimeoutError
    monkeypatch.setattr(providers, '_fetch_models', fetch)
    monkeypatch.setattr(providers.time, 'monotonic', lambda: now[0])
    for _ in range(3):
        assert providers.context_window('colibri', 'slow-one', quick=True) == (120_000, 'assumed')
    assert len(asked) == 1
    now[0] += 60
    providers.context_window('colibri', 'slow-one', quick=True)
    assert len(asked) == 2


def test_a_new_chat_still_asks_a_server_that_was_slow(monkeypatch, tmp_path):
    monkeypatch.setattr(providers, '_cache_dir', lambda: tmp_path)
    monkeypatch.setattr(providers, '_HUNG', {'colibri': providers.time.monotonic()})
    monkeypatch.setattr(providers, '_fetch_models', lambda p, timeout: [{'id': 'late-one', 'context': 32_768}])
    assert providers.context_window('colibri', 'late-one', quick=True) == (120_000, 'assumed')
    assert providers.context_tokens('colibri', 'late-one') == 32_768


def test_stop_during_a_later_call_keeps_the_count_of_the_first(tmp_path):
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.outputs import ChatGeneration, ChatResult
    (tmp_path / 'a.txt').write_text('some words\n' * 700)
    session = Session(None, Workspace(tmp_path, mode='yolo'), provider='openrouter', model='m')
    calls = []

    class Model(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, *a, **k):
            calls.append(1)
            if len(calls) == 2:
                session.workspace.stopped = True
                raise ConnectionError('cut')
            return ChatResult(generations=[ChatGeneration(message=AIMessage(
                '', tool_calls=[{'name': 'read_file', 'args': {'path': 'a.txt'}, 'id': 'x'}],
                usage_metadata={'input_tokens': 3000, 'output_tokens': 20, 'total_tokens': 3020}))])

    session._llm = Model(messages=iter([]), disable_streaming=True)
    list(session.ask('read a.txt'))
    assert len(calls) == 2 and session.context()['used'] > 3020 + 1500  # the file came after the count


def test_nothing_is_free_when_the_chat_is_over_its_budget(tmp_path):
    history = [m for i in range(12) for m in (HumanMessage(f'{i}' * 9000), AIMessage('ok'))]
    assert context_report(history, Workspace(tmp_path), window=20_000)['free'] == 0


def test_a_summary_survives_a_refused_setting(tmp_path):
    class Llm:
        stream_usage = True

        def model_copy(self, update):
            new = Llm()
            new.stream_usage = update['stream_usage']
            return new

        def stream(self, prompt):
            if self.stream_usage:
                raise ValueError("Unexpected field 'stream_options'")
            yield AIMessage('short summary')
    session = Session(Llm(), Workspace(tmp_path))
    session.history = [HumanMessage('a' * 9000), AIMessage('b'), HumanMessage('c'), AIMessage('d')]
    assert session.compact(keep_turns=1) and 'short summary' in session.history[0].content


# ---- the total at which older turns are summarized (0.58.0)
def _limit(monkeypatch, tokens):
    from vesper import onboarding
    monkeypatch.setattr(onboarding, 'load_config', lambda: {'compact_at': tokens, 'repo_map': False})


def _chat(turns, size=7000):
    return [m for i in range(turns) for m in (HumanMessage(f'{i}' * size), AIMessage('ok'))]


def test_a_chosen_limit_is_the_total_and_not_the_window(monkeypatch, tmp_path):
    ws = Workspace(tmp_path)
    free = context_report(_chat(2), ws, 'openai', 'gpt-4.1')
    assert not free['limited'] and free['compact_at'] > 600_000 and free['reserved'] > 0
    _limit(monkeypatch, 50_000)
    report = context_report(_chat(2), ws, 'openai', 'gpt-4.1')
    assert report['limited'] and abs(report['compact_at'] - 50_000) <= 2
    assert report['used'] + report['free'] == report['compact_at'] and report['compact_auto'] == free['compact_at']
    assert (report['window'], report['window_source']) == (1_047_576, 'documented')
    assert report['used'] == context_report(_chat(2), ws, 'openai', 'gpt-4.1', limit=0)['used']


def test_a_limit_uses_what_the_provider_counted(tmp_path):
    ws, history = Workspace(tmp_path), _chat(2)
    from vesper.coder import _size, fixed_sizes
    fixed = fixed_sizes(ws)
    chars = sum(fixed.values()) + sum(map(_size, history))
    basis = {'provider': 'openai', 'model': 'gpt-4.1', 'tokens': chars // 2, 'chars': chars, 'fixed': fixed}
    report = context_report(history, ws, 'openai', 'gpt-4.1', limit=50_000, basis=basis)
    assert report['exact'] and abs(report['compact_at'] - 50_000) <= 2


def test_a_limit_leaves_room_to_work_and_never_passes_what_the_model_takes(tmp_path):
    ws = Workspace(tmp_path)
    low = context_report([], ws, 'openai', 'gpt-4.1', limit=1)
    assert low['limited'] and low['compact_at'] >= low['used'] + 7_900
    high = context_report([], ws, 'openai', 'gpt-4.1', limit=2_000_000)
    assert not high['limited'] and high['compact_at'] < high['window']


def _summarizing(tmp_path, asked):
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.outputs import ChatGeneration, ChatResult

    class Model(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, *a, **k):
            summary = len(messages) == 2 and str(messages[1].content).startswith('USER: ')
            asked.append(messages)
            return ChatResult(generations=[ChatGeneration(message=AIMessage('short summary' if summary else 'done'))])
    return Session(Model(messages=iter([]), disable_streaming=True), Workspace(tmp_path), provider='openai', model='gpt-4.1', context_tokens=1_047_576)


def test_older_turns_are_summarized_at_the_chosen_total(monkeypatch, tmp_path):
    for limit, summarized in ((0, False), (40_000, False), (20_000, True)):
        _limit(monkeypatch, limit)
        session = _summarizing(tmp_path, [])
        session.history = _chat(12)  # about 24,000 tokens, more with the prompt
        list(session.ask('go on'))
        opened = str(session.history[0].content).startswith(SUMMARY_OPEN)
        assert opened is summarized, limit


def test_an_open_chat_follows_a_changed_limit(monkeypatch, tmp_path):
    session = _summarizing(tmp_path, [])
    session.history = _chat(12)
    _limit(monkeypatch, 0)
    assert not session.context()['limited']
    _limit(monkeypatch, 60_000)
    assert abs(session.context()['compact_at'] - 60_000) <= 2


def test_a_summary_leaves_room_when_the_latest_turns_are_long(monkeypatch, tmp_path):
    _limit(monkeypatch, 20_000)
    session = _summarizing(tmp_path, [])
    session.history = _chat(12, 15_000)  # each of the latest turns is about 8,600 tokens
    list(session.ask('go on'))
    assert session.context()['free'] > 0


def test_a_summary_never_shortens_the_latest_message(monkeypatch, tmp_path):
    for limit, window, size in ((0, 32_000, 56_000), (20_000, 1_047_576, 50_000), (20_000, 1_047_576, 90_000)):
        _limit(monkeypatch, limit)
        session = _summarizing(tmp_path, [])
        session.context_tokens = window
        spec = 'x' * size + ' THE END OF THE SPEC'
        session.history = [*_chat(2, 9000), HumanMessage(spec), AIMessage('read it')]
        list(session.ask('now build it'))
        assert any(m.content == spec for m in session.history if isinstance(m, HumanMessage)), (limit, size)


def test_a_long_first_message_is_kept_while_the_window_has_room(monkeypatch, tmp_path):
    _limit(monkeypatch, 20_000)
    session = _summarizing(tmp_path, [])
    spec = 'x' * 90_000 + ' THE END OF THE SPEC'
    session.history = [HumanMessage(spec), AIMessage('read it')]
    list(session.ask('now build it'))
    assert session.history[0].content == spec


def test_a_summary_is_not_made_for_every_message(monkeypatch, tmp_path):
    _limit(monkeypatch, 20_000)
    asked = []
    session = _summarizing(tmp_path, asked)
    for i in range(12):
        list(session.ask(f'{i % 10}' * 22_000))
    summaries = [n for n, m in enumerate(asked) if len(m) == 2 and str(m[1].content).startswith('USER: ')]
    assert 2 <= len(summaries) <= 6 and all(b - a > 2 for a, b in zip(summaries, summaries[1:])), summaries


def test_a_damaged_limit_is_ignored(monkeypatch, tmp_path):
    for bad in ('50000', True, -5, None, 1.5, [1]):
        _limit(monkeypatch, bad)
        assert not context_report([], Workspace(tmp_path), 'openai', 'gpt-4.1')['limited'], bad


def test_the_parts_can_be_listed(tmp_path):
    from vesper.coder import context_items
    (tmp_path / 'AGENTS.md').write_text('Use tabs.\n')
    items = context_items(Workspace(tmp_path))
    assert [i['name'] for i in items['instructions']] == ['AGENTS.md']
    assert {'read_file', 'edit_file', 'subagent'} <= {i['name'] for i in items['tools']}
    assert all(i['chars'] > 0 for part in items.values() for i in part)
    assert 'Use tabs' not in str(items)
