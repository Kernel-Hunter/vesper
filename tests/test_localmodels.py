"""The local-model installer: catalog + machine fit, and an offline install run."""

from __future__ import annotations

import json
from pathlib import Path

from vesper import localmodels as lm


def test_catalog_has_uncensored_models_with_compat():
    cat = lm.catalog()
    ids = {m["id"] for m in cat}
    assert {"huihui-35b", "qwen3-14b-abliterated", "qwen3-32b-abliterated"} <= ids
    for m in cat:
        assert m["compat"]["status"] in ("good", "tight", "no", "unknown")
        assert m["compat"]["reason"]
        assert "installed" in m


def test_compat_tracks_ram():
    model = {"ram_min_gb": 24, "ram_good_gb": 32, "moe": False}
    assert lm.compat(model, {"ram_gb": 64})["status"] == "good"
    assert lm.compat(model, {"ram_gb": 26})["status"] == "tight"
    assert lm.compat(model, {"ram_gb": 16})["status"] == "no"
    assert lm.compat(model, {"ram_gb": 16})["fits"] is False
    assert lm.compat(model, {"ram_gb": 0})["status"] == "unknown"


def test_unknown_model_errors():
    events = list(lm.install("nope"))
    assert events[0][0] == "error"


def test_install_without_engine_clones_first_and_needs_git(monkeypatch, tmp_path):
    # No engine and no git: install() tries to fetch Colibri and stops asking for git.
    monkeypatch.setattr(lm, "ENGINE_DIR", tmp_path / "colibri")
    monkeypatch.setattr(lm, "_coli", lambda: None)
    monkeypatch.setattr(lm.shutil, "which", lambda name: None)
    events = list(lm.install("qwen3-14b-abliterated"))
    assert events[-1][0] == "error"
    assert "git" in events[-1][1]["message"].lower()


def test_install_downloads_converts_and_registers(monkeypatch, tmp_path):
    monkeypatch.setattr(lm, "MODELS_DIR", tmp_path / "colibri-models")
    monkeypatch.setattr(lm, "_coli", lambda: "/fake/coli")
    monkeypatch.setattr(lm, "_win", lambda: False)  # pin to the .sh path regardless of host OS
    monkeypatch.setattr(lm, "_download", lambda url, dest, cb: dest.write_bytes(b"GGUF"))

    def fake_run(cmd, **kw):
        # `coli import <gguf> --out <folder>` writes a .colibri; `coli setup` just succeeds.
        if "import" in cmd:
            out = Path(cmd[cmd.index("--out") + 1])
            (out / "model.colibri").write_bytes(b"COLIBRI")
        class R: returncode = 0; stdout = ""; stderr = ""
        return R()
    monkeypatch.setattr(lm.subprocess, "run", fake_run)

    events = list(lm.install("qwen3-14b-abliterated"))
    kinds = [e for e, _ in events]
    assert kinds[0] == "start"
    assert kinds[-1] == "done"
    assert "phase" in kinds  # includes the engine-setup phase

    folder = lm.MODELS_DIR / "qwen3-14b-abliterated"
    assert (folder / "Qwen3-14B-abliterated.Q4_K_M.gguf").is_file()
    assert list(folder.glob("*.colibri"))
    assert (lm.MODELS_DIR / "start-qwen3-14b-abliterated.sh").is_file()

    cfg = json.loads((Path(lm._config_path())).read_text())
    assert "colibri/qwen3-14b-abliterated" in cfg["local_servers"]
    assert "qwen3-14b-abliterated" in lm.installed_ids()


def test_install_engine_without_git_errors(monkeypatch, tmp_path):
    monkeypatch.setattr(lm, "ENGINE_DIR", tmp_path / "colibri")
    monkeypatch.setattr(lm.shutil, "which", lambda name: None)  # no coli, no git
    events = list(lm.install_engine())
    assert events[-1][0] == "error"
    assert "git" in events[-1][1]["message"].lower()


def test_install_engine_clones_and_builds(monkeypatch, tmp_path):
    engine = tmp_path / "colibri"
    monkeypatch.setattr(lm, "ENGINE_DIR", engine)
    monkeypatch.setattr(lm.shutil, "which", lambda name: "/usr/bin/git" if name == "git" else None)

    def fake_run(cmd, **kw):
        if "clone" in cmd:  # git clone <repo> <dest>: lay down the launcher
            (engine / "c").mkdir(parents=True, exist_ok=True)
            (engine / "c" / "coli").write_text("#!/usr/bin/env python3\n")
        class R: returncode = 0; stdout = ""; stderr = ""
        return R()
    monkeypatch.setattr(lm.subprocess, "run", fake_run)

    kinds = [e for e, _ in lm.install_engine()]
    assert kinds[0] == "start"
    assert kinds[-1] == "done"
    assert lm.engine_installed()
    assert lm._coli() == str(engine / "c" / "coli")


def test_install_engine_already_present_is_noop(monkeypatch, tmp_path):
    monkeypatch.setattr(lm, "ENGINE_DIR", tmp_path / "colibri")
    monkeypatch.setattr(lm, "_coli", lambda: "/usr/local/bin/coli")
    events = list(lm.install_engine())
    assert len(events) == 1 and events[0][0] == "done"


def test_coli_honours_colibri_home(monkeypatch, tmp_path):
    home = tmp_path / "mycheckout"
    (home / "c").mkdir(parents=True)
    (home / "c" / "coli").write_text("#!/usr/bin/env python3\n")
    monkeypatch.setattr(lm.shutil, "which", lambda name: None)
    monkeypatch.setenv("COLIBRI_HOME", str(home))
    assert lm._coli() == str(home / "c" / "coli")


def test_install_writes_cmd_script_on_windows(monkeypatch, tmp_path):
    monkeypatch.setattr(lm, "MODELS_DIR", tmp_path / "colibri-models")
    monkeypatch.setattr(lm, "_coli", lambda: "C:/colibri/c/coli.cmd")
    monkeypatch.setattr(lm, "_win", lambda: True)
    monkeypatch.setattr(lm, "_download", lambda url, dest, cb: dest.write_bytes(b"GGUF"))

    def fake_run(cmd, **kw):
        if "import" in cmd:
            (Path(cmd[cmd.index("--out") + 1]) / "model.colibri").write_bytes(b"C")
        class R: returncode = 0; stdout = ""; stderr = ""
        return R()
    monkeypatch.setattr(lm.subprocess, "run", fake_run)

    kinds = [e for e, _ in lm.install("qwen3-14b-abliterated")]
    assert kinds[-1] == "done"
    assert (lm.MODELS_DIR / "start-qwen3-14b-abliterated.cmd").is_file()
    assert not (lm.MODELS_DIR / "start-qwen3-14b-abliterated.sh").exists()
