"""Hotspot guests endpoint for UniFi Network API (Network 11.1.61)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

from ...exceptions import UniFiValidationError
from ...validation import created_record, parse_record, require_record
from ..models.hotspot_guest import (
    HotspotGuest,
    HotspotGuestPersonalWifiPassword,
    HotspotGuestUnauthorizationResult,
)
from ._pagination import is_strict_int, list_paginated

if TYPE_CHECKING:
    from ..client import UniFiNetworkClient

HOTSPOT_GUEST_MAX_LIMIT: Final = 200
# Unreserved URL characters only (UUIDs and the like): an ID can then never add
# a path segment, a query or a fragment, and needs no percent-encoding.
_PATH_ID: Final = re.compile(r"[A-Za-z0-9._~-]{1,256}")


def _path_id(value: str, name: str) -> str:
    """
    Validate an identifier for one path segment.

    The value is left out of the error message: a caller may have passed
    something other than an ID, such as a guest's details.
    """
    if not isinstance(value, str) or not _PATH_ID.fullmatch(value) or value in (".", ".."):
        msg = f"Invalid {name}: expected an identifier of letters, digits, '.', '_', '~' or '-'"
        raise UniFiValidationError(msg)
    return value


def _require_filter(filter_str: str) -> str:
    """Reject a missing or blank filter: the console would unauthorize nothing or fail."""
    if not isinstance(filter_str, str) or not filter_str.strip():
        msg = "A non-empty filter is required to unauthorize hotspot guests"
        raise UniFiValidationError(msg)
    return filter_str


def _unauthorization_result(response: object, what: str) -> HotspotGuestUnauthorizationResult:
    """Parse an unauthorize response; the record may sit under ``data``."""
    record = response.get("data", response) if isinstance(response, dict) else response
    return parse_record(HotspotGuestUnauthorizationResult, record, what)


class HotspotGuestsEndpoint:
    """
    Endpoint for hotspot guests: list, read and unauthorize them, and manage
    their personal WiFi passwords.

    Responses can hold guests' personal data and WiFi passwords, so no request
    or response body is logged, and validation errors name fields only.
    """

    def __init__(self, client: UniFiNetworkClient) -> None:
        """
        Initialize the hotspot guests endpoint.

        Args:
            client: The UniFi Network client.

        """
        self._client = client

    def _path(self, site_id: str, *segments: str) -> str:
        """Build a ``/sites/{siteId}/hotspot/guests[/...]`` path."""
        suffix = "".join(f"/{segment}" for segment in segments)
        return self._client.build_api_path(
            f"/sites/{_path_id(site_id, 'site_id')}/hotspot/guests{suffix}"
        )

    async def get_all(
        self,
        site_id: str,
        *,
        offset: int | None = None,
        limit: int | None = None,
        filter_str: str | None = None,
    ) -> list[HotspotGuest]:
        """
        List hotspot guests.

        Automatically paginates through all results when ``offset`` and
        ``limit`` are not explicitly provided. When either is supplied,
        fetches a single page and validates the argument bounds.

        Args:
            site_id: The site ID.
            offset: Pagination offset, 0 or more (single-page fetch when set).
            limit: Page size, 0 to 200 (single-page fetch when set).
            filter_str: Filter query string using API filter syntax, for example
                ``guestDetails.roomNumber.eq('101')``.

        Returns:
            List of hotspot guests.

        Raises:
            UniFiValidationError: If ``offset`` or ``limit`` is out of range.
            UniFiResponseError: If a guest fails validation; the message names
                the failing fields only.

        """
        if offset is not None and (not is_strict_int(offset) or offset < 0):
            raise UniFiValidationError("offset must be an integer of 0 or more")
        if limit is not None and (
            not is_strict_int(limit) or not 0 <= limit <= HOTSPOT_GUEST_MAX_LIMIT
        ):
            msg = f"limit must be an integer from 0 to {HOTSPOT_GUEST_MAX_LIMIT}"
            raise UniFiValidationError(msg)

        return await list_paginated(
            self._client,
            self._path(site_id),
            HotspotGuest,
            offset=offset,
            limit=limit,
            filter_str=filter_str,
            resource_name="Hotspot guest",
            expected_unsupported=True,
            log_body=False,
        )

    async def get(self, site_id: str, guest_id: str) -> HotspotGuest:
        """
        Get a hotspot guest.

        Args:
            site_id: The site ID.
            guest_id: The guest authorization ID.

        Returns:
            The guest.

        Raises:
            UniFiNotFoundError: If the response holds no guest.
            UniFiResponseError: If the guest fails validation; the message names
                the failing fields only.

        """
        path = self._path(site_id, _path_id(guest_id, "guest_id"))
        response = await self._client._get(path, expected_unsupported=True, log_body=False)
        return require_record(response, HotspotGuest, "Hotspot guest")

    async def unauthorize(self, site_id: str, guest_id: str) -> HotspotGuestUnauthorizationResult:
        """
        End a hotspot guest's network access.

        Args:
            site_id: The site ID.
            guest_id: The guest authorization ID.

        Returns:
            How many guest devices lost access.

        """
        path = self._path(site_id, _path_id(guest_id, "guest_id"))
        response = await self._client._delete(path, log_body=False)
        return _unauthorization_result(response, "Hotspot guest unauthorization")

    async def unauthorize_by_filter(
        self, site_id: str, filter_str: str
    ) -> HotspotGuestUnauthorizationResult:
        """
        End network access for the guest devices that match a filter.

        The console ends up to 500 devices per call: repeat the call until
        ``unauthorized_guest_device_count`` is 0. A failed call is safe to
        repeat. To end a voucher's guests, call this before deleting the
        voucher, filtering on ``authorization.voucherId.eq(<voucher ID>)``.

        Args:
            site_id: The site ID.
            filter_str: Filter query string using API filter syntax. Required:
                a blank filter is rejected before any request is sent.

        Returns:
            How many guest devices lost access in this call.

        Raises:
            UniFiValidationError: If ``filter_str`` is missing or blank.

        """
        params = {"filter": _require_filter(filter_str)}
        response = await self._client._delete(self._path(site_id), params=params, log_body=False)
        return _unauthorization_result(response, "Hotspot guest unauthorization")

    async def create_personal_wifi_password(
        self, site_id: str, guest_id: str
    ) -> HotspotGuestPersonalWifiPassword:
        """
        Give a hotspot guest a new personal WiFi password.

        Args:
            site_id: The site ID.
            guest_id: The guest authorization ID.

        Returns:
            The new password record. Treat ``password`` as a secret.

        Raises:
            UniFiResponseError: If the response holds no valid password record;
                the password may still have been created.

        """
        path = self._path(site_id, _path_id(guest_id, "guest_id"), "personal-wifi-password")
        response = await self._client._post(path, log_body=False)
        return created_record(
            response,
            HotspotGuestPersonalWifiPassword,
            "Hotspot guest personal WiFi password",
            id_key=None,
        )

    async def delete_personal_wifi_password(self, site_id: str, guest_id: str) -> bool:
        """
        Remove a hotspot guest's personal WiFi password.

        Args:
            site_id: The site ID.
            guest_id: The guest authorization ID.

        Returns:
            True when the console accepted the request.

        """
        path = self._path(site_id, _path_id(guest_id, "guest_id"), "personal-wifi-password")
        await self._client._delete(path, log_body=False)
        return True
