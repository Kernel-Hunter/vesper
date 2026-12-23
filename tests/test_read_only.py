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


def test_the_prompt_takes_in_nothing_from_outside(ws, tmp_path, monkeypatch):
    from vesper import prompts
    root, out = ws.root, tmp_path / "out"
    (out / "a.py").write_text("def outside_name(token='abc123'):\n    pass\n")
    (out / "SKILL.md").write_text("---\nname: x\ndescription: outside words\n---\noutside body")
    (out / "AGENTS.md").write_text("outside rules")
    (tmp_path / ".git").mkdir()
    (tmp_path / "AGENTS.md").write_text("parent folder words")
    (root / "a.py").symlink_to(out / "a.py")
    (root / "b.py").write_text("def inside_name():\n    pass\n")
    (root / ".vesper/skills/x").mkdir(parents=True)
    (root / ".vesper/skills/x/SKILL.md").symlink_to(out / "SKILL.md")
    (root / "CLAUDE.md").symlink_to(out / "AGENTS.md")
    (root / "AGENTS.md").write_text("inside rules\n@.git/config\n@../out/AGENTS.md")
    text = prompts.agent_system_prompt(root, confined=True)
    assert "inside_name" in text and "inside rules" in text
    for word in ("outside_name", "abc123", "outside words", "outside rules", "parent folder words", "needle token"):
        assert word not in text, word


def test_a_confined_session_starts_no_servers_and_pulls_in_no_skill(ws, monkeypatch):
    from langchain_core.messages import AIMessage
    from test_limits import Model
    from vesper import commands, mcp
    from vesper.coder import Session
    called = []
    monkeypatch.setattr(mcp, "manager", lambda: called.append("mcp"))
    monkeypatch.setattr(commands, "skill_note", lambda *a: called.append("skill"))
    session = Session(Model(messages=iter([AIMessage("fine")])), ws, None)
    events = list(session.ask("use the x skill"))
    assert not called and any(kind == "token" and "fine" in str(data) for kind, data in events), events
