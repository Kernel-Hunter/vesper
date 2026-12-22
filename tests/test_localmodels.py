"""The local-model installer: catalog + machine fit, and offline install runs against a fake `coli`."""

from __future__ import annotations

import json
import shlex
from pathlib import Path

from vesper import localmodels as lm


def test_catalog_has_uncensored_models_with_compat():
    cat = lm.catalog()
    ids = [m["id"] for m in cat]
    assert {"qwen3-4b-abliterated", "qwen3-8b-abliterated", "huihui-35b",
            "qwen3-14b-abliterated", "qwen3-32b-abliterated"} <= set(ids)
    for m in cat:
        assert m["repo"] and m["file"].endswith(".gguf"), m["id"]  # every model is downloadable
        assert m["compat"]["status"] in ("good", "tight", "no", "unknown")
        assert m["compat"]["reason"]
        assert "installed" in m and "recommended" in m
    assert sum(m["recommended"] for m in cat) <= 1


def test_compat_tracks_ram_and_counts_vram():
    model = {"ram_min_gb": 24, "ram_good_gb": 32, "moe": False}
    assert lm.compat(model, {"ram_gb": 64})["status"] == "good"
    assert lm.compat(model, {"ram_gb": 26})["status"] == "tight"
    assert lm.compat(model, {"ram_gb": 16})["status"] == "no"
    assert lm.compat(model, {"ram_gb": 16})["fits"] is False
    assert lm.compat(model, {"ram_gb": 0})["status"] == "unknown"
    # 16 GB RAM + a 12 GB RTX 3060: Colibri splits layers, so a 32B runs.
    tight = lm.compat(model, {"ram_gb": 16, "vram_gb": 12})
    assert tight["status"] == "tight" and "VRAM" in tight["reason"]


def test_best_fit_is_the_strongest_that_fits():
    def m(i, s):
        return {"id": i, "compat": {"status": s}}
    assert lm.best_fit([m("4b", "good"), m("8b", "good"), m("14b", "tight"), m("32b", "no")]) == "8b"
    assert lm.best_fit([m("4b", "tight"), m("8b", "tight"), m("32b", "no")]) == "8b"
    assert lm.best_fit([m("32b", "no")]) is None


def test_unknown_model_errors():
    events = list(lm.install("nope"))
    assert events[0][0] == "error"


def test_install_without_engine_clones_first_and_needs_git(monkeypatch, tmp_path):
    monkeypatch.setattr(lm, "ENGINE_DIR", tmp_path / "colibri")
    monkeypatch.setattr(lm, "_coli", lambda: None)
    monkeypatch.setattr(lm.shutil, "which", lambda name: None)
    events = list(lm.install("qwen3-14b-abliterated"))
    assert events[-1][0] == "error"
    assert "git" in events[-1][1]["message"].lower()


def _fake_coli(monkeypatch, tmp_path, launcher: Path, setup_ok=True):
    """A fake `coli`: import writes config.json into --out; setup records setup.json like the real one,
    here with a prebuilt engine's own launcher (the no-compiler case)."""
    monkeypatch.setattr(lm, "MODELS_DIR", tmp_path / "colibri-models")
    monkeypatch.setattr(lm, "_free_gb", lambda p: 500.0)  # the machine running the tests may have a full disk
    monkeypatch.setattr(lm, "_fixed_drives", lambda: [])  # tests that pretend to be Windows also run on Linux and macOS
    monkeypatch.setattr(lm, "drive_kind", lambda p: "unknown")
    monkeypatch.setattr(lm, "SETUP_HOME", tmp_path / "setup-home")
    monkeypatch.setattr(lm, "_coli", lambda: str(tmp_path / "checkout" / "c" / "coli"))
    monkeypatch.setattr(lm, "_download", lambda url, dest, cb: dest.write_bytes(b"GGUF"))
    calls = []

    def fake_run(cmd, **kw):
        calls.append((cmd, kw))
        if "import" in cmd:
            (Path(cmd[cmd.index("--out") + 1]) / "config.json").write_text("{}")
        if "setup" in cmd and setup_ok:
            assert kw["env"]["COLI_SETUP_HOME"] == str(lm.SETUP_HOME)
            folder = cmd[cmd.index("--model-dir") + 1]
            lm.SETUP_HOME.mkdir(parents=True, exist_ok=True)
            (lm.SETUP_HOME / "setup.json").write_text(json.dumps({
                "status": "ready", "model_dir": folder, "launcher": str(launcher), "engine": "/x/qwen36",
                "engine_source": "release v2.4.0", "backend": "vulkan", "env": {"COLI_VULKAN": "1"},
                "args": ["web", "--model", folder, "--host", "127.0.0.1", "--port", "8000", "--auto-tier"]}))
        class R: returncode = 0; stdout = ""; stderr = ""
        return R()
    monkeypatch.setattr(lm.subprocess, "run", fake_run)

    def fake_stream(cmd, timeout, env=None):  # coli import / setup run through _stream (live output)
        done = fake_run(cmd, env=env or {})
        return done.returncode, ""
        yield  # noqa: B901 - makes this a generator, like the real one

    monkeypatch.setattr(lm, "_stream", fake_stream)
    return calls


def test_install_runs_what_setup_configured(monkeypatch, tmp_path):
    runtime = tmp_path / "setup-home" / "runtime" / "colibri-v2.4.0" / "coli"
    _fake_coli(monkeypatch, tmp_path, runtime)
    monkeypatch.setattr(lm, "_win", lambda: False)

    kinds = [e for e, _ in lm.install("qwen3-14b-abliterated")]
    assert kinds[0] == "start" and kinds[-1] == "done"

    folder = lm.MODELS_DIR / "qwen3-14b-abliterated"
    assert (folder / "Qwen3-14B-abliterated.Q4_K_M.gguf").is_file()
    script = (lm.MODELS_DIR / "start-qwen3-14b-abliterated.sh").read_text()
    # The prebuilt engine's launcher, as a plain API server, on Vesper's port and model id, with setup's env.
    assert f"exec {shlex.join([str(runtime), 'serve', '--model', str(folder)])}" in script  # quoted on Windows paths
    assert "--port 8000" in script and "--model-id qwen3-14b-abliterated" in script and "--auto-tier" in script
    assert "export COLI_VULKAN=1" in script and "COLI_SETUP_HOME=" in script
    assert " web " not in script

    cfg = json.loads(Path(lm._config_path()).read_text())
    assert "colibri/qwen3-14b-abliterated" in cfg["local_servers"]
    assert "qwen3-14b-abliterated" in lm.installed_ids()


def test_install_fails_when_setup_records_nothing(monkeypatch, tmp_path):
    _fake_coli(monkeypatch, tmp_path, tmp_path / "x" / "coli", setup_ok=False)
    events = list(lm.install("qwen3-14b-abliterated"))
    assert events[-1][0] == "error" and "configuration" in events[-1][1]["message"]
    assert not list(lm.MODELS_DIR.glob("start-*"))


def test_install_ignores_another_models_setup_json(monkeypatch, tmp_path):
    _fake_coli(monkeypatch, tmp_path, tmp_path / "x" / "coli", setup_ok=False)
    lm.SETUP_HOME.mkdir(parents=True)
    (lm.SETUP_HOME / "setup.json").write_text(json.dumps(
        {"model_dir": str(tmp_path / "other"), "launcher": "/y/coli", "args": ["web"]}))
    events = list(lm.install("qwen3-14b-abliterated"))
    assert events[-1][0] == "error"


def test_install_writes_cmd_script_on_windows(monkeypatch, tmp_path):
    runtime = tmp_path / "setup-home" / "runtime" / "colibri-v2.4.0"
    runtime.mkdir(parents=True)
    (runtime / "coli.cmd").write_text("@echo off\r\n")
    _fake_coli(monkeypatch, tmp_path, runtime / "coli")
    monkeypatch.setattr(lm, "_win", lambda: True)

    kinds = [e for e, _ in lm.install("qwen3-14b-abliterated")]
    assert kinds[-1] == "done"
    script = (lm.MODELS_DIR / "start-qwen3-14b-abliterated.cmd").read_text()
    assert "call " in script and "coli.cmd" in script and "serve" in script and 'set "COLI_VULKAN=1"' in script
    assert not (lm.MODELS_DIR / "start-qwen3-14b-abliterated.sh").exists()


def test_install_engine_without_git_errors(monkeypatch, tmp_path):
    monkeypatch.setattr(lm, "ENGINE_DIR", tmp_path / "colibri")
    monkeypatch.setattr(lm.shutil, "which", lambda name: None)  # no coli, no git
    events = list(lm.install_engine())
    assert events[-1][0] == "error"
    assert "git" in events[-1][1]["message"].lower()


def test_install_engine_clones_and_checks_the_launcher(monkeypatch, tmp_path):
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


def test_install_engine_reports_missing_python(monkeypatch, tmp_path):
    engine = tmp_path / "colibri"
    (engine / "c").mkdir(parents=True)
    (engine / "c" / "coli").write_text("#!/usr/bin/env python3\n")
    monkeypatch.setattr(lm, "ENGINE_DIR", engine)
    calls = iter([None, str(engine / "c" / "coli")])  # first check: not installed yet; then found
    monkeypatch.setattr(lm, "_coli", lambda: next(calls))

    class R: returncode = 1; stdout = ""; stderr = "python3: not found"
    monkeypatch.setattr(lm.subprocess, "run", lambda cmd, **kw: R())
    events = list(lm.install_engine())
    assert events[-1][0] == "error" and "Python" in events[-1][1]["message"]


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


def test_models_dir_moves_to_the_roomiest_disk_when_home_is_full(monkeypatch, tmp_path):
    full, roomy = tmp_path / "C", tmp_path / "G"
    monkeypatch.setattr("vesper.providers.HOME", tmp_path / "vesper-home")
    monkeypatch.setattr(lm, "MODELS_DIR", full / "colibri-models")
    monkeypatch.setattr(lm, "_win", lambda: True)
    monkeypatch.setattr(lm, "_fixed_drives", lambda: [full, roomy])
    monkeypatch.setattr(lm, "_free_gb", lambda p: 13.0 if str(p).startswith(str(full)) else 181.0)
    monkeypatch.setattr(lm, "drive_kind", lambda p: "ssd" if str(p).startswith(str(full)) else "hdd")
    assert lm.models_dir(10) == full / "colibri-models"  # fits at home
    chosen = lm.models_dir(26)
    assert chosen == roomy / "colibri-models"
    assert lm.models_dir(10) == chosen  # remembered in config.json
    monkeypatch.setenv("VESPER_MODELS_DIR", str(tmp_path / "mine"))
    assert lm.models_dir(26) == tmp_path / "mine"


def test_download_resumes_a_partial_file(monkeypatch, tmp_path):
    import io

    data = b"0123456789" * 1000
    dest = tmp_path / "m.gguf"
    (tmp_path / "m.gguf.part").write_bytes(data[:4000])
    seen = []

    class Resp(io.BytesIO):
        status = 206
        headers = {"Content-Length": str(len(data) - 4000)}
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_open(req, timeout=0, context=None):
        seen.append(req.get_header("Range"))
        return Resp(data[4000:])

    monkeypatch.setattr(lm.urllib.request, "urlopen", fake_open)
    lm._download("https://huggingface.co/x", dest, lambda m: None)
    assert seen == ["bytes=4000-"] and dest.read_bytes() == data and not (tmp_path / "m.gguf.part").exists()


def test_models_dir_prefers_a_solid_state_disk_over_a_roomier_hard_drive(monkeypatch, tmp_path):
    home, hdd, ssd = tmp_path / "C", tmp_path / "G", tmp_path / "D"
    monkeypatch.setattr("vesper.providers.HOME", tmp_path / "vesper-home")
    monkeypatch.setattr(lm, "MODELS_DIR", home / "colibri-models")
    monkeypatch.setattr(lm, "_win", lambda: True)
    monkeypatch.setattr(lm, "_fixed_drives", lambda: [home, hdd, ssd])
    free = {str(home): 13.0, str(hdd): 400.0, str(ssd): 60.0}
    monkeypatch.setattr(lm, "_free_gb", lambda p: next(v for k, v in free.items() if str(p).startswith(k)))
    monkeypatch.setattr(lm, "drive_kind", lambda p: "hdd" if str(p).startswith(str(hdd)) else "ssd")
    assert lm.models_dir(500) == lm.MODELS_DIR  # nothing fits: the install then reports the missing space
    assert lm.models_dir(26) == ssd / "colibri-models"
