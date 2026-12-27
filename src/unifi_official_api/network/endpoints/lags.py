"""Switching LAG and MC-LAG endpoints for UniFi Network API."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...validation import require_record
from ..models.lag import LAG, McLagDomain
from ._pagination import list_paginated

if TYPE_CHECKING:
    from ..client import UniFiNetworkClient


class LagsEndpoint:
    """
    Endpoint for read-only access to switching LAGs and MC-LAG domains.

    Covers UniFi Network 10.4.57 ``/switching/lags`` and
    ``/switching/mc-lag-domains`` resources.
    """

    def __init__(self, client: UniFiNetworkClient) -> None:
        """
        Initialize the LAGs endpoint.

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
    ) -> list[LAG]:
        """
        List all link aggregation groups for a site.

        Automatically paginates through all results when ``offset``/``limit``
        are not explicitly provided.

        Args:
            site_id: The site ID.
            offset: Pagination offset (single-page fetch when set).
            limit: Maximum results (single-page fetch when set).
            filter_str: Optional filter query string.

        Returns:
            List of LAGs.

        Raises:
            UniFiResponseError: If an item in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/switching/lags")
        return await list_paginated(
            self._client,
            path,
            LAG,
            offset=offset,
            limit=limit,
            filter_str=filter_str,
        )

    async def get(self, site_id: str, lag_id: str) -> LAG:
        """
        Get a specific link aggregation group.

        Args:
            site_id: The site ID.
            lag_id: The LAG ID.

        Returns:
            The LAG.

        Raises:
            UniFiNotFoundError: If the response holds no LAG.
            UniFiResponseError: If the LAG in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/switching/lags/{lag_id}")
        return require_record(await self._client._get(path), LAG, f"LAG {lag_id}", id_key=None)

    async def get_mc_lag_domains(
        self,
        site_id: str,
        *,
        offset: int | None = None,
        limit: int | None = None,
        filter_str: str | None = None,
    ) -> list[McLagDomain]:
        """
        List all multi-chassis LAG domains for a site.

        Args:
            site_id: The site ID.
            offset: Pagination offset (single-page fetch when set).
            limit: Maximum results (single-page fetch when set).
            filter_str: Optional filter query string.

        Returns:
            List of MC-LAG domains.

        Raises:
            UniFiResponseError: If an item in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/switching/mc-lag-domains")
        return await list_paginated(
            self._client,
            path,
            McLagDomain,
            offset=offset,
            limit=limit,
            filter_str=filter_str,
        )

    async def get_mc_lag_domain(self, site_id: str, mc_lag_domain_id: str) -> McLagDomain:
        """
        Get a specific multi-chassis LAG domain.

        Args:
            site_id: The site ID.
            mc_lag_domain_id: The MC-LAG domain ID.

        Returns:
            The MC-LAG domain.

        Raises:
            UniFiNotFoundError: If the response holds no MC-LAG domain.
            UniFiResponseError: If the MC-LAG domain in the response fails validation.

        """
        path = self._client.build_api_path(
            f"/sites/{site_id}/switching/mc-lag-domains/{mc_lag_domain_id}"
        )
        return require_record(
            await self._client._get(path),
            McLagDomain,
            f"MC-LAG domain {mc_lag_domain_id}",
            id_key=None,
        )
