"""The one-time star hint (star.py): after the fifth interactive session, once, never when piped."""
import json

import pytest

from vesper import star


@pytest.fixture
def tty(tmp_path, monkeypatch):
    monkeypatch.setattr(star, "_file", lambda: tmp_path / "cache" / "star.json")
    monkeypatch.setattr(star, "_quiet", lambda: False)
    return tmp_path / "cache" / "star.json"


def test_hint_comes_after_the_fifth_session_and_only_once(tty):
    for _ in range(star.SESSIONS_NEEDED - 1):
        assert star.after_session() is None
    assert star.after_session() == star.HINT
    assert all(star.after_session() is None for _ in range(10))
    assert json.loads(tty.read_text())["shown"] is True


def test_count_is_remembered_between_runs(tty):
    tty.parent.mkdir(parents=True)
    tty.write_text(json.dumps({"sessions": star.SESSIONS_NEEDED - 1}))
    assert star.after_session() == star.HINT


def test_garbage_state_starts_again(tty):
    tty.parent.mkdir(parents=True)
    tty.write_text("not json")
    assert star.after_session() is None


def test_silent_and_not_counted_when_not_interactive(tmp_path, monkeypatch):
    monkeypatch.setattr(star, "_file", lambda: tmp_path / "star.json")
    monkeypatch.delenv("VESPER_FAKE_LLM", raising=False)
    # pytest's stdin is not a terminal, so this is the piped case
    for _ in range(star.SESSIONS_NEEDED + 2):
        assert star.after_session() is None
    assert not (tmp_path / "star.json").exists()


@pytest.mark.parametrize("name", ["CI", "VESPER_FAKE_LLM", "VESPER_NO_STAR_HINT"])
def test_switches_silence_it(name, monkeypatch):
    monkeypatch.setenv(name, "1")
    assert star._quiet()


def test_unwritable_state_never_repeats_the_hint(tty, monkeypatch):
    def boom(*a, **k):
        raise OSError("read-only")

    monkeypatch.setattr(star.Path, "write_text", boom)
    for _ in range(star.SESSIONS_NEEDED + 1):
        assert star.after_session() is None
