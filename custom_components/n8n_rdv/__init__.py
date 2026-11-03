"""The n8n Rendez-vous integration."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, TypeAlias

import voluptuous as vol

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, EVENT_HOMEASSISTANT_STARTED, Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.typing import ConfigType

from .const import (
    CARD_FILENAME,
    CARD_URL,
    DECISION_ACCEPT,
    DECISION_DECLINE,
    DOMAIN,
    SERVICE_DECIDE,
    SERVICE_REFRESH,
    STATIC_URL_PATH,
    VALID_DECISIONS,
)
from .coordinator import N8nRdvCoordinator

_LOGGER = logging.getLogger(__name__)

N8nRdvConfigEntry: TypeAlias = ConfigEntry[N8nRdvCoordinator]

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BUTTON]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

ATTR_ENTRY_ID = "entry_id"
ATTR_UID = "uid"
ATTR_DECISION = "decision"
ATTR_TITLE = "title"
ATTR_DATE = "date"
ATTR_START_TIME = "start_time"
ATTR_END_TIME = "end_time"
ATTR_ALL_DAY = "all_day"
ATTR_LOCATION = "location"
ATTR_NOTES = "notes"

SERVICE_DECIDE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_UID): cv.string,
        vol.Required(ATTR_DECISION): vol.In(VALID_DECISIONS),
        vol.Optional(ATTR_ENTRY_ID): cv.string,
        vol.Optional(ATTR_ENTITY_ID): cv.string,
        vol.Optional(ATTR_TITLE): cv.string,
        vol.Optional(ATTR_DATE): cv.string,
        vol.Optional(ATTR_START_TIME): cv.string,
        vol.Optional(ATTR_END_TIME): cv.string,
        vol.Optional(ATTR_ALL_DAY): vol.Any(bool, cv.string),
        vol.Optional(ATTR_LOCATION): cv.string,
        vol.Optional(ATTR_NOTES): cv.string,
    }
)

SERVICE_REFRESH_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_ENTRY_ID): cv.string,
        vol.Optional(ATTR_ENTITY_ID): cv.string,
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up domain-level static frontend assets and actions."""
    domain_data = hass.data.setdefault(DOMAIN, {})

    if not domain_data.get("frontend_registered"):
        await _async_setup_frontend(hass)
        domain_data["frontend_registered"] = True

    if not hass.services.has_service(DOMAIN, SERVICE_DECIDE):
        _register_services(hass)

    return True


async def async_setup_entry(hass: HomeAssistant, entry: N8nRdvConfigEntry) -> bool:
    """Set up n8n Rendez-vous from a config entry."""
    # Ensure static card & services are registered even if added dynamically via UI without restart
    domain_data = hass.data.setdefault(DOMAIN, {})
    if not domain_data.get("frontend_registered"):
        await _async_setup_frontend(hass)
        domain_data["frontend_registered"] = True
    if not hass.services.has_service(DOMAIN, SERVICE_DECIDE):
        _register_services(hass)

    coordinator = N8nRdvCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: N8nRdvConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: N8nRdvConfigEntry) -> None:
    """Clean up Lovelace storage resource when the last config entry is removed."""
    remaining = [
        item
        for item in hass.config_entries.async_entries(DOMAIN)
        if item.entry_id != entry.entry_id
    ]
    if not remaining:
        await _async_unregister_lovelace_resource(hass)


async def _async_reload_entry(hass: HomeAssistant, entry: N8nRdvConfigEntry) -> None:
    """Reload config entry when options or data are updated."""
    await hass.config_entries.async_reload(entry.entry_id)


async def _async_setup_frontend(hass: HomeAssistant) -> None:
    """Serve the bundled Lovelace custom card and register it automatically."""
    frontend_dir = Path(__file__).parent / "frontend"
    try:
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    url_path=STATIC_URL_PATH,
                    path=str(frontend_dir),
                    cache_headers=False,
                )
            ]
        )
    except RuntimeError:
        _LOGGER.debug("Static path %s already registered", STATIC_URL_PATH)

    # Register Lovelace resource
    await _async_register_lovelace_resource(hass)

    # If Home Assistant is still starting up, schedule a retry once started
    # to guarantee registration even if lovelace was not ready yet
    if not hass.is_running:
        async def _on_started(_event: Any) -> None:
            await _async_register_lovelace_resource(hass)

        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _on_started)


async def _async_register_lovelace_resource(hass: HomeAssistant) -> None:
    """Register or update the bundled card in Lovelace storage resources."""
    lovelace_data = hass.data.get("lovelace")
    if lovelace_data is None:
        return

    mode = getattr(
        lovelace_data, "resource_mode", getattr(lovelace_data, "mode", None)
    )
    resources = getattr(lovelace_data, "resources", None)
    if mode != "storage" or resources is None:
        return

    try:
        if hasattr(resources, "loaded") and not resources.loaded:
            await resources.async_load()

        prefix = f"{STATIC_URL_PATH}/{CARD_FILENAME}"
        existing = [
            item
            for item in resources.async_items()
            if str(item.get("url") or "").startswith(prefix)
        ]

        if not existing:
            await resources.async_create_item(
                {"res_type": "module", "url": CARD_URL}
            )
            _LOGGER.info("Registered custom Lovelace card resource: %s", CARD_URL)
        else:
            primary = existing[0]
            if primary.get("url") != CARD_URL or primary.get("res_type") != "module":
                await resources.async_update_item(
                    primary["id"], {"res_type": "module", "url": CARD_URL}
                )
                _LOGGER.info("Updated custom Lovelace card resource to %s", CARD_URL)
            for duplicate in existing[1:]:
                await resources.async_delete_item(duplicate["id"])
    except Exception:
        _LOGGER.debug(
            "Could not register Lovelace storage resource (fallback add_extra_js_url active)",
            exc_info=True,
        )


async def _async_unregister_lovelace_resource(hass: HomeAssistant) -> None:
    """Remove the bundled card from Lovelace storage resources if present."""
    lovelace_data = hass.data.get("lovelace")
    if lovelace_data is None:
        return

    mode = getattr(
        lovelace_data, "resource_mode", getattr(lovelace_data, "mode", None)
    )
    resources = getattr(lovelace_data, "resources", None)
    if mode != "storage" or resources is None:
        return

    try:
        if hasattr(resources, "loaded") and not resources.loaded:
            await resources.async_load()

        prefix = f"{STATIC_URL_PATH}/{CARD_FILENAME}"
        for item in list(resources.async_items()):
            if str(item.get("url") or "").startswith(prefix):
                await resources.async_delete_item(item["id"])
    except Exception:
        _LOGGER.debug("Could not clean up Lovelace storage resource", exc_info=True)


def _resolve_coordinator(
    hass: HomeAssistant,
    *,
    entry_id: str | None = None,
    entity_id: str | None = None,
    uid: str | None = None,
) -> N8nRdvCoordinator:
    """Locate the target N8nRdvCoordinator for a service call."""
    if entry_id:
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN or not hasattr(entry, "runtime_data"):
            raise ServiceValidationError(
                f"Instance {DOMAIN} introuvable ou non chargée (entry_id={entry_id})."
            )
        return entry.runtime_data

    if entity_id:
        ent_reg = er.async_get(hass)
        ent_entry = ent_reg.async_get(entity_id)
        if ent_entry and ent_entry.config_entry_id:
            entry = hass.config_entries.async_get_entry(ent_entry.config_entry_id)
            if entry and entry.domain == DOMAIN and hasattr(entry, "runtime_data"):
                return entry.runtime_data

    loaded_entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not loaded_entries:
        raise HomeAssistantError(
            "Aucune instance de l'intégration n8n Rendez-vous n'est configurée ou active."
        )

    if len(loaded_entries) == 1:
        return loaded_entries[0].runtime_data

    if uid:
        for entry in loaded_entries:
            coord: N8nRdvCoordinator = entry.runtime_data
            if coord.data and any(
                str(item.get("uid") or "") == uid for item in coord.data.appointments
            ):
                return coord

    raise ServiceValidationError(
        "Plusieurs instances n8n Rendez-vous sont actives ; précisez 'entity_id' ou 'entry_id'."
    )


def _register_services(hass: HomeAssistant) -> None:
    """Register domain actions n8n_rdv.decide and n8n_rdv.refresh."""

    async def _async_handle_decide(call: ServiceCall) -> ServiceResponse:
        uid = str(call.data[ATTR_UID]).strip()
        decision = str(call.data[ATTR_DECISION]).strip().lower()
        coordinator = _resolve_coordinator(
            hass,
            entry_id=call.data.get(ATTR_ENTRY_ID),
            entity_id=call.data.get(ATTR_ENTITY_ID),
            uid=uid,
        )

        result = await coordinator.async_decide_appointment(
            uid=uid,
            decision=decision if decision in (DECISION_ACCEPT, DECISION_DECLINE) else decision,
            title=call.data.get(ATTR_TITLE),
            date=call.data.get(ATTR_DATE),
            start_time=call.data.get(ATTR_START_TIME),
            end_time=call.data.get(ATTR_END_TIME),
            all_day=call.data.get(ATTR_ALL_DAY),
            location=call.data.get(ATTR_LOCATION),
            notes=call.data.get(ATTR_NOTES),
        )
        if call.return_response:
            return result
        return None

    async def _async_handle_refresh(call: ServiceCall) -> None:
        entry_id = call.data.get(ATTR_ENTRY_ID)
        entity_id = call.data.get(ATTR_ENTITY_ID)
        if entry_id or entity_id:
            coordinator = _resolve_coordinator(
                hass, entry_id=entry_id, entity_id=entity_id
            )
            await coordinator.async_request_refresh()
            return

        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            coord: N8nRdvCoordinator = entry.runtime_data
            await coord.async_request_refresh()

    hass.services.async_register(
        DOMAIN,
        SERVICE_DECIDE,
        _async_handle_decide,
        schema=SERVICE_DECIDE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REFRESH,
        _async_handle_refresh,
        schema=SERVICE_REFRESH_SCHEMA,
    )
