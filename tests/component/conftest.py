from __future__ import annotations

import copy

import pytest
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from pytest_homeassistant_custom_component.common import MockConfigEntry

# Imported early, or the test plugin's own custom_components folder hides ours.
import custom_components.homelab  # noqa: F401

DATA = {CONF_HOST: "192.0.2.10", CONF_PORT: 9743, CONF_TOKEN: "a-token-for-the-tests"}
URL = "http://192.0.2.10:9743/v1/status"

STATUS = {
    "version": "0.1.0",
    "id": "abc",
    "name": "pi",
    "system": {
        "cpu_percent": 12.5,
        "memory": {"total": 4000, "used": 1000, "percent": 25.0},
        "temperature": 48.3,
        "boot_time": "2026-12-01T10:00:00+00:00",
        "disks": [{"path": "/", "total": 100, "free": 40, "percent": 60.0}],
    },
    "gpus": [],
    "services": [
        {"id": "agent", "name": "My App", "up": True, "latency_ms": 12, "error": None},
        {"id": "money", "name": "Money", "up": False, "latency_ms": None, "error": "HTTP 502"},
    ],
}


@pytest.fixture(autouse=True)
def custom_integrations(enable_custom_integrations):
    """Let Home Assistant load custom_components."""


@pytest.fixture
def status():
    return copy.deepcopy(STATUS)


@pytest.fixture
async def entry(hass, aioclient_mock, status):
    aioclient_mock.get(URL, json=status)
    entry = MockConfigEntry(domain="homelab", title="pi", data=DATA, unique_id="abc")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
