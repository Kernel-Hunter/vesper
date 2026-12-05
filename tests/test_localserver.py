"""A local model server starts when its model is picked and stops on a switch or on quit."""

import dataclasses
import json
import socket
import sys

from vesper import localserver
from vesper import providers as prov

FAKE = """
import http.server, json, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"data": [{"id": "tiny"}]}).encode()
        self.send_response(200); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
"""


def test_the_server_follows_the_picked_model(tmp_path, monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    script = tmp_path / "fake.py"
    script.write_text(FAKE)
    monkeypatch.setattr(prov, "HOME", tmp_path)
    monkeypatch.setitem(prov.PROVIDERS, "colibri",
                        dataclasses.replace(prov.PROVIDERS["colibri"], base_url=f"http://127.0.0.1:{port}/v1"))
    (tmp_path / "config.json").write_text(json.dumps(
        {"local_servers": {"colibri/tiny": f'"{sys.executable}" "{script}" {port}'}}))
    base = f"http://127.0.0.1:{port}/v1"
    said = []
    try:
        localserver.use("colibri", "tiny", notify=said.append)
        assert localserver._serving(base, "tiny") and said
        first = localserver._state["proc"]
        localserver.use("colibri", "tiny")             # same model: the same server keeps running
        assert localserver._state["proc"] is first
        localserver.use("openai", "gpt-4.1-mini")      # another model: stopped
        assert first.poll() is not None and not localserver._serving(base, "tiny")
        localserver.use("colibri", "tiny")
        assert localserver._serving(base, "tiny")
    finally:
        localserver.stop()                              # what quitting runs
    assert not localserver._serving(base, "tiny")


def test_a_model_without_a_command_starts_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(prov, "HOME", tmp_path)
    localserver.use("colibri", "unknown")
    assert localserver._state["proc"] is None


def test_the_picker_lists_a_model_vesper_can_start(tmp_path, monkeypatch):
    monkeypatch.setattr(prov, "HOME", tmp_path)
    monkeypatch.setitem(prov.PROVIDERS, "colibri",
                        dataclasses.replace(prov.PROVIDERS["colibri"], base_url="http://127.0.0.1:9/v1"))  # nothing there
    (tmp_path / "config.json").write_text(json.dumps({"local_servers": {"colibri/big": "start-big"}}))
    catalog = prov.model_catalog("colibri", timeout=1)
    assert [m["id"] for m in catalog["models"]] == ["big"]
    assert "starts it when you pick big" in catalog["error"]
