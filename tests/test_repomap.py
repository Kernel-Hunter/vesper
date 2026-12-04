"""The repo map (repomap.py). Offline."""
from vesper import prompts, repomap
from vesper.workspace import Workspace


def test_the_most_used_file_comes_first_with_its_definitions(tmp_path):
    (tmp_path / "core.py").write_text("class Engine:\n    def start(self):\n        pass\n\ndef helper():\n    pass\n")
    for n in range(3):
        (tmp_path / f"use{n}.py").write_text(f"from core import Engine, helper\n\ndef job{n}():\n    Engine().start()\n")
    (tmp_path / "web.ts").write_text("export function render(x: number) {\n  return x\n}\n")
    (tmp_path / "notes.md").write_text("class NotCode:\n")
    text = repomap.build(Workspace(tmp_path))
    assert text.startswith("core.py:\n  1: class Engine:\n  5: def helper():")  # top level only
    assert "web.ts:\n  1: export function render(x: number) {" in text and "NotCode" not in text
    assert len(repomap.build(Workspace(tmp_path), max_chars=40).splitlines()) <= 6


def test_it_is_in_the_prompt_unless_turned_off(tmp_path, monkeypatch):
    (tmp_path / "app.py").write_text("def serve():\n    pass\n")
    assert "# Repository map" in prompts.agent_system_prompt(tmp_path) and "serve" in prompts.agent_system_prompt(tmp_path)
    monkeypatch.setattr("vesper.onboarding.load_config", lambda: {"repo_map": False})
    assert "# Repository map" not in prompts.agent_system_prompt(tmp_path)
    empty = tmp_path / "empty"
    empty.mkdir()
    assert repomap.build(Workspace(empty)) == ""
