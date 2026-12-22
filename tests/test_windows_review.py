"""Defects found while reviewing the Windows fixes."""

import io
import os
import shlex
import sys
import threading
import urllib.error

import pytest

from vesper import desktop, labs, localmodels as lm, mcp, providers


class _Resp(io.BytesIO):
    status = 200

    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_a_second_download_of_the_same_file_is_refused(monkeypatch, tmp_path):
    started, release = threading.Event(), threading.Event()

    def fake_open(req, timeout=0, context=None):
        started.set()
        release.wait(10)
        return _Resp(b"abc")

    monkeypatch.setattr(lm.urllib.request, "urlopen", fake_open)
    dest = tmp_path / "m.gguf"
    first = threading.Thread(target=lm._download, args=("https://huggingface.co/x", dest, lambda m: None))
    first.start()
    try:
        assert started.wait(10)
        with pytest.raises(OSError, match="already downloading"):
            lm._download("https://huggingface.co/x", dest, lambda m: None)
    finally:
        release.set()
        first.join(10)
    assert dest.read_bytes() == b"abc"


def test_the_hugging_face_token_is_not_sent_to_the_redirect_host(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setenv("HF_TOKEN", "test-token")
    monkeypatch.setattr(lm.urllib.request, "urlopen",
                        lambda req, timeout=0, context=None: seen.append(req) or _Resp(b"abc"))
    lm._download("https://huggingface.co/x", tmp_path / "m.gguf", lambda m: None)
    assert seen[0].get_header("Authorization") == "Bearer test-token"
    assert "Authorization" in seen[0].unredirected_hdrs and "Authorization" not in seen[0].headers


def test_a_part_file_longer_than_the_real_file_is_downloaded_again(monkeypatch, tmp_path):
    dest = tmp_path / "m.gguf"
    (tmp_path / "m.gguf.part").write_bytes(b"0123456789")

    def fake_open(req, timeout=0, context=None):
        if req.get_header("Range"):
            raise urllib.error.HTTPError(req.full_url, 416, "range", {"Content-Range": "bytes */4"}, None)
        return _Resp(b"good")

    monkeypatch.setattr(lm.urllib.request, "urlopen", fake_open)
    monkeypatch.setattr(lm.time, "sleep", lambda s: None)
    lm._download("https://huggingface.co/x", dest, lambda m: None)
    assert dest.read_bytes() == b"good"


def test_a_chatty_command_still_hits_its_timeout():
    code = "import time\nfor i in range(200):\n print(i, flush=True); time.sleep(0.05)"
    gen = lm._stream([sys.executable, "-c", code], timeout=1)
    started = lm.time.monotonic()
    while True:
        try:
            next(gen)
        except StopIteration as done:
            assert done.value[0] is None
            break
    assert lm.time.monotonic() - started < 5


def test_a_start_script_in_a_folder_with_spaces_is_registered_quoted(monkeypatch, tmp_path):
    saved = {}
    from vesper import onboarding
    monkeypatch.setattr(onboarding, "save_config", lambda d: saved.update(d))
    monkeypatch.setattr(lm, "_local_servers", lambda: {})
    monkeypatch.setattr(lm, "_win", lambda: False)
    script = tmp_path / "My Disk" / "start-m.sh"
    lm._register({"id": "m"}, script)
    assert shlex.split(saved["local_servers"]["colibri/m"]) == [str(script)]


@pytest.mark.skipif(sys.platform == "win32", reason="posix behaviour")
def test_a_browser_that_fails_at_once_does_not_leave_vesper_waiting(monkeypatch):
    class Failed:
        returncode = 1

        def __init__(self, *a, **k):
            pass

        def wait(self):
            return 1

    monkeypatch.setattr(desktop, "_browser_candidates", lambda: ["/bin/false"])
    monkeypatch.setattr(desktop.subprocess, "Popen", Failed)
    monkeypatch.setattr(desktop.time, "sleep", lambda s: pytest.fail("kept waiting on a browser that never opened"))
    assert desktop._app_mode_browser("http://127.0.0.1:1/") is False


def _labs_calls(monkeypatch, inspect):
    calls = []

    def run(cmd, timeout=1800):
        calls.append(cmd)
        return (True, inspect) if cmd[1] == "inspect" else (True, "")

    monkeypatch.setattr(labs, "_run", run)
    list(labs._keep_container_running("vesper-kali", "kali"))
    return [c[1] for c in calls]


def test_a_leftover_install_container_is_replaced(monkeypatch):
    assert _labs_calls(monkeypatch, 'false ["bash","-lc","apt-get update"]') == ["inspect", "rm", "run"]


def test_a_stopped_long_running_container_is_started(monkeypatch):
    assert _labs_calls(monkeypatch, 'false ["sleep","infinity"]') == ["inspect", "start"]


def test_ollama_is_started_on_the_configured_port(monkeypatch):
    seen = {}
    answers = iter([False, True])
    monkeypatch.delenv("VESPER_NO_OLLAMA_START", raising=False)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9999/v1")
    monkeypatch.setattr(providers, "ollama_up", lambda *a: next(answers))
    monkeypatch.setattr(providers, "ollama_binary", lambda: "/usr/local/bin/ollama")
    monkeypatch.setattr(providers, "_OLLAMA_TRIED", float("-inf"))
    monkeypatch.setattr(providers.subprocess, "Popen", lambda *a, **k: seen.update(k))
    assert providers.start_ollama(wait=2)
    assert seen["env"]["OLLAMA_HOST"] == "127.0.0.1:9999"


def test_a_program_in_the_current_folder_does_not_replace_one_on_path(monkeypatch, tmp_path):
    name = "mytool.cmd" if sys.platform == "win32" else "mytool"
    tools, project = tmp_path / "tools", tmp_path / "project"
    for folder in (tools, project):
        folder.mkdir()
        (folder / name).write_text("#!/bin/sh\n")
        (folder / name).chmod(0o755)
    monkeypatch.chdir(project)
    expected = os.path.normcase(str(tools / name))
    for path in (str(tools), f".{os.pathsep}{tools}"):
        assert os.path.normcase(mcp.resolve_program(name, path)) == expected
    assert mcp.resolve_program("nothing-like-this", str(tools)) == "nothing-like-this"
