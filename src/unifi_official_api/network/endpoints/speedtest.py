"""Gateway speedtest endpoint for UniFi Network API."""

from __future__ import annotations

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
            ValueError: If ``site_name`` is blank.
            UniFiNotFoundError: If the controller returns HTTP 404.
            UniFiAPIError: If the controller returns HTTP 200 with ``meta.rc == "error"``.
            UniFiResponseError: If the controller returns HTTP 405, 5xx, or a malformed payload.
            UniFiAuthenticationError: If authentication fails.
            UniFiTimeoutError: If the request times out.
            UniFiConnectionError: If the connection fails.

        """
        cleaned_site = site_name.strip() if isinstance(site_name, str) else ""
        if not cleaned_site:
            msg = "site_name is required"
            raise ValueError(msg)

        path = self._client.build_legacy_v2_api_path(cleaned_site, ENDPOINT_SPEEDTEST)
        response = await self._client._get(path, expected_unsupported=True)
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
        1. ``POST /cmd/devmgr/speedtest`` with ``{"interface_name": interface_name}``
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
                ``interface_name`` is blank.
            UniFiUnsupportedError: If all targeted routes return permanent rejections.
            UniFiAPIError: If a whole-gateway trigger returns ``meta.rc == "error"``.
            UniFiResponseError: On HTTP 4xx/5xx errors that do not trigger fallback.
            UniFiAuthenticationError: On authentication errors on whole-gateway calls.
            UniFiTimeoutError: If the request times out.
            UniFiConnectionError: If the connection fails.

        """
        cleaned_site = site_name.strip() if isinstance(site_name, str) else ""
        if not cleaned_site:
            msg = "site_name is required"
            raise ValueError(msg)

        cleaned_mac = device_mac.strip() if isinstance(device_mac, str) else ""
        if not cleaned_mac:
            msg = "device_mac is required"
            raise ValueError(msg)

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

        cleaned_iface = interface_name.strip() if isinstance(interface_name, str) else ""
        if not cleaned_iface:
            msg = "interface_name must be a non-empty string when provided"
            raise ValueError(msg)

        targeted_routes: tuple[tuple[SpeedtestTriggerRoute, str, dict[str, Any]], ...] = (
            (
                "devmgr_speedtest",
                self._client.build_legacy_api_path(cleaned_site, "/cmd/devmgr/speedtest"),
                {"interface_name": cleaned_iface},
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

        last_error: Exception | None = None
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
                    continue
                raise
            return SpeedtestTriggerResult(
                route=route_name,
                targeted=True,
                interface_name=cleaned_iface,
            )

        msg = (
            f"Targeted speedtest for interface '{cleaned_iface}' is not supported "
            "by this UniFi console"
        )
        raise UniFiUnsupportedError(msg) from last_error
