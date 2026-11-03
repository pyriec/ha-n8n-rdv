"""Constants for the n8n Rendez-vous integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "n8n_rdv"
VERSION: Final = "1.0.1"

# Configuration & Options keys
CONF_BASE_URL: Final = "base_url"
CONF_LIST_PATH: Final = "list_path"
CONF_DECISION_PATH: Final = "decision_path"
CONF_AUTH_TYPE: Final = "auth_type"
CONF_USERNAME: Final = "username"
CONF_TOKEN: Final = "token"
CONF_HEADER_NAME: Final = "header_name"
CONF_VERIFY_SSL: Final = "verify_ssl"
CONF_SCAN_INTERVAL: Final = "scan_interval"

# Native n8n Webhook authentication modes
AUTH_TYPE_HEADER: Final = "header_auth"
AUTH_TYPE_BASIC: Final = "basic_auth"
AUTH_TYPE_BEARER: Final = "bearer_auth"
AUTH_TYPE_NONE: Final = "none"
VALID_AUTH_TYPES: Final = (
    AUTH_TYPE_HEADER,
    AUTH_TYPE_BASIC,
    AUTH_TYPE_BEARER,
    AUTH_TYPE_NONE,
)

# Default values (aligned with n8n native Webhook defaults)
DEFAULT_NAME: Final = "RDV n8n"
DEFAULT_LIST_PATH: Final = "/webhook/table-data"
DEFAULT_DECISION_PATH: Final = "/webhook/rdv-decision"
DEFAULT_AUTH_TYPE: Final = AUTH_TYPE_HEADER
DEFAULT_HEADER_NAME: Final = "Authorization"
DEFAULT_VERIFY_SSL: Final = True
DEFAULT_SCAN_INTERVAL: Final = 120
MIN_SCAN_INTERVAL: Final = 15
MAX_SCAN_INTERVAL: Final = 3600
REQUEST_TIMEOUT: Final = 25

# Sentinel expected by n8n Workflow 3 when an optional field was not edited
UNSET_SENTINEL: Final = "__UNSET__"

# Frontend static card serving
STATIC_URL_PATH: Final = f"/{DOMAIN}_static"
CARD_FILENAME: Final = "n8n-rdv-card.js"
CARD_URL: Final = f"{STATIC_URL_PATH}/{CARD_FILENAME}?v={VERSION}"

# Services / Actions
SERVICE_DECIDE: Final = "decide"
SERVICE_REFRESH: Final = "refresh"

DECISION_ACCEPT: Final = "accept"
DECISION_DECLINE: Final = "decline"
VALID_DECISIONS: Final = (DECISION_ACCEPT, DECISION_DECLINE)
