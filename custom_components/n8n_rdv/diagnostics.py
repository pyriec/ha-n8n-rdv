"""Diagnostics support for n8n Rendez-vous (with strict credential redaction)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_TOKEN, CONF_USERNAME
from .coordinator import N8nRdvCoordinator

TO_REDACT = {
    CONF_TOKEN,
    CONF_USERNAME,
    "token",
    "username",
    "authorization",
    "x-ha-token",
    "email_from",
    "organizer_email",
    "attendees",
    "description",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry with secrets redacted."""
    coordinator: N8nRdvCoordinator = entry.runtime_data
    payload = coordinator.data

    return {
        "entry": {
            "title": entry.title,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "update_interval_seconds": (
                coordinator.update_interval.total_seconds()
                if coordinator.update_interval
                else None
            ),
            "pending_count": payload.count if payload else 0,
            "updated_at": payload.updated_at_raw if payload else None,
            "appointments": async_redact_data(
                payload.appointments if payload else [], TO_REDACT
            ),
        },
    }
