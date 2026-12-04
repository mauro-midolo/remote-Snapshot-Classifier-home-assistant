"""Sensors with the classification result."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import MODE_FIXED, STATE_UNCERTAIN
from .coordinator import RemoteClassifierConfigEntry, RemoteClassifierCoordinator
from .entity import RemoteClassifierEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RemoteClassifierConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            ClassificationSensor(coordinator),
            ConfidenceSensor(coordinator),
        ]
    )


class ClassificationSensor(RemoteClassifierEntity, SensorEntity):
    """The most likely class (or 'uncertain'), or the free answer of the model."""

    _attr_translation_key = "classification"

    def __init__(self, coordinator: RemoteClassifierCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "classification")
        if coordinator.settings.mode == MODE_FIXED:
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = [*coordinator.labels, STATE_UNCERTAIN]

    @property
    def native_value(self) -> str | None:
        """Return the classification."""
        data = self.coordinator.data
        return data.state if data else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the details of the last analysis."""
        data = self.coordinator.data
        if data is None:
            return None
        settings = self.coordinator.settings
        attributes = data.as_dict()
        del attributes["state"]
        attributes.update(
            {
                "threshold": settings.threshold,
                "snapshot_time": data.snapshot_time.isoformat(),
                "analyzed_at": data.analyzed_at.isoformat(),
                "inference_seconds": round(data.duration, 2),
                "model": settings.model,
            }
        )
        return attributes


class ConfidenceSensor(RemoteClassifierEntity, SensorEntity):
    """How sure the model is of its answer."""

    _attr_translation_key = "confidence"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: RemoteClassifierCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "confidence")

    @property
    def native_value(self) -> float | None:
        """Return the confidence in percent."""
        data = self.coordinator.data
        return round(data.confidence * 100, 2) if data else None
