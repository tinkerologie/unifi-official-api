"""Network models for UniFi Network API."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

if TYPE_CHECKING:
    from ...exceptions import UniFiResponseError
    from .vpn_client import VpnClient

_LEGACY_WAN_OPTIONAL_KEYS: tuple[str, ...] = (
    "name",
    "purpose",
    "wan_networkgroup",
    "wan_load_balance_type",
    "wan_load_balance_weight",
    "wan_failover_priority",
)


def project_legacy_wan_fields(record: Mapping[str, Any]) -> dict[str, Any]:
    """
    Extract only allowlisted non-secret WAN fields from a Classic networkconf dict.

    Maps ``_id`` or ``id`` to ``id``, preserves explicit non-null ``enabled``
    (omitted or ``None`` leaves the model default ``True``), and drops all other
    keys so PPPoE passwords, VPN keys, RADIUS secrets, and arbitrary extras
    never enter Pydantic validation or ``model_dump()``.
    """
    raw_id = record.get("_id")
    if raw_id is None or raw_id == "":
        raw_id = record.get("id")
    projected: dict[str, Any] = {"id": raw_id}
    raw_enabled = record.get("enabled")
    if raw_enabled is not None:
        projected["enabled"] = raw_enabled
    for key in _LEGACY_WAN_OPTIONAL_KEYS:
        if key in record:
            projected[key] = record[key]
    return projected


class WanLoadBalanceType(StrEnum):
    """WAN load-balancing modes reported by Classic ``rest/networkconf``."""

    WEIGHTED = "weighted"
    FAILOVER_ONLY = "failover-only"


class NetworkType(StrEnum):
    """Types of networks."""

    CORPORATE = "corporate"
    GUEST = "guest"
    WAN = "wan"
    VPN = "vpn"


class NetworkPurpose(StrEnum):
    """Network purposes."""

    CORPORATE = "corporate"
    GUEST = "guest"
    VLAN_ONLY = "vlan-only"
    REMOTE_USER_VPN = "remote-user-vpn"
    SITE_VPN = "site-vpn"


class Network(BaseModel):
    """Model representing a network configuration."""

    id: str
    name: str
    site_id: str | None = Field(default=None, alias="siteId")
    type: NetworkType | None = None
    purpose: NetworkPurpose | None = None
    enabled: bool = True
    vlan_id: int | None = Field(default=None, alias="vlanId")
    subnet: str | None = None
    gateway_ip: str | None = Field(default=None, alias="gatewayIp")
    dhcp_enabled: bool = Field(default=True, alias="dhcpEnabled")
    dhcp_start: str | None = Field(default=None, alias="dhcpStart")
    dhcp_stop: str | None = Field(default=None, alias="dhcpStop")
    dhcp_lease_time: int | None = Field(default=None, alias="dhcpLeaseTime")
    domain_name: str | None = Field(default=None, alias="domainName")
    igmp_snooping: bool = Field(default=False, alias="igmpSnooping")
    ipv6_enabled: bool = Field(default=False, alias="ipv6Enabled")

    model_config = {"populate_by_name": True, "extra": "allow"}


class LegacyWanConfig(BaseModel):
    """
    Allowlisted WAN configuration from Classic ``rest/networkconf``.

    Exposes only non-secret WAN identity and load-balancing fields. Unknown
    fields and credentials (PPPoE passwords, VPN keys, RADIUS secrets) are
    stripped before validation and ignored by ``extra="ignore"``.

    Boolean or non-integer values for ``wan_load_balance_weight`` and
    ``wan_failover_priority`` are coerced to ``None`` (matching the library's
    optional Classic/v2 numeric field convention, rather than dropping or
    failing the whole WAN list).
    """

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    id: str = Field(min_length=1, description="WAN network configuration identifier")
    name: str | None = Field(default=None, description="WAN display name")
    enabled: bool = Field(default=True, description="Whether the WAN configuration is enabled")
    purpose: str | None = Field(
        default=None,
        description="Classic network purpose (for example wan or wan2)",
    )
    wan_networkgroup: str | None = Field(
        default=None,
        description="Classic WAN network group identifier (for example WAN or WAN2)",
    )
    wan_load_balance_type: WanLoadBalanceType | str | None = Field(
        default=None,
        union_mode="left_to_right",
        description="Classic WAN load-balancing mode (for example weighted or failover-only)",
    )
    wan_load_balance_weight: int | None = Field(
        default=None,
        description="Classic WAN load-balancing weight when configured",
    )
    wan_failover_priority: int | None = Field(
        default=None,
        description="Classic WAN failover priority when configured",
    )

    @model_validator(mode="before")
    @classmethod
    def _allowlist_fields(cls, value: object) -> object:
        """Project only allowlisted fields so raw secrets never reach model state."""
        if not isinstance(value, Mapping):
            return value
        return project_legacy_wan_fields(value)

    @field_validator("wan_load_balance_weight", "wan_failover_priority", mode="before")
    @classmethod
    def _validate_optional_int(cls, value: object) -> int | None:
        """Preserve integers (including 0); coerce booleans and non-integers to None."""
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return value


@dataclass(frozen=True, slots=True)
class LegacyNetworkConfigBundle:
    """
    Non-secret views of one Classic ``rest/networkconf`` read.

    ``NetworksEndpoint.get_legacy_network_config_bundle()`` fetches
    ``rest/networkconf`` once and returns the views that
    ``VpnClientsEndpoint.list_vpn_clients()``,
    ``VpnClientsEndpoint.list_site_to_site_vpns()`` and
    ``NetworksEndpoint.get_legacy_wan_configs()`` return from separate reads.

    Attributes:
        vpn_clients: VPN client networks with only the fields ``VpnClient``
            declares; a record that fails validation is skipped, as in
            ``list_vpn_clients()``.
        site_to_site_vpns: Dicts with only ``id``, ``name``, ``vpn_type`` and
            ``enabled``.
        wan_configs: Allowlisted WAN configurations, or ``None`` when a WAN
            record is invalid (see ``wan_error``).
        wan_error: The sanitized error for an invalid WAN record. It isolates
            the WAN view, so the VPN views are still filled.

    """

    vpn_clients: list[VpnClient]
    site_to_site_vpns: list[dict[str, Any]]
    wan_configs: list[LegacyWanConfig] | None
    wan_error: UniFiResponseError | None = None
