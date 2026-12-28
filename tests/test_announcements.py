"""Messages from the makers of Vesper (announcements.py). Offline: the download is faked."""
import json
import time
from pathlib import Path

import pytest

from vesper import announcements, updates

PAGE = "https://github.com/Kernel-Hunter/vesper/releases/latest"


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A cache folder of its own, version 0.64.0 on Windows, and a file on GitHub the test writes."""
    monkeypatch.setattr(announcements, "_store", lambda: tmp_path / "cache" / "announcements.json")
    monkeypatch.setattr(updates, "current", lambda: "0.64.0")
    monkeypatch.setattr(updates, "checks_off", lambda: False)
    monkeypatch.setattr(announcements, "system", lambda: "windows")
    served = {"messages": [], "calls": 0}

    def download(timeout=5):
        served["calls"] += 1
        if served["messages"] is None:
            raise OSError("no network")
        return json.dumps({"messages": served["messages"]}).encode()

    monkeypatch.setattr(announcements, "_download", download)
    return served


def message(**more):
    return {"id": "a", "title": "Install this one by hand", "text": "The updater is broken.", "until": "2999-01-01", **more}


def test_a_message_shows_until_it_is_closed(world):
    world["messages"] = [message(url=PAGE, link="Download")]
    assert announcements.messages() == [{"id": "a", "title": "Install this one by hand", "text": "The updater is broken.",
                                         "url": PAGE, "link": "Download"}]
    announcements.close("a")
    assert announcements.messages() == []


def test_the_terminal_and_the_app_each_show_it(world):
    world["messages"] = [message()]
    announcements.close("a", "terminal")
    assert announcements.messages(where="terminal") == []
    assert len(announcements.messages()) == 1


@pytest.mark.parametrize("limits,shown", [
    ({}, True), ({"before": "0.64.0"}, False), ({"before": "0.65.0"}, True), ({"from": "0.64.0"}, True),
    ({"from": "0.65.0"}, False), ({"systems": ["windows"]}, True), ({"systems": ["macos", "linux"]}, False),
    ({"until": "2020-01-01"}, False), ({"where": ["terminal"]}, False), ({"where": ["app"]}, True)])
def test_who_sees_it(world, limits, shown):
    world["messages"] = [message(**limits)]
    assert bool(announcements.messages()) is shown


@pytest.mark.parametrize("broken", [
    {"id": ""}, {"id": 5}, {"title": ""}, {"text": None}, {"title": "x" * 200}, {"text": "x" * 900}, {"until": "soon"},
    {"until": None}, {"systems": "windows"}, {"systems": ["dos"]}, {"before": 64}, {"before": "next"}, {"where": ["mail"]},
    {"url": "https://example.com/"}, {"url": "javascript:alert(1)"}, {"url": "http://github.com/Kernel-Hunter/vesper/"},
    {"url": "https://github.com/Kernel-Hunter/vesper/../../other/thing"}, {"url": "https://github.com/Kernel-Hunter/vesper-2/"}])
def test_a_wrong_message_is_left_out_and_the_next_one_still_shows(world, broken):
    world["messages"] = [message(**broken), message(id="b")]
    assert [m["id"] for m in announcements.messages()] == ["b"]


def test_text_cannot_steer_the_terminal(world):
    world["messages"] = [message(text="one\x1b[2J two\x07\u202e", title="[red]T[/red]\x1b]0;x")]
    shown = announcements.messages()[0]
    assert "\x1b" not in shown["text"] + shown["title"] and "\x07" not in shown["text"] and "\u202e" not in shown["text"]


def test_github_is_asked_every_few_hours_and_offline_keeps_the_last_answer(world):
    assert announcements.messages(fetch=False) == [] and world["calls"] == 0
    world["messages"] = [message()]
    announcements.messages()
    announcements.messages()
    assert world["calls"] == 1
    saved = json.loads(announcements._store().read_text())
    announcements._store().write_text(json.dumps({**saved, "at": time.time() - announcements.CHECK_EVERY_S - 1}))
    world["messages"] = None
    assert len(announcements.messages()) == 1 and world["calls"] == 2
    announcements.messages()
    assert world["calls"] == 2  # a failure waits too


@pytest.mark.parametrize("raw", ["", "[]", "{", '{"messages": 4}', '{"messages": [3, null, "x"]}'])
def test_a_damaged_file_shows_nothing(world, monkeypatch, raw):
    monkeypatch.setattr(announcements, "_download", lambda timeout=5: raw.encode())
    assert announcements.messages() == []


def test_turning_update_checks_off_turns_messages_off(world, monkeypatch):
    world["messages"] = [message()]
    monkeypatch.setattr(updates, "checks_off", lambda: True)
    assert announcements.messages() == [] and world["calls"] == 0


def test_every_message_in_the_repository_is_valid():
    listed = json.loads((Path(__file__).parent.parent / "announcements.json").read_text(encoding="utf-8"))["messages"]
    assert [m["id"] for m in listed if announcements.read(m) is None] == []
    assert len({m["id"] for m in listed}) == len(listed)


def test_the_page_reads_and_closes_a_message(client, tmp_path, monkeypatch):
    local = tmp_path / "messages.json"
    local.write_text(json.dumps({"messages": [message()]}), encoding="utf-8")
    monkeypatch.setenv("VESPER_ANNOUNCEMENTS_FILE", str(local))
    monkeypatch.setattr(updates, "checks_off", lambda: False)
    monkeypatch.setattr(announcements, "_store", lambda: tmp_path / "cache" / "a.json")
    assert [m["id"] for m in client.get("/api/announcements").json()["messages"]] == ["a"]
    assert client.post("/api/announcements", json={"close": 5}).status_code == 400
    assert client.post("/api/announcements", json={"close": "a"}).status_code == 200
    assert client.get("/api/announcements").json() == {"messages": []}
    client.headers.pop("X-Token")
    assert client.get("/api/announcements").status_code in (401, 403)


def test_the_terminal_says_it_once(world, monkeypatch, capsys):
    from vesper import tui

    world["messages"] = [message(url=PAGE, title="Read [this]")]
    monkeypatch.setattr(updates, "check", lambda *a, **k: None)
    announcements.messages("terminal")
    said = []
    monkeypatch.setattr(tui.console, "print", lambda text, **k: said.append(str(text)))
    tui.update_notice()
    tui.update_notice()
    assert said == [f"Read [this]. The updater is broken. {PAGE}"]


def test_a_broken_answer_is_like_being_offline(world, monkeypatch):
    import http.client

    def cut(timeout=5):
        raise http.client.IncompleteRead(b"")

    monkeypatch.setattr(announcements, "_download", cut)
    assert announcements.messages() == []
