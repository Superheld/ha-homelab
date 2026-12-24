"""The Melder, tested against fake /proc and /sys trees and real local servers."""

from __future__ import annotations

import http.client
import http.server
import importlib.util
import json
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
# Loaded as a lone file: it must work without Home Assistant around it.
PATH = ROOT / "custom_components" / "homelab" / "melder.py"
spec = importlib.util.spec_from_file_location("homelab_melder", PATH)
assert spec and spec.loader
melder = importlib.util.module_from_spec(spec)
sys.modules["homelab_melder"] = melder
spec.loader.exec_module(melder)

TOKEN = "a-token-for-the-tests"


@pytest.fixture(autouse=True)
def sockets(socket_enabled):
    """The Home Assistant test plugin forbids sockets; these tests need them."""


@pytest.fixture
def root(tmp_path: Path) -> Path:
    files = {
        "etc/machine-id": "0123456789abcdef0123456789abcdef\n",
        "proc/stat": "cpu  100 0 100 700 100 0 0 0 0 0\nbtime 1700000000\n",
        "proc/meminfo": "MemTotal: 4000 kB\nMemFree: 100 kB\nMemAvailable: 3000 kB\n",
        "sys/class/thermal/thermal_zone0/type": "cpu-thermal\n",
        "sys/class/thermal/thermal_zone0/temp": "48312\n",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    return tmp_path


@pytest.fixture
def web():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(int(self.path.strip("/")))
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port
    server.shutdown()
    server.server_close()


def test_system_values(root):
    sampler = melder.Sampler(melder.Config(name="pi", disks=(str(root),)), root)
    (root / "proc/stat").write_text("cpu  150 0 125 725 100 0 0 0 0 0\nbtime 1700000001\n")
    system = sampler.sample()["system"]
    assert system["cpu_percent"] == 75.0
    assert system["memory"] == {"total": 4096000, "used": 1024000, "percent": 25.0}
    assert system["temperature"] == 48.3
    assert system["boot_time"] == "2023-11-14T22:13:21+00:00"
    assert 0 <= system["disks"][0]["percent"] <= 100


def test_boot_time_ignores_small_clock_changes(root):
    sampler = melder.Sampler(melder.Config(name="pi"), root)
    first = sampler.sample()["system"]["boot_time"]
    (root / "proc/stat").write_text("cpu  1 0 1 1 1 0 0 0\nbtime 1700000002\n")
    assert sampler.sample()["system"]["boot_time"] == first
    (root / "proc/stat").write_text("cpu  1 0 1 1 1 0 0 0\nbtime 1700009999\n")
    assert sampler.sample()["system"]["boot_time"] != first


def test_missing_values_do_not_break_the_rest(root):
    (root / "proc/meminfo").unlink()
    (root / "sys/class/thermal/thermal_zone0/temp").unlink()
    config = melder.Config(name="pi", disks=("/does/not/exist",))
    system = melder.Sampler(config, root).sample()["system"]
    assert system["memory"] is None
    assert system["temperature"] is None
    assert system["disks"][0]["error"]
    assert system["boot_time"]


def test_machine_id_does_not_leak(root):
    sampler = melder.Sampler(melder.Config(name="pi"), root)
    assert "0123456789abcdef" not in json.dumps(sampler.sample())


def test_gpu_without_values(tmp_path, monkeypatch):
    fake = tmp_path / "nvidia-smi"
    fake.write_text("#!/bin/sh\necho '0, NVIDIA GB10, 37, 51, [N/A]'\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    assert melder.gpus() == [
        {"index": 0, "name": "NVIDIA GB10", "percent": 37.0, "temperature": 51.0, "power": None}
    ]


@pytest.mark.parametrize(
    ("status", "expect", "up"),
    [(200, (), True), (404, (), False), (500, (), False), (401, (401,), True), (200, (401,), False)],
)
def test_http_check(web, status, expect, up):
    url = f"http://127.0.0.1:{web}/{status}"
    result = melder.check(melder.Service("x", "X", url=url, expect_status=expect))
    assert result["up"] is up
    assert (result["error"] is None) is up


def test_tcp_check(web):
    assert melder.check(melder.Service("x", "X", tcp=("127.0.0.1", web)))["up"]
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    result = melder.check(melder.Service("x", "X", tcp=("127.0.0.1", port)))
    assert not result["up"]
    assert result["latency_ms"] is None


def test_config():
    config = melder.parse_config(
        'name="pi"\n[[services]]\nid="a"\nurl="https://127.0.0.1/health"\nverify_tls=false\n'
        '[[services]]\nid="b"\ntcp="[::1]:5432"\n'
    )
    assert config.services[0].verify_tls is False
    assert config.services[1].tcp == ("::1", 5432)


def test_shipped_config_is_valid():
    text = (ROOT / "melder" / "config.toml").read_text()
    assert melder.parse_config(text).services == ()
    # The examples must work too once the "#" is taken away.
    lines = [line[1:] if line[:2] not in ("# ", "#") else "" for line in
             text[text.index("#[[services]]"):].splitlines()]
    assert len(melder.parse_config("\n".join(lines)).services) == 2


@pytest.mark.parametrize(
    "text",
    [
        "port = 'x'", "interval = 1", "prot = 1", "disks = '/'", "[[services]]\nid='a'",
        "[[services]]\nid='A b'\ntcp='h:1'", "[[services]]\nid='a'\nurl='file:///etc/passwd'",
        "[[services]]\nid='a'\ntcp='h'", "nonsense",
        "[[services]]\nid='a'\ntcp='h:1'\n[[services]]\nid='a'\ntcp='h:2'",
    ],
)
def test_bad_config_is_refused(text):
    with pytest.raises(melder.ConfigError):
        melder.parse_config(text)


def _get(port, path="/v1/status", token=TOKEN):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("GET", path, headers={"Authorization": f"Bearer {token}"} if token else {})
    response = connection.getresponse()
    body = json.loads(response.read())
    connection.close()
    return response.status, body


def test_server(root):
    config = melder.Config(name="pi", listen="127.0.0.1", port=0)
    sampler = melder.Sampler(config, root)
    server = melder.make_server(config, TOKEN, sampler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_port
        assert _get(port)[0] == 503
        sampler.sample()
        status, body = _get(port)
        assert (status, body["name"], body["version"]) == (200, "pi", melder.__version__)
        assert _get(port, token=None)[0] == 401
        assert _get(port, token="wrong")[0] == 401
        assert _get(port, path="/")[0] == 404
        # A sampler that hangs must not keep reporting old values as current.
        sampler._latest = (time.monotonic() - 10_000, body)
        assert _get(port)[0] == 503
    finally:
        server.shutdown()
        server.server_close()
