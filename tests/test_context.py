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
