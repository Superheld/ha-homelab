"""Homelab: machines and their services, reported by the Homelab Melder."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.loader import async_get_integration

from .const import DOMAIN
from .coordinator import HomelabConfigEntry, HomelabCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]

_DASHBOARD_URL = "/homelab/homelab-dashboard.js"
_DASHBOARD_KEY = f"{DOMAIN}_dashboard_registered"


async def _async_register_dashboard(hass: HomeAssistant) -> None:
    """Serve the dashboard strategy. The sensors work without it, so never fail."""
    if hass.data.get(_DASHBOARD_KEY):
        return
    hass.data[_DASHBOARD_KEY] = True
    path = Path(__file__).parent / "homelab-dashboard.js"
    try:
        await hass.http.async_register_static_paths([StaticPathConfig(_DASHBOARD_URL, str(path), False)])
        version = (await async_get_integration(hass, DOMAIN)).version
        add_extra_js_url(hass, f"{_DASHBOARD_URL}?v={version}")
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Could not register the Homelab dashboard", exc_info=True)


async def async_setup_entry(hass: HomeAssistant, entry: HomelabConfigEntry) -> bool:
    """Set up one machine."""
    await _async_register_dashboard(hass)
    coordinator = HomelabCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    # Create the machine before its services, which point to it.
    registry = dr.async_get(hass)
    uid = coordinator.data["id"]
    registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, uid)},
        name=coordinator.data["name"],
        manufacturer="Homelab Melder",
        sw_version=coordinator.data["version"],
    )
    wanted = {(DOMAIN, uid)} | {(DOMAIN, f"{uid}_{service}") for service in coordinator.services}
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if not device.identifiers & wanted:
            registry.async_update_device(device.id, remove_config_entry_id=entry.entry_id)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    layout = coordinator.layout()
    gpus = set(coordinator.gpus)

    @callback
    def _reload_on_new_layout() -> None:
        """A service or disk was added or removed in the Melder's configuration."""
        if coordinator.last_update_success and (
            coordinator.layout() != layout or set(coordinator.gpus) - gpus
        ):
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(coordinator.async_add_listener(_reload_on_new_layout))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HomelabConfigEntry) -> bool:
    """Unload one machine."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
