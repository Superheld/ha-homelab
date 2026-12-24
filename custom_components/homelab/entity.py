"""Base classes: the machine and its services."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import HomelabCoordinator


class MachineEntity(CoordinatorEntity[HomelabCoordinator]):
    """Belongs to the machine itself."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: HomelabCoordinator, key: str) -> None:
        super().__init__(coordinator)
        uid = coordinator.data["id"]
        self._attr_unique_id = f"{uid}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, uid)})


class ServiceEntity(CoordinatorEntity[HomelabCoordinator]):
    """Belongs to one service, a device below the machine."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: HomelabCoordinator, service_id: str, key: str) -> None:
        super().__init__(coordinator)
        uid = coordinator.data["id"]
        self._service_id = service_id
        self._attr_unique_id = f"{uid}_service_{service_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{uid}_{service_id}")},
            name=coordinator.services[service_id]["name"],
            via_device=(DOMAIN, uid),
        )

    @property
    def service(self) -> dict[str, Any] | None:
        return self.coordinator.services.get(self._service_id)

    @property
    def available(self) -> bool:
        return super().available and self.service is not None
