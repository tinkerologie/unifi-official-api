"""ACL Rules endpoint for UniFi Network API."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ...validation import created_record, require_record, written_record
from ..models.acl import ACLAction, ACLRule, ACLRuleOrdering, ACLRuleType
from ._pagination import list_paginated

if TYPE_CHECKING:
    from ..client import UniFiNetworkClient


class ACLEndpoint:
    """Endpoint for managing ACL (Access Control List) rules."""

    def __init__(self, client: UniFiNetworkClient) -> None:
        """
        Initialize the ACL endpoint.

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
    ) -> list[ACLRule]:
        """
        List all ACL rules.

        Automatically paginates through all results when ``offset`` and
        ``limit`` are not explicitly provided.

        Args:
            site_id: The site ID.
            offset: Pagination offset (single-page fetch when set).
            limit: Maximum results, max 200 (single-page fetch when set).
            filter_str: Filter query string using API filter syntax.
                Example: "action.eq('BLOCK')" or "and(enabled.eq(true), type.eq('IPV4'))"

        Returns:
            List of ACL rules.

        Raises:
            UniFiResponseError: If an item in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/acl-rules")
        return await list_paginated(
            self._client,
            path,
            ACLRule,
            offset=offset,
            limit=limit,
            filter_str=filter_str,
            resource_name="ACL rule",
            max_limit=200,
        )

    async def get(self, site_id: str, rule_id: str) -> ACLRule:
        """
        Get a specific ACL rule.

        Args:
            site_id: The site ID.
            rule_id: The ACL rule ID.

        Returns:
            The ACL rule.

        Raises:
            UniFiNotFoundError: If the response holds no ACL rule.
            UniFiResponseError: If the ACL rule in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/acl-rules/{rule_id}")
        return require_record(
            await self._client._get(path), ACLRule, f"ACL rule {rule_id}", id_key=None
        )

    async def create(
        self,
        site_id: str,
        *,
        name: str,
        rule_type: ACLRuleType = ACLRuleType.IPV4,
        action: ACLAction = ACLAction.BLOCK,
        index: int = 0,
        enabled: bool = True,
        description: str | None = None,
        **kwargs: Any,
    ) -> ACLRule:
        """
        Create a new ACL rule.

        Args:
            site_id: The site ID.
            name: Rule name.
            rule_type: Rule type (IPV4 or MAC).
            action: Allow or block action.
            index: Priority index (lower = higher priority).
            enabled: Whether rule is active.
            description: Optional description.
            **kwargs: Additional parameters (sourceFilter, destinationFilter, etc).

        Returns:
            The created ACL rule.

        Raises:
            UniFiResponseError: If the console accepted the request but the response
                holds no valid ACL rule. The ACL rule may have been created.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/acl-rules")
        data: dict[str, Any] = {
            "type": rule_type.value,
            "name": name,
            "action": action.value,
            "index": index,
            "enabled": enabled,
        }
        if description:
            data["description"] = description
        data.update(kwargs)

        response = await self._client._post(path, json_data=data)
        return created_record(response, ACLRule, "ACL rule", id_key=None)

    async def update(
        self,
        site_id: str,
        rule_id: str,
        **kwargs: Any,
    ) -> ACLRule:
        """
        Update an ACL rule.

        Args:
            site_id: The site ID.
            rule_id: The ACL rule ID.
            **kwargs: Parameters to update.

        Returns:
            The updated ACL rule.

        Raises:
            UniFiNotFoundError: If the follow-up ``get()`` finds no ACL rule.
            UniFiResponseError: If the follow-up ``get()`` response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/acl-rules/{rule_id}")
        written = written_record(
            await self._client._put(path, json_data=kwargs), ACLRule, id_key=None
        )
        if written is not None:
            return written
        return await self.get(site_id, rule_id)

    async def delete(self, site_id: str, rule_id: str) -> bool:
        """
        Delete an ACL rule.

        Only user-defined rules can be deleted.

        Args:
            site_id: The site ID.
            rule_id: The ACL rule ID.

        Returns:
            True if successful.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/acl-rules/{rule_id}")
        await self._client._delete(path)
        return True

    async def get_ordering(self, site_id: str) -> ACLRuleOrdering:
        """
        Get user-defined ACL rule ordering.

        Args:
            site_id: The site ID.

        Returns:
            The ACL rule ordering.

        Raises:
            UniFiNotFoundError: If the response holds no ACL rule ordering.
            UniFiResponseError: If the ACL rule ordering in the response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/acl-rules/ordering")
        return require_record(
            await self._client._get(path), ACLRuleOrdering, "ACL rule ordering", id_key=None
        )

    async def update_ordering(
        self,
        site_id: str,
        *,
        ordered_rule_ids: list[str],
    ) -> ACLRuleOrdering:
        """
        Reorder user-defined ACL rules.

        Args:
            site_id: The site ID.
            ordered_rule_ids: List of ACL rule IDs in desired order.

        Returns:
            The updated ACL rule ordering.

        Raises:
            UniFiNotFoundError: If the follow-up ``get_ordering()`` finds no ACL rule ordering.
            UniFiResponseError: If the follow-up ``get_ordering()`` response fails validation.

        """
        path = self._client.build_api_path(f"/sites/{site_id}/acl-rules/ordering")
        data: dict[str, Any] = {
            "orderedAclRuleIds": ordered_rule_ids,
        }
        written = written_record(
            await self._client._put(path, json_data=data), ACLRuleOrdering, id_key=None
        )
        if written is not None:
            return written
        return await self.get_ordering(site_id)
