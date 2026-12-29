"""Tests for NetworksEndpoint.get_legacy_network_config_bundle and its shared projections."""

from __future__ import annotations

import dataclasses
import logging
from typing import Any
from unittest.mock import AsyncMock

import aiohttp
import pytest
from aioresponses import aioresponses

from unifi_official_api import (
    ApiKeyAuth,
    ConnectionType,
    UniFiAPIError,
    UniFiAuthenticationError,
    UniFiConnectionError,
    UniFiNotFoundError,
    UniFiRateLimitError,
    UniFiResponseError,
    UniFiTimeoutError,
)
from unifi_official_api.network import (
    LegacyNetworkConfigBundle,
    LegacyWanConfig,
    UniFiNetworkClient,
    VpnClient,
)
from unifi_official_api.network.models import (
    LegacyNetworkConfigBundle as ModelsLegacyNetworkConfigBundle,
)

LOCAL_URL = "https://192.168.1.1/proxy/network/api/s/default/rest/networkconf"
REMOTE_URL = (
    "https://api.ui.com/v1/connector/consoles/cid-123/network/api/s/default/rest/networkconf"
)

# Fake secrets that raw networkconf records carry; none may be logged or raised.
SECRETS = {
    "wan_pppoe": "fake-pppoe-password",
    "wan_radius": "fake-wan-radius-secret",
    "vpn_client_pw": "fake-vpn-client-password",
    "vpn_client_key": "fake-wireguard-private-key",
    "vpn_client_bad": "fake-invalid-vpn-client-secret",
    "site_vpn_psk": "fake-ipsec-psk",
    "site_vpn_peer": "fake-peer-secret",
    "invalid_wan": "fake-invalid-wan-secret",
    "meta_msg": "fake-meta-message-secret",
}


def _mixed_records() -> list[dict[str, Any]]:
    """One record of each kind the bundle projects, plus a LAN, with fake secrets."""
    return [
        {"_id": "lan-1", "name": "Default", "purpose": "corporate", "ip_subnet": "10.0.0.1/24"},
        {
            "_id": "wan-1",
            "name": "Fiber",
            "purpose": "wan",
            "wan_networkgroup": "WAN",
            "wan_load_balance_type": "weighted",
            "wan_load_balance_weight": 75,
            "x_wan_password": SECRETS["wan_pppoe"],
            "x_radius_secret": SECRETS["wan_radius"],
        },
        {
            "id": "wan-2",
            "name": "Cable",
            "purpose": "wan2",
            "enabled": False,
            "wan_networkgroup": "WAN2",
            "wan_failover_priority": 2,
        },
        {
            "_id": "vpnc-1",
            "name": "Privado",
            "purpose": "vpn-client",
            "vpn_type": "openvpn-client",
            "enabled": True,
            "x_openvpn_password": SECRETS["vpn_client_pw"],
            "wireguard_client_private_key": SECRETS["vpn_client_key"],
        },
        {
            "_id": "s2s-1",
            "name": "HQ",
            "purpose": "site-vpn",
            "vpn_type": "ipsec-vpn",
            "enabled": False,
            "x_ipsec_pre_shared_key": SECRETS["site_vpn_psk"],
            "ipsec_peer_ip": "203.0.113.9",
        },
        {
            "id": "s2s-2",
            "name": "Branch",
            "purpose": "site-vpn",
            "vpn_type": "openvpn-site",
            "x_openvpn_shared_secret_key": SECRETS["site_vpn_peer"],
        },
        {"name": "no-id", "purpose": "site-vpn"},
    ]


def _invalid_wan_record() -> dict[str, Any]:
    """A WAN record without an id: LegacyWanConfig rejects it."""
    return {
        "purpose": "wan",
        "wan_networkgroup": "WAN3",
        "x_wan_password": SECRETS["invalid_wan"],
    }


def _invalid_vpn_client_record() -> dict[str, Any]:
    """A vpn-client record without a name: VpnClient rejects it."""
    return {
        "_id": "vpnc-bad",
        "purpose": "vpn-client",
        "x_openvpn_password": SECRETS["vpn_client_bad"],
    }


def _declared(clients: list[VpnClient]) -> list[dict[str, Any]]:
    """Dump only declared fields: list_vpn_clients keeps raw extras, the bundle does not."""
    return [client.model_dump(include=set(VpnClient.model_fields)) for client in clients]


def _assert_no_secrets(text: str) -> None:
    for label, secret in SECRETS.items():
        assert secret not in text, label


def test_bundle_is_exported_and_frozen_slotted() -> None:
    """The bundle is a frozen, slotted dataclass exported next to the other models."""
    assert LegacyNetworkConfigBundle is ModelsLegacyNetworkConfigBundle
    assert dataclasses.is_dataclass(LegacyNetworkConfigBundle)
    assert "__slots__" in vars(LegacyNetworkConfigBundle)

    bundle = LegacyNetworkConfigBundle(vpn_clients=[], site_to_site_vpns=[], wan_configs=[])
    assert bundle.wan_error is None
    with pytest.raises(dataclasses.FrozenInstanceError):
        bundle.wan_configs = None  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError)):
        bundle.extra = 1  # type: ignore[attr-defined]


class TestBundleRead:
    """The bundle read: one request, same views as the three single reads."""

    async def test_local_one_get_returns_all_three_views(
        self, network_client: UniFiNetworkClient, mock_aioresponse: aioresponses
    ) -> None:
        """A local read makes exactly one GET and fills the three views."""
        mock_aioresponse.get(
            LOCAL_URL, status=200, payload={"meta": {"rc": "ok"}, "data": _mixed_records()}
        )

        bundle = await network_client.networks.get_legacy_network_config_bundle("default")

        assert sum(len(calls) for calls in mock_aioresponse.requests.values()) == 1
        ((method, url),) = mock_aioresponse.requests
        assert method == "GET"
        assert str(url) == LOCAL_URL
        assert isinstance(bundle, LegacyNetworkConfigBundle)
        assert [client.id for client in bundle.vpn_clients] == ["vpnc-1"]
        assert bundle.site_to_site_vpns == [
            {"id": "s2s-1", "name": "HQ", "vpn_type": "ipsec-vpn", "enabled": False},
            {"id": "s2s-2", "name": "Branch", "vpn_type": "openvpn-site", "enabled": True},
        ]
        assert bundle.wan_configs is not None
        assert [wan.id for wan in bundle.wan_configs] == ["wan-1", "wan-2"]
        assert bundle.wan_configs[1].enabled is False
        assert bundle.wan_error is None

    async def test_remote_one_get_returns_all_three_views(
        self, mock_aioresponse: aioresponses
    ) -> None:
        """A remote read goes through the connector and makes exactly one GET."""
        mock_aioresponse.get(REMOTE_URL, status=200, payload={"data": _mixed_records()})

        async with UniFiNetworkClient(
            auth=ApiKeyAuth(api_key="cloud-key"),
            connection_type=ConnectionType.REMOTE,
            console_id="cid-123",
        ) as client:
            bundle = await client.networks.get_legacy_network_config_bundle("default")

        assert sum(len(calls) for calls in mock_aioresponse.requests.values()) == 1
        ((method, url),) = mock_aioresponse.requests
        assert (method, str(url)) == ("GET", REMOTE_URL)
        assert [client.id for client in bundle.vpn_clients] == ["vpnc-1"]
        assert len(bundle.site_to_site_vpns) == 2
        assert bundle.wan_configs is not None
        assert len(bundle.wan_configs) == 2

    async def test_request_does_not_log_the_body(self, network_client: UniFiNetworkClient) -> None:
        """The single GET is sent with log_body=False on the legacy path."""
        get = AsyncMock(return_value={"data": _mixed_records()})
        network_client._get = get  # type: ignore[method-assign]

        await network_client.networks.get_legacy_network_config_bundle("default")

        get.assert_awaited_once_with(
            "/proxy/network/api/s/default/rest/networkconf", log_body=False
        )

    async def test_empty_site_name_raises_value_error(
        self, network_client: UniFiNetworkClient, mock_aioresponse: aioresponses
    ) -> None:
        """An empty site name raises before any request is sent."""
        with pytest.raises(ValueError, match="site_name is required"):
            await network_client.networks.get_legacy_network_config_bundle("")

        assert not mock_aioresponse.requests

    @pytest.mark.parametrize("remote", [False, True], ids=["local", "remote"])
    async def test_parity_with_the_three_single_methods(
        self, remote: bool, network_client: UniFiNetworkClient, mock_aioresponse: aioresponses
    ) -> None:
        """On one mixed payload each view equals the single method that returns it."""
        url = REMOTE_URL if remote else LOCAL_URL
        mock_aioresponse.get(
            url, status=200, payload={"meta": {"rc": "ok"}, "data": _mixed_records()}, repeat=True
        )

        if remote:
            async with UniFiNetworkClient(
                auth=ApiKeyAuth(api_key="cloud-key"),
                connection_type=ConnectionType.REMOTE,
                console_id="cid-123",
            ) as client:
                bundle, vpn_clients, site_vpns, wan_configs = await _all_four(client)
        else:
            bundle, vpn_clients, site_vpns, wan_configs = await _all_four(network_client)

        assert vpn_clients
        assert site_vpns
        assert wan_configs
        assert _declared(bundle.vpn_clients) == _declared(vpn_clients)
        assert all(isinstance(item, VpnClient) for item in bundle.vpn_clients)
        assert bundle.site_to_site_vpns == site_vpns
        assert bundle.wan_configs == wan_configs
        assert all(isinstance(item, LegacyWanConfig) for item in wan_configs)
        assert bundle.wan_error is None

    async def test_bare_list_payload(
        self, network_client: UniFiNetworkClient, mock_aioresponse: aioresponses
    ) -> None:
        """A bare list payload is accepted like in get_legacy_wan_configs."""
        mock_aioresponse.get(LOCAL_URL, status=200, payload=_mixed_records())

        bundle = await network_client.networks.get_legacy_network_config_bundle("default")

        assert len(bundle.vpn_clients) == 1
        assert len(bundle.site_to_site_vpns) == 2
        assert bundle.wan_configs is not None
        assert len(bundle.wan_configs) == 2

    @pytest.mark.parametrize(
        "payload",
        [
            {"data": None},
            {"meta": {"rc": "ok"}, "data": None},
            {"data": []},
            [],
            {},
        ],
        ids=["null-data", "null-data-meta", "empty-data", "empty-list", "empty-dict"],
    )
    async def test_empty_payloads_give_empty_views(
        self,
        payload: Any,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """No data is an empty bundle, not an error."""
        mock_aioresponse.get(LOCAL_URL, status=200, payload=payload)

        bundle = await network_client.networks.get_legacy_network_config_bundle("default")

        assert bundle == LegacyNetworkConfigBundle(
            vpn_clients=[], site_to_site_vpns=[], wan_configs=[]
        )

    async def test_empty_body_gives_empty_views(
        self, network_client: UniFiNetworkClient, mock_aioresponse: aioresponses
    ) -> None:
        """An empty response body is an empty bundle, as for get_legacy_wan_configs."""
        mock_aioresponse.get(LOCAL_URL, status=200, body="")

        bundle = await network_client.networks.get_legacy_network_config_bundle("default")

        assert bundle.vpn_clients == []
        assert bundle.site_to_site_vpns == []
        assert bundle.wan_configs == []

    async def test_non_vpn_non_wan_records_only(
        self, network_client: UniFiNetworkClient, mock_aioresponse: aioresponses
    ) -> None:
        """A site with only LAN networks has three empty views."""
        mock_aioresponse.get(
            LOCAL_URL,
            status=200,
            payload={"data": [{"_id": "lan", "name": "LAN", "purpose": "corporate"}]},
        )

        bundle = await network_client.networks.get_legacy_network_config_bundle("default")

        assert bundle.vpn_clients == []
        assert bundle.site_to_site_vpns == []
        assert bundle.wan_configs == []


async def _all_four(
    client: UniFiNetworkClient,
) -> tuple[LegacyNetworkConfigBundle, list[VpnClient], list[dict[str, Any]], list[Any]]:
    bundle = await client.networks.get_legacy_network_config_bundle("default")
    return (
        bundle,
        await client.vpn_clients.list_vpn_clients("default"),
        await client.vpn_clients.list_site_to_site_vpns("default"),
        await client.networks.get_legacy_wan_configs("default"),
    )


class TestFailureIsolation:
    """An invalid record fails only its own view."""

    async def test_invalid_wan_record_isolates_the_wan_view(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """An invalid WAN record gives wan_configs None and wan_error; VPN views are filled."""
        payload = {"data": [*_mixed_records(), _invalid_wan_record()]}
        mock_aioresponse.get(LOCAL_URL, status=200, payload=payload, repeat=True)

        bundle = await network_client.networks.get_legacy_network_config_bundle("default")

        assert bundle.wan_configs is None
        assert isinstance(bundle.wan_error, UniFiResponseError)
        assert bundle.wan_error.status_code == 200
        assert "failed validation" in bundle.wan_error.message
        assert bundle.wan_error.response_body is None
        assert bundle.wan_error.__cause__ is None
        assert bundle.wan_error.__context__ is None
        assert bundle.wan_error.__traceback__ is None
        assert [client.id for client in bundle.vpn_clients] == ["vpnc-1"]
        assert [tunnel["id"] for tunnel in bundle.site_to_site_vpns] == ["s2s-1", "s2s-2"]

        # The single methods behave the same way: only the WAN read fails.
        with pytest.raises(UniFiResponseError) as single:
            await network_client.networks.get_legacy_wan_configs("default")
        assert single.value.message == bundle.wan_error.message
        assert _declared(bundle.vpn_clients) == _declared(
            await network_client.vpn_clients.list_vpn_clients("default")
        )
        assert bundle.site_to_site_vpns == await network_client.vpn_clients.list_site_to_site_vpns(
            "default"
        )

    async def test_invalid_vpn_client_is_skipped(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """An invalid vpn-client record is skipped with a sanitized debug line."""
        caplog.set_level(logging.DEBUG)
        payload = {"data": [_invalid_vpn_client_record(), *_mixed_records()]}
        mock_aioresponse.get(LOCAL_URL, status=200, payload=payload, repeat=True)

        bundle = await network_client.networks.get_legacy_network_config_bundle("default")

        assert [client.id for client in bundle.vpn_clients] == ["vpnc-1"]
        assert bundle.wan_configs is not None
        assert bundle.wan_error is None
        assert "Skipping invalid VPN client item (ValidationError: name)" in caplog.text
        assert SECRETS["vpn_client_bad"] not in caplog.text
        assert _declared(bundle.vpn_clients) == _declared(
            await network_client.vpn_clients.list_vpn_clients("default")
        )


class TestRaisedErrors:
    """Request, envelope and meta errors still raise from the method."""

    async def test_meta_error_raises_api_error_with_code(
        self, network_client: UniFiNetworkClient, mock_aioresponse: aioresponses
    ) -> None:
        """meta.rc == 'error' raises UniFiAPIError carrying the machine code."""
        mock_aioresponse.get(
            LOCAL_URL,
            status=200,
            payload={"meta": {"rc": "error", "msg": "api.err.NoPermission"}, "data": []},
        )

        with pytest.raises(UniFiAPIError) as exc_info:
            await network_client.networks.get_legacy_network_config_bundle("default")

        assert exc_info.value.status_code == 200
        assert exc_info.value.api_error_code == "api.err.NoPermission"

    async def test_meta_error_message_is_sanitized(
        self, network_client: UniFiNetworkClient, mock_aioresponse: aioresponses
    ) -> None:
        """A meta.msg that is not an error code is dropped from the raised error."""
        mock_aioresponse.get(
            LOCAL_URL,
            status=200,
            payload={"meta": {"rc": "error", "msg": SECRETS["meta_msg"]}, "data": []},
        )

        with pytest.raises(UniFiAPIError) as exc_info:
            await network_client.networks.get_legacy_network_config_bundle("default")

        err = exc_info.value
        assert err.api_error_code is None
        assert err.response_body is None
        _assert_no_secrets(f"{err!s} {err!r}")

    @pytest.mark.parametrize(
        "payload",
        [
            {"data": "not-a-list"},
            {"data": {"_id": "x"}},
            {"data": [1, "two"]},
            {"data": [{"_id": "ok"}, "bad"]},
            "plain-string",
            7,
        ],
        ids=["str-data", "dict-data", "scalar-items", "mixed-items", "str-payload", "int-payload"],
    )
    async def test_malformed_envelope_raises_response_error(
        self,
        payload: Any,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """A malformed envelope raises UniFiResponseError, as get_legacy_wan_configs does."""
        mock_aioresponse.get(LOCAL_URL, status=200, payload=payload, repeat=True)

        with pytest.raises(UniFiResponseError) as exc_info:
            await network_client.networks.get_legacy_network_config_bundle("default")
        with pytest.raises(UniFiResponseError):
            await network_client.networks.get_legacy_wan_configs("default")

        assert exc_info.value.status_code == 200
        assert exc_info.value.response_body is None

    async def test_authentication_error_propagates(
        self, network_client: UniFiNetworkClient, mock_aioresponse: aioresponses
    ) -> None:
        """HTTP 401 raises UniFiAuthenticationError."""
        mock_aioresponse.get(LOCAL_URL, status=401, body="Unauthorized")

        with pytest.raises(UniFiAuthenticationError) as exc_info:
            await network_client.networks.get_legacy_network_config_bundle("default")

        assert exc_info.value.status_code == 401

    async def test_transport_and_http_errors_propagate(
        self, network_client: UniFiNetworkClient, mock_aioresponse: aioresponses
    ) -> None:
        """404, 429, 500, bad JSON, timeout and connection errors raise from the method."""
        mock_aioresponse.get(LOCAL_URL, status=404, body="Not Found")
        with pytest.raises(UniFiNotFoundError):
            await network_client.networks.get_legacy_network_config_bundle("default")

        mock_aioresponse.get(LOCAL_URL, status=429, headers={"Retry-After": "30"}, body="Slow")
        with pytest.raises(UniFiRateLimitError):
            await network_client.networks.get_legacy_network_config_bundle("default")

        mock_aioresponse.get(LOCAL_URL, status=500, body="Server Error")
        with pytest.raises(UniFiResponseError) as err_500:
            await network_client.networks.get_legacy_network_config_bundle("default")
        assert err_500.value.status_code == 500

        mock_aioresponse.get(
            LOCAL_URL, status=200, body="{not-valid-json", content_type="application/json"
        )
        with pytest.raises(UniFiResponseError):
            await network_client.networks.get_legacy_network_config_bundle("default")

        mock_aioresponse.get(LOCAL_URL, exception=TimeoutError("timed out"))
        with pytest.raises(UniFiTimeoutError):
            await network_client.networks.get_legacy_network_config_bundle("default")

        mock_aioresponse.get(LOCAL_URL, exception=aiohttp.ClientError("network down"))
        with pytest.raises(UniFiConnectionError):
            await network_client.networks.get_legacy_network_config_bundle("default")


class TestSecrets:
    """Raw networkconf secrets never reach logs, errors or the projected views."""

    async def test_valid_payload_leaks_no_secret(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Debug logs and the WAN and site-to-site views carry no secret."""
        caplog.set_level(logging.DEBUG)
        mock_aioresponse.get(LOCAL_URL, status=200, payload={"data": _mixed_records()})

        bundle = await network_client.networks.get_legacy_network_config_bundle("default")

        assert bundle.wan_configs
        assert bundle.site_to_site_vpns
        _assert_no_secrets(caplog.text)
        _assert_no_secrets(repr(bundle))
        assert [client.model_extra for client in bundle.vpn_clients] == [{}]
        _assert_no_secrets(str([client.model_dump() for client in bundle.vpn_clients]))
        for wan in bundle.wan_configs:
            assert wan.model_extra is None
        for tunnel in bundle.site_to_site_vpns:
            assert set(tunnel) == {"id", "name", "vpn_type", "enabled"}

    async def test_invalid_records_leak_no_secret(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """An invalid WAN and an invalid vpn-client record leak nothing via logs or wan_error."""
        caplog.set_level(logging.DEBUG)
        payload = {"data": [*_mixed_records(), _invalid_wan_record(), _invalid_vpn_client_record()]}
        mock_aioresponse.get(LOCAL_URL, status=200, payload=payload)

        bundle = await network_client.networks.get_legacy_network_config_bundle("default")

        assert bundle.wan_configs is None
        assert bundle.wan_error is not None
        _assert_no_secrets(caplog.text)
        _assert_no_secrets(str(bundle.wan_error))
        _assert_no_secrets(repr(bundle.wan_error))
        _assert_no_secrets(repr(bundle.site_to_site_vpns))
        assert bundle.wan_error.response_body is None

    async def test_error_paths_leak_no_secret(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Meta-error and malformed-envelope errors carry no secret from the response."""
        caplog.set_level(logging.DEBUG)
        mock_aioresponse.get(
            LOCAL_URL,
            status=200,
            payload={
                "meta": {"rc": "error", "msg": f"boom {SECRETS['meta_msg']}"},
                "data": _mixed_records(),
            },
        )
        with pytest.raises(UniFiAPIError) as meta_err:
            await network_client.networks.get_legacy_network_config_bundle("default")

        mock_aioresponse.get(
            LOCAL_URL,
            status=200,
            payload={"data": [*_mixed_records(), "malformed"]},
        )
        with pytest.raises(UniFiResponseError) as malformed_err:
            await network_client.networks.get_legacy_network_config_bundle("default")

        for err in (meta_err.value, malformed_err.value):
            _assert_no_secrets(f"{err!s} {err!r}")
            assert err.response_body is None
        _assert_no_secrets(caplog.text)
