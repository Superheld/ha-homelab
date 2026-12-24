"""Measures the machine Home Assistant itself runs on, without a Melder."""

from __future__ import annotations

import hashlib
import time

from homeassistant.core import HomeAssistant
from homeassistant.helpers import instance_id

from .melder import Config, Sampler

NAME = "Home Assistant"


async def async_local_uid(hass: HomeAssistant) -> str:
    """A stable id. The container may have no machine-id, the instance has one."""
    instance = await instance_id.async_get(hass)
    return hashlib.sha256(f"homelab-local:{instance}".encode()).hexdigest()[:32]


async def async_create_sampler(hass: HomeAssistant) -> Sampler:
    """The Melder's own measuring code, for this machine."""
    # In the container "/" is not the disk; the configuration lies on the real one.
    config = Config(name=NAME, disks=(hass.config.config_dir,))
    uid = await async_local_uid(hass)

    def create() -> Sampler:
        sampler = Sampler(config, uid=uid)
        time.sleep(0.5)  # CPU load is the difference between two readings
        return sampler

    return await hass.async_add_executor_job(create)
