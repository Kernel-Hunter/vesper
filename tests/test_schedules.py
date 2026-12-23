"""Scheduled recipes (schedules.py). Offline: fake clock, fake spawn, and the fake model."""
import datetime as dt
import json
import os
import sys
import time

import pytest

from vesper import schedules as sc


def at(day, hour=0, minute=0):
    """A local time in the week of Monday 2 Nov 2026 (day 0 = Monday)."""
    return dt.datetime(2026, 11, 2 + day, hour, minute).timestamp()


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    """No real login job, and a home folder of its own for each test."""
    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    calls = []
    monkeypatch.setattr(sc, "install_job", lambda: calls.append("install"))
    monkeypatch.setattr(sc, "remove_job", lambda: calls.append("remove"))
    monkeypatch.setattr(sc, "job_installed", lambda: "install" in calls and calls[-1] != "remove")
    return calls


@pytest.mark.parametrize("text, spec", [
    ("every 30m", {"every": 1800}), ("every 2 hours", {"every": 7200}), ("hourly", {"every": 3600}),
    ("09:00", {"days": list(range(7)), "hour": 9, "minute": 0}),
    ("daily 9:05", {"days": list(range(7)), "hour": 9, "minute": 5}),
    ("Weekdays 08:30", {"days": [0, 1, 2, 3, 4], "hour": 8, "minute": 30}),
    ("weekends 10:00", {"days": [5, 6], "hour": 10, "minute": 0}),
    ("thu,mon 23:59", {"days": [0, 3], "hour": 23, "minute": 59}),
])
def test_when_is_parsed(text, spec):
    assert sc.parse_when(text) == spec


@pytest.mark.parametrize("text", ["every 30s", "daily 25:00", "funday 09:00", "tomorrow", "mon 9:00 pm"])
def test_bad_when_is_refused(text):
    with pytest.raises(sc.ScheduleError):
        sc.parse_when(text)


def test_a_missed_slot_runs_once_and_intervals_count_from_the_last_run():
    recipe = {"when": "weekdays 09:00", "created": at(0, 8)}
    assert not sc.is_due(recipe, at(0, 8, 59))
    assert sc.is_due(recipe, at(0, 9))
    assert sc.is_due(recipe, at(2, 10))  # asleep since Monday: one run on waking, not three
    recipe["last_run"] = at(2, 10)
    assert not sc.is_due(recipe, at(2, 23)) and not sc.is_due(recipe, at(3, 8, 59))
    assert sc.is_due(recipe, at(3, 9))
    assert not sc.is_due({"when": "weekdays 09:00", "created": at(4, 10)}, at(6, 12))  # the weekend
    assert sc.next_time({"when": "weekdays 09:00"}, at(4, 10)) == at(7, 9)
    every = {"when": "every 2h", "created": at(0, 8)}
    assert not sc.is_due(every, at(0, 9, 59)) and sc.is_due(every, at(0, 10))
    assert sc.next_time(every, at(0, 9)) == at(0, 10)
    assert not sc.is_due({**every, "paused": True}, at(1))


def test_tick_starts_each_due_recipe_once(tmp_path, jobs):
    sc.add("a", "say hi", tmp_path, "every 1m", now=at(0, 8))
    sc.add("b", "say bye", tmp_path, "daily 12:00", now=at(0, 8))
    started = []

    def spawn(name):
        started.append(name)
        return 999999  # a pid that is not running

    assert sc.tick(at(0, 8, 1), spawn) == ["a"]
    assert sc.tick(at(0, 8, 1), spawn) == []  # the same minute again: nothing new
    assert sc.tick(at(0, 12, 5), spawn) == ["a", "b"]
    sc.update("a", pid=os.getpid())  # still running: skipped
    assert sc.tick(at(0, 13), spawn) == []
    with pytest.raises(sc.ScheduleError):
        sc.add("b", "again", tmp_path, "hourly")
    with pytest.raises(sc.ScheduleError):
        sc.add("c", "x", tmp_path / "missing", "hourly")


def test_a_run_is_saved_as_a_conversation(tmp_path, jobs, monkeypatch):
    monkeypatch.setenv("VESPER_FAKE_LLM", "1")
    sc.add("hello", "Say hello", tmp_path, "daily 09:00")
    result = sc.run("hello", limit=120)
    assert result["ok"], result
    from vesper.store import Store

    saved = Store(sc.home() / "vesper.db").get_session(result["session"])
    assert saved["source"] == "schedule" and saved["title"].startswith("hello · ")
    recipe = sc.load()[0]
    assert recipe["pid"] is None and recipe["last"]["session"] == result["session"] and recipe["last_run"]
    assert sc.describe(recipe, recipe["last"]["at"] + 60)["last"].startswith("ok")


def test_a_run_that_hangs_is_stopped(tmp_path, jobs, monkeypatch):
    sc.add("slow", "x", tmp_path, "hourly")
    monkeypatch.setattr(sc, "vesper_command", lambda: [sys.executable, "-c", "import time; time.sleep(60)"])
    result = sc.run("slow", limit=1)
    assert not result["ok"] and "Stopped" in result["error"]
    assert "failed" in sc.describe(sc.load()[0], result["at"] + 5)["last"]


def test_the_command(tmp_path, jobs, capsys):
    assert sc.command(["add", "nightly", "-C", str(tmp_path), "--every", "2h", "check", "the", "build"]) == 0
    assert jobs == ["install"]
    assert sc.command(["add", "bad", "-C", str(tmp_path), "--at", "noon", "x"]) == 2
    capsys.readouterr()
    sc.command(["list", "--json"])
    rows = json.loads(capsys.readouterr().out)
    assert [(r["name"], r["when"], r["mode"], r["prompt"]) for r in rows] == [
        ("nightly", "every 2h", "ask", "check the build")]
    assert sc.command(["pause", "nightly"]) == 0 and sc.load()[0]["paused"]
    assert sc.command(["rm", "nightly"]) == 0 and sc.load() == [] and jobs[-1] == "remove"
    assert sc.command(["rm", "nightly"]) == 2


def test_the_login_job_files():
    plist = sc.plist_text(["/usr/bin/python3", "-c", "x", "schedule", "tick"], sc.log_path())
    assert "<key>StartInterval</key><integer>60</integer>" in plist and "<key>PATH</key>" in plist
    assert "KeepAlive" not in plist
    service, timer = sc.unit_texts(["/usr/bin/python3", "-c", "import sys; x", "schedule", "tick"], sc.log_path())
    assert "Type=oneshot" in service and '"import sys; x"' in service and "OnCalendar=minutely" in timer


def test_the_slash_command_adds_in_the_current_folder(tmp_path, jobs, monkeypatch, capsys):
    from vesper import tui

    monkeypatch.setenv("VESPER_FAKE_LLM", "1")
    (tmp_path / "proj").mkdir()
    app = tui.App(tmp_path / "proj", "ask", {}, None)
    app.schedule('add notes --every 5m "list the TODO comments"')
    assert sc.load()[0]["folder"] == str((tmp_path / "proj").resolve())
    app.schedule("")
    assert "notes" in capsys.readouterr().out
    app.schedule("add --nonsense")  # argparse's error is printed, the prompt stays up


def test_starting_one_by_hand_and_changing_it(tmp_path, jobs, monkeypatch):
    started = []
    monkeypatch.setattr(sc, "_spawn", lambda name: started.append(name) or os.getpid())
    sc.add("nightly", "Check the build", tmp_path, "daily 03:00", now=at(0, 1))
    sc.start("nightly")
    assert started == ["nightly"] and sc.describe(sc.load()[0], time.time())["running"]
    with pytest.raises(sc.ScheduleError, match="already running"):
        sc.start("nightly")
    sc.update("nightly", pid=None, last_run=at(0, 3))
    # A new time that already passed today waits for tomorrow; it is not a run that was missed.
    sc.change("nightly", when="daily 08:00", prompt=" New text ", mode="yolo", now=at(1, 9))
    recipe = sc.load()[0]
    assert (recipe["when"], recipe["prompt"], recipe["mode"]) == ("daily 08:00", "New text", "yolo")
    assert not sc.is_due(recipe, at(1, 9, 1)) and sc.is_due(recipe, at(2, 8))
    for bad in ({"when": "noon"}, {"prompt": " "}, {"mode": "root"}, {"folder": str(tmp_path / "gone")}, {"folder": " "}):
        with pytest.raises(sc.ScheduleError):
            sc.change("nightly", **bad)
    # Nor does a pause count as missed runs when it ends.
    sc.pause("nightly", True)
    assert not sc.is_due(sc.load()[0], at(3, 8))
    sc.pause("nightly", False, now=at(3, 9))
    assert not sc.is_due(sc.load()[0], at(3, 10)) and sc.is_due(sc.load()[0], at(4, 8))


def test_the_packaged_app_starts_runs_with_its_own_program(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", "/Applications/Vesper.app/Contents/Resources/engine/vesper-engine")
    monkeypatch.delenv("APPIMAGE", raising=False)
    assert sc.vesper_command() == [sys.executable, "--cli"] and sc.job_command() == [sys.executable, "--cli"]
    # An AppImage and an app opened from its disk image are gone from that path after they quit.
    monkeypatch.setattr(sc.shutil, "which", lambda name: None)
    monkeypatch.setenv("APPIMAGE", "/home/a/Vesper.AppImage")
    assert sc.job_command() is None and "while Vesper is open" in sc.install_job()
    monkeypatch.delenv("APPIMAGE")
    monkeypatch.setattr(sys, "executable", "/private/var/folders/x/AppTranslocation/y/Vesper.app/vesper-engine")
    assert sc.job_command() is None
    monkeypatch.setattr(sc.shutil, "which", lambda name: "/home/a/.local/bin/vesper")
    assert sc.job_command() == ["/home/a/.local/bin/vesper"]


def test_the_engine_passes_terminal_commands_on():
    import subprocess
    from pathlib import Path

    entry = Path(__file__).resolve().parent.parent / "packaging" / "engine_entry.py"
    done = subprocess.run([sys.executable, str(entry), "--cli", "schedule", "list", "--json"], capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stdout.strip()) == (0, "[]"), done.stderr


def test_the_open_app_starts_what_is_due(tmp_path, jobs, monkeypatch):
    ticks = []
    monkeypatch.setattr(sc, "tick", lambda: ticks.append(1) if len(ticks) else ticks.append(1) or 1 / 0)
    stop = sc.keep_ticking(every=0.02)
    time.sleep(0.15)
    assert not ticks  # no recipes: nothing to look at
    sc.add("a", "x", tmp_path, "hourly")
    deadline = time.time() + 5
    while len(ticks) < 3 and time.time() < deadline:
        time.sleep(0.02)
    stop.set()
    assert len(ticks) >= 3  # and one bad round does not end it


def test_the_app_manages_schedules(tmp_path, jobs, monkeypatch):
    from fastapi.testclient import TestClient

    from vesper import server

    monkeypatch.setattr(sc, "_spawn", lambda name: os.getpid())
    client = TestClient(server.create_app("t", engine=server.Engine()), headers={"X-Token": "t", "Host": "127.0.0.1"})

    def post(**body):
        return client.post("/api/schedules", json=body)

    assert client.get("/api/schedules").json()["schedules"] == []
    new = {"name": "standup", "prompt": "Sum up", "folder": str(tmp_path), "when": "weekdays 09:00", "mode": "plan"}
    got = post(action="add", **new).json()
    assert jobs == ["install"] and got["background"] is True
    [row] = got["schedules"]
    assert {k: row[k] for k in new} == {**new, "folder": str(tmp_path.resolve())}
    assert row["next_at"] > time.time() and not row["running"] and not row["paused"] and row["result"] is None
    assert post(action="add", **new).status_code == 400
    assert "Not a schedule" in post(action="add", **{**new, "name": "b", "when": "noon"}).json()["detail"]
    assert post(action="change", name="standup", when="every 2h").json()["schedules"][0]["when"] == "every 2h"
    assert post(action="pause", name="standup").json()["schedules"][0]["paused"]
    assert not post(action="resume", name="standup").json()["schedules"][0]["paused"]
    assert post(action="run", name="standup").json()["schedules"][0]["running"]
    assert post(action="nope", name="standup").status_code == 400 and post(action="run", name="gone").status_code == 400
    assert post(action="add", name=5).status_code == 400 and post(action="change", name="standup", when=3).status_code == 400
    assert post(action="remove", name="standup").json()["schedules"] == [] and jobs[-1] == "remove"


def test_a_run_that_fails_names_its_conversation(tmp_path, jobs, monkeypatch, capsys):
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel

    from vesper import tui

    class Broken(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, *args, **kwargs):
            raise RuntimeError("no such model")

    monkeypatch.setenv("VESPER_FAKE_LLM", "1")
    monkeypatch.setattr(tui, "read_piped", lambda has: "")
    monkeypatch.setattr(tui, "make_llm", lambda cfg: Broken(messages=iter([]), disable_streaming=True))
    assert tui.main(["-C", str(tmp_path), "--json", "Say hello"]) == 1
    last = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert last["type"] == "result" and not last["ok"] and "no such model" in last["error"]
    from vesper.store import Store

    assert Store().get_session(last["session"])["title"]


def test_a_run_that_dies_at_once_does_not_look_busy(tmp_path, jobs, monkeypatch):
    monkeypatch.setattr(sc, "vesper_command", lambda: [sys.executable, "-c", "pass"])
    sc.add("a", "x", tmp_path, "hourly")
    sc.start("a")
    deadline = time.time() + 10
    while sc.describe(sc.load()[0], time.time())["running"] and time.time() < deadline:
        time.sleep(0.05)
    assert not sc.describe(sc.load()[0], time.time())["running"]
    assert sc.tick(now=time.time() + 3601) == ["a"]
