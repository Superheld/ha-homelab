"""Is the machine reachable, is the service running?"""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import HomelabConfigEntry, HomelabCoordinator
from .entity import MachineEntity, ServiceEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: HomelabConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = [
        ServiceSensor(coordinator, service) for service in coordinator.services
    ]
    if not coordinator.is_local:  # Home Assistant always reaches itself
        entities.append(ReachableSensor(coordinator))
    async_add_entities(entities)


class ReachableSensor(MachineEntity, BinarySensorEntity):
    """Stays available when the machine is gone: saying so is its job."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_translation_key = "reachable"

    def __init__(self, coordinator: HomelabCoordinator) -> None:
        super().__init__(coordinator, "reachable")

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.last_update_success


class ServiceSensor(ServiceEntity, BinarySensorEntity):
    """On while the service answers."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_translation_key = "service"

    def __init__(self, coordinator: HomelabCoordinator, service_id: str) -> None:
        super().__init__(coordinator, service_id, "up")

    @property
    def is_on(self) -> bool | None:
        return self.service["up"] if self.service else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"error": self.service["error"]} if self.service else {}
