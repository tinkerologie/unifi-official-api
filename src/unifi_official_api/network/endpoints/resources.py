"""Supporting resources endpoint for UniFi Network API."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..models.resources import (
    DeviceTag,
    RADIUSProfile,
    VPNServer,
    VPNTunnel,
    WANInterface,
)
from ._pagination import list_paginated

if TYPE_CHECKING:
    from ..client import UniFiNetworkClient


class ResourcesEndpoint:
    """Endpoint for accessing supporting network resources."""

    def __init__(self, client: UniFiNetworkClient) -> None:
        """
        Initialize the resources endpoint.

        Args:
            client: The UniFi Network client.

        """
        self._client = client

    # WAN Interfaces

    async def get_wan_interfaces(
        self,
        site_id: str,
        *,
        offset: int | None = None,
        limit: int | None = None,
        filter_str: str | None = None,  # noqa: ARG002 - retained for compatibility
    ) -> list[WANInterface]:
        """
        List all WAN interfaces.

        Automatically paginates through all results when ``offset`` and
        ``limit`` are not explicitly provided.

        Args:
            site_id: The site ID.
            offset: Pagination offset (single-page fetch when set).
            limit: Maximum results (single-page fetch when set).
            filter_str: Unsupported by getWansOverviewPage; ignored.

        Returns:
            List of WAN interfaces.

        Raises:
            UniFiResponseError: If an item in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/wans")
        return await list_paginated(
            self._client,
            path,
            WANInterface,
            offset=offset,
            limit=limit,
            filter_str=None,
            resource_name="WAN interface",
        )

    # VPN Tunnels

    async def get_vpn_tunnels(
        self,
        site_id: str,
        *,
        offset: int | None = None,
        limit: int | None = None,
        filter_str: str | None = None,
    ) -> list[VPNTunnel]:
        """
        List all site-to-site VPN tunnels.

        Automatically paginates through all results when ``offset`` and
        ``limit`` are not explicitly provided.

        Args:
            site_id: The site ID.
            offset: Pagination offset (single-page fetch when set).
            limit: Maximum results (single-page fetch when set).
            filter_str: Filter query string using API filter syntax.

        Returns:
            List of VPN tunnels.

        Raises:
            UniFiResponseError: If an item in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/vpn/site-to-site-tunnels")
        return await list_paginated(
            self._client,
            path,
            VPNTunnel,
            offset=offset,
            limit=limit,
            filter_str=filter_str,
            resource_name="VPN tunnel",
        )

    # VPN Servers

    async def get_vpn_servers(
        self,
        site_id: str,
        *,
        offset: int | None = None,
        limit: int | None = None,
        filter_str: str | None = None,
    ) -> list[VPNServer]:
        """
        List all VPN servers.

        Automatically paginates through all results when ``offset`` and
        ``limit`` are not explicitly provided.

        Args:
            site_id: The site ID.
            offset: Pagination offset (single-page fetch when set).
            limit: Maximum results (single-page fetch when set).
            filter_str: Filter query string using API filter syntax.

        Returns:
            List of VPN servers.

        Raises:
            UniFiResponseError: If an item in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/vpn/servers")
        return await list_paginated(
            self._client,
            path,
            VPNServer,
            offset=offset,
            limit=limit,
            filter_str=filter_str,
            resource_name="VPN server",
        )

    # RADIUS Profiles

    async def get_radius_profiles(
        self,
        site_id: str,
        *,
        offset: int | None = None,
        limit: int | None = None,
        filter_str: str | None = None,
    ) -> list[RADIUSProfile]:
        """
        List all RADIUS profiles.

        Automatically paginates through all results when ``offset`` and
        ``limit`` are not explicitly provided.

        Args:
            site_id: The site ID.
            offset: Pagination offset (single-page fetch when set).
            limit: Maximum results (single-page fetch when set).
            filter_str: Filter query string using API filter syntax.

        Returns:
            List of RADIUS profiles.

        Raises:
            UniFiResponseError: If an item in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/radius/profiles")
        return await list_paginated(
            self._client,
            path,
            RADIUSProfile,
            offset=offset,
            limit=limit,
            filter_str=filter_str,
            resource_name="RADIUS profile",
        )

    # Device Tags

    async def get_device_tags(
        self,
        site_id: str,
        *,
        offset: int | None = None,
        limit: int | None = None,
        filter_str: str | None = None,
    ) -> list[DeviceTag]:
        """
        List all device tags.

        Automatically paginates through all results when ``offset`` and
        ``limit`` are not explicitly provided.

        Args:
            site_id: The site ID.
            offset: Pagination offset (single-page fetch when set).
            limit: Maximum results (single-page fetch when set).
            filter_str: Filter query string using API filter syntax.

        Returns:
            List of device tags.

        Raises:
            UniFiResponseError: If an item in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/device-tags")
        return await list_paginated(
            self._client,
            path,
            DeviceTag,
            offset=offset,
            limit=limit,
            filter_str=filter_str,
            resource_name="Device tag",
        )
