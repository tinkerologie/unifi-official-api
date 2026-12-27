"""Traffic Matching endpoint for UniFi Network API."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ...validation import created_record, require_record, written_record
from ..models.traffic import (
    Country,
    DPIApplication,
    DPICategory,
    TrafficMatchingList,
    TrafficMatchingType,
)
from ._pagination import list_paginated

if TYPE_CHECKING:
    from ..client import UniFiNetworkClient


_MAX_PORT_NUMBER = 65535


class TrafficEndpoint:
    """Endpoint for managing traffic matching lists and DPI resources."""

    def __init__(self, client: UniFiNetworkClient) -> None:
        """
        Initialize the traffic endpoint.

        Args:
            client: The UniFi Network client.

        """
        self._client = client

    # Traffic Matching Lists

    async def get_all_lists(
        self,
        site_id: str,
        *,
        offset: int | None = None,
        limit: int | None = None,
        filter_str: str | None = None,
    ) -> list[TrafficMatchingList]:
        """
        List all traffic matching lists.

        Automatically paginates through all results when ``offset`` and
        ``limit`` are not explicitly provided.

        Args:
            site_id: The site ID.
            offset: Pagination offset (single-page fetch when set).
            limit: Maximum results, max 200 (single-page fetch when set).
            filter_str: Filter query string using API filter syntax.
                Example: "type.eq('IP_ADDRESS')" or "name.like('block*')"

        Returns:
            List of traffic matching lists.

        Raises:
            UniFiResponseError: If an item in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/traffic-matching-lists")
        return await list_paginated(
            self._client,
            path,
            TrafficMatchingList,
            offset=offset,
            limit=limit,
            filter_str=filter_str,
            resource_name="Traffic matching list",
            max_limit=200,
        )

    async def get_list(self, site_id: str, list_id: str) -> TrafficMatchingList:
        """
        Get a specific traffic matching list.

        Args:
            site_id: The site ID.
            list_id: The list ID.

        Returns:
            The traffic matching list.

        Raises:
            UniFiNotFoundError: If the response holds no traffic matching list.
            UniFiResponseError: If the list in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/traffic-matching-lists/{list_id}")
        return require_record(
            await self._client._get(path),
            TrafficMatchingList,
            f"Traffic matching list {list_id}",
            id_key=None,
        )

    async def create_list(
        self,
        site_id: str,
        *,
        name: str,
        list_type: TrafficMatchingType,
        entries: list[str] | None = None,
        items: list[dict[str, Any]] | None = None,
        description: str | None = None,
    ) -> TrafficMatchingList:
        """
        Create a new traffic matching list.

        Args:
            site_id: The site ID.
            name: List name.
            list_type: List type.
            entries: Single integer port strings for PORTS lists only (1-65535).
            items: Pre-built spec items, mutually exclusive with entries.
            description: Unsupported legacy argument; the schema has no description.

        Returns:
            The created traffic matching list.

        Raises:
            ValueError: If the description, entries or items are invalid; no request is made.
            UniFiResponseError: If the console accepted the request but the response
                holds no valid list. The list may have been created.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/traffic-matching-lists")
        if description is not None:
            msg = "description is unsupported for traffic matching lists"
            raise ValueError(msg)
        if entries is not None and items is not None:
            msg = "Supply either entries or items, not both"
            raise ValueError(msg)
        if entries is not None:
            if list_type != TrafficMatchingType.PORTS:
                msg = "Use items for non-PORTS traffic matching lists"
                raise ValueError(msg)
            items = []
            for entry in entries:
                if not entry.isascii() or not entry.isdecimal():
                    msg = "Use items for port ranges or non-integer entries"
                    raise ValueError(msg)
                port = int(entry)
                if not 1 <= port <= _MAX_PORT_NUMBER:
                    msg = "Use items with port numbers in the range 1-65535"
                    raise ValueError(msg)
                items.append({"type": "PORT_NUMBER", "value": port})
        if not items:
            msg = "items must contain at least one item"
            raise ValueError(msg)
        data: dict[str, Any] = {
            "name": name,
            "type": list_type.value,
            "items": items,
        }

        response = await self._client._post(path, json_data=data)
        return created_record(response, TrafficMatchingList, "Traffic matching list", id_key=None)

    async def update_list(
        self,
        site_id: str,
        list_id: str,
        **kwargs: Any,
    ) -> TrafficMatchingList:
        """
        Update a traffic matching list.

        Args:
            site_id: The site ID.
            list_id: The list ID.
            **kwargs: Parameters to update.

        Returns:
            The updated traffic matching list.

        Raises:
            UniFiNotFoundError: If the follow-up ``get_list()`` finds no traffic matching list.
            UniFiResponseError: If the follow-up ``get_list()`` response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/traffic-matching-lists/{list_id}")
        written = written_record(
            await self._client._put(path, json_data=kwargs), TrafficMatchingList, id_key=None
        )
        if written is not None:
            return written
        return await self.get_list(site_id, list_id)

    async def delete_list(self, site_id: str, list_id: str) -> bool:
        """
        Delete a traffic matching list.

        Args:
            site_id: The site ID.
            list_id: The list ID.

        Returns:
            True if successful.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/traffic-matching-lists/{list_id}")
        await self._client._delete(path)
        return True

    # DPI Resources

    async def get_dpi_categories(
        self,
        *,
        offset: int | None = None,
        limit: int | None = None,
        filter_str: str | None = None,
    ) -> list[DPICategory]:
        """
        List all DPI categories.

        Automatically paginates through all results when ``offset`` and
        ``limit`` are not explicitly provided.

        Args:
            offset: Pagination offset (single-page fetch when set).
            limit: Maximum results, max 200 (single-page fetch when set).
            filter_str: Filter query string using API filter syntax.

        Returns:
            List of DPI categories.

        Raises:
            UniFiResponseError: If an item in the response fails validation.

        """
        path = self._client.build_api_path("/dpi/categories")
        return await list_paginated(
            self._client,
            path,
            DPICategory,
            offset=offset,
            limit=limit,
            filter_str=filter_str,
            resource_name="DPI category",
            max_limit=200,
        )

    async def get_dpi_applications(
        self,
        *,
        offset: int | None = None,
        limit: int | None = None,
        filter_str: str | None = None,
    ) -> list[DPIApplication]:
        """
        List all DPI applications.

        Automatically paginates through all results when ``offset`` and
        ``limit`` are not explicitly provided.

        Args:
            offset: Pagination offset (single-page fetch when set).
            limit: Maximum results, max 200 (single-page fetch when set).
            filter_str: Filter query string using API filter syntax.

        Returns:
            List of DPI applications.

        Raises:
            UniFiResponseError: If an item in the response fails validation.

        """
        path = self._client.build_api_path("/dpi/applications")
        return await list_paginated(
            self._client,
            path,
            DPIApplication,
            offset=offset,
            limit=limit,
            filter_str=filter_str,
            resource_name="DPI application",
            max_limit=200,
        )

    async def get_countries(
        self,
        *,
        offset: int | None = None,
        limit: int | None = None,
        filter_str: str | None = None,
    ) -> list[Country]:
        """
        List all countries/regions.

        Automatically paginates through all results when ``offset`` and
        ``limit`` are not explicitly provided.

        Args:
            offset: Pagination offset (single-page fetch when set).
            limit: Maximum results, max 200 (single-page fetch when set).
            filter_str: Filter query string using API filter syntax.

        Returns:
            List of countries.

        Raises:
            UniFiResponseError: If an item in the response fails validation.

        """
        path = self._client.build_api_path("/countries")
        return await list_paginated(
            self._client,
            path,
            Country,
            offset=offset,
            limit=limit,
            filter_str=filter_str,
            resource_name="Country",
            max_limit=200,
        )
