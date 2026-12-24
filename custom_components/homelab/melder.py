#!/usr/bin/env python3
"""Homelab Melder: reports the state of this machine as JSON, read-only.

One file, standard library only (Python 3.11+). A background thread takes the
measurements; requests only ever get the latest result, so asking often costs
the machine nothing.

The file has two lives: the Debian package installs it as a program of its own,
and the Home Assistant component imports it to measure the machine it runs on.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import logging
import os
import re
import shutil
import socket
import ssl
import subprocess
import threading
import time
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

__version__ = "0.2.1"

LOG = logging.getLogger("homelab-melder")
STATUS_PATH = "/v1/status"
MIN_TOKEN_LENGTH = 16


class ConfigError(Exception):
    """The configuration cannot be used."""


@dataclass(frozen=True)
class Service:
    """One service to check: over HTTP (url) or by opening a port (tcp)."""

    id: str
    name: str
    url: str | None = None
    tcp: tuple[str, int] | None = None
    verify_tls: bool = True
    expect_status: tuple[int, ...] = ()
    timeout: float = 5.0


@dataclass(frozen=True)
class Config:
    name: str
    listen: str = "0.0.0.0"
    port: int = 9743
    interval: float = 15.0
    disks: tuple[str, ...] = ("/",)
    services: tuple[Service, ...] = field(default=())


# --- configuration ---------------------------------------------------------


def _number(raw: dict[str, Any], key: str, default: float, low: float, high: float) -> float:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int | float) or not low <= value <= high:
        raise ConfigError(f"{key} must be a number from {low:g} to {high:g}")
    return value


def _reject_unknown(raw: dict[str, Any], allowed: set[str], where: str) -> None:
    if unknown := sorted(set(raw) - allowed):
        raise ConfigError(f"{where}: unknown setting {', '.join(unknown)}")


def _parse_service(raw: dict[str, Any]) -> Service:
    service_id = raw.get("id")
    if not isinstance(service_id, str) or not re.fullmatch(r"[a-z0-9_]+", service_id):
        raise ConfigError("every service needs an id of a-z, 0-9 and _")
    where = f"service {service_id}"
    _reject_unknown(
        raw, {"id", "name", "url", "tcp", "verify_tls", "expect_status", "timeout"}, where
    )
    url, tcp = raw.get("url"), raw.get("tcp")
    if (url is None) == (tcp is None):
        raise ConfigError(f"{where}: set either url or tcp")
    if url is not None and not (isinstance(url, str) and url.startswith(("http://", "https://"))):
        raise ConfigError(f"{where}: url must start with http:// or https://")
    address = None
    if tcp is not None:
        host, _, port = str(tcp).rpartition(":")
        if not host or not port.isdigit() or not 0 < int(port) < 65536:
            raise ConfigError(f"{where}: tcp must look like 127.0.0.1:5432")
        address = (host.strip("[]"), int(port))
    expect = raw.get("expect_status", [])
    if not isinstance(expect, list) or not all(type(code) is int for code in expect):
        raise ConfigError(f"{where}: expect_status must be a list like [200, 401]")
    verify = raw.get("verify_tls", True)
    if not isinstance(verify, bool):
        raise ConfigError(f"{where}: verify_tls must be true or false")
    return Service(
        id=service_id,
        name=str(raw.get("name", service_id)),
        url=url,
        tcp=address,
        verify_tls=verify,
        expect_status=tuple(expect),
        timeout=_number(raw, "timeout", 5, 0.1, 30),
    )


def parse_config(text: str) -> Config:
    """Turn the TOML text into a Config, or say what is wrong with it."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as err:
        raise ConfigError(str(err)) from err
    _reject_unknown(raw, {"name", "listen", "port", "interval", "disks", "services"}, "config")
    disks = raw.get("disks", ["/"])
    if not isinstance(disks, list) or not all(isinstance(d, str) for d in disks):
        raise ConfigError('disks must be a list like ["/"]')
    entries = raw.get("services", [])
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise ConfigError("services must be written as [[services]]")
    services = tuple(_parse_service(entry) for entry in entries)
    if len({s.id for s in services}) != len(services):
        raise ConfigError("two services share the same id")
    return Config(
        name=str(raw.get("name") or socket.gethostname()),
        listen=str(raw.get("listen", "0.0.0.0")),
        port=int(_number(raw, "port", 9743, 1, 65535)),
        interval=_number(raw, "interval", 15, 5, 3600),
        disks=tuple(disks),
        services=services,
    )


# --- measurements ----------------------------------------------------------


def machine_uid(root: Path) -> str:
    """A stable id. The machine-id itself is confidential, so only a hash leaves."""
    machine_id = (root / "etc/machine-id").read_text().strip()
    return hashlib.sha256(f"homelab-melder:{machine_id}".encode()).hexdigest()[:32]


def cpu_times(root: Path) -> tuple[int, int]:
    """(idle, total) ticks since boot."""
    fields = (root / "proc/stat").read_text().splitlines()[0].split()[1:9]
    ticks = [int(f) for f in fields]
    return ticks[3] + ticks[4], sum(ticks)


def cpu_percent(before: tuple[int, int], after: tuple[int, int]) -> float | None:
    total = after[1] - before[1]
    if total <= 0:
        return None
    return round(min(100.0, max(0.0, 100 * (1 - (after[0] - before[0]) / total))), 1)


def memory(root: Path) -> dict[str, Any]:
    info: dict[str, int] = {}
    for line in (root / "proc/meminfo").read_text().splitlines():
        key, _, rest = line.partition(":")
        info[key] = int(rest.split()[0]) * 1024
    total, used = info["MemTotal"], info["MemTotal"] - info["MemAvailable"]
    return {"total": total, "used": used, "percent": round(100 * used / total, 1)}


def temperature(root: Path) -> float | None:
    """The CPU's temperature, or the hottest zone if none is named after it."""
    cpu: list[float] = []
    other: list[float] = []
    for zone in sorted((root / "sys/class/thermal").glob("thermal_zone*")):
        try:
            kind = (zone / "type").read_text().strip().lower()
            value = int((zone / "temp").read_text()) / 1000
        except (OSError, ValueError):
            continue
        if -40 < value < 150:
            (cpu if re.search(r"cpu|x86_pkg|soc", kind) else other).append(value)
    found = cpu or other
    return round(max(found), 1) if found else None


def boot_time(root: Path) -> int:
    for line in (root / "proc/stat").read_text().splitlines():
        if line.startswith("btime "):
            return int(line.split()[1])
    raise ValueError("no btime in /proc/stat")


def disk(path: str) -> dict[str, Any]:
    try:
        usage = shutil.disk_usage(path)
    except OSError as err:
        return {"path": path, "error": err.strerror or str(err)}
    # As df does it: blocks reserved for root count as neither used nor free.
    usable = usage.used + usage.free
    percent = round(100 * usage.used / usable, 1) if usable else None
    return {"path": path, "total": usage.total, "free": usage.free, "percent": percent}


def gpus() -> list[dict[str, Any]]:
    """NVIDIA GPUs; empty where there is no nvidia-smi."""
    binary = shutil.which("nvidia-smi")
    if binary is None:
        return []
    query = "index,name,utilization.gpu,temperature.gpu,power.draw"
    try:
        out = subprocess.run(
            [binary, f"--query-gpu={query}", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError) as err:
        LOG.warning("nvidia-smi failed: %s", err)
        return []

    def number(text: str) -> float | None:
        try:
            return float(text)
        except ValueError:  # "[N/A]"
            return None

    result = []
    for line in out.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) == 5:
            result.append({
                "index": int(parts[0]), "name": parts[1], "percent": number(parts[2]),
                "temperature": number(parts[3]), "power": number(parts[4]),
            })
    return result


# --- services --------------------------------------------------------------


def _check_http(service: Service) -> str | None:
    """None if the service is fine, otherwise what is wrong."""
    assert service.url is not None
    context = ssl.create_default_context()
    if not service.verify_tls:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context)
    )
    request = urllib.request.Request(
        service.url, headers={"User-Agent": f"homelab-melder/{__version__}"}
    )
    try:
        with opener.open(request, timeout=service.timeout) as response:
            status = response.status
    except urllib.error.HTTPError as err:
        status = err.code
        err.close()
    fine = status in service.expect_status if service.expect_status else 200 <= status < 400
    return None if fine else f"HTTP {status}"


def check(service: Service) -> dict[str, Any]:
    started = time.monotonic()
    try:
        if service.tcp:
            socket.create_connection(service.tcp, timeout=service.timeout).close()
            error = None
        else:
            error = _check_http(service)
    except Exception as err:  # whatever a broken service answers, it is "down"
        reason = getattr(err, "reason", None) or err
        error = str(reason) or type(err).__name__
    elapsed = round((time.monotonic() - started) * 1000)
    return {
        "id": service.id, "name": service.name, "up": error is None,
        "latency_ms": elapsed if error is None else None, "error": error,
    }


# --- sampling --------------------------------------------------------------


def _attempt(what: str, measure: Callable[[], Any], fallback: Any = None) -> Any:
    """One value that cannot be read must not take the others with it."""
    try:
        return measure()
    except Exception as err:
        LOG.warning("cannot read %s: %s", what, err)
        return fallback


class Sampler:
    """Measures every `interval` seconds and keeps the latest result."""

    def __init__(self, config: Config, root: Path = Path("/"), uid: str | None = None) -> None:
        self.config = config
        self.root = root
        self.uid = uid or machine_uid(root)
        self._cpu = _attempt("cpu", lambda: cpu_times(root))
        self._boot: int | None = None
        self._latest: tuple[float, dict[str, Any]] | None = None

    def _cpu_percent(self) -> float | None:
        before, self._cpu = self._cpu, cpu_times(self.root)
        return cpu_percent(before, self._cpu) if before else None

    def _boot_time(self) -> str:
        # The kernel's value moves a little when the clock is adjusted. Report
        # only real changes, or Home Assistant would log a new boot each time.
        now = boot_time(self.root)
        if self._boot is None or abs(now - self._boot) > 60:
            self._boot = now
        return datetime.fromtimestamp(self._boot, UTC).isoformat()

    def sample(self) -> dict[str, Any]:
        services = self.config.services
        with ThreadPoolExecutor(max_workers=max(1, min(16, len(services)))) as pool:
            checked = list(pool.map(check, services))
        root = self.root
        result = {
            "version": __version__,
            "id": self.uid,
            "name": self.config.name,
            "system": {
                "cpu_percent": _attempt("cpu", self._cpu_percent),
                "memory": _attempt("memory", lambda: memory(root)),
                "temperature": _attempt("temperature", lambda: temperature(root)),
                "boot_time": _attempt("boot time", self._boot_time),
                "disks": [disk(path) for path in self.config.disks],
            },
            "gpus": _attempt("gpus", gpus, []),
            "services": checked,
        }
        self._latest = (time.monotonic(), result)
        return result

    def latest(self) -> dict[str, Any] | None:
        """The latest result, or None when sampling has stalled."""
        if self._latest is None:
            return None
        taken, result = self._latest
        if time.monotonic() - taken > 3 * self.config.interval + 60:
            return None
        return result

    def run(self) -> None:
        while True:
            time.sleep(self.config.interval)
            try:
                self.sample()
            except Exception:
                LOG.exception("sampling failed")


# --- HTTP ------------------------------------------------------------------


def make_server(config: Config, token: str, sampler: Sampler) -> ThreadingHTTPServer:
    expected = f"Bearer {token}".encode()

    class Handler(BaseHTTPRequestHandler):
        timeout = 10  # drop clients that connect and say nothing
        server_version = "homelab-melder"
        sys_version = ""

        def do_GET(self) -> None:
            given = self.headers.get("Authorization", "").encode()
            if not hmac.compare_digest(given, expected):
                self._reply(401, {"error": "unauthorized"})
            elif self.path != STATUS_PATH:
                self._reply(404, {"error": "not found"})
            elif (status := sampler.latest()) is None:
                self._reply(503, {"error": "no current measurements"})
            else:
                self._reply(200, status)

        def _reply(self, code: int, body: dict[str, Any]) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if code == 401:
                self.send_header("WWW-Authenticate", "Bearer")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: Any) -> None:
            LOG.debug("%s %s", self.address_string(), format % args)

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        address_family = socket.AF_INET6 if ":" in config.listen else socket.AF_INET

    return Server((config.listen, config.port), Handler)


def main() -> None:
    # systemd hands both files over this way (LoadCredential); the service's
    # own user cannot read them in /etc.
    base = Path(os.environ.get("CREDENTIALS_DIRECTORY", "/etc/homelab-melder"))
    parser = argparse.ArgumentParser(description="Reports the state of this machine as JSON.")
    parser.add_argument("--config", type=Path, default=base / "config.toml")
    parser.add_argument("--token-file", type=Path, default=base / "token")
    parser.add_argument("--once", action="store_true", help="measure once, print it and exit")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        config = parse_config(args.config.read_text())
        if args.once:
            sampler = Sampler(config)
            time.sleep(1)
            print(json.dumps(sampler.sample(), indent=2, ensure_ascii=False))
            return
        token = args.token_file.read_text().strip()
        if len(token) < MIN_TOKEN_LENGTH:
            raise ConfigError(f"the token needs at least {MIN_TOKEN_LENGTH} characters")
    except (ConfigError, OSError) as err:
        raise SystemExit(f"homelab-melder: {err}") from err

    sampler = Sampler(config)
    server = make_server(config, token, sampler)
    time.sleep(1)  # CPU load is the difference between two readings
    sampler.sample()
    threading.Thread(target=sampler.run, daemon=True).start()
    LOG.info("version %s, listening on %s:%s", __version__, config.listen, config.port)
    server.serve_forever()


if __name__ == "__main__":
    main()
