"""DNS Policies endpoint for UniFi Network API."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ...validation import created_record, require_record, written_record
from ..models.dns import DNSPolicy, DNSRecordType
from ._pagination import list_paginated

if TYPE_CHECKING:
    from ..client import UniFiNetworkClient


class DNSEndpoint:
    """
    Endpoint for managing DNS policies.

    DNS policies allow custom DNS record management on a UniFi site,
    including A, AAAA, CNAME, MX, TXT, SRV records, and domain forwarding.
    """

    def __init__(self, client: UniFiNetworkClient) -> None:
        """
        Initialize the DNS endpoint.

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
        filter_query: str | None = None,
    ) -> list[DNSPolicy]:
        """
        List all DNS policies.

        Automatically paginates through all results when ``offset`` and
        ``limit`` are not explicitly provided.

        Args:
            site_id: The site ID.
            offset: Pagination offset (single-page fetch when set).
            limit: Maximum results to return (single-page fetch when set).
            filter_query: Optional filter query string.

        Returns:
            List of DNS policies.

        Raises:
            UniFiResponseError: If an item in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/dns/policies")
        return await list_paginated(
            self._client,
            path,
            DNSPolicy,
            offset=offset,
            limit=limit,
            filter_str=filter_query,
            resource_name="DNS policy",
        )

    async def get(self, site_id: str, policy_id: str) -> DNSPolicy:
        """
        Get a specific DNS policy.

        Args:
            site_id: The site ID.
            policy_id: The DNS policy ID.

        Returns:
            The DNS policy.

        Raises:
            UniFiNotFoundError: If the response holds no DNS policy.
            UniFiResponseError: If the DNS policy in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/dns/policies/{policy_id}")
        return require_record(
            await self._client._get(path), DNSPolicy, f"DNS policy {policy_id}", id_key=None
        )

    async def create(
        self,
        site_id: str,
        *,
        record_type: str | DNSRecordType,
        enabled: bool = True,
        domain: str | None = None,
        ipv4_address: str | None = None,
        ttl_seconds: int | None = None,
        **kwargs: Any,
    ) -> DNSPolicy:
        """
        Create a new DNS policy.

        Args:
            site_id: The site ID.
            record_type: The DNS record type (A_RECORD, AAAA_RECORD, etc).
            enabled: Whether the policy is enabled.
            domain: The domain name.
            ipv4_address: The IPv4 address (for A records).
            ttl_seconds: Time to live in seconds.
            **kwargs: Additional parameters.

        Returns:
            The created DNS policy.

        Raises:
            UniFiResponseError: If the console accepted the request but the response
                holds no valid DNS policy. The DNS policy may have been created.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/dns/policies")
        type_value = record_type.value if isinstance(record_type, DNSRecordType) else record_type
        data: dict[str, Any] = {
            "type": type_value,
            "enabled": enabled,
        }
        if domain is not None:
            data["domain"] = domain
        if ipv4_address is not None:
            data["ipv4Address"] = ipv4_address
        if ttl_seconds is not None:
            data["ttlSeconds"] = ttl_seconds
        data.update(kwargs)

        response = await self._client._post(path, json_data=data)
        return created_record(response, DNSPolicy, "DNS policy", id_key=None)

    async def update(
        self,
        site_id: str,
        policy_id: str,
        *,
        record_type: str | DNSRecordType | None = None,
        enabled: bool | None = None,
        domain: str | None = None,
        ipv4_address: str | None = None,
        ttl_seconds: int | None = None,
        **kwargs: Any,
    ) -> DNSPolicy:
        """
        Update a DNS policy.

        Args:
            site_id: The site ID.
            policy_id: The DNS policy ID.
            record_type: The DNS record type.
            enabled: Whether the policy is enabled.
            domain: The domain name.
            ipv4_address: The IPv4 address.
            ttl_seconds: Time to live in seconds.
            **kwargs: Additional parameters.

        Returns:
            The updated DNS policy.

        Raises:
            UniFiNotFoundError: If the follow-up ``get()`` finds no DNS policy.
            UniFiResponseError: If the follow-up ``get()`` response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/dns/policies/{policy_id}")
        data: dict[str, Any] = {}
        if record_type is not None:
            data["type"] = (
                record_type.value if isinstance(record_type, DNSRecordType) else record_type
            )
        if enabled is not None:
            data["enabled"] = enabled
        if domain is not None:
            data["domain"] = domain
        if ipv4_address is not None:
            data["ipv4Address"] = ipv4_address
        if ttl_seconds is not None:
            data["ttlSeconds"] = ttl_seconds
        data.update(kwargs)

        written = written_record(
            await self._client._put(path, json_data=data), DNSPolicy, id_key=None
        )
        if written is not None:
            return written
        return await self.get(site_id, policy_id)

    async def delete(self, site_id: str, policy_id: str) -> bool:
        """
        Delete a DNS policy.

        Args:
            site_id: The site ID.
            policy_id: The DNS policy ID.

        Returns:
            True if successful.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/dns/policies/{policy_id}")
        await self._client._delete(path)
        return True
