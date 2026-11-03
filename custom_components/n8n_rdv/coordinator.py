"""DataUpdateCoordinator for the n8n Rendez-vous integration."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    N8nRdvApiClient,
    N8nRdvAuthError,
    N8nRdvBadRequestError,
    N8nRdvConnectionError,
    N8nRdvError,
    N8nRdvIpBlockedError,
    N8nRdvPayload,
)
from .const import (
    CONF_AUTH_TYPE,
    CONF_BASE_URL,
    CONF_DECISION_PATH,
    CONF_HEADER_NAME,
    CONF_LIST_PATH,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    DEFAULT_AUTH_TYPE,
    DEFAULT_DECISION_PATH,
    DEFAULT_HEADER_NAME,
    DEFAULT_LIST_PATH,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


def get_merged_entry_config(entry: ConfigEntry) -> dict[str, Any]:
    """Merge ConfigEntry data and options (options take precedence)."""
    return {**entry.data, **entry.options}


class N8nRdvCoordinator(DataUpdateCoordinator[N8nRdvPayload]):
    """Coordinator polling pending appointments from n8n and dispatching decisions."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the coordinator for a config entry."""
        cfg = get_merged_entry_config(entry)
        verify_ssl = bool(cfg.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL))
        scan_seconds = int(cfg.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))

        session = async_get_clientsession(hass, verify_ssl=verify_ssl)
        self.api = N8nRdvApiClient(
            session,
            base_url=str(cfg.get(CONF_BASE_URL, "")),
            auth_type=str(cfg.get(CONF_AUTH_TYPE, DEFAULT_AUTH_TYPE)),
            username=str(cfg.get(CONF_USERNAME, "")),
            token=str(cfg.get(CONF_TOKEN, "")),
            list_path=str(cfg.get(CONF_LIST_PATH, DEFAULT_LIST_PATH)),
            decision_path=str(cfg.get(CONF_DECISION_PATH, DEFAULT_DECISION_PATH)),
            header_name=str(cfg.get(CONF_HEADER_NAME, DEFAULT_HEADER_NAME)),
        )

        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(seconds=max(15, scan_seconds)),
        )

    async def _async_update_data(self) -> N8nRdvPayload:
        """Fetch latest pending appointments from n8n."""
        try:
            return await self.api.async_get_appointments()
        except N8nRdvAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (N8nRdvIpBlockedError, N8nRdvError) as err:
            raise UpdateFailed(str(err)) from err

    async def async_decide_appointment(
        self,
        *,
        uid: str,
        decision: str,
        title: str | None = None,
        date: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        all_day: bool | str | None = None,
        location: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Send decision to n8n via HA server, update state optimistically, then refresh."""
        try:
            result = await self.api.async_submit_decision(
                uid=uid,
                decision=decision,
                title=title,
                date=date,
                start_time=start_time,
                end_time=end_time,
                all_day=all_day,
                location=location,
                notes=notes,
            )
        except N8nRdvAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(str(err)) from err
        except (
            N8nRdvIpBlockedError,
            N8nRdvBadRequestError,
            N8nRdvConnectionError,
            N8nRdvError,
        ) as err:
            raise HomeAssistantError(str(err)) from err

        # Optimistic local removal before full refresh from n8n
        if self.data is not None:
            remaining = [
                item
                for item in self.data.appointments
                if str(item.get("uid") or "") != uid
            ]
            self.async_set_updated_data(
                N8nRdvPayload(
                    ok=self.data.ok,
                    count=len(remaining),
                    appointments=remaining,
                    updated_at=self.data.updated_at,
                    updated_at_raw=self.data.updated_at_raw,
                )
            )

        await self.async_request_refresh()
        return result
