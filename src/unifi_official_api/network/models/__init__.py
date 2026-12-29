"""Pydantic models for UniFi Network API."""

from __future__ import annotations

from .acl import (
    ACLAction,
    ACLDestinationFilter,
    ACLDeviceFilter,
    ACLMetadata,
    ACLRule,
    ACLRuleOrdering,
    ACLRuleType,
    ACLSourceFilter,
    MetadataOrigin,
)
from .application import ApplicationInfo
from .client import Client, ClientType
from .device import (
    Device,
    DeviceFeatures,
    DeviceInterfacePort,
    DeviceInterfaces,
    DevicePort,
    DevicePortPoE,
    DeviceState,
    DeviceSwitchingFeature,
    DeviceType,
    DeviceUplink,
    LegacyOutletMetrics,
    LegacyPortMetrics,
    Outlet,
    PortBytesMetrics,
    device_id_is_mac,
    parse_outlet_metrics,
    parse_port_metrics,
)
from .dns import DNSPolicy, DNSPolicyMetadata, DNSRecordType
from .firewall import (
    FirewallAction,
    FirewallActionConfig,
    FirewallPolicyOrdering,
    FirewallProtocol,
    FirewallRule,
    FirewallZone,
    OrderedFirewallPolicyIds,
)
from .hotspot_guest import (
    GuestAuthorizationDetails,
    GuestAuthorizationMethod,
    GuestAuthorizationUsage,
    HotspotGuest,
    HotspotGuestDetails,
    HotspotGuestPersonalWifiPassword,
    HotspotGuestUnauthorizationResult,
)
from .lag import (
    LAG,
    LagMember,
    LagType,
    McLagDomain,
    McLagLocalLag,
    McLagPeer,
    McLagRole,
)
from .nat_rule import NatRule, is_predefined_nat_rule
from .network import (
    LegacyNetworkConfigBundle,
    LegacyWanConfig,
    Network,
    NetworkPurpose,
    NetworkType,
    WanLoadBalanceType,
)
from .port_forward import PortForward
from .report import (
    DEFAULT_SITE_REPORT_ATTRS,
    SITE_REPORT_INTERVALS,
    SiteReportBucket,
)
from .resources import (
    DeviceTag,
    RADIUSProfile,
    VPNServer,
    VPNServerType,
    VPNTunnel,
    VPNTunnelStatus,
    WANInterface,
    WANStatus,
)
from .routes import PolicyBasedRoute
from .site import Site, SiteHealth
from .speedtest import SpeedtestResult, SpeedtestTriggerResult, SpeedtestTriggerRoute
from .stack import (
    SwitchStack,
    SwitchStackLag,
    SwitchStackLagMember,
    SwitchStackMember,
    SwitchStackPage,
    SwitchStackUnit,
    SwitchStackUnitRole,
)
from .static_route import StaticRoute
from .stats import (
    STATS_PERIODS,
    StatisticsSource,
    StatsSeries,
    StatsSeriesBucket,
)
from .traffic import (
    Country,
    DPIApplication,
    DPICategory,
    TrafficMatchingList,
    TrafficMatchingType,
)
from .traffic_rule import TrafficRule
from .voucher import Voucher, VoucherCreateRequest
from .vpn_client import VpnClient
from .wifi import WifiNetwork, WifiSecurity

__all__ = [
    # Application
    "ApplicationInfo",
    # ACL
    "ACLAction",
    "ACLDestinationFilter",
    "ACLDeviceFilter",
    "ACLMetadata",
    "ACLRule",
    "ACLRuleOrdering",
    "ACLRuleType",
    "ACLSourceFilter",
    "MetadataOrigin",
    # Client
    "Client",
    "ClientType",
    # Device
    "Device",
    "DeviceFeatures",
    "DeviceInterfacePort",
    "DeviceInterfaces",
    "DevicePort",
    "DevicePortPoE",
    "DeviceState",
    "DeviceSwitchingFeature",
    "DeviceType",
    "DeviceUplink",
    "LegacyOutletMetrics",
    "LegacyPortMetrics",
    "Outlet",
    "PortBytesMetrics",
    "device_id_is_mac",
    "parse_outlet_metrics",
    "parse_port_metrics",
    # DNS
    "DNSPolicy",
    "DNSPolicyMetadata",
    "DNSRecordType",
    # Firewall
    "FirewallAction",
    "FirewallActionConfig",
    "FirewallPolicyOrdering",
    "FirewallProtocol",
    "FirewallRule",
    "FirewallZone",
    "OrderedFirewallPolicyIds",
    # LAG / switch stacking
    "LAG",
    "LagMember",
    "LagType",
    "McLagDomain",
    "McLagLocalLag",
    "McLagPeer",
    "McLagRole",
    "SwitchStack",
    "SwitchStackLag",
    "SwitchStackLagMember",
    "SwitchStackMember",
    "SwitchStackPage",
    "SwitchStackUnit",
    "SwitchStackUnitRole",
    # Network
    "LegacyNetworkConfigBundle",
    "LegacyWanConfig",
    "Network",
    "NetworkPurpose",
    "NetworkType",
    "WanLoadBalanceType",
    # Report
    "DEFAULT_SITE_REPORT_ATTRS",
    "SITE_REPORT_INTERVALS",
    "SiteReportBucket",
    # Resources
    "DeviceTag",
    "RADIUSProfile",
    "VPNServer",
    "VPNServerType",
    "VPNTunnel",
    "VPNTunnelStatus",
    "WANInterface",
    "WANStatus",
    # NAT Rule
    "NatRule",
    "is_predefined_nat_rule",
    # Port Forward
    "PortForward",
    # Routes
    "PolicyBasedRoute",
    # Site
    "Site",
    "SiteHealth",
    # Speedtest
    "SpeedtestResult",
    "SpeedtestTriggerResult",
    "SpeedtestTriggerRoute",
    # Static Route
    "StaticRoute",
    # Traffic
    "Country",
    "DPIApplication",
    "DPICategory",
    "TrafficMatchingList",
    "TrafficMatchingType",
    # Traffic Rule
    "TrafficRule",
    # Hotspot guests
    "GuestAuthorizationDetails",
    "GuestAuthorizationMethod",
    "GuestAuthorizationUsage",
    "HotspotGuest",
    "HotspotGuestDetails",
    "HotspotGuestPersonalWifiPassword",
    "HotspotGuestUnauthorizationResult",
    # Voucher
    "Voucher",
    "VoucherCreateRequest",
    # VPN Client
    "VpnClient",
    # WiFi
    "WifiNetwork",
    "WifiSecurity",
    # Statistics
    "STATS_PERIODS",
    "StatisticsSource",
    "StatsSeries",
    "StatsSeriesBucket",
]
