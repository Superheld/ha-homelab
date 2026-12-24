"""The integration from the outside: config flow in, entity states out."""

from __future__ import annotations

import copy
from datetime import timedelta

import pytest
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

DATA = {"host": "192.0.2.10", "port": 9743, "token": "a-token-for-the-tests"}
URL = "http://192.0.2.10:9743/v1/status"


async def poll(hass):
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done(wait_background_tasks=True)


def answer(aioclient_mock, **kwargs):
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL, **kwargs)


async def test_setup(hass, aioclient_mock, status):
    aioclient_mock.get(URL, json=status)
    flow = await hass.config_entries.flow.async_init("homelab", context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {**DATA, "token": f" {DATA['token']}\n"}
    )
    await hass.async_block_till_done()
    assert result["type"] == "create_entry"
    assert result["title"] == "pi"
    assert result["data"] == DATA
    assert aioclient_mock.mock_calls[0][3]["Authorization"] == f"Bearer {DATA['token']}"


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        ({"status": 401}, "invalid_auth"),
        ({"status": 500}, "cannot_connect"),
        ({"exc": TimeoutError}, "cannot_connect"),
        ({"json": {"some": "thing"}}, "cannot_connect"),
        ({"text": "<html>"}, "cannot_connect"),
    ],
)
async def test_setup_errors(hass, aioclient_mock, reply, error):
    aioclient_mock.get(URL, **reply)
    flow = await hass.config_entries.flow.async_init("homelab", context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], DATA)
    assert result["errors"] == {"base": error}


async def test_same_machine_twice(hass, entry):
    flow = await hass.config_entries.flow.async_init("homelab", context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], DATA)
    assert result["reason"] == "already_configured"


async def test_states(hass, entry):
    expected = {
        "binary_sensor.pi_reachable": "on",
        "sensor.pi_cpu": "12.5",
        "sensor.pi_memory": "25.0",
        "sensor.pi_temperature": "48.3",
        "sensor.pi_disk": "60.0",
        "sensor.pi_last_start": "2026-12-01T10:00:00+00:00",
        "binary_sensor.my_app_running": "on",
        "sensor.my_app_response_time": "12",
        "binary_sensor.money_running": "off",
        "sensor.money_response_time": "unknown",
    }
    assert {s.entity_id: s.state for s in hass.states.async_all()} == expected
    assert hass.states.get("binary_sensor.money_running").attributes["error"] == "HTTP 502"


async def test_services_are_devices_below_the_machine(hass, entry):
    registry = dr.async_get(hass)
    machine = registry.async_get_device({("homelab", "abc")})
    assert registry.async_get_device({("homelab", "abc_agent")}).via_device_id == machine.id


async def test_machine_goes_away_and_comes_back(hass, entry, aioclient_mock, status):
    answer(aioclient_mock, exc=TimeoutError)
    await poll(hass)
    assert hass.states.get("binary_sensor.pi_reachable").state == "off"
    assert hass.states.get("sensor.pi_cpu").state == "unavailable"
    assert hass.states.get("binary_sensor.my_app_running").state == "unavailable"
    answer(aioclient_mock, json=status)
    await poll(hass)
    assert hass.states.get("binary_sensor.pi_reachable").state == "on"


async def test_another_machine_at_the_address(hass, entry, aioclient_mock, status):
    answer(aioclient_mock, json={**status, "id": "other"})
    await poll(hass)
    assert hass.states.get("binary_sensor.pi_reachable").state == "off"


async def test_added_and_removed_services(hass, entry, aioclient_mock, status):
    changed = copy.deepcopy(status)
    changed["services"][1] = {**changed["services"][1], "id": "new", "name": "New"}
    answer(aioclient_mock, json=changed)
    await poll(hass)
    assert hass.states.get("binary_sensor.new_running")
    assert hass.states.get("binary_sensor.money_running") is None
    assert dr.async_get(hass).async_get_device({("homelab", "abc_money")}) is None


async def test_gpu_appears(hass, entry, aioclient_mock, status):
    gpu = {"index": 0, "name": "GB10", "percent": 37.0, "temperature": 51.0, "power": None}
    answer(aioclient_mock, json={**status, "gpus": [gpu]})
    await poll(hass)
    assert hass.states.get("sensor.pi_gpu").state == "37.0"
    assert hass.states.get("sensor.pi_gpu_power").state == "unknown"


async def test_missing_values(hass, entry, aioclient_mock, status):
    empty = dict.fromkeys(("cpu_percent", "memory", "temperature", "boot_time"))
    system = {**empty, "disks": [{"path": "/", "error": "gone"}]}
    answer(aioclient_mock, json={**status, "system": system})
    await poll(hass)
    assert hass.states.get("binary_sensor.pi_reachable").state == "on"
    assert hass.states.get("sensor.pi_memory").state == "unknown"
    assert hass.states.get("sensor.pi_disk").state == "unknown"


async def test_new_token(hass, entry, aioclient_mock, status):
    answer(aioclient_mock, status=401)
    await poll(hass)
    [flow] = hass.config_entries.flow.async_progress()
    assert flow["step_id"] == "reauth_confirm"
    answer(aioclient_mock, json=status)
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"token": "another-token-here"})
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.data["token"] == "another-token-here"
    assert entry.state is ConfigEntryState.LOADED


async def test_new_address(hass, entry, aioclient_mock, status):
    aioclient_mock.get("http://192.0.2.20:9743/v1/status", json=status)
    flow = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {**DATA, "host": "192.0.2.20"})
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["host"] == "192.0.2.20"
