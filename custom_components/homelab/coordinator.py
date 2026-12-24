"""Polls one machine."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import MelderAuthError, MelderError, async_get_status
from .const import DOMAIN, SCAN_INTERVAL

_LOGGER = logging.getLogger(__name__)

type HomelabConfigEntry = ConfigEntry[HomelabCoordinator]


class HomelabCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Holds the latest answer of one Melder."""

    config_entry: HomelabConfigEntry

    def __init__(self, hass: HomeAssistant, entry: HomelabConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} {entry.title}", update_interval=SCAN_INTERVAL
        )

    async def _async_update_data(self) -> dict[str, Any]:
        data = self.config_entry.data
        try:
            status = await async_get_status(
                async_get_clientsession(self.hass), data[CONF_HOST], data[CONF_PORT], data[CONF_TOKEN]
            )
        except MelderAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except MelderError as err:
            raise UpdateFailed(str(err)) from err
        if status["id"] != self.config_entry.unique_id:
            # The address went to another machine; do not mix up the histories.
            raise UpdateFailed(f"another machine answers at {data[CONF_HOST]}: {status['name']}")
        return status

    @property
    def services(self) -> dict[str, dict[str, Any]]:
        return {service["id"]: service for service in self.data["services"]}

    @property
    def disks(self) -> dict[str, dict[str, Any]]:
        return {disk["path"]: disk for disk in self.data["system"]["disks"]}

    @property
    def gpus(self) -> dict[int, dict[str, Any]]:
        return {gpu["index"]: gpu for gpu in self.data["gpus"]}

    def layout(self) -> tuple[Any, ...]:
        """What decides which entities exist."""
        # GPUs only ever count as added: nvidia-smi can fail for a moment.
        names = {key: service["name"] for key, service in self.services.items()}
        return names, set(self.disks), self.data["name"], self.data["version"]
