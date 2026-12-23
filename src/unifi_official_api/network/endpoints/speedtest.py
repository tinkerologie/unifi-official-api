"""Gateway speedtest endpoint for UniFi Network API."""

from __future__ import annotations

import re
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

from ...const import ENDPOINT_SPEEDTEST
from ...exceptions import (
    UniFiAPIError,
    UniFiAuthenticationError,
    UniFiResponseError,
    UniFiUnsupportedError,
)
from ...validation import parse_records
from ..models.speedtest import (
    SpeedtestResult,
    SpeedtestTriggerResult,
    SpeedtestTriggerRoute,
)

if TYPE_CHECKING:
    from ..client import UniFiNetworkClient

_PERMANENT_RESPONSE_REJECTION_STATUSES: frozenset[int] = frozenset(
    {
        HTTPStatus.BAD_REQUEST,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.METHOD_NOT_ALLOWED,
    }
)
_PERMANENT_AUTH_REJECTION_STATUSES: frozenset[int] = frozenset(
    {
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
    }
)
_SITE_NAME_RE = re.compile(r"[0-9A-Za-z_-]{1,64}")
_DEVICE_MAC_RE = re.compile(r"[0-9A-Fa-f][0-9A-Fa-f:.-]{0,63}")
_INTERFACE_NAME_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z._:@-]{0,63}")


def _validate_site_name(site_name: str) -> str:
    """Validate a UniFi classic site name against path and query injection."""
    if not isinstance(site_name, str) or not site_name.strip():
        msg = "site_name is required"
        raise ValueError(msg)
    if not _SITE_NAME_RE.fullmatch(site_name):
        msg = "Invalid site_name identifier"
        raise ValueError(msg)
    return site_name


def _validate_device_mac(device_mac: str) -> str:
    """Validate a bounded gateway MAC address with no control characters."""
    if not isinstance(device_mac, str) or not device_mac.strip():
        msg = "device_mac is required"
        raise ValueError(msg)
    if not _DEVICE_MAC_RE.fullmatch(device_mac):
        msg = "Invalid device_mac identifier"
        raise ValueError(msg)
    return device_mac


def _validate_interface_name(interface_name: str) -> str:
    """Validate a bounded WAN interface name with no control characters."""
    if not isinstance(interface_name, str) or not interface_name.strip():
        msg = "interface_name must be a non-empty string when provided"
        raise ValueError(msg)
    if not _INTERFACE_NAME_RE.fullmatch(interface_name):
        msg = "Invalid interface_name identifier"
        raise ValueError(msg)
    return interface_name


def _is_permanent_targeted_rejection(
    err: UniFiAuthenticationError | UniFiResponseError,
) -> bool:
    """Return True when an error indicates a targeted speedtest route is unsupported."""
    if isinstance(err, UniFiAPIError):
        return True
    if isinstance(err, UniFiAuthenticationError):
        return err.status_code in _PERMANENT_AUTH_REJECTION_STATUSES
    return err.status_code in _PERMANENT_RESPONSE_REJECTION_STATUSES


class SpeedtestEndpoint:
    """
    Endpoint for gateway speedtest history and trigger operations.

    Targets:
    - ``GET /proxy/network/v2/api/site/{site_name}/speedtest`` (per-WAN history)
    - ``POST /proxy/network/api/s/{site_name}/cmd/devmgr`` (whole-gateway / targeted)
    - ``POST /proxy/network/api/s/{site_name}/cmd/devmgr/speedtest`` (targeted)
    - ``POST /proxy/network/v2/api/site/{site_name}/speedtest`` (targeted v2)
    """

    def __init__(self, client: UniFiNetworkClient) -> None:
        """Initialize the Speedtest endpoint."""
        self._client = client

    @staticmethod
    def _extract_history_items(response: Any) -> list[dict[str, Any]]:
        """Extract speedtest history records from bare list or data-wrapped envelopes."""
        if response is None:
            return []

        raw_items: Any
        if isinstance(response, list):
            raw_items = response
        elif isinstance(response, dict):
            if "data" not in response:
                return []
            raw_items = response["data"]
            if raw_items is None:
                return []
        else:
            msg = "Speedtest history response payload is malformed"
            raise UniFiResponseError(msg, status_code=200)

        if not isinstance(raw_items, list) or not all(isinstance(item, dict) for item in raw_items):
            msg = "Speedtest history response payload is malformed"
            raise UniFiResponseError(msg, status_code=200)

        return raw_items

    async def get_history(self, site_name: str) -> list[SpeedtestResult]:
        """
        Fetch per-WAN gateway speedtest history for a Network site.

        Targets the legacy v2 site speedtest endpoint on both local and remote
        connector connections. Handles bare list payloads and ``{"data": [...]}``
        envelopes.

        Args:
            site_name: The UniFi classic site name (for example ``default``).

        Returns:
            List of validated ``SpeedtestResult`` models.

        Raises:
            ValueError: If ``site_name`` is blank or contains invalid characters.
            UniFiNotFoundError: If the controller returns HTTP 404.
            UniFiUnsupportedError: If the controller returns HTTP 405.
            UniFiAPIError: If the controller returns HTTP 200 with ``meta.rc == "error"``.
            UniFiResponseError: If the controller returns 5xx or a malformed payload.
            UniFiAuthenticationError: If authentication fails.
            UniFiTimeoutError: If the request times out.
            UniFiConnectionError: If the connection fails.

        """
        cleaned_site = _validate_site_name(site_name)

        path = self._client.build_legacy_v2_api_path(cleaned_site, ENDPOINT_SPEEDTEST)
        try:
            response = await self._client._get(path, expected_unsupported=True)
        except UniFiResponseError as err:
            if err.status_code == HTTPStatus.METHOD_NOT_ALLOWED:
                msg = "Gateway speedtest history endpoint is not supported by this UniFi console"
                raise UniFiUnsupportedError(msg) from err
            raise
        items = self._extract_history_items(response)
        return parse_records(SpeedtestResult, items, "Speedtest history")

    async def trigger(
        self,
        site_name: str,
        device_mac: str,
        *,
        interface_name: str | None = None,
    ) -> SpeedtestTriggerResult:
        """
        Trigger a whole-gateway or targeted per-WAN speedtest on a UniFi gateway.

        When ``interface_name`` is omitted, issues the Classic ``cmd/devmgr``
        speedtest command for ``device_mac``.

        When ``interface_name`` is provided, tries the three known targeted
        firmware routes in order:
        1. ``POST /cmd/devmgr/speedtest`` with ``cmd="speedtest"`` and ``interface_name``
        2. ``POST /cmd/devmgr`` with ``cmd="speedtest"``, ``mac``, and ``interface_name``
        3. ``POST /v2/api/site/{site_name}/speedtest`` with ``{"interface_name": interface_name}``

        Only permanent rejections (HTTP 400, 401, 403, 404, 405, or HTTP 200
        ``meta.rc == "error"``) advance to the next route. Transient failures
        (5xx, 429, timeouts, connection errors) propagate immediately.

        Args:
            site_name: The UniFi classic site name (for example ``default``).
            device_mac: The gateway MAC address.
            interface_name: Optional WAN interface name (for example ``eth8``)
                to run a targeted per-WAN speedtest.

        Returns:
            ``SpeedtestTriggerResult`` identifying the route that accepted the trigger.

        Raises:
            ValueError: If ``site_name``, ``device_mac``, or a provided
                ``interface_name`` is blank or contains invalid characters.
            UniFiUnsupportedError: If all targeted routes return permanent rejections
                (other than universal authentication failure or HTTP 401).
            UniFiAPIError: If a whole-gateway trigger returns ``meta.rc == "error"``.
            UniFiResponseError: On HTTP 4xx/5xx errors that do not trigger fallback.
            UniFiAuthenticationError: On authentication errors on whole-gateway calls,
                or when targeted routes fail with universal 401/403 or any HTTP 401.
            UniFiTimeoutError: If the request times out.
            UniFiConnectionError: If the connection fails.

        """
        cleaned_site = _validate_site_name(site_name)
        cleaned_mac = _validate_device_mac(device_mac)

        devmgr_path = self._client.build_legacy_api_path(cleaned_site, "/cmd/devmgr")
        if interface_name is None:
            await self._client._post(
                devmgr_path,
                json_data={"cmd": "speedtest", "mac": cleaned_mac},
            )
            return SpeedtestTriggerResult(
                route="devmgr",
                targeted=False,
                interface_name=None,
            )

        cleaned_iface = _validate_interface_name(interface_name)

        targeted_routes: tuple[tuple[SpeedtestTriggerRoute, str, dict[str, Any]], ...] = (
            (
                "devmgr_speedtest",
                self._client.build_legacy_api_path(cleaned_site, "/cmd/devmgr/speedtest"),
                {"cmd": "speedtest", "interface_name": cleaned_iface},
            ),
            (
                "devmgr_targeted",
                devmgr_path,
                {
                    "cmd": "speedtest",
                    "mac": cleaned_mac,
                    "interface_name": cleaned_iface,
                },
            ),
            (
                "v2_speedtest",
                self._client.build_legacy_v2_api_path(cleaned_site, ENDPOINT_SPEEDTEST),
                {"interface_name": cleaned_iface},
            ),
        )

        auth_error: UniFiAuthenticationError | None = None
        non_auth_error: UniFiResponseError | None = None
        last_error: UniFiAuthenticationError | UniFiResponseError | None = None
        for route_name, path, payload in targeted_routes:
            try:
                await self._client._post(
                    path,
                    json_data=payload,
                    expected_unsupported=True,
                )
            except (UniFiAuthenticationError, UniFiResponseError) as err:
                if _is_permanent_targeted_rejection(err):
                    last_error = err
                    if isinstance(err, UniFiAuthenticationError):
                        if auth_error is None or err.status_code == HTTPStatus.UNAUTHORIZED:
                            auth_error = err
                    else:
                        non_auth_error = err
                    continue
                raise
            return SpeedtestTriggerResult(
                route=route_name,
                targeted=True,
                interface_name=cleaned_iface,
            )

        if auth_error is not None and (
            non_auth_error is None or auth_error.status_code == HTTPStatus.UNAUTHORIZED
        ):
            raise auth_error

        msg = (
            f"Targeted speedtest for interface '{cleaned_iface}' is not supported "
            "by this UniFi console"
        )
        raise UniFiUnsupportedError(msg) from last_error
