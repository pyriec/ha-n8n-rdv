"""Button platform for n8n Rendez-vous."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import N8nRdvCoordinator
from .sensor import build_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the manual refresh button for n8n Rendez-vous."""
    coordinator: N8nRdvCoordinator = entry.runtime_data
    async_add_entities([N8nRdvRefreshButton(coordinator, entry)])


class N8nRdvRefreshButton(CoordinatorEntity[N8nRdvCoordinator], ButtonEntity):
    """Button triggering an immediate server-side refresh from n8n."""

    _attr_has_entity_name = True
    _attr_translation_key = "refresh"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:refresh"

    def __init__(self, coordinator: N8nRdvCoordinator, entry: ConfigEntry) -> None:
        """Initialize the refresh button."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_refresh"
        self._attr_device_info = build_device_info(entry)

    async def async_press(self) -> None:
        """Handle button press."""
        await self.coordinator.async_request_refresh()
