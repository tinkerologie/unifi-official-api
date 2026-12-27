"""Tests for automatic pagination across Network Integration API list endpoints (#146, #147)."""

from __future__ import annotations

import logging
import re
from typing import Any

import pytest
from aioresponses import aioresponses
from yarl import URL

from unifi_official_api import (
    ApiKeyAuth,
    ConnectionType,
    UniFiResponseError,
    UniFiValidationError,
)
from unifi_official_api.network import UniFiNetworkClient

SITE_ID = "site-1"
BASE_URL = "https://192.168.1.1"
API_PREFIX = f"{BASE_URL}/proxy/network/integration/v1"


def _local_client() -> UniFiNetworkClient:
    return UniFiNetworkClient(
        auth=ApiKeyAuth(api_key="test-key"),
        base_url=BASE_URL,
        connection_type=ConnectionType.LOCAL,
    )


def _device_doc(idx: int) -> dict[str, Any]:
    return {
        "id": f"dev-{idx}",
        "name": f"AP {idx}",
        "macAddress": f"aa:bb:cc:dd:{(idx // 256) % 256:02x}:{idx % 256:02x}",
        "model": "U7-Lite",
    }


def _recorded_params(mock: aioresponses, path_suffix: str) -> list[dict[str, Any] | None]:
    """Return the query param dicts for all GET requests whose path ends with path_suffix."""
    out: list[dict[str, Any] | None] = []
    for (method, url), calls in mock.requests.items():
        if method == "GET" and url.path.endswith(path_suffix):
            for call in calls:
                out.append(call.kwargs.get("params"))
    return out


class TestDevicesPagination:
    """Pagination tests for DevicesEndpoint.get_all and get_pending_adoption (#146)."""

    async def test_get_all_fetches_more_than_25_devices(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """Sites with 40 adopted devices return all 40 in one limit=100 request."""
        docs = [_device_doc(i) for i in range(40)]
        mock_aioresponse.get(
            f"{API_PREFIX}/sites/{SITE_ID}/devices?offset=0&limit=100",
            payload={"offset": 0, "limit": 100, "count": 40, "totalCount": 40, "data": docs},
        )

        async with _local_client() as client:
            devices = await client.devices.get_all(SITE_ID)

        assert [d.id for d in devices] == [f"dev-{i}" for i in range(40)]
        assert _recorded_params(mock_aioresponse, f"/sites/{SITE_ID}/devices") == [
            {"offset": 0, "limit": 100}
        ]

    async def test_get_all_auto_paginates_multiple_pages(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """Sites with 225 devices paginate across 3 pages advancing offset by count."""
        docs = [_device_doc(i) for i in range(225)]
        mock_aioresponse.get(
            f"{API_PREFIX}/sites/{SITE_ID}/devices?offset=0&limit=100",
            payload={
                "offset": 0,
                "limit": 100,
                "count": 100,
                "totalCount": 225,
                "data": docs[:100],
            },
        )
        mock_aioresponse.get(
            f"{API_PREFIX}/sites/{SITE_ID}/devices?offset=100&limit=100",
            payload={
                "offset": 100,
                "limit": 100,
                "count": 100,
                "totalCount": 225,
                "data": docs[100:200],
            },
        )
        mock_aioresponse.get(
            f"{API_PREFIX}/sites/{SITE_ID}/devices?offset=200&limit=100",
            payload={
                "offset": 200,
                "limit": 100,
                "count": 25,
                "totalCount": 225,
                "data": docs[200:],
            },
        )

        async with _local_client() as client:
            devices = await client.devices.get_all(SITE_ID)

        assert len(devices) == 225
        assert [d.id for d in devices[:3]] == ["dev-0", "dev-1", "dev-2"]
        assert [d.id for d in devices[-2:]] == ["dev-223", "dev-224"]

    async def test_get_all_handles_server_enforced_smaller_page_cap(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """Pagination continues when a controller caps pages below limit=100."""
        docs = [_device_doc(i) for i in range(120)]
        for offset in (0, 50, 100):
            chunk = docs[offset : offset + 50]
            mock_aioresponse.get(
                f"{API_PREFIX}/sites/{SITE_ID}/devices?offset={offset}&limit=100",
                payload={
                    "offset": offset,
                    "limit": 50,
                    "count": len(chunk),
                    "totalCount": 120,
                    "data": chunk,
                },
            )

        async with _local_client() as client:
            devices = await client.devices.get_all(SITE_ID)

        assert [d.id for d in devices] == [f"dev-{i}" for i in range(120)]

    async def test_get_all_forwards_filter_str_on_every_page(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """filter_str is passed on every auto-paginated page request."""
        docs = [_device_doc(i) for i in range(120)]
        filter_expr = "state.eq('ONLINE')"
        mock_aioresponse.get(
            URL(f"{API_PREFIX}/sites/{SITE_ID}/devices").with_query(
                {"offset": 0, "limit": 100, "filter": filter_expr}
            ),
            payload={
                "offset": 0,
                "limit": 100,
                "count": 100,
                "totalCount": 120,
                "data": docs[:100],
            },
        )
        mock_aioresponse.get(
            URL(f"{API_PREFIX}/sites/{SITE_ID}/devices").with_query(
                {"offset": 100, "limit": 100, "filter": filter_expr}
            ),
            payload={
                "offset": 100,
                "limit": 100,
                "count": 20,
                "totalCount": 120,
                "data": docs[100:],
            },
        )

        async with _local_client() as client:
            devices = await client.devices.get_all(SITE_ID, filter_str=filter_expr)

        assert len(devices) == 120

    @pytest.mark.parametrize(
        ("kwargs", "expected_params"),
        [
            ({"offset": 25}, {"offset": 25}),
            ({"limit": 10}, {"limit": 10}),
            ({"offset": 25, "limit": 10}, {"offset": 25, "limit": 10}),
            (
                {"offset": 0, "limit": 25, "filter_str": "model.eq('U7-Lite')"},
                {"offset": 0, "limit": 25, "filter": "model.eq('U7-Lite')"},
            ),
        ],
    )
    async def test_get_all_manual_pagination_single_request(
        self,
        mock_aioresponse: aioresponses,
        kwargs: dict[str, Any],
        expected_params: dict[str, Any],
    ) -> None:
        """Explicit offset or limit performs a single manual page request."""
        mock_aioresponse.get(
            URL(f"{API_PREFIX}/sites/{SITE_ID}/devices").with_query(expected_params),
            payload={
                "offset": expected_params.get("offset", 0),
                "limit": expected_params.get("limit", 25),
                "count": 1,
                "totalCount": 40,
                "data": [_device_doc(0)],
            },
        )

        async with _local_client() as client:
            devices = await client.devices.get_all(SITE_ID, **kwargs)

        assert [d.id for d in devices] == ["dev-0"]
        assert _recorded_params(mock_aioresponse, f"/sites/{SITE_ID}/devices") == [expected_params]

    @pytest.mark.parametrize(
        "payload",
        [
            {"data": [_device_doc(0)]},
            {"count": 0, "totalCount": 40, "data": [_device_doc(0)]},
            {"count": -5, "totalCount": 40, "data": [_device_doc(0)]},
            {"count": True, "totalCount": 40, "data": [_device_doc(0)]},
            {"count": 1, "totalCount": True, "data": [_device_doc(0)]},
            {"count": "1", "totalCount": 40, "data": [_device_doc(0)]},
            [_device_doc(0)],
        ],
    )
    async def test_get_all_terminates_safely_on_missing_or_invalid_envelope(
        self,
        mock_aioresponse: aioresponses,
        payload: Any,
    ) -> None:
        """Missing/invalid totalCount or count and unwrapped lists stop cleanly after 1 page."""
        mock_aioresponse.get(
            f"{API_PREFIX}/sites/{SITE_ID}/devices?offset=0&limit=100",
            payload=payload,
        )

        async with _local_client() as client:
            devices = await client.devices.get_all(SITE_ID)

        assert [d.id for d in devices] == ["dev-0"]
        assert len(_recorded_params(mock_aioresponse, f"/sites/{SITE_ID}/devices")) == 1

    async def test_get_all_handles_empty_204_response(self, mock_aioresponse: aioresponses) -> None:
        """A None (204) response returns an empty list without looping."""
        mock_aioresponse.get(
            f"{API_PREFIX}/sites/{SITE_ID}/devices?offset=0&limit=100",
            status=204,
        )

        async with _local_client() as client:
            assert await client.devices.get_all(SITE_ID) == []

    async def test_get_all_handles_scalar_non_dict_response(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """A scalar JSON response terminates cleanly with an empty list."""
        mock_aioresponse.get(
            f"{API_PREFIX}/sites/{SITE_ID}/devices?offset=0&limit=100",
            payload="unexpected-scalar",
        )

        async with _local_client() as client:
            assert await client.devices.get_all(SITE_ID) == []

    async def test_get_all_skips_invalid_device_without_shifting_offset(
        self,
        mock_aioresponse: aioresponses,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Invalid devices are skipped with sanitized warnings while offset advances by count."""
        page1 = [_device_doc(i) for i in range(99)] + [{"id": 12345, "name": "SecretBadDevice"}]
        page2 = [_device_doc(i) for i in range(100, 120)]
        mock_aioresponse.get(
            f"{API_PREFIX}/sites/{SITE_ID}/devices?offset=0&limit=100",
            payload={"offset": 0, "limit": 100, "count": 100, "totalCount": 120, "data": page1},
        )
        mock_aioresponse.get(
            f"{API_PREFIX}/sites/{SITE_ID}/devices?offset=100&limit=100",
            payload={"offset": 100, "limit": 100, "count": 20, "totalCount": 120, "data": page2},
        )

        with caplog.at_level(logging.WARNING):
            async with _local_client() as client:
                devices = await client.devices.get_all(SITE_ID)

        assert len(devices) == 119
        assert "Failed to validate device" in caplog.text
        assert "SecretBadDevice" not in caplog.text
        assert _recorded_params(mock_aioresponse, f"/sites/{SITE_ID}/devices") == [
            {"offset": 0, "limit": 100},
            {"offset": 100, "limit": 100},
        ]

    async def test_get_pending_adoption_auto_paginates_and_manual_passthrough(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """get_pending_adoption auto-paginates when offset/limit are omitted and supports manual."""
        docs = [_device_doc(i) for i in range(115)]
        mock_aioresponse.get(
            f"{API_PREFIX}/pending-devices?offset=0&limit=100",
            payload={
                "offset": 0,
                "limit": 100,
                "count": 100,
                "totalCount": 115,
                "data": docs[:100],
            },
        )
        mock_aioresponse.get(
            f"{API_PREFIX}/pending-devices?offset=100&limit=100",
            payload={
                "offset": 100,
                "limit": 100,
                "count": 15,
                "totalCount": 115,
                "data": docs[100:],
            },
        )
        mock_aioresponse.get(
            re.compile(re.escape(f"{API_PREFIX}/pending-devices") + r"\?.*limit=5.*"),
            payload={"offset": 0, "limit": 5, "count": 5, "totalCount": 115, "data": docs[:5]},
        )

        async with _local_client() as client:
            all_pending = await client.devices.get_pending_adoption()
            one_page = await client.devices.get_pending_adoption(limit=5)

        assert len(all_pending) == 115
        assert len(one_page) == 5


def _guest_doc(idx: int) -> dict[str, Any]:
    return {
        "id": f"guest-{idx}",
        "macAddress": f"ba:42:8b:0d:{(idx // 256) % 256:02x}:{idx % 256:02x}",
        "authorization": {
            "authorizationMethod": "VOUCHER",
            "authorizedAt": "2026-12-19T10:00:00Z",
            "expiresAt": "2026-12-20T10:00:00Z",
        },
    }


def _mock_two_pages(
    mock: aioresponses,
    path_suffix: str,
    docs: list[dict[str, Any]],
    *,
    filter_expr: str | None = None,
) -> None:
    """Register two auto-paginated pages (100 + remainder) for a local endpoint."""
    base = f"{API_PREFIX}{path_suffix}"
    q1: dict[str, Any] = {"offset": 0, "limit": 100}
    q2: dict[str, Any] = {"offset": 100, "limit": 100}
    if filter_expr:
        q1["filter"] = filter_expr
        q2["filter"] = filter_expr
    mock.get(
        URL(base).with_query(q1),
        payload={
            "offset": 0,
            "limit": 100,
            "count": 100,
            "totalCount": len(docs),
            "data": docs[:100],
        },
    )
    mock.get(
        URL(base).with_query(q2),
        payload={
            "offset": 100,
            "limit": 100,
            "count": len(docs) - 100,
            "totalCount": len(docs),
            "data": docs[100:],
        },
    )


class TestRemainingNetworkEndpointsPagination:
    """Pagination tests for all 16 Network Integration API list methods (#147)."""

    async def test_sites_get_all_multi_page_skips_invalid_and_preserves_offset(
        self,
        mock_aioresponse: aioresponses,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """SitesEndpoint.get_all paginates, skips invalid sites, and advances by envelope count."""
        page1 = [{"id": f"site-{i}", "name": f"Site {i}"} for i in range(99)] + [
            {"id": 999, "name": None}
        ]
        page2 = [{"id": f"site-{i}", "name": f"Site {i}"} for i in range(100, 115)]
        mock_aioresponse.get(
            f"{API_PREFIX}/sites?offset=0&limit=100",
            payload={"offset": 0, "limit": 100, "count": 100, "totalCount": 115, "data": page1},
        )
        mock_aioresponse.get(
            f"{API_PREFIX}/sites?offset=100&limit=100",
            payload={"offset": 100, "limit": 100, "count": 15, "totalCount": 115, "data": page2},
        )

        with caplog.at_level(logging.WARNING):
            async with _local_client() as client:
                sites = await client.sites.get_all(expected_unsupported=True)

        assert len(sites) == 114
        assert "Skipping site that failed to parse" in caplog.text
        assert "999" not in caplog.text
        assert _recorded_params(mock_aioresponse, "/sites") == [
            {"offset": 0, "limit": 100},
            {"offset": 100, "limit": 100},
        ]

    async def test_sites_get_all_manual_single_page(self, mock_aioresponse: aioresponses) -> None:
        """SitesEndpoint.get_all supports explicit single-page manual pagination."""
        mock_aioresponse.get(
            f"{API_PREFIX}/sites?offset=10&limit=5",
            payload={
                "offset": 10,
                "limit": 5,
                "count": 1,
                "totalCount": 40,
                "data": [{"id": "site-10", "name": "Site 10"}],
            },
        )
        async with _local_client() as client:
            sites = await client.sites.get_all(offset=10, limit=5)

        assert [s.id for s in sites] == ["site-10"]

    async def test_wifi_get_all_auto_paginates_and_strictly_validates_page_2(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """WifiEndpoint.get_all paginates across pages and raises on malformed page 2 records."""
        docs = [{"id": f"wifi-{i}", "name": f"SSID {i}", "enabled": True} for i in range(110)]
        _mock_two_pages(mock_aioresponse, f"/sites/{SITE_ID}/wifi/broadcasts", docs)

        async with _local_client() as client:
            networks = await client.wifi.get_all(SITE_ID)
        assert len(networks) == 110

        bad_docs = [*docs[:100], {"id": 123, "name": None}]
        _mock_two_pages(mock_aioresponse, f"/sites/{SITE_ID}/wifi/broadcasts", bad_docs)
        async with _local_client() as client:
            with pytest.raises(UniFiResponseError) as err:
                await client.wifi.get_all(SITE_ID)
        assert "WiFi network" in err.value.message

    async def test_networks_get_all_auto_paginates_and_manual_single_page(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """NetworksEndpoint.get_all auto-paginates and supports manual single-page calls."""
        docs = [{"id": f"net-{i}", "name": f"VLAN {i}"} for i in range(112)]
        _mock_two_pages(mock_aioresponse, f"/sites/{SITE_ID}/networks", docs)
        mock_aioresponse.get(
            f"{API_PREFIX}/sites/{SITE_ID}/networks?limit=5",
            payload={"offset": 0, "limit": 5, "count": 5, "totalCount": 112, "data": docs[:5]},
        )

        async with _local_client() as client:
            all_nets = await client.networks.get_all(SITE_ID)
            page = await client.networks.get_all(SITE_ID, limit=5)

        assert len(all_nets) == 112
        assert len(page) == 5

    async def test_firewall_list_zones_auto_paginates(self, mock_aioresponse: aioresponses) -> None:
        """FirewallEndpoint.list_zones auto-paginates across pages."""
        docs = [{"id": f"zone-{i}", "name": f"Zone {i}"} for i in range(105)]
        _mock_two_pages(mock_aioresponse, f"/sites/{SITE_ID}/firewall/zones", docs)

        async with _local_client() as client:
            zones = await client.firewall.list_zones(SITE_ID)

        assert len(zones) == 105

    async def test_acl_get_all_auto_paginates(self, mock_aioresponse: aioresponses) -> None:
        """ACLEndpoint.get_all auto-paginates when offset and limit are omitted."""
        docs = [
            {"id": f"acl-{i}", "name": f"Rule {i}", "action": "ALLOW", "type": "IPV4"}
            for i in range(108)
        ]
        _mock_two_pages(mock_aioresponse, f"/sites/{SITE_ID}/acl-rules", docs)

        async with _local_client() as client:
            all_rules = await client.acl.get_all(SITE_ID)

        assert len(all_rules) == 108

    async def test_acl_get_all_manual_single_param_and_limit_clamp(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """ACLEndpoint.get_all forwards only supplied manual params and clamps limit to 200."""
        docs = [
            {"id": f"acl-{i}", "name": f"Rule {i}", "action": "ALLOW", "type": "IPV4"}
            for i in range(30)
        ]
        mock_aioresponse.get(
            f"{API_PREFIX}/sites/{SITE_ID}/acl-rules?limit=200",
            payload={"offset": 0, "limit": 200, "count": 2, "totalCount": 30, "data": docs[:2]},
        )
        mock_aioresponse.get(
            f"{API_PREFIX}/sites/{SITE_ID}/acl-rules?offset=25",
            payload={
                "offset": 25,
                "limit": 25,
                "count": 1,
                "totalCount": 30,
                "data": [docs[25]],
            },
        )

        async with _local_client() as client:
            clamped = await client.acl.get_all(SITE_ID, limit=500)
            offset_only = await client.acl.get_all(SITE_ID, offset=25)

        assert len(clamped) == 2
        assert [r.id for r in offset_only] == ["acl-25"]

    async def test_dns_get_all_auto_paginates_and_forwards_filter_query(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """DNSEndpoint.get_all auto-paginates, preserves filter_query, and supports manual page."""
        docs = [
            {"id": f"dns-{i}", "type": "A_RECORD", "domain": f"host{i}.local", "enabled": True}
            for i in range(106)
        ]
        _mock_two_pages(
            mock_aioresponse,
            f"/sites/{SITE_ID}/dns/policies",
            docs,
            filter_expr="enabled.eq(true)",
        )
        mock_aioresponse.get(
            f"{API_PREFIX}/sites/{SITE_ID}/dns/policies?offset=10",
            payload={
                "offset": 10,
                "limit": 25,
                "count": 1,
                "totalCount": 106,
                "data": [docs[10]],
            },
        )

        async with _local_client() as client:
            policies = await client.dns.get_all(SITE_ID, filter_query="enabled.eq(true)")
            manual = await client.dns.get_all(SITE_ID, offset=10)

        assert len(policies) == 106
        assert [p.id for p in manual] == ["dns-10"]

    async def test_hotspot_guests_get_all_auto_paginates(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """HotspotGuestsEndpoint.get_all auto-paginates across pages."""
        docs = [_guest_doc(i) for i in range(109)]
        _mock_two_pages(mock_aioresponse, f"/sites/{SITE_ID}/hotspot/guests", docs)

        async with _local_client() as client:
            all_guests = await client.hotspot_guests.get_all(SITE_ID)

        assert len(all_guests) == 109

    async def test_hotspot_guests_get_all_manual_single_param(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """HotspotGuestsEndpoint.get_all forwards only supplied manual offset or limit."""
        docs = [_guest_doc(i) for i in range(10)]
        mock_aioresponse.get(
            f"{API_PREFIX}/sites/{SITE_ID}/hotspot/guests?offset=5",
            payload={"offset": 5, "limit": 25, "count": 1, "totalCount": 10, "data": [docs[5]]},
        )
        mock_aioresponse.get(
            f"{API_PREFIX}/sites/{SITE_ID}/hotspot/guests?limit=0",
            payload={"offset": 0, "limit": 0, "count": 0, "totalCount": 10, "data": []},
        )

        async with _local_client() as client:
            offset_only = await client.hotspot_guests.get_all(SITE_ID, offset=5)
            zero_limit = await client.hotspot_guests.get_all(SITE_ID, limit=0)

        assert [g.id for g in offset_only] == ["guest-5"]
        assert zero_limit == []

    async def test_hotspot_guests_get_all_rejects_out_of_range_manual_bounds(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """HotspotGuestsEndpoint.get_all raises UniFiValidationError on invalid explicit bounds."""
        async with _local_client() as client:
            with pytest.raises(UniFiValidationError, match="limit"):
                await client.hotspot_guests.get_all(SITE_ID, limit=201)
            with pytest.raises(UniFiValidationError, match="offset"):
                await client.hotspot_guests.get_all(SITE_ID, offset=-1)
        assert not mock_aioresponse.requests

    async def test_resources_wan_interfaces_auto_paginate_and_ignore_filter(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """ResourcesEndpoint.get_wan_interfaces auto-paginates and ignores filter_str."""
        wan_docs = [{"id": f"wan-{i}", "name": f"WAN {i}"} for i in range(104)]
        _mock_two_pages(mock_aioresponse, f"/sites/{SITE_ID}/wans", wan_docs)

        async with _local_client() as client:
            wans = await client.resources.get_wan_interfaces(SITE_ID, filter_str="ignored")

        assert len(wans) == 104
        assert _recorded_params(mock_aioresponse, f"/sites/{SITE_ID}/wans") == [
            {"offset": 0, "limit": 100},
            {"offset": 100, "limit": 100},
        ]

    @pytest.mark.parametrize(
        ("method_name", "path_suffix", "count", "prefix"),
        [
            ("get_vpn_tunnels", f"/sites/{SITE_ID}/vpn/site-to-site-tunnels", 103, "tun"),
            ("get_vpn_servers", f"/sites/{SITE_ID}/vpn/servers", 102, "srv"),
            ("get_radius_profiles", f"/sites/{SITE_ID}/radius/profiles", 101, "rad"),
            ("get_device_tags", f"/sites/{SITE_ID}/device-tags", 105, "tag"),
        ],
    )
    async def test_resources_endpoint_auto_paginates(
        self,
        mock_aioresponse: aioresponses,
        method_name: str,
        path_suffix: str,
        count: int,
        prefix: str,
    ) -> None:
        """Each ResourcesEndpoint list method auto-paginates across pages."""
        docs = [{"id": f"{prefix}-{i}", "name": f"Item {i}"} for i in range(count)]
        _mock_two_pages(mock_aioresponse, path_suffix, docs)

        async with _local_client() as client:
            method = getattr(client.resources, method_name)
            items = await method(SITE_ID)

        assert len(items) == count

    @pytest.mark.parametrize(
        ("method_name", "args", "path_suffix", "docs"),
        [
            (
                "get_all_lists",
                (SITE_ID,),
                f"/sites/{SITE_ID}/traffic-matching-lists",
                [
                    {"id": f"tml-{i}", "name": f"List {i}", "type": "PORTS", "items": []}
                    for i in range(104)
                ],
            ),
            (
                "get_dpi_categories",
                (),
                "/dpi/categories",
                [{"id": i, "name": f"Category {i}"} for i in range(103)],
            ),
            (
                "get_dpi_applications",
                (),
                "/dpi/applications",
                [{"id": i, "name": f"App {i}"} for i in range(102)],
            ),
            (
                "get_countries",
                (),
                "/countries",
                [{"code": f"C{i:02d}", "name": f"Country {i}"} for i in range(105)],
            ),
        ],
    )
    async def test_traffic_endpoint_auto_paginates(
        self,
        mock_aioresponse: aioresponses,
        method_name: str,
        args: tuple[str, ...],
        path_suffix: str,
        docs: list[dict[str, Any]],
    ) -> None:
        """Each TrafficEndpoint list method auto-paginates across pages."""
        _mock_two_pages(mock_aioresponse, path_suffix, docs)

        async with _local_client() as client:
            method = getattr(client.traffic, method_name)
            items = await method(*args)

        assert len(items) == len(docs)

    async def test_traffic_get_countries_clamps_manual_limit(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """TrafficEndpoint.get_countries clamps explicit manual limit to 200."""
        country_docs = [{"code": f"C{i:02d}", "name": f"Country {i}"} for i in range(2)]
        mock_aioresponse.get(
            f"{API_PREFIX}/countries?limit=200",
            payload={
                "offset": 0,
                "limit": 200,
                "count": 2,
                "totalCount": 105,
                "data": country_docs,
            },
        )

        async with _local_client() as client:
            clamped = await client.traffic.get_countries(limit=500)

        assert len(clamped) == 2
