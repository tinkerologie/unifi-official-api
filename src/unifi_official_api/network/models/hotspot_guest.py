"""Hotspot guest models for UniFi Network Integration API (Network 11.1.61)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class GuestAuthorizationMethod(StrEnum):
    """How a hotspot guest was authorized."""

    VOUCHER = "VOUCHER"
    API = "API"
    OTHER = "OTHER"

    @classmethod
    def _missing_(cls, value: object) -> GuestAuthorizationMethod | None:
        """Match a method case-insensitively."""
        if isinstance(value, str):
            return next((member for member in cls if member.value == value.upper()), None)
        return None


class GuestAuthorizationUsage(BaseModel):
    """Data and time a guest authorization has used so far."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    bytes: int | None = None
    duration_sec: int | None = Field(default=None, alias="durationSec")
    rx_bytes: int | None = Field(default=None, alias="rxBytes")
    tx_bytes: int | None = Field(default=None, alias="txBytes")


class GuestAuthorizationDetails(BaseModel):
    """
    Authorization of a hotspot guest.

    ``authorization_method`` keeps an unknown method as its raw string, so a
    method a later console adds does not fail the read.
    """

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    authorization_method: GuestAuthorizationMethod | str = Field(
        alias="authorizationMethod", union_mode="left_to_right"
    )
    authorized_at: datetime = Field(alias="authorizedAt")
    expires_at: datetime = Field(alias="expiresAt")
    data_usage_limit_mbytes: int | None = Field(default=None, alias="dataUsageLimitMBytes")
    rx_rate_limit_kbps: int | None = Field(default=None, alias="rxRateLimitKbps")
    tx_rate_limit_kbps: int | None = Field(default=None, alias="txRateLimitKbps")
    usage: GuestAuthorizationUsage | None = None
    voucher_id: str | None = Field(default=None, alias="voucherId")


class HotspotGuestDetails(BaseModel):
    """
    What a guest entered on the hotspot portal.

    Every field is personal data, so none of them appears in ``repr()``.
    """

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    email: str | None = Field(default=None, repr=False)
    first_name: str | None = Field(default=None, alias="firstName", repr=False)
    last_name: str | None = Field(default=None, alias="lastName", repr=False)
    room_number: str | None = Field(default=None, alias="roomNumber", repr=False)

    def __repr_args__(self) -> list[tuple[str | None, object]]:
        """Leave every field out of ``repr()``, unknown extras included: all may be personal."""
        return []


class HotspotGuestPersonalWifiPassword(BaseModel):
    """
    A guest's own WiFi password.

    ``password`` is left out by the console for read-only API keys and for a
    password the guest chose. It never appears in ``repr()``.
    """

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    chosen_by_guest: bool = Field(alias="chosenByGuest")
    ssid: str
    password: str | None = Field(default=None, repr=False)


class HotspotGuest(BaseModel):
    """A guest authorized on a site's hotspot."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    id: str
    mac_address: str = Field(alias="macAddress")
    authorization: GuestAuthorizationDetails
    guest_details: HotspotGuestDetails | None = Field(default=None, alias="guestDetails")
    personal_wifi_password: HotspotGuestPersonalWifiPassword | None = Field(
        default=None, alias="personalWifiPassword"
    )


class HotspotGuestUnauthorizationResult(BaseModel):
    """How many guest devices an unauthorize call ended."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    unauthorized_guest_device_count: int = Field(alias="unauthorizedGuestDeviceCount")
