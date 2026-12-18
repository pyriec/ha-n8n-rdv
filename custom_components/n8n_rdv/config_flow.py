"""Config flow and Options flow for n8n Rendez-vous."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    N8nRdvApiClient,
    N8nRdvAuthError,
    N8nRdvConnectionError,
    N8nRdvError,
    N8nRdvInvalidUrlError,
    N8nRdvIpBlockedError,
    build_webhook_url,
)
from .const import (
    AUTH_TYPE_BASIC,
    AUTH_TYPE_NONE,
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
    DEFAULT_NAME,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    VALID_AUTH_TYPES,
)
from .coordinator import get_merged_entry_config

_LOGGER = logging.getLogger(__name__)


class MissingCredentialsError(N8nRdvError):
    """Raised when required credentials for the chosen auth mode are missing."""


async def _async_validate_connection(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> str:
    """Validate credentials & endpoints against the n8n server and return normalized list URL."""
    verify_ssl = bool(data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL))
    session = async_get_clientsession(hass, verify_ssl=verify_ssl)
    client = N8nRdvApiClient(
        session,
        base_url=str(data.get(CONF_BASE_URL, "")),
        auth_type=str(data.get(CONF_AUTH_TYPE, DEFAULT_AUTH_TYPE)),
        username=str(data.get(CONF_USERNAME, "")),
        token=str(data.get(CONF_TOKEN, "")),
        list_path=str(data.get(CONF_LIST_PATH, DEFAULT_LIST_PATH)),
        decision_path=str(data.get(CONF_DECISION_PATH, DEFAULT_DECISION_PATH)),
        header_name=str(data.get(CONF_HEADER_NAME, DEFAULT_HEADER_NAME)),
    )
    await client.async_get_appointments()
    return client.list_url


def _build_full_schema(
    defaults: Mapping[str, Any], *, include_name: bool = True
) -> vol.Schema:
    """Build voluptuous schema aligned with native n8n Webhook authentication modes."""
    fields: dict[Any, Any] = {}
    if include_name:
        fields[
            vol.Required(CONF_NAME, default=defaults.get(CONF_NAME, DEFAULT_NAME))
        ] = TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT))

    fields.update(
        {
            vol.Required(
                CONF_BASE_URL, default=defaults.get(CONF_BASE_URL, "")
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.URL)),
            vol.Required(
                CONF_AUTH_TYPE,
                default=defaults.get(CONF_AUTH_TYPE, DEFAULT_AUTH_TYPE),
            ): SelectSelector(
                SelectSelectorConfig(
                    options=list(VALID_AUTH_TYPES),
                    translation_key="auth_type",
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_TOKEN, default=defaults.get(CONF_TOKEN, "")
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
            vol.Required(
                CONF_HEADER_NAME,
                default=defaults.get(CONF_HEADER_NAME, DEFAULT_HEADER_NAME),
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT)),
            vol.Optional(
                CONF_USERNAME, default=defaults.get(CONF_USERNAME, "")
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT)),
            vol.Required(
                CONF_LIST_PATH,
                default=defaults.get(CONF_LIST_PATH, DEFAULT_LIST_PATH),
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT)),
            vol.Required(
                CONF_DECISION_PATH,
                default=defaults.get(CONF_DECISION_PATH, DEFAULT_DECISION_PATH),
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT)),
            vol.Required(
                CONF_SCAN_INTERVAL,
                default=int(defaults.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_SCAN_INTERVAL,
                    max=MAX_SCAN_INTERVAL,
                    step=5,
                    unit_of_measurement="s",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_VERIFY_SSL,
                default=bool(defaults.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)),
            ): BooleanSelector(),
        }
    )
    return vol.Schema(fields)


class N8nRdvConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for n8n Rendez-vous."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize flow state."""
        self._reauth_entry: ConfigEntry | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> N8nRdvOptionsFlow:
        """Create the options flow handler."""
        return N8nRdvOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step configured by the user."""
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                cleaned = self._normalize_input(user_input)
                list_url = await _async_validate_connection(self.hass, cleaned)
            except MissingCredentialsError:
                errors["base"] = "missing_credentials"
            except N8nRdvInvalidUrlError:
                errors["base"] = "invalid_url"
            except N8nRdvIpBlockedError:
                errors["base"] = "ip_not_whitelisted"
            except N8nRdvAuthError:
                errors["base"] = "invalid_auth"
            except (N8nRdvConnectionError, N8nRdvError):
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error while validating n8n connection")
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(list_url.lower())
                self._abort_if_unique_id_configured()

                title = str(cleaned.pop(CONF_NAME, DEFAULT_NAME)).strip() or DEFAULT_NAME
                return self.async_create_entry(title=title, data=cleaned)

        return self.async_show_form(
            step_id="user",
            data_schema=_build_full_schema(user_input or {}, include_name=True),
            description_placeholders={"example_url": "https://n8n.example.com"},
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle reauthentication triggered when n8n returns HTTP 401/403."""
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Prompt user for updated credentials."""
        errors: dict[str, str] = {}
        assert self._reauth_entry is not None
        merged = get_merged_entry_config(self._reauth_entry)
        is_basic = merged.get(CONF_AUTH_TYPE) == AUTH_TYPE_BASIC

        if user_input is not None:
            updated = {
                **merged,
                CONF_TOKEN: str(user_input.get(CONF_TOKEN, "")).strip(),
            }
            if is_basic and CONF_USERNAME in user_input:
                updated[CONF_USERNAME] = str(user_input.get(CONF_USERNAME, "")).strip()
            try:
                await _async_validate_connection(self.hass, updated)
            except N8nRdvIpBlockedError:
                errors["base"] = "ip_not_whitelisted"
            except N8nRdvAuthError:
                errors["base"] = "invalid_auth"
            except N8nRdvInvalidUrlError:
                errors["base"] = "invalid_url"
            except N8nRdvError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during n8n reauthentication")
                errors["base"] = "unknown"
            else:
                new_data = {
                    **self._reauth_entry.data,
                    CONF_TOKEN: updated[CONF_TOKEN],
                    CONF_USERNAME: updated.get(CONF_USERNAME, ""),
                }
                return self.async_update_reload_and_abort(
                    self._reauth_entry,
                    data=new_data,
                    options={},
                )

        reauth_fields: dict[Any, Any] = {}
        if is_basic:
            reauth_fields[
                vol.Required(
                    CONF_USERNAME, default=merged.get(CONF_USERNAME, "")
                )
            ] = TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT))
        reauth_fields[vol.Required(CONF_TOKEN)] = TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(reauth_fields),
            description_placeholders={"name": self._reauth_entry.title},
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allow full reconfiguration from the integration menu."""
        reconfig_entry = self._get_reconfigure_entry()
        merged = get_merged_entry_config(reconfig_entry)
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                cleaned = self._normalize_input(user_input)
                list_url = await _async_validate_connection(self.hass, cleaned)
            except MissingCredentialsError:
                errors["base"] = "missing_credentials"
            except N8nRdvInvalidUrlError:
                errors["base"] = "invalid_url"
            except N8nRdvIpBlockedError:
                errors["base"] = "ip_not_whitelisted"
            except N8nRdvAuthError:
                errors["base"] = "invalid_auth"
            except N8nRdvError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during n8n reconfiguration")
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(list_url.lower())
                self._abort_if_unique_id_mismatch(reason="wrong_endpoint")
                return self.async_update_reload_and_abort(
                    reconfig_entry,
                    data=cleaned,
                    options={},
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_build_full_schema(user_input or merged, include_name=False),
            errors=errors,
        )

    @staticmethod
    def _normalize_input(raw: Mapping[str, Any]) -> dict[str, Any]:
        """Normalize user input values and validate required auth fields."""
        auth_type = str(raw.get(CONF_AUTH_TYPE, DEFAULT_AUTH_TYPE)).strip()
        if auth_type not in VALID_AUTH_TYPES:
            auth_type = DEFAULT_AUTH_TYPE

        token = str(raw.get(CONF_TOKEN, "")).strip()
        username = str(raw.get(CONF_USERNAME, "")).strip()

        if auth_type != AUTH_TYPE_NONE and not token:
            raise MissingCredentialsError("Secret or password is required")
        if auth_type == AUTH_TYPE_BASIC and not username:
            raise MissingCredentialsError("Username is required for Basic Auth")

        cleaned: dict[str, Any] = {
            CONF_BASE_URL: str(raw.get(CONF_BASE_URL, "")).strip().rstrip("/"),
            CONF_AUTH_TYPE: auth_type,
            CONF_USERNAME: username,
            CONF_TOKEN: token,
            CONF_LIST_PATH: str(raw.get(CONF_LIST_PATH, DEFAULT_LIST_PATH)).strip()
            or DEFAULT_LIST_PATH,
            CONF_DECISION_PATH: str(
                raw.get(CONF_DECISION_PATH, DEFAULT_DECISION_PATH)
            ).strip()
            or DEFAULT_DECISION_PATH,
            CONF_HEADER_NAME: str(
                raw.get(CONF_HEADER_NAME, DEFAULT_HEADER_NAME)
            ).strip()
            or DEFAULT_HEADER_NAME,
            CONF_SCAN_INTERVAL: int(raw.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
            CONF_VERIFY_SSL: bool(raw.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)),
        }
        if CONF_NAME in raw:
            cleaned[CONF_NAME] = str(raw[CONF_NAME]).strip()

        build_webhook_url(cleaned[CONF_BASE_URL], cleaned[CONF_LIST_PATH])
        build_webhook_url(cleaned[CONF_BASE_URL], cleaned[CONF_DECISION_PATH])
        return cleaned


class N8nRdvOptionsFlow(OptionsFlow):
    """Handle options updates (interval, endpoints, auth, SSL) for n8n Rendez-vous."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the integration options."""
        errors: dict[str, str] = {}
        current = get_merged_entry_config(self.config_entry)

        if user_input is not None:
            try:
                cleaned = N8nRdvConfigFlow._normalize_input(user_input)
                await _async_validate_connection(self.hass, cleaned)
            except MissingCredentialsError:
                errors["base"] = "missing_credentials"
            except N8nRdvInvalidUrlError:
                errors["base"] = "invalid_url"
            except N8nRdvIpBlockedError:
                errors["base"] = "ip_not_whitelisted"
            except N8nRdvAuthError:
                errors["base"] = "invalid_auth"
            except N8nRdvError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error while saving n8n options")
                errors["base"] = "unknown"
            else:
                self.hass.config_entries.async_update_entry(
                    self.config_entry,
                    data=cleaned,
                )
                return self.async_create_entry(title="", data={})

        return self.async_show_form(
            step_id="init",
            data_schema=_build_full_schema(user_input or current, include_name=False),
            errors=errors,
        )
