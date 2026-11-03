"""Server-side HTTP client for n8n RDV webhooks."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
import json
from typing import Any
from urllib.parse import urlparse

import aiohttp
from homeassistant.util import dt as dt_util

from .const import (
    AUTH_TYPE_BASIC,
    AUTH_TYPE_BEARER,
    AUTH_TYPE_HEADER,
    AUTH_TYPE_NONE,
    DEFAULT_AUTH_TYPE,
    DEFAULT_DECISION_PATH,
    DEFAULT_HEADER_NAME,
    DEFAULT_LIST_PATH,
    REQUEST_TIMEOUT,
    UNSET_SENTINEL,
    VALID_DECISIONS,
)


class N8nRdvError(Exception):
    """Base exception for n8n RDV API errors."""


class N8nRdvInvalidUrlError(N8nRdvError):
    """Raised when a configured webhook URL is syntactically invalid."""


class N8nRdvAuthError(N8nRdvError):
    """Raised when n8n rejects webhook credentials (HTTP 401/403)."""


class N8nRdvIpBlockedError(N8nRdvError):
    """Raised when n8n rejects the Home Assistant server IP via ipWhitelist."""


class N8nRdvBadRequestError(N8nRdvError):
    """Raised when n8n rejects a decision request (HTTP 400/404/422 or ok=false)."""


class N8nRdvConnectionError(N8nRdvError):
    """Raised on network, timeout, SSL, or HTTP 5xx errors."""


@dataclass(slots=True)
class N8nRdvPayload:
    """Normalized data returned by the n8n list webhook."""

    ok: bool = True
    count: int = 0
    appointments: list[dict[str, Any]] = field(default_factory=list)
    updated_at: datetime | None = None
    updated_at_raw: str = ""


def build_webhook_url(base_url: str, path_or_url: str) -> str:
    """Build and validate an absolute http(s) webhook URL."""
    raw_path = (path_or_url or "").strip()
    if raw_path.startswith(("http://", "https://")):
        full_url = raw_path
    else:
        clean_base = (base_url or "").strip().rstrip("/")
        if not clean_base:
            raise N8nRdvInvalidUrlError("Base URL is empty")
        if not clean_base.startswith(("http://", "https://")):
            clean_base = f"https://{clean_base}"
        clean_rel = "/" + raw_path.lstrip("/") if raw_path else ""
        full_url = f"{clean_base}{clean_rel}"

    parsed = urlparse(full_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise N8nRdvInvalidUrlError(f"Invalid URL: {full_url}")

    return full_url


def _extract_error_message(raw_text: str) -> str:
    """Extract 'message' or 'error' from n8n native or custom JSON responses."""
    if not raw_text.strip():
        return ""
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError:
        return raw_text.strip()[:200]
    if isinstance(parsed, dict):
        msg = parsed.get("message") or parsed.get("error")
        if msg:
            return str(msg).strip()
    return raw_text.strip()[:200]


def _raise_for_forbidden_or_unauth(status: int, raw_text: str) -> None:
    """Distinguish n8n native ipWhitelist rejection from credential failure."""
    detail = _extract_error_message(raw_text)
    lower = detail.lower()
    if status == 403 and ("whitelist" in lower or "ip is not" in lower):
        raise N8nRdvIpBlockedError(
            detail
            or "Adresse IP du serveur Home Assistant bloquée par l'IP Whitelist n8n."
        )
    raise N8nRdvAuthError(
        detail or f"Authentification refusée par n8n (HTTP {status})."
    )


class N8nRdvApiClient:
    """Async API client executed strictly on the Home Assistant server."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        base_url: str,
        auth_type: str = DEFAULT_AUTH_TYPE,
        username: str = "",
        token: str = "",
        list_path: str = DEFAULT_LIST_PATH,
        decision_path: str = DEFAULT_DECISION_PATH,
        header_name: str = DEFAULT_HEADER_NAME,
        timeout: int = REQUEST_TIMEOUT,
    ) -> None:
        """Initialize the API client with support for native n8n Webhook auth modes."""
        self._session = session
        self._list_url = build_webhook_url(base_url, list_path or DEFAULT_LIST_PATH)
        self._decision_url = build_webhook_url(
            base_url, decision_path or DEFAULT_DECISION_PATH
        )
        self._auth_type = (auth_type or DEFAULT_AUTH_TYPE).strip()
        self._username = (username or "").strip()
        self._token = (token or "").strip()
        self._header_name = (
            (header_name or DEFAULT_HEADER_NAME).strip() or DEFAULT_HEADER_NAME
        )
        self._timeout = aiohttp.ClientTimeout(total=timeout)

    @property
    def list_url(self) -> str:
        """Return resolved GET webhook URL."""
        return self._list_url

    @property
    def decision_url(self) -> str:
        """Return resolved POST webhook URL."""
        return self._decision_url

    def _headers(self) -> dict[str, str]:
        """Build HTTP headers according to the configured n8n auth mode."""
        headers: dict[str, str] = {
            "Accept": "application/json",
        }
        if self._auth_type == AUTH_TYPE_HEADER and self._token:
            headers[self._header_name] = self._token
        elif self._auth_type == AUTH_TYPE_BEARER and self._token:
            val = (
                self._token
                if self._token.lower().startswith("bearer ")
                else f"Bearer {self._token}"
            )
            headers["Authorization"] = val
        return headers

    def _basic_auth(self) -> aiohttp.BasicAuth | None:
        """Build aiohttp BasicAuth when Basic Auth mode is selected."""
        if self._auth_type == AUTH_TYPE_BASIC and (self._username or self._token):
            return aiohttp.BasicAuth(self._username, self._token)
        if self._auth_type == AUTH_TYPE_NONE:
            return None
        return None

    async def async_get_appointments(self) -> N8nRdvPayload:
        """Fetch pending appointments from n8n Workflow 2."""
        try:
            async with self._session.get(
                self._list_url,
                headers=self._headers(),
                auth=self._basic_auth(),
                timeout=self._timeout,
            ) as resp:
                raw_text = await resp.text()
                if resp.status in (401, 403):
                    _raise_for_forbidden_or_unauth(resp.status, raw_text)
                if resp.status >= 400:
                    detail = _extract_error_message(raw_text)
                    raise N8nRdvConnectionError(
                        f"Erreur HTTP {resp.status} sur {self._list_url}: {detail}"
                    )
        except N8nRdvError:
            raise
        except (TimeoutError, asyncio.TimeoutError) as err:
            raise N8nRdvConnectionError(
                f"Délai d'attente dépassé vers {self._list_url}"
            ) from err
        except aiohttp.ClientError as err:
            raise N8nRdvConnectionError(
                f"Impossible de joindre le serveur n8n ({err})"
            ) from err

        if not raw_text.strip():
            now = dt_util.now()
            return N8nRdvPayload(
                ok=True,
                count=0,
                appointments=[],
                updated_at=now,
                updated_at_raw=now.isoformat(),
            )

        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError as err:
            raise N8nRdvConnectionError(
                f"Réponse non-JSON reçue depuis n8n: {raw_text[:180]}"
            ) from err

        if isinstance(parsed, list):
            raw_items = parsed
            ok = True
            updated_raw = ""
        elif isinstance(parsed, dict):
            if parsed.get("ok") is False:
                err_msg = str(
                    parsed.get("error") or parsed.get("message") or "Réponse d'erreur n8n"
                )
                if "forbidden" in err_msg.lower() or "authorization" in err_msg.lower():
                    raise N8nRdvAuthError(err_msg)
                raise N8nRdvConnectionError(err_msg)
            raw_items = parsed.get("appointments")
            if not isinstance(raw_items, list):
                raw_items = []
            ok = bool(parsed.get("ok", True))
            updated_raw = str(parsed.get("updated_at") or "").strip()
        else:
            raise N8nRdvConnectionError("Format JSON inattendu renvoyé par n8n")

        appointments = [
            item
            for item in raw_items
            if isinstance(item, dict) and str(item.get("uid") or "").strip()
        ]

        parsed_dt = dt_util.parse_datetime(updated_raw) if updated_raw else None
        if parsed_dt is None:
            parsed_dt = dt_util.now()
            if not updated_raw:
                updated_raw = parsed_dt.isoformat(timespec="seconds")

        return N8nRdvPayload(
            ok=ok,
            count=len(appointments),
            appointments=appointments,
            updated_at=parsed_dt,
            updated_at_raw=updated_raw,
        )

    async def async_submit_decision(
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
        """Submit accept/decline decision (and optional edits) to n8n Workflow 3."""
        clean_uid = (uid or "").strip()
        clean_decision = (decision or "").strip().lower()
        if not clean_uid:
            raise N8nRdvBadRequestError("L'identifiant 'uid' du rendez-vous est requis.")
        if clean_decision not in VALID_DECISIONS:
            raise N8nRdvBadRequestError(
                f"Décision invalide '{decision}' (attendu: accept ou decline)."
            )

        if all_day is None or all_day == "":
            all_day_str = ""
        elif isinstance(all_day, bool):
            all_day_str = "true" if all_day else "false"
        else:
            all_day_str = (
                "true"
                if str(all_day).strip().lower() in ("true", "1", "yes", "on")
                else "false"
            )

        body: dict[str, str] = {
            "uid": clean_uid,
            "decision": clean_decision,
            "title": "" if title is None else str(title),
            "date": "" if date is None else str(date),
            "start_time": "" if start_time is None else str(start_time),
            "end_time": "" if end_time is None else str(end_time),
            "all_day": all_day_str,
            "location": UNSET_SENTINEL if location is None else str(location),
            "notes": UNSET_SENTINEL if notes is None else str(notes),
        }

        try:
            async with self._session.post(
                self._decision_url,
                headers=self._headers(),
                auth=self._basic_auth(),
                json=body,
                timeout=self._timeout,
            ) as resp:
                raw_text = await resp.text()
                parsed_json: dict[str, Any] = {}
                if raw_text.strip():
                    try:
                        candidate = json.loads(raw_text)
                        if isinstance(candidate, dict):
                            parsed_json = candidate
                    except json.JSONDecodeError:
                        parsed_json = {}

                if resp.status in (401, 403):
                    _raise_for_forbidden_or_unauth(resp.status, raw_text)
                if resp.status in (400, 404, 422):
                    raise N8nRdvBadRequestError(
                        _extract_error_message(raw_text)
                        or f"Requête refusée par n8n (HTTP {resp.status})."
                    )
                if resp.status >= 500:
                    raise N8nRdvConnectionError(
                        _extract_error_message(raw_text)
                        or f"Erreur interne n8n (HTTP {resp.status})."
                    )
        except N8nRdvError:
            raise
        except (TimeoutError, asyncio.TimeoutError) as err:
            raise N8nRdvConnectionError(
                f"Délai d'attente dépassé vers {self._decision_url}"
            ) from err
        except aiohttp.ClientError as err:
            raise N8nRdvConnectionError(
                f"Impossible de joindre le serveur n8n ({err})"
            ) from err

        if parsed_json.get("ok") is False:
            raise N8nRdvBadRequestError(
                str(
                    parsed_json.get("error")
                    or parsed_json.get("message")
                    or "Échec du traitement dans n8n."
                )
            )

        return parsed_json or {"ok": True, "uid": clean_uid, "decision": clean_decision}
