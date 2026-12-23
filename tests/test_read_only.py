"""--read-only: a run that reads files below its folder and can do nothing else. Offline."""
import pytest

from vesper import subagents
from vesper import workspace as wsmod
from vesper.workspace import ToolError, Workspace


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / ".git").mkdir()
    (root / ".git/config").write_text("needle token")
    (root / "src/a.txt").write_text("needle inside")
    out = tmp_path / "out"
    out.mkdir()
    (out / "secret.txt").write_text("needle outside")
    (root / "file.txt").symlink_to(out / "secret.txt")
    (root / "folder").symlink_to(out, target_is_directory=True)
    (root / "alias.txt").symlink_to(root / "src/a.txt")
    return Workspace(root, mode="yolo", confined=True)


def test_only_tools_that_read_are_there(ws):
    names = {t.name for t in ws.tools()}
    assert names == {"list_files", "read_file", "glob", "grep", "update_tasks"}
    child = subagents._helper_workspace(ws)
    assert child.confined and {t.name for t in child.tools()} == names


@pytest.mark.parametrize("path", ["../out/secret.txt", "/etc/hosts", "~/.ssh", "file.txt", "folder/secret.txt", "folder", "..", ".git/config", "src/../../out", "/proc/self/environ"])
def test_nothing_outside_can_be_read(ws, path):
    for tool in (ws.read_file, ws.list_files, lambda p: ws.grep("needle", p), lambda p: ws.glob("*", p)):
        with pytest.raises(ToolError, match="outside"):
            tool(path)


def test_searches_and_lists_do_not_follow_links_out(ws, tmp_path):
    assert "inside" in ws.grep("needle") and "outside" not in ws.grep("needle") and "token" not in ws.grep("needle")
    assert "secret.txt" not in ws.list_files(".", 5) and "a.txt" in ws.glob("**/*.txt") and "inside" in ws.read_file("alias.txt")
    with pytest.raises(ToolError):
        ws.glob(f"{tmp_path}/out/*.txt")


def test_a_key_at_the_cut_is_hidden(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_abcdefghijklmnopqrstuvwxyz123456")
    key = "gsk_abcdefghijklmnopqrstuvwxyz123456"
    (tmp_path / "log.txt").write_text("x" * 280 + key + "\n" + "y" * (wsmod.MAX_LINE_CHARS - 20) + key)
    tool = {t.name: t for t in Workspace(tmp_path).tools()}
    assert "gsk_abc" not in tool["grep"].invoke({"pattern": "x"}) and "gsk_abc" not in tool["read_file"].invoke({"path": "log.txt"})
    half = wsmod.MAX_OUTPUT_CHARS // 2
    assert "gsk_abc" not in wsmod._middle("z" * (half - 20) + key + "z" * half * 2)
