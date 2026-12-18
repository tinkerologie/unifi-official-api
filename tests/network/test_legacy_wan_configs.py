"""Tests for NetworksEndpoint.get_legacy_wan_configs and LegacyWanConfig model."""

from __future__ import annotations

import logging
from typing import Any

import aiohttp
import pytest
from aioresponses import aioresponses
from pydantic import ValidationError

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
    LegacyWanConfig,
    UniFiNetworkClient,
    WanLoadBalanceType,
)
from unifi_official_api.network.models import (
    LegacyWanConfig as ModelsLegacyWanConfig,
)
from unifi_official_api.network.models import (
    WanLoadBalanceType as ModelsWanLoadBalanceType,
)

LOCAL_URL = "https://192.168.1.1/proxy/network/api/s/default/rest/networkconf"
REMOTE_URL = (
    "https://api.ui.com/v1/connector/consoles/cid-123/network/api/s/default/rest/networkconf"
)

_SECRET_FIELDS: dict[str, Any] = {
    "x_wan_password": "fake-pppoe-password",
    "wan_password": "fake-wan-password",
    "x_ipsec_pre_shared_key": "fake-ipsec-psk",
    "x_openvpn_shared_secret_key": "fake-ovpn-secret",
    "radius_secret": "fake-radius-secret",
    "x_radius_secret": "fake-x-radius-secret",
    "x_authkey": "fake-auth-key",
    "x_passphrase": "fake-passphrase",
    "wan_dns1": "1.1.1.1",
    "arbitrary_extra_field": "should-not-leak",
}


class TestLegacyWanExports:
    """Tests for public exports of LegacyWanConfig and WanLoadBalanceType."""

    def test_public_exports_match_models_package(self) -> None:
        """LegacyWanConfig and WanLoadBalanceType are exported from network and network.models."""
        assert LegacyWanConfig is ModelsLegacyWanConfig
        assert WanLoadBalanceType is ModelsWanLoadBalanceType
        assert WanLoadBalanceType.WEIGHTED == "weighted"
        assert WanLoadBalanceType.FAILOVER_ONLY == "failover-only"


class TestLegacyWanConfigModel:
    """Unit tests for LegacyWanConfig strict allowlist validation and coercions."""

    def test_strips_secrets_and_ignores_extra_fields(self) -> None:
        """Secrets and unknown extra keys never reach model_extra or model_dump()."""
        raw_payload: dict[str, Any] = {
            "_id": "wan-1",
            "name": "Primary Fiber",
            "enabled": True,
            "purpose": "wan",
            "wan_networkgroup": "WAN",
            "wan_load_balance_type": "weighted",
            "wan_load_balance_weight": 75,
            "wan_failover_priority": 1,
            **_SECRET_FIELDS,
        }

        config = LegacyWanConfig.model_validate(raw_payload)

        assert config.id == "wan-1"
        assert config.name == "Primary Fiber"
        assert config.enabled is True
        assert config.purpose == "wan"
        assert config.wan_networkgroup == "WAN"
        assert config.wan_load_balance_type is WanLoadBalanceType.WEIGHTED
        assert config.wan_load_balance_weight == 75
        assert config.wan_failover_priority == 1
        assert config.model_extra is None

        dumped = config.model_dump()
        dumped_json = config.model_dump(mode="json")
        assert set(dumped) == {
            "id",
            "name",
            "enabled",
            "purpose",
            "wan_networkgroup",
            "wan_load_balance_type",
            "wan_load_balance_weight",
            "wan_failover_priority",
        }
        for secret_key in _SECRET_FIELDS:
            assert secret_key not in dumped
            assert secret_key not in dumped_json

    def test_omitted_and_null_balancing_fields_stay_none(self) -> None:
        """Omitted or null balancing fields are preserved as None without defaults."""
        omitted = LegacyWanConfig.model_validate({"_id": "wan-1", "purpose": "wan"})
        assert omitted.enabled is True
        assert omitted.name is None
        assert omitted.wan_networkgroup is None
        assert omitted.wan_load_balance_type is None
        assert omitted.wan_load_balance_weight is None
        assert omitted.wan_failover_priority is None

        nulls = LegacyWanConfig.model_validate(
            {
                "id": "wan-2",
                "enabled": None,
                "purpose": None,
                "wan_networkgroup": "WAN2",
                "wan_load_balance_type": None,
                "wan_load_balance_weight": None,
                "wan_failover_priority": None,
            }
        )
        assert nulls.id == "wan-2"
        assert nulls.enabled is True
        assert nulls.purpose is None
        assert nulls.wan_networkgroup == "WAN2"
        assert nulls.wan_load_balance_type is None
        assert nulls.wan_load_balance_weight is None
        assert nulls.wan_failover_priority is None

    def test_explicit_false_enabled_is_preserved(self) -> None:
        """Explicit enabled=False stays False."""
        config = LegacyWanConfig.model_validate(
            {"_id": "wan-1", "enabled": False, "purpose": "wan"}
        )
        assert config.enabled is False

    @pytest.mark.parametrize(
        "bad_value",
        [True, False, "50", "abc", 1.5, [1], {"v": 1}],
        ids=["bool-true", "bool-false", "str-num", "str-alpha", "float", "list", "dict"],
    )
    def test_booleans_and_non_integers_rejected_to_none(self, bad_value: Any) -> None:
        """Booleans and non-integers for weight and priority become None instead of coercing."""
        config = LegacyWanConfig.model_validate(
            {
                "_id": "wan-1",
                "purpose": "wan",
                "wan_load_balance_weight": bad_value,
                "wan_failover_priority": bad_value,
            }
        )
        assert config.wan_load_balance_weight is None
        assert config.wan_failover_priority is None

    def test_zero_weight_and_priority_preserved(self) -> None:
        """Zero integer weight/priority is preserved rather than treated as falsy."""
        config = LegacyWanConfig.model_validate(
            {
                "_id": "wan-1",
                "purpose": "wan",
                "wan_load_balance_weight": 0,
                "wan_failover_priority": 0,
            }
        )
        assert config.wan_load_balance_weight == 0
        assert config.wan_failover_priority == 0

    def test_unknown_load_balance_type_preserved_as_raw_str(self) -> None:
        """Unknown firmware wan_load_balance_type strings remain raw str without error."""
        config = LegacyWanConfig.model_validate(
            {
                "_id": "wan-1",
                "purpose": "wan",
                "wan_load_balance_type": "adaptive-future-mode",
            }
        )
        assert type(config.wan_load_balance_type) is str
        assert config.wan_load_balance_type == "adaptive-future-mode"

    def test_non_mapping_input_raises_validation_error(self) -> None:
        """Non-mapping input is rejected cleanly by Pydantic validation."""
        with pytest.raises(ValidationError):
            LegacyWanConfig.model_validate("not-a-mapping")

    def test_blank_underscore_id_falls_back_to_id(self) -> None:
        """Empty _id falls back to id when projecting fields."""
        config = LegacyWanConfig.model_validate({"_id": "", "id": "wan-fallback", "purpose": "wan"})
        assert config.id == "wan-fallback"


class TestNetworksGetLegacyWanConfigs:
    """Tests for NetworksEndpoint.get_legacy_wan_configs."""

    async def test_weighted_dual_wan_and_non_wan_filtering(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Filters to WAN records only and parses weighted dual-WAN (75/25) configs."""
        payload = {
            "meta": {"rc": "ok"},
            "data": [
                {
                    "_id": "corp-1",
                    "name": "Default LAN",
                    "purpose": "corporate",
                    "enabled": True,
                    "ip_subnet": "192.168.1.1/24",
                    "wan_networkgroup": "",
                },
                {
                    "_id": "guest-1",
                    "name": "Guest WiFi",
                    "purpose": "guest",
                    "enabled": True,
                    "wan_networkgroup": None,
                },
                {
                    "_id": "vpn-1",
                    "name": "Office VPN",
                    "purpose": "vpn-client",
                    "enabled": True,
                    "x_openvpn_shared_secret_key": "fake-ovpn-secret",
                },
                {
                    "_id": "s2s-1",
                    "name": "Site VPN",
                    "purpose": "site-vpn",
                    "x_ipsec_pre_shared_key": "fake-ipsec-psk",
                },
                {
                    "_id": "wan-1",
                    "name": "Fiber Primary",
                    "enabled": True,
                    "purpose": "wan",
                    "wan_networkgroup": "WAN",
                    "wan_load_balance_type": "weighted",
                    "wan_load_balance_weight": 75,
                    **_SECRET_FIELDS,
                },
                {
                    "id": "wan-2",
                    "name": "Cable Backup",
                    "enabled": True,
                    "purpose": "wan2",
                    "wan_networkgroup": "WAN2",
                    "wan_load_balance_type": "weighted",
                    "wan_load_balance_weight": 25,
                    **_SECRET_FIELDS,
                },
            ],
        }
        mock_aioresponse.get(LOCAL_URL, status=200, payload=payload)

        configs = await network_client.networks.get_legacy_wan_configs("default")

        assert len(configs) == 2
        assert configs[0] == LegacyWanConfig(
            id="wan-1",
            name="Fiber Primary",
            enabled=True,
            purpose="wan",
            wan_networkgroup="WAN",
            wan_load_balance_type=WanLoadBalanceType.WEIGHTED,
            wan_load_balance_weight=75,
            wan_failover_priority=None,
        )
        assert configs[0].wan_load_balance_type is WanLoadBalanceType.WEIGHTED
        assert configs[1] == LegacyWanConfig(
            id="wan-2",
            name="Cable Backup",
            enabled=True,
            purpose="wan2",
            wan_networkgroup="WAN2",
            wan_load_balance_type=WanLoadBalanceType.WEIGHTED,
            wan_load_balance_weight=25,
            wan_failover_priority=None,
        )
        for cfg in configs:
            dumped = cfg.model_dump()
            for secret_key in _SECRET_FIELDS:
                assert secret_key not in dumped

    async def test_failover_only_dual_wan(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Parses failover-only dual-WAN configs with failover priorities."""
        mock_aioresponse.get(
            LOCAL_URL,
            status=200,
            payload={
                "meta": {"rc": "ok"},
                "data": [
                    {
                        "_id": "wan-1",
                        "name": "WAN1",
                        "purpose": "wan",
                        "wan_networkgroup": "WAN",
                        "wan_load_balance_type": "failover-only",
                        "wan_failover_priority": 1,
                    },
                    {
                        "_id": "wan-2",
                        "name": "WAN2",
                        "purpose": "wan2",
                        "wan_networkgroup": "WAN2",
                        "wan_load_balance_type": "failover-only",
                        "wan_failover_priority": 2,
                    },
                ],
            },
        )

        configs = await network_client.networks.get_legacy_wan_configs("default")

        assert len(configs) == 2
        assert configs[0].wan_load_balance_type is WanLoadBalanceType.FAILOVER_ONLY
        assert configs[0].wan_failover_priority == 1
        assert configs[0].wan_load_balance_weight is None
        assert configs[1].wan_load_balance_type is WanLoadBalanceType.FAILOVER_ONLY
        assert configs[1].wan_failover_priority == 2
        assert configs[1].wan_load_balance_weight is None

    async def test_three_wan_hybrid_disabled_and_missing_fields(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Handles 3-WAN hybrid setup, disabled WAN, wan_networkgroup-only match, and missing fields."""
        mock_aioresponse.get(
            LOCAL_URL,
            status=200,
            payload={
                "data": [
                    {
                        "_id": "wan-1",
                        "name": "WAN1 Fiber",
                        "purpose": "wan",
                        "wan_networkgroup": "WAN",
                        "wan_load_balance_type": "weighted",
                        "wan_load_balance_weight": 60,
                        "wan_failover_priority": 1,
                    },
                    {
                        "_id": "wan-2",
                        "name": "WAN2 Cable",
                        "enabled": False,
                        "purpose": "wan2",
                        "wan_networkgroup": "WAN2",
                        "wan_load_balance_type": "weighted",
                        "wan_load_balance_weight": 40,
                        "wan_failover_priority": 2,
                    },
                    {
                        "_id": "wan-3",
                        "name": "WAN3 LTE",
                        # No purpose, matched via wan_networkgroup; balancing fields omitted
                        "wan_networkgroup": "WAN3",
                    },
                ]
            },
        )

        configs = await network_client.networks.get_legacy_wan_configs("default")

        assert len(configs) == 3
        assert configs[0].enabled is True
        assert configs[0].wan_load_balance_weight == 60
        assert configs[1].enabled is False
        assert configs[1].wan_load_balance_weight == 40
        assert configs[2].enabled is True
        assert configs[2].purpose is None
        assert configs[2].wan_networkgroup == "WAN3"
        assert configs[2].wan_load_balance_type is None
        assert configs[2].wan_load_balance_weight is None
        assert configs[2].wan_failover_priority is None

    async def test_remote_connector_routing(self, mock_aioresponse: aioresponses) -> None:
        """Queries remote Site Manager connector rest/networkconf path without /proxy."""
        mock_aioresponse.get(
            REMOTE_URL,
            status=200,
            payload={
                "meta": {"rc": "ok"},
                "data": [
                    {
                        "_id": "wan-remote",
                        "name": "Remote WAN",
                        "purpose": "wan",
                        "wan_networkgroup": "WAN",
                        "wan_load_balance_type": "failover-only",
                        "wan_failover_priority": 1,
                    }
                ],
            },
        )

        async with UniFiNetworkClient(
            auth=ApiKeyAuth(api_key="cloud-key"),
            connection_type=ConnectionType.REMOTE,
            console_id="cid-123",
        ) as client:
            configs = await client.networks.get_legacy_wan_configs("default")

        assert len(configs) == 1
        assert configs[0].id == "wan-remote"
        assert configs[0].wan_load_balance_type is WanLoadBalanceType.FAILOVER_ONLY

    async def test_bare_list_payload_supported(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Supports bare list payloads in addition to {'data': [...]} envelopes."""
        mock_aioresponse.get(
            LOCAL_URL,
            status=200,
            payload=[
                {
                    "_id": "wan-bare",
                    "purpose": "wan",
                    "wan_load_balance_type": "future-mode",
                }
            ],
        )

        configs = await network_client.networks.get_legacy_wan_configs("default")

        assert len(configs) == 1
        assert configs[0].id == "wan-bare"
        assert type(configs[0].wan_load_balance_type) is str
        assert configs[0].wan_load_balance_type == "future-mode"

    async def test_omits_secrets_from_debug_logs(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Passes log_body=False so raw networkconf secrets never appear in DEBUG logs."""
        caplog.set_level(logging.DEBUG)
        mock_aioresponse.get(
            LOCAL_URL,
            status=200,
            payload={
                "data": [
                    {
                        "_id": "wan-1",
                        "purpose": "wan",
                        "x_wan_password": "secret-should-not-be-logged",
                    }
                ]
            },
        )

        configs = await network_client.networks.get_legacy_wan_configs("default")

        assert len(configs) == 1
        assert "secret-should-not-be-logged" not in caplog.text

    @pytest.mark.parametrize(
        "response_kwargs",
        [
            {"payload": []},
            {"payload": {"meta": {"rc": "ok"}, "data": []}},
            {"payload": {"meta": {"rc": "ok"}, "data": None}},
            {"payload": {}},
            {"body": ""},
        ],
        ids=["empty-list", "empty-data-list", "null-data", "empty-dict", "empty-body"],
    )
    async def test_empty_responses_return_empty_list(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        response_kwargs: dict[str, object],
    ) -> None:
        """Empty payloads return an empty list."""
        mock_aioresponse.get(LOCAL_URL, status=200, **response_kwargs)  # type: ignore[arg-type]

        assert await network_client.networks.get_legacy_wan_configs("default") == []

    @pytest.mark.parametrize(
        "malformed",
        [
            {"data": "not-a-list"},
            {"data": {"_id": "wan-1"}},
            {"data": ["not-a-dict"]},
            {"data": [123, None]},
            ["not-a-dict"],
            123,
            "unexpected-string",
        ],
        ids=[
            "data-str",
            "data-dict",
            "data-str-item",
            "data-non-dict-items",
            "bare-non-dict-list",
            "bare-int",
            "bare-str",
        ],
    )
    async def test_malformed_non_list_or_non_dict_raises_response_error(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        malformed: object,
    ) -> None:
        """Malformed, non-list, or non-dict payloads raise UniFiResponseError."""
        mock_aioresponse.get(LOCAL_URL, status=200, payload=malformed)

        with pytest.raises(UniFiResponseError) as exc_info:
            await network_client.networks.get_legacy_wan_configs("default")

        assert exc_info.value.status_code == 200

    async def test_invalid_wan_record_raises_sanitized_response_error(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """A WAN record missing a valid id raises sanitized UniFiResponseError without secrets."""
        mock_aioresponse.get(
            LOCAL_URL,
            status=200,
            payload={
                "data": [
                    {
                        "purpose": "wan",
                        "wan_networkgroup": "WAN",
                        "x_wan_password": "do-not-leak-secret",
                    }
                ]
            },
        )

        with pytest.raises(UniFiResponseError) as exc_info:
            await network_client.networks.get_legacy_wan_configs("default")

        err = exc_info.value
        assert err.status_code == 200
        assert "failed validation" in err.message
        assert "do-not-leak-secret" not in err.message
        assert err.__cause__ is None
        assert err.__context__ is None

    async def test_classic_meta_rc_error_raises_api_error(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """HTTP 200 meta.rc == 'error' raises UniFiAPIError preserving meta.msg."""
        mock_aioresponse.get(
            LOCAL_URL,
            status=200,
            payload={
                "meta": {"rc": "error", "msg": "api.err.Invalid"},
                "data": [],
            },
        )

        with pytest.raises(UniFiAPIError) as exc_info:
            await network_client.networks.get_legacy_wan_configs("default")

        assert exc_info.value.status_code == 200
        assert exc_info.value.message == "api.err.Invalid"
        assert exc_info.value.api_error_code == "api.err.Invalid"

    async def test_classic_meta_rc_error_blank_msg_uses_default(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """HTTP 200 meta.rc == 'error' without msg uses default error message."""
        mock_aioresponse.get(
            LOCAL_URL,
            status=200,
            payload={"meta": {"rc": "error", "msg": "   "}, "data": []},
        )

        with pytest.raises(UniFiAPIError) as exc_info:
            await network_client.networks.get_legacy_wan_configs("default")

        assert exc_info.value.status_code == 200
        assert exc_info.value.message == "UniFi Classic API returned an error"
        assert exc_info.value.api_error_code is None

    async def test_non_dict_meta_does_not_fail_valid_data(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Non-dict meta field does not prevent parsing valid WAN data."""
        mock_aioresponse.get(
            LOCAL_URL,
            status=200,
            payload={"meta": "ok", "data": [{"_id": "wan-1", "purpose": "wan"}]},
        )

        configs = await network_client.networks.get_legacy_wan_configs("default")
        assert len(configs) == 1
        assert configs[0].id == "wan-1"

    @pytest.mark.parametrize(
        ("record", "expected_included"),
        [
            (
                {
                    "_id": "vpn-wan-group",
                    "purpose": "vpn-client",
                    "wan_networkgroup": "WAN",
                },
                False,
            ),
            (
                {
                    "_id": "corp-lan-group",
                    "purpose": "corporate",
                    "wan_networkgroup": "LAN",
                },
                False,
            ),
            (
                {
                    "_id": "guest-wan2-group",
                    "purpose": "guest",
                    "wan_networkgroup": "WAN2",
                },
                False,
            ),
            (
                {
                    "_id": "vlan-wan-group",
                    "purpose": "vlan-only",
                    "wan_networkgroup": "WAN",
                },
                False,
            ),
            (
                {
                    "_id": "remote-vpn-wan-group",
                    "purpose": "remote-user-vpn",
                    "wan_networkgroup": "WAN",
                },
                False,
            ),
            (
                {
                    "_id": "site-vpn-wan-group",
                    "purpose": "site-vpn",
                    "wan_networkgroup": "WAN",
                },
                False,
            ),
            (
                {
                    "_id": "no-purpose-wan2",
                    "wan_networkgroup": "WAN2",
                },
                True,
            ),
            (
                {
                    "_id": "unknown-purpose-wan",
                    "purpose": "custom-uplink",
                    "wan_networkgroup": "WAN",
                },
                True,
            ),
            (
                {
                    "_id": "unknown-purpose-lan",
                    "purpose": "custom-segment",
                    "wan_networkgroup": "LAN",
                },
                False,
            ),
            (
                {
                    "_id": "no-purpose-lan",
                    "wan_networkgroup": "LAN",
                },
                False,
            ),
            (
                {
                    "_id": "empty-purpose-wan-lower",
                    "purpose": "",
                    "wan_networkgroup": "wan2",
                },
                True,
            ),
            (
                {
                    "_id": "corp-wan-group",
                    "purpose": "corporate",
                    "wan_networkgroup": "WAN",
                },
                False,
            ),
            (
                {
                    "_id": "wan2-purpose-lan-group",
                    "purpose": "wan2",
                    "wan_networkgroup": "LAN",
                },
                True,
            ),
        ],
        ids=[
            "vpn-client-plus-wan-excluded",
            "corporate-plus-lan-excluded",
            "guest-plus-wan2-excluded",
            "vlan-only-plus-wan-excluded",
            "remote-user-vpn-plus-wan-excluded",
            "site-vpn-plus-wan-excluded",
            "no-purpose-plus-wan2-included",
            "unknown-purpose-plus-wan-included",
            "unknown-purpose-plus-lan-excluded",
            "no-purpose-plus-lan-excluded",
            "empty-purpose-plus-lowercase-wan-included",
            "corporate-plus-wan-excluded",
            "wan2-purpose-plus-lan-group-included",
        ],
    )
    async def test_wan_filter_contradictory_and_edge_records(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        record: dict[str, Any],
        expected_included: bool,
    ) -> None:
        """Known non-WAN purposes exclude WAN groups; fallback requires WAN* group."""
        mock_aioresponse.get(LOCAL_URL, status=200, payload={"data": [record]})

        configs = await network_client.networks.get_legacy_wan_configs("default")

        expected_ids = [record["_id"]] if expected_included else []
        assert [cfg.id for cfg in configs] == expected_ids

    @pytest.mark.parametrize(
        "meta_msg",
        [
            "password=FAKE-NOT-A-SECRET",
            "api.err.Invalid password=FAKE-NOT-A-SECRET",
            "api.err.Bad\npassword=FAKE-NOT-A-SECRET",
        ],
        ids=["raw-secret", "prefix-plus-secret", "multiline-secret"],
    )
    async def test_classic_meta_rc_error_drops_non_code_msg(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        meta_msg: str,
    ) -> None:
        """Arbitrary meta.msg values are replaced with a generic error and api_error_code=None."""
        mock_aioresponse.get(
            LOCAL_URL,
            status=200,
            payload={"meta": {"rc": "error", "msg": meta_msg}, "data": []},
        )

        with pytest.raises(UniFiAPIError) as exc_info:
            await network_client.networks.get_legacy_wan_configs("default")

        exc = exc_info.value
        assert type(exc) is UniFiAPIError
        assert exc.status_code == 200
        assert exc.message == "UniFi Classic API returned an error"
        assert exc.api_error_code is None
        assert "FAKE-NOT-A-SECRET" not in str(exc)
        assert "FAKE-NOT-A-SECRET" not in repr(exc)
        assert "FAKE-NOT-A-SECRET" not in exc.message

    async def test_classic_meta_rc_error_preserves_machine_code(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Valid api.err.* machine codes remain in message and api_error_code."""
        mock_aioresponse.get(
            LOCAL_URL,
            status=200,
            payload={"meta": {"rc": "error", "msg": "api.err.NoPermission"}, "data": []},
        )

        with pytest.raises(UniFiAPIError) as exc_info:
            await network_client.networks.get_legacy_wan_configs("default")

        exc = exc_info.value
        assert type(exc) is UniFiAPIError
        assert exc.status_code == 200
        assert exc.message == "api.err.NoPermission"
        assert exc.api_error_code == "api.err.NoPermission"

    async def test_http_auth_and_transport_errors_propagate(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """HTTP 401/403/404/429/500, invalid JSON, timeout, and connection errors propagate."""
        mock_aioresponse.get(LOCAL_URL, status=401, body="Unauthorized")
        with pytest.raises(UniFiAuthenticationError) as err_401:
            await network_client.networks.get_legacy_wan_configs("default")
        assert err_401.value.status_code == 401

        mock_aioresponse.get(LOCAL_URL, status=403, body="Forbidden")
        with pytest.raises(UniFiAuthenticationError) as err_403:
            await network_client.networks.get_legacy_wan_configs("default")
        assert err_403.value.status_code == 403

        mock_aioresponse.get(LOCAL_URL, status=404, body="Not Found")
        with pytest.raises(UniFiNotFoundError) as err_404:
            await network_client.networks.get_legacy_wan_configs("default")
        assert err_404.value.status_code == 404

        mock_aioresponse.get(LOCAL_URL, status=429, headers={"Retry-After": "30"}, body="Slow down")
        with pytest.raises(UniFiRateLimitError) as err_429:
            await network_client.networks.get_legacy_wan_configs("default")
        assert err_429.value.status_code == 429

        mock_aioresponse.get(LOCAL_URL, status=500, body="Server Error")
        with pytest.raises(UniFiResponseError) as err_500:
            await network_client.networks.get_legacy_wan_configs("default")
        assert err_500.value.status_code == 500

        mock_aioresponse.get(
            LOCAL_URL, status=200, body="{not-valid-json", content_type="application/json"
        )
        with pytest.raises(UniFiResponseError):
            await network_client.networks.get_legacy_wan_configs("default")

        mock_aioresponse.get(LOCAL_URL, exception=TimeoutError("timed out"))
        with pytest.raises(UniFiTimeoutError):
            await network_client.networks.get_legacy_wan_configs("default")

        mock_aioresponse.get(LOCAL_URL, exception=aiohttp.ClientError("network down"))
        with pytest.raises(UniFiConnectionError):
            await network_client.networks.get_legacy_wan_configs("default")

    async def test_empty_site_name_raises_value_error(
        self,
        network_client: UniFiNetworkClient,
    ) -> None:
        """Empty site_name raises ValueError before sending any HTTP request."""
        with pytest.raises(ValueError, match="site_name is required"):
            await network_client.networks.get_legacy_wan_configs("")
