"""`--schema`: a one-shot answer as JSON that matches a JSON Schema.

A small checker for the part of JSON Schema that describes answers. A schema with a keyword it does
not know is refused at the start, because ignoring the keyword would let wrong answers pass.
"""
from __future__ import annotations

import json
import math
import re
from fractions import Fraction
from pathlib import Path

TRIES = 2  # times the model may correct an answer that does not match
MAX_SCHEMA_CHARS = 50_000
MAX_DEPTH = 60
NOTES = {"$schema", "$id", "$comment", "title", "description", "default", "examples", "$defs", "definitions", "format", "deprecated"}
CHECKED = {"type", "enum", "const", "properties", "required", "additionalProperties", "items", "minItems", "maxItems", "uniqueItems",
           "minLength", "maxLength", "pattern", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
           "anyOf", "oneOf", "allOf", "not", "$ref"}
TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}




def _strings(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _count(v) -> bool:
    return _number(v) and v >= 0 and v == int(v)


# What each keyword must hold; without this a typo in the schema would crash or check something else.
HOLDS = {
    **dict.fromkeys(("minItems", "maxItems", "minLength", "maxLength"), (_count, "a whole number")),
    **dict.fromkeys(("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"), (_number, "a number")),
    **dict.fromkeys(("properties", "$defs", "definitions"), (lambda v: isinstance(v, dict), "an object")),
    **dict.fromkeys(("anyOf", "oneOf", "allOf"), (lambda v: isinstance(v, list) and bool(v), "a list with something in it")),
    "multipleOf": (lambda v: _number(v) and v > 0, "a number above 0"), "enum": (lambda v: isinstance(v, list), "a list"),
    "required": (_strings, "a list of names"), "uniqueItems": (lambda v: isinstance(v, bool), "true or false"),
    "type": (lambda v: isinstance(v, str) or (_strings(v) and bool(v)), "a type or a list of types"),
    "pattern": (lambda v: isinstance(v, str), "text"),
}


class SchemaError(ValueError):
    pass


def load(given: str) -> dict:
    """The schema from a file, or typed in place when it starts with `{`."""
    try:
        text = given if given.lstrip().startswith("{") else Path(given).expanduser().read_text(encoding="utf-8-sig")
        schema = _strict(text)
    except OSError as exc:
        raise SchemaError(f"Cannot read the schema {given}: {exc.strerror}") from None
    except (ValueError, RecursionError) as exc:
        raise SchemaError(f"The schema is not valid JSON: {exc}") from None
    if len(text) > MAX_SCHEMA_CHARS:
        raise SchemaError("The schema is too long.")
    if not isinstance(schema, dict):
        raise SchemaError("The schema must be a JSON object.")
    _known(schema, schema, 0, set())
    return schema


def _known(node, root: dict, depth: int, followed: set[str]) -> None:
    if isinstance(node, bool):
        return
    if not isinstance(node, dict):
        raise SchemaError("Each part of the schema must be an object, true or false.")
    if depth > MAX_DEPTH:
        raise SchemaError("The schema is nested too deep.")
    if strange := sorted(set(node) - NOTES - CHECKED):
        raise SchemaError(f"Vesper cannot check {', '.join(strange)} in a schema.")
    for key, (fits, what) in HOLDS.items():
        if key in node and not fits(node[key]):
            raise SchemaError(f"{key} in the schema must be {what}, not {json.dumps(node[key])[:80]}.")
    types = node.get("type", [])
    for name in types if isinstance(types, list) else [types]:
        if name not in (*TYPES, "number", "integer"):
            raise SchemaError(f"Unknown type in the schema: {name}")
    if "$ref" in node:
        target = _follow(node["$ref"], root)
        if not isinstance(target, (dict, bool)):
            raise SchemaError(f"The schema refers to {node['$ref']}, which is no schema.")
        if node["$ref"] not in followed:  # it can lead to a place that nothing else checks
            followed.add(node["$ref"])
            _known(target, root, depth + 1, followed)
    try:
        re.compile(node.get("pattern", ""))
    except (re.error, TypeError):
        raise SchemaError(f"Bad pattern in the schema: {node['pattern']}") from None
    inner = [*node.get("properties", {}).values(), *node.get("$defs", {}).values(), *node.get("definitions", {}).values(),
             *node.get("anyOf", []), *node.get("oneOf", []), *node.get("allOf", []),
             *(node[k] for k in ("items", "additionalProperties", "not") if k in node)]
    for part in inner:
        _known(part, root, depth + 1, followed)


def _follow(ref, root: dict):
    here = root
    if not isinstance(ref, str) or not ref.startswith("#"):
        raise SchemaError(f"Vesper follows only references inside the schema, not {ref}")
    for key in filter(None, ref[1:].split("/")):
        key = key.replace("~1", "/").replace("~0", "~")
        if not isinstance(here, dict) or key not in here:
            raise SchemaError(f"The schema refers to {ref}, which it does not have.")
        here = here[key]
    return here


def _same(a, b) -> bool:
    """1 and 1.0 are equal in JSON; 1 and true are not."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(_same, a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return a == b


def _is(value, name: str) -> bool:
    if name in ("number", "integer"):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and (name == "number" or value == int(value))
    return isinstance(value, TYPES[name])


def problems(value, schema, root: dict | None = None, at: str = "", depth: int = 0) -> list[str]:
    """What is wrong with `value`, each with the place in it; [] when it matches."""
    root = schema if root is None else root
    where = at or "the answer"
    if schema is True:
        return []
    if schema is False:
        return [f"{where} must not be there"]
    if depth > MAX_DEPTH:
        return [f"{where} is nested too deep"]
    out: list[str] = []

    def inside(part, val=value, place=at) -> list[str]:
        return problems(val, part, root, place, depth + 1)

    if "$ref" in schema:
        out += inside(_follow(schema["$ref"], root))
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is(value, n) for n in names):
            return [*out, f"{where} must be {' or '.join(names)}"]
    if "enum" in schema and not any(_same(value, v) for v in schema["enum"]):
        out.append(f"{where} must be one of {json.dumps(schema['enum'], ensure_ascii=False)}")
    if "const" in schema and not _same(value, schema["const"]):
        out.append(f"{where} must be {json.dumps(schema['const'], ensure_ascii=False)}")
    if isinstance(value, dict):
        out += [f"{where} lacks {key}" for key in schema.get("required", []) if key not in value]
        listed = schema.get("properties", {})
        for key, val in value.items():
            place = f"{at}.{key}" if at else key
            if key in listed:
                out += inside(listed[key], val, place)
            elif "additionalProperties" in schema:
                out += inside(schema["additionalProperties"], val, place)
    if isinstance(value, list):
        for i, val in enumerate(value if "items" in schema else []):
            out += inside(schema["items"], val, f"{at}[{i}]")
        if schema.get("uniqueItems") and any(_same(a, b) for i, a in enumerate(value) for b in value[:i]):
            out.append(f"{where} has the same item twice")
    size = {"minItems": list, "maxItems": list, "minLength": str, "maxLength": str}
    for key, kind in size.items():
        if key in schema and isinstance(value, kind) and (len(value) < schema[key] if key[:3] == "min" else len(value) > schema[key]):
            out.append(f"{where} must have at {'least' if key[:3] == 'min' else 'most'} {schema[key]} {'items' if kind is list else 'characters'}")
    if isinstance(value, str) and "pattern" in schema and not re.search(schema["pattern"], value):
        out.append(f"{where} must match {schema['pattern']}")
    if _is(value, "number"):
        for key, bad, text in (("minimum", lambda v, n: v < n, "at least"), ("maximum", lambda v, n: v > n, "at most"),
                               ("exclusiveMinimum", lambda v, n: v <= n, "more than"), ("exclusiveMaximum", lambda v, n: v >= n, "less than")):
            if key in schema and bad(value, schema[key]):
                out.append(f"{where} must be {text} {schema[key]}")
        if "multipleOf" in schema and not _multiple(value, schema["multipleOf"]):
            out.append(f"{where} must be a multiple of {schema['multipleOf']}")
    for part in schema.get("allOf", []):
        out += inside(part)
    for key in ("anyOf", "oneOf"):
        if key in schema:
            tries = [inside(part) for part in schema[key]]
            fits = sum(not t for t in tries)
            if not fits:
                out.append(f"{where} fits none of the allowed forms ({min(tries, key=len)[0]})")
            elif key == "oneOf" and fits > 1:
                out.append(f"{where} fits more than one form")
    if "not" in schema and not inside(schema["not"]):
        out.append(f"{where} has a form that is not allowed")
    return out


def _multiple(value, step) -> bool:
    return Fraction(str(value)) % Fraction(str(step)) == 0  # as written: 0.3 is a multiple of 0.1


def _strict(text: str):
    """JSON without NaN, Infinity or a number too big to hold."""
    def refuse(name):
        raise ValueError(f"{name} is not JSON")

    def number(digits):
        value = float(digits)
        if math.isinf(value):
            raise ValueError("a number is too big")
        return value
    return json.loads(text, parse_constant=refuse, parse_float=number)


def read(answer: str, schema: dict) -> tuple[object, list[str]]:
    """(the value in the model's answer, what is wrong with it). A code block or a sentence around the JSON is dropped."""
    answer = answer.strip()
    blocks = re.findall(r"```(?:json)?[ \t]*\n(.*?)\n[ \t]*```", answer, re.S | re.I)
    cuts = [answer[answer.find(a):answer.rfind(b) + 1] for a, b in ("{}", "[]") if 0 <= answer.find(a) < answer.rfind(b)]
    first = None
    for text in (answer, *reversed(blocks), *sorted(cuts, key=len, reverse=True)):
        try:
            value = _strict(text)
            wrong = problems(value, schema)
        except (ValueError, RecursionError):
            continue
        if not wrong:
            return value, []
        first = first or (value, wrong)
    return first or (None, ["the answer is not JSON"])


def ask_for(schema: dict) -> str:
    return ("\n\n<note>A program reads your last message. When the work is done, that message must be only JSON, without any "
            f"other text, and match this JSON Schema:\n{json.dumps(schema, ensure_ascii=False)}</note>")


def correct(wrong: list[str]) -> str:
    return ("Your last message does not match the JSON Schema: " + "; ".join(wrong[:12])[:2000]
            + ". Send only the corrected JSON, without any other text.")
