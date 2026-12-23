"""--schema: a one-shot answer as JSON that matches a schema. Offline."""
import json

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from vesper import schema, tui

S = {"type": "object", "required": ["ok", "n"], "additionalProperties": False,
     "properties": {"ok": {"type": "boolean"}, "n": {"type": "integer", "minimum": 1}, "tags": {"type": "array", "items": {"enum": ["a", "b"]}, "uniqueItems": True},
                    "who": {"$ref": "#/$defs/who"}},
     "$defs": {"who": {"anyOf": [{"type": "null"}, {"type": "string", "pattern": "^[A-Z]", "maxLength": 5}]}}}


@pytest.mark.parametrize("value", [{"ok": True, "n": 1}, {"ok": False, "n": 2.0, "tags": [], "who": None}, {"ok": True, "n": 3, "tags": ["a", "b"], "who": "Ada"}])
def test_values_that_match(value):
    assert schema.problems(value, S) == []


@pytest.mark.parametrize("value,says", [
    ([], "must be object"), ({"n": 1}, "lacks ok"), ({"ok": 1, "n": 1}, "ok must be boolean"), ({"ok": True, "n": True}, "n must be integer"),
    ({"ok": True, "n": 1.5}, "n must be integer"), ({"ok": True, "n": 0}, "at least 1"), ({"ok": True, "n": 1, "x": 1}, "x must not"),
    ({"ok": True, "n": 1, "tags": ["a", "c"]}, "tags[1]"), ({"ok": True, "n": 1, "tags": ["a", "a"]}, "twice"), ({"ok": True, "n": 1, "who": "ada"}, "who"),
])
def test_values_that_do_not(value, says):
    assert says in "; ".join(schema.problems(value, S))


def test_true_is_not_one_and_oneof_wants_exactly_one():
    assert schema.problems(True, {"enum": [1]}) and not schema.problems(1.0, {"const": 1})
    assert schema.problems(3, {"oneOf": [{"minimum": 1}, {"maximum": 5}]}) and not schema.problems(9, {"oneOf": [{"minimum": 1}, {"maximum": 5}]})
    assert schema.problems(0.35, {"multipleOf": 0.1}) and not schema.problems(0.3, {"multipleOf": 0.1})


@pytest.mark.parametrize("bad", ['{"patternProperties": {}}', '{"type": "text"}', '{"$ref": "https://x.y/z"}', '{"$ref": "#/$defs/no"}', '{"pattern": "("}', "[1]", "{", "/no/such/file.json",
                                 '{"properties": [1]}', '{"anyOf": 5}', '{"anyOf": []}', '{"required": 5}', '{"required": "ab"}', '{"enum": 5}', '{"minLength": "3"}',
                                 '{"multipleOf": 0}', '{"maximum": 10, "exclusiveMaximum": true}', '{"$ref": "#/title", "title": "x"}', '{"items": 5}', '{"type": []}',
                                 '{"$ref": "#/default", "default": {"required": 5}}', '{"minimum": 1e400}', '{"properties": {"a": 1}}', "[" * 100_000])
def test_a_schema_that_cannot_be_checked_is_refused(bad):
    with pytest.raises(schema.SchemaError):
        schema.load(bad)


def test_a_schema_that_refers_to_itself_ends():
    tree = {"$ref": "#/$defs/t", "$defs": {"t": {"type": "object", "properties": {"kids": {"type": "array", "items": {"$ref": "#/$defs/t"}}}}}}
    assert schema.load(json.dumps(tree)) and schema.problems({"kids": [{"kids": []}]}, tree) == [] and schema.problems({"kids": [1]}, tree)
    assert schema.problems(1, {"$ref": "#"})


@pytest.mark.parametrize("answer", ['{"ok": true, "n": 1}', 'Here it is:\n```json\n{"ok": true, "n": 1}\n```\nDone.', 'Sure: {"ok": true, "n": 1} there you go',
                                    '```\n{"ok": 5}\n```\nbetter:\n```\n{"ok": true, "n": 1}\n```'])
def test_the_json_is_found_in_the_answer(answer):
    assert schema.read(answer, S) == ({"ok": True, "n": 1}, [])


def test_odd_numbers():
    assert schema.read("1e400", {"type": "number"})[1] and schema.read("[" * 100_000, {})[1]
    assert not schema.read("9" * 400, {"type": "integer"})[1] and schema.read("9" * 400, {"multipleOf": 0.7})
    assert not schema.problems(100000000.3, {"multipleOf": 0.1}) and not schema.problems(4, {"multipleOf": 2})
    assert not schema.problems(10**30, {"multipleOf": 1}) and not schema.problems(1e30, {"multipleOf": 5}) and schema.problems(10**30 + 1, {"multipleOf": 2})


def test_no_json_and_nan():
    assert schema.read("no", S)[1] and schema.read('{"n": NaN}', {})[1]


class Fake(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def run(tmp_path, monkeypatch, replies, *args):
    left = iter([AIMessage(r) if isinstance(r, str) else r for r in replies])
    seen = []

    class Seen(Fake):
        def _generate(self, messages, *a, **k):
            seen.append(messages)
            return super()._generate(messages, *a, **k)

    monkeypatch.setattr(tui, "open_store", lambda: None)
    monkeypatch.setattr(tui, "read_piped", lambda has: "")
    monkeypatch.setattr(tui, "load_config", lambda: {"provider": "ollama", "model": "m"})
    monkeypatch.setattr(tui, "provider_ready", lambda p: True)
    monkeypatch.setattr(tui, "make_llm", lambda cfg: Seen(messages=left, disable_streaming=True))
    monkeypatch.setattr(tui, "make_switcher", lambda cfg: None)
    return tui.main(["-C", str(tmp_path), *args, "how is it?"]), seen


def test_only_the_json_is_printed_after_a_correction(tmp_path, monkeypatch, capsys):
    (tmp_path / "s.json").write_text(json.dumps(S))
    look = AIMessage("Let me look {}", tool_calls=[{"name": "list_files", "id": "1", "args": {}}])
    code, seen = run(tmp_path, monkeypatch, [look, '{"ok": true}', '{"ok": true, "n": 4}'], "--schema", str(tmp_path / "s.json"))
    out = capsys.readouterr().out
    assert code == 0 and json.loads(out) == {"ok": True, "n": 4}
    assert "JSON Schema" in str(seen[0]) and "lacks n" in str(seen[-1][-1].content)


def test_an_answer_that_never_matches_is_an_error(tmp_path, monkeypatch, capsys):
    code, seen = run(tmp_path, monkeypatch, ["no", "no", "no", "no"], "--schema", json.dumps(S))
    got = capsys.readouterr()
    assert code == 1 and got.out.strip() == "" and "not JSON" in got.err and len(seen) == 3


@pytest.mark.parametrize("turns,calls", [("1", 1), ("2", 2)])
def test_corrections_count_toward_the_limits(tmp_path, monkeypatch, capsys, turns, calls):
    code, seen = run(tmp_path, monkeypatch, ["no"] * 5, "--schema", json.dumps(S), "--max-turns", turns)
    assert code == 3 and len(seen) == calls and capsys.readouterr().out.strip() == ""


def test_the_value_is_in_the_json_result(tmp_path, monkeypatch, capsys):
    code, _ = run(tmp_path, monkeypatch, ['{"ok": true, "n": 4}'], "--json", "--schema", json.dumps(S))
    last = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert code == 0 and last["ok"] is True and last["data"] == {"ok": True, "n": 4}


def test_wrong_use(tmp_path, monkeypatch, capsys):
    assert run(tmp_path, monkeypatch, [], "--schema", "{")[0] == 2
    monkeypatch.setattr(tui, "read_piped", lambda has: "")
    assert tui.main(["-C", str(tmp_path), "--schema", "{}"]) == 2


def test_a_dropped_try_is_not_printed(tmp_path, monkeypatch, capsys):
    from test_fallback import Drops
    from vesper import fallback

    monkeypatch.setattr(fallback, "WAITS", (0.01,))
    run(tmp_path, monkeypatch, [], "--schema", "{")  # sets the fakes
    monkeypatch.setattr(tui, "load_config", lambda: {"provider": "groq", "model": "m"})
    monkeypatch.setattr(tui, "make_llm", lambda cfg: Drops(messages=iter([]), fails=1))
    assert tui.main(["-C", str(tmp_path), "go"]) == 0
    assert capsys.readouterr().out.strip() == "The whole answer."
