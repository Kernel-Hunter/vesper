"""The desktop app starts from Finder with a bare PATH; the engine takes the user's shell PATH."""

import os
import sys

import pytest

from vesper import desktop

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Windows apps inherit the full PATH")


def _shell(tmp_path, body):
    path = tmp_path / "shell"
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)
    return str(path)


def test_the_login_shells_path_is_added(monkeypatch, tmp_path):
    body = 'echo "motd noise"\nPATH="/opt/homebrew/bin:/usr/bin"\neval "$2"\n'
    monkeypatch.setenv("SHELL", _shell(tmp_path, body))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    desktop.adopt_login_path()
    assert os.environ["PATH"].split(os.pathsep) == ["/opt/homebrew/bin", "/usr/bin", "/bin"]


@pytest.mark.parametrize("body", ["exit 3\n", "sleep 30\n"])
def test_a_shell_that_fails_or_hangs_leaves_the_path_alone(monkeypatch, tmp_path, body):
    monkeypatch.setenv("SHELL", _shell(tmp_path, body))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    desktop.adopt_login_path(timeout=1)
    assert os.environ["PATH"] == "/usr/bin:/bin"
