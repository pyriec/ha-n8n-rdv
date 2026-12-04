"""Sensor platform for n8n Rendez-vous."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_BASE_URL, DOMAIN, VERSION
from .coordinator import N8nRdvCoordinator


def build_device_info(entry: ConfigEntry) -> DeviceInfo:
    """Build shared DeviceInfo for a config entry."""
    base_url = str(entry.data.get(CONF_BASE_URL, "")).strip() or None
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="n8n",
        model="Webhook Rendez-vous",
        sw_version=VERSION,
        entry_type=DeviceEntryType.SERVICE,
        configuration_url=base_url,
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up n8n Rendez-vous sensors from a config entry."""
    coordinator: N8nRdvCoordinator = entry.runtime_data
    async_add_entities(
        [
            N8nRdvPendingSensor(coordinator, entry),
            N8nRdvLastSyncSensor(coordinator, entry),
        ]
    )


class N8nRdvPendingSensor(CoordinatorEntity[N8nRdvCoordinator], SensorEntity):
    """Sensor exposing the count and full list of pending n8n appointments."""

    _attr_has_entity_name = True
    _attr_translation_key = "pending_appointments"
    _attr_native_unit_of_measurement = "RDV"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:calendar-clock"
    _unrecorded_attributes = frozenset({"appointments", "updated_at"})

    def __init__(self, coordinator: N8nRdvCoordinator, entry: ConfigEntry) -> None:
        """Initialize the pending appointments sensor."""
        super().__init__(coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_pending_appointments"
        self._attr_device_info = build_device_info(entry)

    @property
    def native_value(self) -> int:
        """Return the number of pending appointments."""
        if self.coordinator.data is None:
            return 0
        return self.coordinator.data.count

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return appointments payload consumed by the bundled Lovelace card."""
        data = self.coordinator.data
        return {
            "integration": DOMAIN,
            "entry_id": self._entry.entry_id,
            "ok": data.ok if data else False,
            "updated_at": data.updated_at_raw if data else "",
            "appointments": data.appointments if data else [],
        }


class N8nRdvLastSyncSensor(CoordinatorEntity[N8nRdvCoordinator], SensorEntity):
    """Diagnostic timestamp sensor showing the last successful n8n sync."""

    _attr_has_entity_name = True
    _attr_translation_key = "last_sync"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:clock-check-outline"

    def __init__(self, coordinator: N8nRdvCoordinator, entry: ConfigEntry) -> None:
        """Initialize the last sync sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_last_sync"
        self._attr_device_info = build_device_info(entry)

    @property
    def native_value(self) -> datetime | None:
        """Return the timestamp of the last n8n synchronization."""
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.updated_at
