"""Networks endpoint for UniFi Network API."""

from __future__ import annotations

import re
from collections.abc import Iterable
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

from ...const import ENDPOINT_NETWORKCONF
from ...exceptions import (
    UniFiAPIError,
    UniFiNetworkReferencesUnavailableError,
    UniFiResponseError,
)
from ...validation import created_record, parse_records, require_record, written_record
from ..models import LegacyNetworkConfigBundle, LegacyWanConfig, Network
from ..models.network import project_legacy_wan_fields
from ._pagination import list_paginated
from .vpn_clients import (
    allowlist_vpn_client_fields,
    project_site_to_site_vpns,
    project_vpn_clients,
)

if TYPE_CHECKING:
    from ..client import UniFiNetworkClient


_NON_WAN_PURPOSES: frozenset[str] = frozenset(
    {
        "corporate",
        "guest",
        "vlan-only",
        "remote-user-vpn",
        "site-vpn",
        "vpn-client",
    }
)
_API_ERROR_CODE_RE = re.compile(r"api\.err\.[A-Za-z0-9_.]+")


def _is_legacy_wan_record(item: dict[str, Any]) -> bool:
    """Return True when a classic networkconf record represents a WAN network."""
    purpose = item.get("purpose")
    if isinstance(purpose, str):
        purpose_norm = purpose.strip().lower()
        if purpose_norm.startswith("wan"):
            return True
        if purpose_norm in _NON_WAN_PURPOSES:
            return False
    wan_group = item.get("wan_networkgroup")
    return isinstance(wan_group, str) and wan_group.strip().lower().startswith("wan")


def project_legacy_wan_configs(items: Iterable[dict[str, Any]]) -> list[LegacyWanConfig]:
    """
    Validate the WAN records of a ``rest/networkconf`` read.

    Filters to WAN records and projects only allowlisted non-secret fields
    into ``LegacyWanConfig``, so PPPoE passwords, VPN keys and RADIUS secrets
    never enter validation.

    Raises:
        UniFiResponseError: If a WAN record fails validation.

    """
    projected = [project_legacy_wan_fields(item) for item in items if _is_legacy_wan_record(item)]
    return parse_records(LegacyWanConfig, projected, "Legacy WAN config")


class NetworksEndpoint:
    """Endpoint for managing network configurations."""

    def __init__(self, client: UniFiNetworkClient) -> None:
        """
        Initialize the networks endpoint.

        Args:
            client: The UniFi Network client.

        """
        self._client = client

    async def get_all(
        self,
        site_id: str,
        *,
        offset: int | None = None,
        limit: int | None = None,
        filter_str: str | None = None,
    ) -> list[Network]:
        """
        List all networks.

        Automatically paginates through all results when ``offset`` and
        ``limit`` are not explicitly provided.

        Args:
            site_id: The site ID.
            offset: Number of networks to skip (single-page fetch when set).
            limit: Maximum number of networks to return (single-page fetch when set).
            filter_str: Filter string for network properties.

        Returns:
            List of networks.

        Raises:
            UniFiResponseError: If an item in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/networks")
        return await list_paginated(
            self._client,
            path,
            Network,
            offset=offset,
            limit=limit,
            filter_str=filter_str,
            resource_name="Network",
        )

    async def get(self, site_id: str, network_id: str) -> Network:
        """
        Get a specific network.

        Args:
            site_id: The site ID.
            network_id: The network ID.

        Returns:
            The network.

        Raises:
            UniFiNotFoundError: If the response holds no network.
            UniFiResponseError: If the network in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/networks/{network_id}")
        return require_record(
            await self._client._get(path), Network, f"Network {network_id}", id_key=None
        )

    async def create(
        self,
        site_id: str,
        *,
        name: str,
        vlan_id: int | None = None,
        subnet: str | None = None,
        dhcp_enabled: bool | None = None,
        **kwargs: Any,
    ) -> Network:
        """
        Create a new network.

        Args:
            site_id: The site ID.
            name: Network name.
            vlan_id: VLAN ID.
            subnet: Unsupported legacy argument; use ipv4Configuration instead.
            dhcp_enabled: Unsupported legacy argument; use ipv4Configuration.
            **kwargs: Spec fields. Required: name, vlanId, management and enabled.
                GATEWAY also requires ipv4Configuration, cellularBackupEnabled,
                internetAccessEnabled and isolationEnabled.

        Returns:
            The created network.

        Raises:
            ValueError: If ``subnet`` or ``dhcp_enabled`` is given; no request is made.
            UniFiResponseError: If the console accepted the request but the response
                holds no valid network. The network may have been created.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/networks")
        if subnet is not None or dhcp_enabled is not None:
            msg = (
                "subnet and dhcp_enabled are unsupported; use ipv4Configuration "
                "and management-specific fields: management, enabled, "
                "cellularBackupEnabled, internetAccessEnabled and isolationEnabled"
            )
            raise ValueError(msg)
        data: dict[str, Any] = {"name": name}
        if vlan_id is not None:
            data["vlanId"] = vlan_id
        data.update(kwargs)

        response = await self._client._post(path, json_data=data)
        return created_record(response, Network, "Network", id_key=None)

    async def update(
        self,
        site_id: str,
        network_id: str,
        **kwargs: Any,
    ) -> Network:
        """
        Update a network via full object replacement (PUT).

        The OpenAPI spec requires `name`, `management`, `vlanId`, and
        `enabled`. Keys in kwargs must match the API's camelCase names. Callers
        should read the existing network first and send the complete object.

        Args:
            site_id: The site ID.
            network_id: The network ID.
            **kwargs: Complete network parameters for replacement (camelCase).

        Returns:
            The updated network.

        Raises:
            UniFiNotFoundError: If the follow-up ``get()`` finds no network.
            UniFiResponseError: If the follow-up ``get()`` response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/networks/{network_id}")
        written = written_record(
            await self._client._put(path, json_data=kwargs), Network, id_key=None
        )
        if written is not None:
            return written
        return await self.get(site_id, network_id)

    async def delete(self, site_id: str, network_id: str) -> bool:
        """
        Delete a network.

        Args:
            site_id: The site ID.
            network_id: The network ID.

        Returns:
            True if successful.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/networks/{network_id}")
        await self._client._delete(path)
        return True

    async def get_references(self, site_id: str, network_id: str) -> dict[str, Any]:
        """
        Get references to a network.

        Returns information about what resources reference this network,
        such as WiFi broadcasts, firewall rules, or other configurations
        that use this network.

        Args:
            site_id: The site ID.
            network_id: The network ID.

        Returns:
            Dictionary containing references to this network.

        Raises:
            UniFiNetworkReferencesUnavailableError: If the console fails to
                build the reference list (HTTP 500). UniFi Network 11.1.61 does
                this for some networks with ``api.unexpected-error``; it is a
                console-side failure that repeating the request does not fix.
                It is a ``UniFiResponseError``, so existing handlers still
                catch it.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/networks/{network_id}/references")
        try:
            response = await self._client._get(path)
        except UniFiResponseError as err:
            if err.status_code != HTTPStatus.INTERNAL_SERVER_ERROR:
                raise
            code = err.api_error_code or "no error code"
            msg = f"Console could not list this network's references (status 500, {code})"
            raise UniFiNetworkReferencesUnavailableError(
                msg,
                status_code=err.status_code,
                response_body=err.response_body,
                api_error_code=err.api_error_code,
            ) from err

        if isinstance(response, dict):
            data = response.get("data", response)
            if isinstance(data, dict):
                return data
        return {}

    async def get_legacy_all(self, site_name: str) -> list[dict[str, Any]]:
        """
        List a site's networks from the classic API (``rest/networkconf``).

        Only the fields needed to work out a network's address range are kept,
        so the VPN keys and secrets classic network records can carry never
        leave this method.

        Args:
            site_name: The classic site name (for example ``default``).

        Returns:
            Dicts with ``id``, ``purpose``, ``enabled`` and ``ip_subnet``.

        """
        path = self._client.build_legacy_api_path(site_name, ENDPOINT_NETWORKCONF)
        response = await self._client._get(path)
        data = response.get("data") if isinstance(response, dict) else None
        if not isinstance(data, list):
            return []
        return [
            {
                "id": item.get("_id") or item.get("id"),
                "purpose": item.get("purpose"),
                "enabled": item.get("enabled") is not False,
                "ip_subnet": item.get("ip_subnet"),
            }
            for item in data
            if isinstance(item, dict)
        ]

    @staticmethod
    def _extract_legacy_wan_items(response: Any) -> list[dict[str, Any]]:
        """Extract raw networkconf dicts or raise on malformed/error payloads."""
        if response is None:
            return []

        raw_items: Any
        if isinstance(response, list):
            raw_items = response
        elif isinstance(response, dict):
            meta = response.get("meta")
            if isinstance(meta, dict):
                rc = meta.get("rc")
                if isinstance(rc, str) and rc.lower() == "error":
                    raw_msg = meta.get("msg")
                    cleaned_msg = raw_msg.strip() if isinstance(raw_msg, str) else ""
                    meta_msg = cleaned_msg if _API_ERROR_CODE_RE.fullmatch(cleaned_msg) else None
                    message = meta_msg or "UniFi Classic API returned an error"
                    raise UniFiAPIError(
                        message,
                        status_code=200,
                        api_error_code=meta_msg,
                    )
            if "data" not in response:
                return []
            raw_items = response["data"]
            if raw_items is None:
                return []
        else:
            msg = "Legacy network configuration response payload is malformed"
            raise UniFiResponseError(msg, status_code=200)

        if not isinstance(raw_items, list) or not all(isinstance(item, dict) for item in raw_items):
            msg = "Legacy network configuration response payload is malformed"
            raise UniFiResponseError(msg, status_code=200)

        return raw_items

    async def get_legacy_wan_configs(self, site_name: str) -> list[LegacyWanConfig]:
        """
        List a site's WAN configurations from the classic API (``rest/networkconf``).

        Queries ``GET .../api/s/{site_name}/rest/networkconf`` via
        ``build_legacy_api_path`` (supporting both local and remote routing),
        filters to WAN records (``purpose`` starting with ``"wan"``, or when
        ``purpose`` is absent/empty/unknown a ``wan_networkgroup`` starting with
        ``"WAN"``, case-insensitive; known non-WAN purposes are always excluded),
        and projects only allowlisted non-secret fields into ``LegacyWanConfig``.

        Args:
            site_name: The classic site name (for example ``default``).

        Returns:
            List of validated ``LegacyWanConfig`` models for WAN networks only.

        Raises:
            ValueError: If ``site_name`` is empty.
            UniFiAPIError: If the controller returns HTTP 200 with ``meta.rc == "error"``.
            UniFiResponseError: If the controller returns a malformed, non-list,
                or non-dict response, an invalid WAN record, or an HTTP error.
            UniFiAuthenticationError: If authentication fails.
            UniFiNotFoundError: If the endpoint returns HTTP 404.
            UniFiRateLimitError: If rate limited.
            UniFiTimeoutError: If the request times out.
            UniFiConnectionError: If the connection fails.

        """
        path = self._client.build_legacy_api_path(site_name, ENDPOINT_NETWORKCONF)
        response = await self._client._get(path, log_body=False)
        items = self._extract_legacy_wan_items(response)
        return project_legacy_wan_configs(items)

    async def get_legacy_network_config_bundle(self, site_name: str) -> LegacyNetworkConfigBundle:
        """
        Read ``rest/networkconf`` once and return its VPN and WAN views.

        Makes a single ``GET .../api/s/{site_name}/rest/networkconf`` (with
        ``log_body=False``) instead of the three that ``list_vpn_clients()``,
        ``list_site_to_site_vpns()`` and ``get_legacy_wan_configs()`` make. The
        views are built by the same projection helpers those methods use, with
        two differences from the VPN methods:

        - ``vpn_clients`` hold only the fields ``VpnClient`` declares.
          ``list_vpn_clients()`` also keeps the raw extra fields, which can
          include passwords and private keys.
        - The envelope is checked as strictly as in ``get_legacy_wan_configs()``.
          ``data`` that is neither null nor a list of objects raises, and null
          or missing ``data`` is empty. The VPN methods accept a single record
          in either place and ignore list items that are not objects.

        An invalid WAN record fails only the WAN view, as it does for
        ``get_legacy_wan_configs()`` alone: ``wan_configs`` is then ``None``,
        ``wan_error`` holds the sanitized error and the VPN views are still
        filled.

        Args:
            site_name: The classic site name (for example ``default``).

        Returns:
            The VPN clients, site-to-site VPNs and WAN configurations.

        Raises:
            UniFiAPIError: If the controller returns HTTP 200 with ``meta.rc == "error"``.
            UniFiResponseError: If the controller returns a malformed payload
                or an HTTP error.
            UniFiAuthenticationError: If authentication fails.
            UniFiNotFoundError: If the endpoint returns HTTP 404.
            UniFiRateLimitError: If rate limited.
            UniFiTimeoutError: If the request times out.
            UniFiConnectionError: If the connection fails.

        """
        path = self._client.build_legacy_api_path(site_name, ENDPOINT_NETWORKCONF)
        response = await self._client._get(path, log_body=False)
        items = self._extract_legacy_wan_items(response)
        vpn_clients = project_vpn_clients(allowlist_vpn_client_fields(item) for item in items)
        site_to_site_vpns = project_site_to_site_vpns(items)
        try:
            wan_configs: list[LegacyWanConfig] | None = project_legacy_wan_configs(items)
        except UniFiResponseError as err:
            # Drop the traceback: its frames hold the raw records.
            return LegacyNetworkConfigBundle(
                vpn_clients=vpn_clients,
                site_to_site_vpns=site_to_site_vpns,
                wan_configs=None,
                wan_error=err.with_traceback(None),
            )
        return LegacyNetworkConfigBundle(
            vpn_clients=vpn_clients,
            site_to_site_vpns=site_to_site_vpns,
            wan_configs=wan_configs,
        )
