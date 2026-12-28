"""Update checks (updates.py). Offline: the GitHub call is faked."""
import json
import sys
import time

from vesper import updates


def test_versions_compare_as_numbers():
    assert updates.newer("v0.44.0", "0.43.9") and updates.newer("0.10.0", "0.9.9")
    assert not updates.newer("v0.43.0", "0.43.0") and not updates.newer("0.42.1", "0.43.0")


def test_github_is_asked_once_a_day_and_offline_keeps_the_last_answer(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "_cache", lambda: tmp_path / "update.json")
    monkeypatch.delenv("VESPER_FAKE_LLM", raising=False)
    monkeypatch.setattr(updates, "current", lambda: "0.43.0")
    calls = []
    monkeypatch.setattr(updates, "latest_tag", lambda timeout=5: calls.append(1) or "v0.44.0")
    assert updates.check(fetch=False) is None  # nothing known yet, and no network
    assert updates.check() == {"current": "0.43.0", "latest": "0.44.0", "available": True}
    assert updates.check()["available"] and len(calls) == 1  # cached for a day
    saved = json.loads((tmp_path / "update.json").read_text())
    (tmp_path / "update.json").write_text(json.dumps({**saved, "at": time.time() - 2 * updates.CHECK_EVERY_S}))

    def offline(timeout=5):
        raise OSError("no network")

    monkeypatch.setattr(updates, "latest_tag", offline)
    assert updates.check()["latest"] == "0.44.0"


def test_checks_can_be_turned_off(monkeypatch):
    monkeypatch.setenv("VESPER_NO_UPDATE_CHECK", "1")
    assert updates.check() is None


def test_a_copy_not_installed_by_the_script_does_not_update_itself(monkeypatch):
    monkeypatch.setattr(updates, "_uv", lambda: None)
    assert updates.install_command("v1.0.0") is None
    ok, message = updates.install("v1.0.0")
    assert not ok and ("install.ps1" if sys.platform == "win32" else "install.sh") in message


def test_the_windows_script_gets_a_console(tmp_path, monkeypatch):
    """Without one `tasklist | find` never ends, and no update was ever installed (until 0.63.0)."""
    started = {}
    monkeypatch.setattr(updates, "_cache", lambda: tmp_path / "update.json")
    monkeypatch.setattr(updates, "_helper", None)
    monkeypatch.setattr(updates.subprocess, "Popen", lambda args, **how: started.update(how, args=args))
    updates._windows_helper(["uv", "tool", "install", "x"])
    assert started["creationflags"] & 0x08000000 and not started["creationflags"] & 0x8
