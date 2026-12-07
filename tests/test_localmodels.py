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


def test_install_without_engine_reports_how_to_get_it(monkeypatch):
    monkeypatch.setattr(lm, "_coli", lambda: None)
    events = list(lm.install("qwen3-14b-abliterated"))
    assert events[0][0] == "error"
    assert "colibri" in events[0][1]["message"].lower()


def test_install_downloads_converts_and_registers(monkeypatch, tmp_path):
    monkeypatch.setattr(lm, "MODELS_DIR", tmp_path / "colibri-models")
    monkeypatch.setattr(lm, "_coli", lambda: "/fake/coli")
    monkeypatch.setattr(lm, "_download", lambda url, dest, cb: dest.write_bytes(b"GGUF"))

    def fake_run(cmd, **kw):
        # `coli import <gguf> --out <folder>` writes a .colibri into the folder
        out = Path(cmd[cmd.index("--out") + 1])
        (out / "model.colibri").write_bytes(b"COLIBRI")
        class R: returncode = 0; stdout = ""; stderr = ""
        return R()
    monkeypatch.setattr(lm.subprocess, "run", fake_run)

    events = list(lm.install("qwen3-14b-abliterated"))
    kinds = [e for e, _ in events]
    assert kinds[0] == "start"
    assert kinds[-1] == "done"

    folder = lm.MODELS_DIR / "qwen3-14b-abliterated"
    assert (folder / "Qwen3-14B-abliterated.Q4_K_M.gguf").is_file()
    assert list(folder.glob("*.colibri"))
    assert (lm.MODELS_DIR / "start-qwen3-14b-abliterated.sh").is_file()

    cfg = json.loads((Path(lm._config_path())).read_text())
    assert "colibri/qwen3-14b-abliterated" in cfg["local_servers"]
    assert "qwen3-14b-abliterated" in lm.installed_ids()
