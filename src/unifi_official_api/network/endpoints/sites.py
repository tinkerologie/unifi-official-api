"""Sites endpoint for UniFi Network API."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from ...validation import sanitized_validation_fields
from ..models import Site
from ._pagination import list_paginated

if TYPE_CHECKING:
    from ..client import UniFiNetworkClient

_LOGGER = logging.getLogger(__name__)


def _parse_site_page(items: list[Any]) -> list[Site]:
    """Parse one page of sites, skipping malformed records without logging values."""
    sites: list[Site] = []
    for item in items:
        try:
            sites.append(Site.model_validate(item))
        except ValidationError as err:
            _LOGGER.warning(
                "Skipping site that failed to parse (%s)",
                sanitized_validation_fields(err, model=Site),
            )
    return sites


class SitesEndpoint:
    """Endpoint for managing UniFi sites."""

    def __init__(self, client: UniFiNetworkClient) -> None:
        """
        Initialize the sites endpoint.

        Args:
            client: The UniFi Network client.

        """
        self._client = client

    async def get_all(
        self,
        *,
        offset: int | None = None,
        limit: int | None = None,
        filter_str: str | None = None,
        expected_unsupported: bool = False,
    ) -> list[Site]:
        """
        List all sites.

        Automatically paginates through all results when ``offset`` and
        ``limit`` are not explicitly provided.

        Args:
            offset: Number of sites to skip (single-page fetch when set).
            limit: Maximum number of sites to return (single-page fetch when set).
            filter_str: Filter string for site properties.
            expected_unsupported: Whether a non-JSON 2xx response is an
                expected unsupported-endpoint signal - a console without the
                Network application. Only lowers the log level of an
                unredirected response; the call still raises.

        Returns:
            List of sites.

        """
        path = self._client.build_api_path("/sites")
        return await list_paginated(
            self._client,
            path,
            Site,
            offset=offset,
            limit=limit,
            filter_str=filter_str,
            parse_page=_parse_site_page,
            expected_unsupported=expected_unsupported,
        )

    async def get_legacy_all(self) -> list[dict[str, Any]]:
        """
        List all sites from the legacy Network API.

        Returns:
            Raw legacy site dictionaries from ``/self/sites``.

        """
        path = self._client.build_legacy_global_api_path("/self/sites")
        response = await self._client._get(path)

        if response is None:
            return []

        data = response.get("data", response) if isinstance(response, dict) else response
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        if isinstance(data, dict):
            return [data]
        return []
