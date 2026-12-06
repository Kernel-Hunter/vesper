"""The opt-in labs: manifest loads, install lays down skill + wordlists, status reflects it."""

from __future__ import annotations

from pathlib import Path

from vesper import labs


def test_pentest_lab_is_bundled():
    ids = [m["id"] for m in labs.available()]
    assert "pentest" in ids
    m = labs.manifest("pentest")
    assert m is not None
    assert m["skill"] == "pentest"
    assert m["tools"]["mac"]["packages"]  # a toolkit for every OS
    assert m["tools"]["linux"]["packages"]
    assert m["tools"]["windows"]["packages"]
    assert any(w["name"] == "common.txt" for w in m["wordlists"])
    assert m.get("authorization")  # an opt-in lab states its scope


def test_os_key_maps_platforms(monkeypatch):
    import platform
    for sys_name, key in [("Darwin", "mac"), ("Windows", "windows"), ("Linux", "linux")]:
        monkeypatch.setattr(platform, "system", lambda n=sys_name: n)
        assert labs.os_key() == key


def test_status_before_install_is_not_installed():
    st = labs.status("pentest")
    assert st is not None
    assert st["installed"] is False
    assert st["skill"] is False


def test_install_lays_down_skill_and_wordlists(monkeypatch):
    # offline: no package manager, no network
    monkeypatch.setattr(labs, "_run", lambda cmd, timeout=1800: (True, ""))
    monkeypatch.setattr(labs, "_download", lambda url: b"alpha\nbravo\ncharlie\n")

    events = list(labs.install("pentest", include_large=False, want_docker=False))
    kinds = [e for e, _ in events]
    assert kinds[0] == "start"
    assert kinds[-1] == "done"

    home = Path(labs._home())
    assert (home / "skills" / "pentest" / "SKILL.md").is_file()
    wl = labs.wordlist_dir("pentest")
    assert (wl / "common.txt").read_text() == "alpha\nbravo\ncharlie\n"
    # a large wordlist is skipped unless include_large
    assert not (wl / "rockyou.txt").is_file()
    assert (labs.lab_home("pentest") / "installed.json").is_file()

    st = labs.status("pentest")
    assert st["installed"] is True
    assert st["skill"] is True
    assert st["wordlists_ok"] >= 1


def test_installed_skill_is_discoverable_by_commands(monkeypatch):
    from vesper import commands
    monkeypatch.setattr(labs, "_run", lambda cmd, timeout=1800: (True, ""))
    monkeypatch.setattr(labs, "_download", lambda url: b"x\n")
    list(labs.install("pentest", include_large=False, want_docker=False))

    names = [s["name"] for s in commands.find_skills(Path.home())]
    assert "pentest" in names


def test_uninstall_removes_skill_and_wordlists(monkeypatch):
    monkeypatch.setattr(labs, "_run", lambda cmd, timeout=1800: (True, ""))
    monkeypatch.setattr(labs, "_download", lambda url: b"x\n")
    list(labs.install("pentest", include_large=False, want_docker=False))

    out = labs.uninstall("pentest")
    assert out["ok"] is True
    assert not (Path(labs._home()) / "skills" / "pentest").exists()
    assert not labs.lab_home("pentest").exists()


def test_unknown_lab_is_handled():
    assert labs.manifest("nope") is None
    assert labs.status("nope") is None
    events = list(labs.install("nope"))
    assert events[0][0] == "error"
    assert labs.uninstall("nope")["ok"] is False
