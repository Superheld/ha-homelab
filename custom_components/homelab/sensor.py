"""Measurements of the machine, its GPUs and its services."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfPower, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType

from .coordinator import HomelabConfigEntry, HomelabCoordinator
from .entity import MachineEntity, ServiceEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class HomelabSensorDescription(SensorEntityDescription):
    """A sensor and where its value is in the answer."""

    value: Callable[[dict[str, Any]], StateType | datetime]


def _percent(key: str, value: Callable[[dict[str, Any]], StateType]) -> HomelabSensorDescription:
    return HomelabSensorDescription(
        key=key,
        translation_key=key,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value=value,
    )


def _temperature(key: str) -> HomelabSensorDescription:
    return HomelabSensorDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value=lambda data: data["temperature"],
    )


MACHINE = (
    _percent("cpu", lambda system: system["cpu_percent"]),
    _percent("memory", lambda system: (system["memory"] or {}).get("percent")),
    _temperature("temperature"),
    HomelabSensorDescription(
        key="boot_time",
        translation_key="boot_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda system: datetime.fromisoformat(system["boot_time"]) if system["boot_time"] else None,
    ),
)

GPU = (
    _percent("gpu", lambda gpu: gpu["percent"]),
    _temperature("gpu_temperature"),
    HomelabSensorDescription(
        key="gpu_power",
        translation_key="gpu_power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value=lambda gpu: gpu["power"],
    ),
)

DISK = _percent("disk", lambda disk: disk.get("percent"))

LATENCY = HomelabSensorDescription(
    key="latency",
    translation_key="latency",
    device_class=SensorDeviceClass.DURATION,
    native_unit_of_measurement=UnitOfTime.MILLISECONDS,
    state_class=SensorStateClass.MEASUREMENT,
    entity_category=EntityCategory.DIAGNOSTIC,
    value=lambda service: service["latency_ms"],
)


async def async_setup_entry(
    hass: HomeAssistant, entry: HomelabConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    system = coordinator.data["system"]
    entities: list[SensorEntity] = [
        MachineSensor(coordinator, description)
        for description in MACHINE
        # Not every machine knows its temperature.
        if description.key != "temperature" or system["temperature"] is not None
    ]
    entities += [DiskSensor(coordinator, path) for path in coordinator.disks]
    entities += [
        GpuSensor(coordinator, description, index) for index in coordinator.gpus for description in GPU
    ]
    entities += [LatencySensor(coordinator, service) for service in coordinator.services]
    async_add_entities(entities)


class MachineSensor(MachineEntity, SensorEntity):
    """CPU, memory, temperature, last start."""

    entity_description: HomelabSensorDescription

    def __init__(self, coordinator: HomelabCoordinator, description: HomelabSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> StateType | datetime:
        return self.entity_description.value(self.coordinator.data["system"])


class DiskSensor(MachineEntity, SensorEntity):
    """How full a disk is."""

    entity_description: HomelabSensorDescription

    def __init__(self, coordinator: HomelabCoordinator, path: str) -> None:
        super().__init__(coordinator, f"disk_{path}")
        self.entity_description = DISK
        self._attr_translation_placeholders = {"path": path}
        self._path = path

    @property
    def native_value(self) -> StateType | datetime:
        disk = self.coordinator.disks.get(self._path)
        return DISK.value(disk) if disk else None


class GpuSensor(MachineEntity, SensorEntity):
    """Load, temperature and power of a GPU."""

    entity_description: HomelabSensorDescription

    def __init__(
        self, coordinator: HomelabCoordinator, description: HomelabSensorDescription, index: int
    ) -> None:
        super().__init__(coordinator, f"{description.key}_{index}")
        self.entity_description = description
        self._attr_translation_placeholders = {"index": f" {index}" if len(coordinator.gpus) > 1 else ""}
        self._index = index

    @property
    def native_value(self) -> StateType | datetime:
        gpu = self.coordinator.gpus.get(self._index)
        return self.entity_description.value(gpu) if gpu else None


class LatencySensor(ServiceEntity, SensorEntity):
    """How long the service takes to answer."""

    entity_description: HomelabSensorDescription

    def __init__(self, coordinator: HomelabCoordinator, service_id: str) -> None:
        super().__init__(coordinator, service_id, "latency")
        self.entity_description = LATENCY

    @property
    def native_value(self) -> StateType | datetime:
        return LATENCY.value(self.service) if self.service else None
