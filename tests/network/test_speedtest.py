"""Tests for UniFi Network speedtest endpoint, models, and Classic meta.rc errors."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import aiohttp
import pytest
from aioresponses import CallbackResult, aioresponses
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
    UniFiUnsupportedError,
)
from unifi_official_api.network import (
    SpeedtestEndpoint,
    SpeedtestResult,
    SpeedtestTriggerResult,
    UniFiNetworkClient,
)
from unifi_official_api.network.endpoints import SpeedtestEndpoint as EndpointsSpeedtestEndpoint


class TestClassicMetaErrorHandling:
    """Tests for HTTP 200 Classic API meta.rc == 'error' envelope detection."""

    async def test_http_200_meta_rc_error_raises_unifi_api_error_with_msg(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """HTTP 200 response with meta.rc == 'error' raises UniFiAPIError preserving meta.msg."""
        mock_aioresponse.post(
            "https://192.168.1.1/proxy/network/api/s/default/cmd/stamgr",
            status=200,
            payload={"meta": {"rc": "error", "msg": "api.err.Invalid"}, "data": []},
        )

        with pytest.raises(UniFiAPIError) as exc_info:
            await network_client.clients.block("default", "00:11:22:33:44:55")

        err = exc_info.value
        assert isinstance(err, UniFiResponseError)
        assert err.status_code == 200
        assert err.message == "api.err.Invalid"
        assert err.api_error_code == "api.err.Invalid"

    async def test_http_200_meta_rc_error_without_msg_uses_default_message(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """HTTP 200 meta.rc == 'error' with missing msg raises UniFiAPIError cleanly."""
        mock_aioresponse.post(
            "https://192.168.1.1/proxy/network/api/s/default/cmd/stamgr",
            status=200,
            payload={"meta": {"rc": "error"}, "data": []},
        )

        with pytest.raises(UniFiAPIError) as exc_info:
            await network_client.clients.block("default", "00:11:22:33:44:55")

        err = exc_info.value
        assert err.status_code == 200
        assert err.api_error_code is None
        assert err.message

    async def test_http_200_meta_rc_ok_succeeds(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """HTTP 200 response with meta.rc == 'ok' succeeds without raising."""
        mock_aioresponse.post(
            "https://192.168.1.1/proxy/network/api/s/default/cmd/stamgr",
            status=200,
            payload={"meta": {"rc": "ok"}, "data": []},
        )

        result = await network_client.clients.block("default", "00:11:22:33:44:55")

        assert result is True

    async def test_mislabeled_json_meta_rc_error_raises_unifi_api_error(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """HTTP 200 text/plain JSON with meta.rc == 'error' on cmd/devmgr raises UniFiAPIError."""
        mock_aioresponse.post(
            "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr",
            status=200,
            body='{"meta": {"rc": "error", "msg": "api.err.Mislabeled"}, "data": []}',
            content_type="text/plain",
        )

        with pytest.raises(UniFiAPIError) as exc_info:
            await network_client.speedtest.trigger("default", "aa:bb:cc:dd:ee:ff")

        assert exc_info.value.message == "api.err.Mislabeled"
        assert exc_info.value.api_error_code == "api.err.Mislabeled"

    async def test_meta_rc_error_redacts_secrets_in_response_body(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Sensitive keys in meta are redacted in UniFiAPIError.response_body."""
        mock_aioresponse.post(
            "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr",
            status=200,
            payload={
                "meta": {
                    "rc": "error",
                    "msg": "api.err.AuthFailed",
                    "apiKey": "super-secret-api-key",
                    "password": "top-secret-password",
                    "nested": {"token": "nested-secret-token"},
                },
                "data": [],
            },
        )

        with pytest.raises(UniFiAPIError) as exc_info:
            await network_client.speedtest.trigger("default", "aa:bb:cc:dd:ee:ff")

        body = exc_info.value.response_body
        assert body is not None
        assert "super-secret-api-key" not in body
        assert "top-secret-password" not in body
        assert "nested-secret-token" not in body
        parsed = json.loads(body)
        assert parsed["apiKey"] == "**REDACTED**"
        assert parsed["password"] == "**REDACTED**"
        assert parsed["nested"]["token"] == "**REDACTED**"

    @pytest.mark.parametrize(
        "payload",
        [
            {"meta": "error", "data": []},
            {"meta": ["error"], "data": []},
            {"meta": 123, "data": []},
            {"meta": {"rc": 500, "msg": "numeric-rc"}, "data": []},
            {"meta": {"rc": None, "msg": "null-rc"}, "data": []},
        ],
        ids=["meta-str", "meta-list", "meta-int", "rc-int", "rc-none"],
    )
    async def test_malformed_non_error_meta_shapes_do_not_raise(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        payload: dict[str, Any],
    ) -> None:
        """Non-dict meta or non-string rc does not crash Classic meta inspection."""
        mock_aioresponse.post(
            "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr",
            status=200,
            payload=payload,
        )

        result = await network_client.speedtest.trigger("default", "aa:bb:cc:dd:ee:ff")
        assert result == SpeedtestTriggerResult(route="devmgr", targeted=False, interface_name=None)

    @pytest.mark.parametrize(
        "raw_msg",
        [123, ["bad"], "   ", ""],
        ids=["msg-int", "msg-list", "msg-whitespace", "msg-empty"],
    )
    async def test_meta_rc_error_with_non_str_or_blank_msg_uses_default_message(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        raw_msg: object,
    ) -> None:
        """Non-string or whitespace meta.msg falls back to default error message."""
        mock_aioresponse.post(
            "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr",
            status=200,
            payload={"meta": {"rc": "error", "msg": raw_msg}, "data": []},
        )

        with pytest.raises(UniFiAPIError) as exc_info:
            await network_client.speedtest.trigger("default", "aa:bb:cc:dd:ee:ff")

        assert exc_info.value.message == "UniFi Classic API returned an error"
        assert exc_info.value.api_error_code is None


class TestSpeedtestResultModel:
    """Tests for SpeedtestResult normalization and forward compatibility."""

    def test_v2_standard_payload(self) -> None:
        """Parses standard UniFi v2 speedtest payload with millisecond timestamp."""
        record = SpeedtestResult.model_validate(
            {
                "_id": "660f1a2b3c4d5e6f7a8b9c0d",
                "site_id": "site-abc",
                "wan_networkgroup": "WAN",
                "interface_name": "eth8",
                "download_mbps": 942.5,
                "upload_mbps": 880.25,
                "latency_ms": 4.2,
                "time": 1734139200000,
                "server": {"city": "London", "country": "GB", "provider": "UI"},
            }
        )
        assert record.id == "660f1a2b3c4d5e6f7a8b9c0d"
        assert record.site_id == "site-abc"
        assert record.wan_networkgroup == "WAN"
        assert record.interface_name == "eth8"
        assert record.download_mbps == 942.5
        assert record.upload_mbps == 880.25
        assert record.latency_ms == 4.2
        assert record.timestamp == datetime.fromtimestamp(1734139200, tz=UTC)
        assert record.timestamp_ms == 1734139200000
        assert record.server == {"city": "London", "country": "GB", "provider": "UI"}
        assert record.model_extra == {}

    def test_legacy_and_camel_case_field_variants(self) -> None:
        """Normalizes firmware field variants and seconds vs milliseconds timestamps."""
        r1 = SpeedtestResult.model_validate(
            {
                "oid": "rec-1",
                "siteId": "site-1",
                "networkgroup": " wan2 ",
                "source_interface": "eth9",
                "xput_download": 512.0,
                "xput_upload": 128.5,
                "latency": 11.4,
                "rundate": 1734139200,
            }
        )
        assert r1.id == "rec-1"
        assert r1.site_id == "site-1"
        assert r1.wan_networkgroup == "WAN2"
        assert r1.interface_name == "eth9"
        assert r1.download_mbps == 512.0
        assert r1.upload_mbps == 128.5
        assert r1.latency_ms == 11.4
        assert r1.timestamp == datetime.fromtimestamp(1734139200, tz=UTC)
        assert r1.timestamp_ms == 1734139200000

        r2 = SpeedtestResult.model_validate(
            {
                "wanNetworkGroup": "WAN",
                "interfaceName": "ppp0",
                "downloadMbps": 300.0,
                "uploadMbps": 50.0,
                "latencyMs": 18,
                "timestamp": 1734139260000,
            }
        )
        assert r2.wan_networkgroup == "WAN"
        assert r2.interface_name == "ppp0"
        assert r2.download_mbps == 300.0
        assert r2.upload_mbps == 50.0
        assert r2.latency_ms == 18.0
        assert r2.timestamp == datetime.fromtimestamp(1734139260, tz=UTC)

        r3 = SpeedtestResult.model_validate(
            {
                "wan_group": "WAN3",
                "interface": "eth10",
                "xput_down": 100,
                "xput_up": 20,
                "ping": 9.5,
                "runDate": "2026-12-14T00:00:00Z",
            }
        )
        assert r3.wan_networkgroup == "WAN3"
        assert r3.interface_name == "eth10"
        assert r3.download_mbps == 100.0
        assert r3.upload_mbps == 20.0
        assert r3.latency_ms == 9.5
        assert r3.timestamp == datetime(2026, 12, 14, 0, 0, 0, tzinfo=UTC)

    def test_null_primary_alias_falls_back_to_populated_variant(self) -> None:
        """Falls back to secondary alias when primary alias key is explicitly None."""
        record = SpeedtestResult.model_validate(
            {
                "download_mbps": None,
                "xput_download": 420.5,
                "upload_mbps": None,
                "xput_upload": 95.0,
                "latency_ms": None,
                "ping": 7.5,
                "timestamp": None,
                "time": 1734139200000,
            }
        )
        assert record.download_mbps == 420.5
        assert record.upload_mbps == 95.0
        assert record.latency_ms == 7.5
        assert record.timestamp == datetime.fromtimestamp(1734139200, tz=UTC)
        assert record.model_extra == {}

    def test_blank_primary_alias_falls_back_to_populated_variant(self) -> None:
        """Falls back to secondary alias when primary alias is an empty or whitespace string."""
        record = SpeedtestResult.model_validate(
            {
                "id": "",
                "_id": "abc",
                "wan_networkgroup": "   ",
                "networkgroup": "wan2",
                "interface_name": "  ",
                "interface": "eth8",
                "timestamp": "",
                "time": 1734139200000,
            }
        )
        assert record.id == "abc"
        assert record.wan_networkgroup == "WAN2"
        assert record.interface_name == "eth8"
        assert record.timestamp == datetime.fromtimestamp(1734139200, tz=UTC)
        assert record.model_extra == {}

    def test_distinct_secondary_aliases_preserved_in_model_extra(self) -> None:
        """Unconsumed secondary alias keys remain in model_extra instead of being stripped."""
        record = SpeedtestResult.model_validate(
            {
                "id": "primary-id",
                "_id": "secondary-id",
                "interface_name": "eth8",
                "interface": "wan0",
                "download_mbps": 0,
                "xput_download": 123.4,
            }
        )
        assert record.id == "primary-id"
        assert record.interface_name == "eth8"
        assert record.download_mbps == 0.0
        assert record.model_extra == {
            "_id": "secondary-id",
            "interface": "wan0",
            "xput_download": 123.4,
        }

    def test_zero_metrics_preserved_and_blank_strings_coerced_to_none(self) -> None:
        """Preserves 0.0 throughput/latency while coercing zero epoch and blank strings to None."""
        record = SpeedtestResult.model_validate(
            {
                "download_mbps": 0,
                "upload_mbps": 0.0,
                "latency_ms": 0,
                "time": 0,
                "wan_networkgroup": "   ",
                "interface_name": "",
            }
        )
        assert record.download_mbps == 0.0
        assert record.upload_mbps == 0.0
        assert record.latency_ms == 0.0
        assert record.timestamp is None
        assert record.timestamp_ms is None
        assert record.wan_networkgroup is None
        assert record.interface_name is None

    def test_numeric_string_metrics_parsed_for_primary_fields_and_aliases(self) -> None:
        """Parses finite non-negative numeric strings (including zeros and whitespace)."""
        primary = SpeedtestResult.model_validate(
            {
                "wan_networkgroup": "WAN",
                "download_mbps": "900.5",
                "upload_mbps": "100",
                "latency_ms": " 12 ",
            }
        )
        assert primary.download_mbps == 900.5
        assert primary.upload_mbps == 100.0
        assert primary.latency_ms == 12.0

        zeros = SpeedtestResult.model_validate(
            {
                "download_mbps": "0",
                "upload_mbps": "0.0",
                "latency_ms": " 0 ",
            }
        )
        assert zeros.download_mbps == 0.0
        assert zeros.upload_mbps == 0.0
        assert zeros.latency_ms == 0.0

        legacy_aliases = SpeedtestResult.model_validate(
            {
                "xput_download": " 512.25 ",
                "xput_up": "0",
                "ping": "7.5",
            }
        )
        assert legacy_aliases.download_mbps == 512.25
        assert legacy_aliases.upload_mbps == 0.0
        assert legacy_aliases.latency_ms == 7.5

        camel_aliases = SpeedtestResult.model_validate(
            {
                "downloadMbps": "300",
                "uploadMbps": "45.5",
                "latencyMs": "0.0",
            }
        )
        assert camel_aliases.download_mbps == 300.0
        assert camel_aliases.upload_mbps == 45.5
        assert camel_aliases.latency_ms == 0.0

    def test_non_string_id_and_non_dict_server_coerced_to_none(self) -> None:
        """Coerces non-string id and non-dict server metadata to None."""
        record = SpeedtestResult.model_validate(
            {
                "id": 12345,
                "server": "not-a-dict",
            }
        )
        assert record.id is None
        assert record.server is None

    @pytest.mark.parametrize(
        "zero_metric",
        [-0.0, "-0.0"],
        ids=["neg-zero-float", "neg-zero-str"],
    )
    def test_negative_zero_metrics_normalized_to_positive_zero(
        self,
        zero_metric: float | str,
    ) -> None:
        """Normalizes negative zero float and string metrics to +0.0."""
        record = SpeedtestResult.model_validate(
            {
                "download_mbps": zero_metric,
                "upload_mbps": zero_metric,
                "latency_ms": zero_metric,
            }
        )
        for val in (record.download_mbps, record.upload_mbps, record.latency_ms):
            assert val is not None
            assert val == 0.0
            assert math.copysign(1.0, val) == 1.0

    @pytest.mark.parametrize(
        "invalid_metric",
        [
            "",
            "   ",
            "fast",
            "1_000",
            "1_2.3",
            "١٢٣",
            "\uff11\uff12\uff13",
            "-1",
            "-0.5",
            "-1.2",
            "nan",
            "NaN",
            "inf",
            "-inf",
            "1e400",
            True,
            False,
            -5.0,
            float("nan"),
            float("inf"),
            float("-inf"),
            10**400,
            None,
            ["10"],
            {"value": 10},
        ],
        ids=[
            "empty-str",
            "whitespace-str",
            "non-numeric-str",
            "underscored-int-str",
            "underscored-float-str",
            "arabic-indic-digits",
            "fullwidth-digits",
            "neg-int-str",
            "neg-float-str",
            "neg-decimal-str",
            "nan-str",
            "NaN-str",
            "inf-str",
            "neg-inf-str",
            "overflow-str",
            "bool-true",
            "bool-false",
            "neg-float",
            "float-nan",
            "float-inf",
            "float-neg-inf",
            "int-overflow",
            "none",
            "list",
            "dict",
        ],
    )
    def test_invalid_string_and_non_string_metrics_coerced_to_none(
        self,
        invalid_metric: object,
    ) -> None:
        """Coerces invalid/non-finite/negative strings and non-numeric values to None."""
        record = SpeedtestResult.model_validate(
            {
                "download_mbps": invalid_metric,
                "upload_mbps": invalid_metric,
                "latency_ms": invalid_metric,
            }
        )
        assert record.download_mbps is None
        assert record.upload_mbps is None
        assert record.latency_ms is None

    def test_timestamp_edge_cases_and_timezone_normalization(self) -> None:
        """Coerces invalid timestamps to None and normalizes naive/offset timestamps to UTC."""
        for bad_ts in ("not-a-timestamp", 10**30, 10**400, "   ", True, ["bad"]):
            rec = SpeedtestResult.model_validate({"timestamp": bad_ts})
            assert rec.timestamp is None

        offset_dt = datetime(2026, 12, 14, 3, 2, 3, tzinfo=timezone(timedelta(hours=2)))
        aware_rec = SpeedtestResult.model_validate({"timestamp": offset_dt})
        assert aware_rec.timestamp == datetime(2026, 12, 14, 1, 2, 3, tzinfo=UTC)

        naive_iso_rec = SpeedtestResult.model_validate({"timestamp": "2026-12-14T01:02:03"})
        assert naive_iso_rec.timestamp == datetime(2026, 12, 14, 1, 2, 3, tzinfo=UTC)

    def test_non_dict_input_raises_validation_error(self) -> None:
        """Non-dict input fails Pydantic validation."""
        with pytest.raises(ValidationError):
            SpeedtestResult.model_validate("not-a-dict")

    def test_datetime_input_and_forward_compatible_extra_fields(self) -> None:
        """Accepts naive datetime inputs (normalized to UTC) and preserves unknown extra fields."""
        naive_dt = datetime(2026, 12, 14, 1, 2, 3)
        record = SpeedtestResult.model_validate(
            {
                "download_mbps": 250.0,
                "timestamp": naive_dt,
                "future_firmware_metric": "abc-123",
                "jitter_ms": 1.8,
            }
        )
        assert record.timestamp == datetime(2026, 12, 14, 1, 2, 3, tzinfo=UTC)
        assert record.model_extra == {
            "future_firmware_metric": "abc-123",
            "jitter_ms": 1.8,
        }

    def test_trigger_result_model(self) -> None:
        """SpeedtestTriggerResult stores route, targeted flag, and optional interface."""
        whole = SpeedtestTriggerResult(route="devmgr", targeted=False)
        assert whole.route == "devmgr"
        assert whole.targeted is False
        assert whole.interface_name is None

        targeted = SpeedtestTriggerResult(
            route="v2_speedtest",
            targeted=True,
            interface_name="eth8",
        )
        assert targeted.route == "v2_speedtest"
        assert targeted.targeted is True
        assert targeted.interface_name == "eth8"


class TestSpeedtestGetHistory:
    """Tests for UniFiNetworkClient.speedtest.get_history."""

    async def test_speedtest_accessor_and_public_exports(
        self,
        network_client: UniFiNetworkClient,
    ) -> None:
        """Client exposes speedtest property and public exports match."""
        assert SpeedtestEndpoint is EndpointsSpeedtestEndpoint
        assert isinstance(network_client.speedtest, SpeedtestEndpoint)

    async def test_get_history_local_bare_list(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Parses bare list payloads on local v2 speedtest path."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/network/v2/api/site/default/speedtest",
            payload=[
                {
                    "wan_networkgroup": "WAN",
                    "download_mbps": 910.5,
                    "upload_mbps": 450.2,
                    "latency_ms": 5.1,
                    "time": 1734139200000,
                },
                {
                    "wan_networkgroup": "WAN2",
                    "xput_download": 120.0,
                    "xput_upload": 40.0,
                    "latency": 22.0,
                    "rundate": 1734139260,
                },
            ],
        )

        results = await network_client.speedtest.get_history("default")

        assert len(results) == 2
        assert results[0].wan_networkgroup == "WAN"
        assert results[0].download_mbps == 910.5
        assert results[0].upload_mbps == 450.2
        assert results[0].latency_ms == 5.1
        assert results[0].timestamp_ms == 1734139200000
        assert results[1].wan_networkgroup == "WAN2"
        assert results[1].download_mbps == 120.0
        assert results[1].timestamp_ms == 1734139260000

    async def test_get_history_local_data_envelope(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Parses {'meta': ..., 'data': [...]} wrapped payloads."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/network/v2/api/site/default/speedtest",
            payload={
                "meta": {"rc": "ok"},
                "data": [
                    {
                        "wan_networkgroup": "WAN",
                        "download_mbps": 500.0,
                        "upload_mbps": 100.0,
                        "latency_ms": 8.0,
                        "time": 1734139200000,
                    }
                ],
            },
        )

        results = await network_client.speedtest.get_history("default")

        assert len(results) == 1
        assert results[0].wan_networkgroup == "WAN"
        assert results[0].download_mbps == 500.0

    async def test_get_history_parses_numeric_string_metrics(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Parses firmware payloads that serialize throughput and latency metrics as strings."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/network/v2/api/site/default/speedtest",
            payload=[
                {
                    "wan_networkgroup": "WAN",
                    "download_mbps": "900.5",
                    "upload_mbps": "100",
                    "latency_ms": " 12 ",
                    "time": 1734139200000,
                },
                {
                    "wan_networkgroup": "WAN2",
                    "xput_download": "0",
                    "xput_up": "0.0",
                    "ping": "fast",
                    "time": 1734139260000,
                },
            ],
        )

        results = await network_client.speedtest.get_history("default")

        assert len(results) == 2
        assert results[0].download_mbps == 900.5
        assert results[0].upload_mbps == 100.0
        assert results[0].latency_ms == 12.0
        assert results[1].download_mbps == 0.0
        assert results[1].upload_mbps == 0.0
        assert results[1].latency_ms is None

    async def test_get_history_remote_connector_path(
        self,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Uses remote Site Manager connector v2 path without /proxy prefix."""
        mock_aioresponse.get(
            "https://api.ui.com/v1/connector/consoles/cid-123/network/v2/api/site/default/speedtest",
            payload=[
                {
                    "wan_networkgroup": "WAN",
                    "download_mbps": 750.0,
                    "upload_mbps": 250.0,
                    "latency_ms": 6.0,
                    "time": 1734139200000,
                }
            ],
        )

        async with UniFiNetworkClient(
            auth=ApiKeyAuth(api_key="cloud-key"),
            connection_type=ConnectionType.REMOTE,
            console_id="cid-123",
        ) as client:
            results = await client.speedtest.get_history("default")

        assert len(results) == 1
        assert results[0].download_mbps == 750.0

    @pytest.mark.parametrize(
        "response_kwargs",
        [
            {"payload": []},
            {"payload": {"meta": {"rc": "ok"}, "data": []}},
            {"payload": {"meta": {"rc": "ok"}, "data": None}},
            {"payload": {}},
            {"body": ""},
        ],
    )
    async def test_get_history_empty_responses_return_empty_list(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        response_kwargs: dict[str, object],
    ) -> None:
        """Empty list, empty data envelope, empty dict, or empty body returns []."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/network/v2/api/site/default/speedtest",
            status=200,
            **response_kwargs,  # type: ignore[arg-type]
        )

        assert await network_client.speedtest.get_history("default") == []

    async def test_get_history_404_raises_not_found(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """HTTP 404 raises UniFiNotFoundError."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/network/v2/api/site/default/speedtest",
            status=404,
            body="Not Found",
        )

        with pytest.raises(UniFiNotFoundError) as exc_info:
            await network_client.speedtest.get_history("default")

        assert exc_info.value.status_code == 404

    async def test_get_history_405_raises_unsupported(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """HTTP 405 raises UniFiUnsupportedError chaining the 405 UniFiResponseError."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/network/v2/api/site/default/speedtest",
            status=405,
            body="Method Not Allowed",
        )

        with pytest.raises(UniFiUnsupportedError) as exc_info:
            await network_client.speedtest.get_history("default")

        assert isinstance(exc_info.value.__cause__, UniFiResponseError)
        assert exc_info.value.__cause__.status_code == 405

    async def test_get_history_transient_500_and_timeout_propagate(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """HTTP 500 and TimeoutError propagate without being masked."""
        url = "https://192.168.1.1/proxy/network/v2/api/site/default/speedtest"
        mock_aioresponse.get(url, status=500, body="Server Error")
        mock_aioresponse.get(url, exception=TimeoutError("timed out"))

        with pytest.raises(UniFiResponseError) as err_500:
            await network_client.speedtest.get_history("default")
        assert err_500.value.status_code == 500

        with pytest.raises(UniFiTimeoutError):
            await network_client.speedtest.get_history("default")

    async def test_get_history_meta_rc_error_raises_api_error(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """HTTP 200 meta.rc == 'error' raises UniFiAPIError preserving meta.msg."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/network/v2/api/site/default/speedtest",
            status=200,
            payload={"meta": {"rc": "error", "msg": "api.err.Unsupported"}, "data": []},
        )

        with pytest.raises(UniFiAPIError) as exc_info:
            await network_client.speedtest.get_history("default")

        assert exc_info.value.message == "api.err.Unsupported"
        assert exc_info.value.api_error_code == "api.err.Unsupported"

    @pytest.mark.parametrize(
        "malformed",
        [
            {"data": "not-a-list"},
            {"data": ["not-a-dict"]},
            ["not-a-dict"],
            123,
        ],
    )
    async def test_get_history_malformed_payload_raises_response_error(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        malformed: object,
    ) -> None:
        """Malformed non-list or non-dict speedtest history payload raises UniFiResponseError."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/network/v2/api/site/default/speedtest",
            status=200,
            payload=malformed,
        )

        with pytest.raises(UniFiResponseError) as exc_info:
            await network_client.speedtest.get_history("default")

        assert exc_info.value.status_code == 200

    @pytest.mark.parametrize(
        ("site_name", "match"),
        [
            ("", "site_name is required"),
            ("   ", "site_name is required"),
            ("../other", "Invalid site_name identifier"),
            ("default/foo", "Invalid site_name identifier"),
            ("default?x=1", "Invalid site_name identifier"),
            ("default#frag", "Invalid site_name identifier"),
            ("default\r\n", "Invalid site_name identifier"),
            ("a" * 65, "Invalid site_name identifier"),
        ],
    )
    async def test_get_history_rejects_invalid_site_name(
        self,
        network_client: UniFiNetworkClient,
        site_name: str,
        match: str,
    ) -> None:
        """Blank, overlong, or path/query-injected site_name raises ValueError before HTTP calls."""
        with pytest.raises(ValueError, match=match):
            await network_client.speedtest.get_history(site_name)


class TestSpeedtestTrigger:
    """Tests for UniFiNetworkClient.speedtest.trigger."""

    async def test_trigger_whole_gateway_local_and_remote(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Whole-gateway trigger posts {cmd: speedtest, mac} to cmd/devmgr on local & remote."""
        recorded: list[tuple[str, Any]] = []

        def record_ok(url: Any, **kwargs: Any) -> CallbackResult:
            recorded.append((str(url), kwargs.get("json")))
            return CallbackResult(status=200, payload={"meta": {"rc": "ok"}, "data": []})

        local_url = "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr"
        remote_url = (
            "https://api.ui.com/v1/connector/consoles/cid-123/network/api/s/default/cmd/devmgr"
        )
        mock_aioresponse.post(local_url, callback=record_ok)
        mock_aioresponse.post(remote_url, callback=record_ok)

        local_result = await network_client.speedtest.trigger("default", "aa:bb:cc:dd:ee:ff")

        async with UniFiNetworkClient(
            auth=ApiKeyAuth(api_key="cloud-key"),
            connection_type=ConnectionType.REMOTE,
            console_id="cid-123",
        ) as remote_client:
            remote_result = await remote_client.speedtest.trigger("default", "aa:bb:cc:dd:ee:ff")

        assert local_result == SpeedtestTriggerResult(
            route="devmgr", targeted=False, interface_name=None
        )
        assert remote_result == SpeedtestTriggerResult(
            route="devmgr", targeted=False, interface_name=None
        )
        assert recorded == [
            (local_url, {"cmd": "speedtest", "mac": "aa:bb:cc:dd:ee:ff"}),
            (remote_url, {"cmd": "speedtest", "mac": "aa:bb:cc:dd:ee:ff"}),
        ]

    async def test_trigger_whole_gateway_meta_rc_error_raises_api_error(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Whole-gateway HTTP 200 meta.rc == 'error' raises UniFiAPIError carrying meta.msg."""
        mock_aioresponse.post(
            "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr",
            status=200,
            payload={"meta": {"rc": "error", "msg": "api.err.SpeedtestAlreadyRunning"}, "data": []},
        )

        with pytest.raises(UniFiAPIError) as exc_info:
            await network_client.speedtest.trigger("default", "aa:bb:cc:dd:ee:ff")

        assert exc_info.value.message == "api.err.SpeedtestAlreadyRunning"
        assert exc_info.value.api_error_code == "api.err.SpeedtestAlreadyRunning"

    @pytest.mark.parametrize("connection_type", [ConnectionType.LOCAL, ConnectionType.REMOTE])
    async def test_trigger_targeted_route1_succeeds_without_fallback(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        connection_type: ConnectionType,
    ) -> None:
        """Targeted trigger POSTs cmd=speedtest and interface_name to route 1 on local & remote."""
        recorded: list[tuple[str, Any]] = []

        def record_ok(url: Any, **kwargs: Any) -> CallbackResult:
            recorded.append((str(url), kwargs.get("json")))
            return CallbackResult(status=200, payload={"meta": {"rc": "ok"}, "data": []})

        if connection_type == ConnectionType.LOCAL:
            route1 = "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr/speedtest"
            mock_aioresponse.post(route1, callback=record_ok)
            result = await network_client.speedtest.trigger(
                "default", "aa:bb:cc:dd:ee:ff", interface_name="eth8"
            )
        else:
            route1 = (
                "https://api.ui.com/v1/connector/consoles/cid-123"
                "/network/api/s/default/cmd/devmgr/speedtest"
            )
            mock_aioresponse.post(route1, callback=record_ok)
            async with UniFiNetworkClient(
                auth=ApiKeyAuth(api_key="cloud-key"),
                connection_type=ConnectionType.REMOTE,
                console_id="cid-123",
            ) as remote_client:
                result = await remote_client.speedtest.trigger(
                    "default", "aa:bb:cc:dd:ee:ff", interface_name="eth8"
                )

        assert result == SpeedtestTriggerResult(
            route="devmgr_speedtest", targeted=True, interface_name="eth8"
        )
        assert recorded == [(route1, {"cmd": "speedtest", "interface_name": "eth8"})]

    @pytest.mark.parametrize(
        "rejection_kwargs",
        [
            {"status": 400, "body": "Bad Request"},
            {"status": 401, "body": "Unauthorized"},
            {"status": 403, "body": "Forbidden"},
            {"status": 404, "body": "Not Found"},
            {"status": 405, "body": "Method Not Allowed"},
            {
                "status": 200,
                "payload": {"meta": {"rc": "error", "msg": "api.err.Invalid"}, "data": []},
            },
        ],
        ids=["400", "401", "403", "404", "405", "meta-rc-error"],
    )
    async def test_trigger_targeted_advances_to_route2_on_permanent_rejection(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        rejection_kwargs: dict[str, Any],
    ) -> None:
        """Permanent rejection on route 1 falls back to route 2 (cmd/devmgr with interface_name)."""
        recorded: list[tuple[str, Any]] = []

        def record_ok(url: Any, **kwargs: Any) -> CallbackResult:
            recorded.append((str(url), kwargs.get("json")))
            return CallbackResult(status=200, payload={"meta": {"rc": "ok"}, "data": []})

        route1 = "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr/speedtest"
        route2 = "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr"
        mock_aioresponse.post(route1, **rejection_kwargs)
        mock_aioresponse.post(route2, callback=record_ok)

        result = await network_client.speedtest.trigger(
            "default", "aa:bb:cc:dd:ee:ff", interface_name="eth9"
        )

        assert result == SpeedtestTriggerResult(
            route="devmgr_targeted", targeted=True, interface_name="eth9"
        )
        assert recorded == [
            (route2, {"cmd": "speedtest", "mac": "aa:bb:cc:dd:ee:ff", "interface_name": "eth9"})
        ]

    @pytest.mark.parametrize("connection_type", [ConnectionType.LOCAL, ConnectionType.REMOTE])
    async def test_trigger_targeted_falls_back_through_all_three_routes(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        connection_type: ConnectionType,
    ) -> None:
        """Advances route 1 -> route 2 -> route 3 (v2 POST) on permanent rejections."""
        recorded: list[tuple[str, Any]] = []

        def record_ok(url: Any, **kwargs: Any) -> CallbackResult:
            recorded.append((str(url), kwargs.get("json")))
            return CallbackResult(status=200, payload={"meta": {"rc": "ok"}, "data": []})

        if connection_type == ConnectionType.LOCAL:
            route1 = "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr/speedtest"
            route2 = "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr"
            route3 = "https://192.168.1.1/proxy/network/v2/api/site/default/speedtest"
            mock_aioresponse.post(route1, status=404, body="Not Found")
            mock_aioresponse.post(
                route2,
                status=200,
                payload={"meta": {"rc": "error", "msg": "api.err.InvalidPayload"}, "data": []},
            )
            mock_aioresponse.post(route3, callback=record_ok)

            result = await network_client.speedtest.trigger(
                "default", "aa:bb:cc:dd:ee:ff", interface_name="eth9"
            )
        else:
            prefix = "https://api.ui.com/v1/connector/consoles/cid-123/network"
            route1 = f"{prefix}/api/s/default/cmd/devmgr/speedtest"
            route2 = f"{prefix}/api/s/default/cmd/devmgr"
            route3 = f"{prefix}/v2/api/site/default/speedtest"
            mock_aioresponse.post(route1, status=404, body="Not Found")
            mock_aioresponse.post(
                route2,
                status=200,
                payload={"meta": {"rc": "error", "msg": "api.err.InvalidPayload"}, "data": []},
            )
            mock_aioresponse.post(route3, callback=record_ok)

            async with UniFiNetworkClient(
                auth=ApiKeyAuth(api_key="cloud-key"),
                connection_type=ConnectionType.REMOTE,
                console_id="cid-123",
            ) as remote_client:
                result = await remote_client.speedtest.trigger(
                    "default", "aa:bb:cc:dd:ee:ff", interface_name="eth9"
                )

        assert result == SpeedtestTriggerResult(
            route="v2_speedtest", targeted=True, interface_name="eth9"
        )
        assert recorded == [(route3, {"interface_name": "eth9"})]

    async def test_trigger_targeted_all_routes_rejected_raises_unsupported(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Raises UniFiUnsupportedError chaining last rejection when all 3 routes reject."""
        route1 = "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr/speedtest"
        route2 = "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr"
        route3 = "https://192.168.1.1/proxy/network/v2/api/site/default/speedtest"

        mock_aioresponse.post(route1, status=404, body="Not Found")
        mock_aioresponse.post(
            route2,
            status=200,
            payload={"meta": {"rc": "error", "msg": "api.err.Invalid"}, "data": []},
        )
        mock_aioresponse.post(route3, status=405, body="Method Not Allowed")

        with pytest.raises(UniFiUnsupportedError) as exc_info:
            await network_client.speedtest.trigger(
                "default", "aa:bb:cc:dd:ee:ff", interface_name="eth9"
            )

        assert isinstance(exc_info.value.__cause__, UniFiResponseError)
        assert exc_info.value.__cause__.status_code == 405

    @pytest.mark.parametrize(
        ("statuses", "expected_status"),
        [
            ((403, 403, 403), 403),
            ((401, 401, 401), 401),
            ((404, 401, 405), 401),
            ((401, 403, 404), 401),
            ((403, 401, 404), 401),
        ],
        ids=[
            "all-403",
            "all-401",
            "mixed-404-401-405",
            "mixed-401-403-404",
            "mixed-403-401-404",
        ],
    )
    async def test_trigger_targeted_reraises_authentication_error_instead_of_unsupported(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        statuses: tuple[int, int, int],
        expected_status: int,
    ) -> None:
        """Universal auth failure or any HTTP 401 re-raises UniFiAuthenticationError."""
        routes = (
            "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr/speedtest",
            "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr",
            "https://192.168.1.1/proxy/network/v2/api/site/default/speedtest",
        )
        for route, status in zip(routes, statuses, strict=True):
            mock_aioresponse.post(route, status=status, body="Auth/Rejected")

        with pytest.raises(UniFiAuthenticationError) as exc_info:
            await network_client.speedtest.trigger(
                "default", "aa:bb:cc:dd:ee:ff", interface_name="eth8"
            )

        assert exc_info.value.status_code == expected_status

    async def test_trigger_targeted_403_then_404_and_405_raises_unsupported(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """A single route 403 followed by 404/405 raises UniFiUnsupportedError."""
        mock_aioresponse.post(
            "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr/speedtest",
            status=403,
            body="Forbidden",
        )
        mock_aioresponse.post(
            "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr",
            status=404,
            body="Not Found",
        )
        mock_aioresponse.post(
            "https://192.168.1.1/proxy/network/v2/api/site/default/speedtest",
            status=405,
            body="Method Not Allowed",
        )

        with pytest.raises(UniFiUnsupportedError) as exc_info:
            await network_client.speedtest.trigger(
                "default", "aa:bb:cc:dd:ee:ff", interface_name="eth8"
            )

        assert isinstance(exc_info.value.__cause__, UniFiResponseError)
        assert exc_info.value.__cause__.status_code == 405

    @pytest.mark.parametrize(
        ("failure_kwargs", "expected_exc"),
        [
            ({"status": 500, "body": "Internal Error"}, UniFiResponseError),
            ({"status": 502, "body": "Bad Gateway"}, UniFiResponseError),
            ({"status": 503, "body": "Service Unavailable"}, UniFiResponseError),
            ({"status": 429, "body": "Too Many Requests"}, UniFiRateLimitError),
            ({"exception": TimeoutError("timed out")}, UniFiTimeoutError),
            ({"exception": aiohttp.ClientError("reset")}, UniFiConnectionError),
        ],
        ids=["500", "502", "503", "429", "timeout", "connection"],
    )
    async def test_trigger_targeted_propagates_transient_failures_immediately(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
        failure_kwargs: dict[str, Any],
        expected_exc: type[Exception],
    ) -> None:
        """Transient failures on route 1 propagate immediately without attempting route 2."""
        route1 = "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr/speedtest"
        route2 = "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr"
        route2_called = False

        def mark_route2(url: Any, **kwargs: Any) -> CallbackResult:
            nonlocal route2_called
            route2_called = True
            return CallbackResult(status=200, payload={"meta": {"rc": "ok"}})

        mock_aioresponse.post(route1, **failure_kwargs)
        mock_aioresponse.post(route2, callback=mark_route2)

        with pytest.raises(expected_exc):
            await network_client.speedtest.trigger(
                "default", "aa:bb:cc:dd:ee:ff", interface_name="eth8"
            )

        assert route2_called is False

    async def test_trigger_targeted_propagates_transient_failure_on_route2(
        self,
        network_client: UniFiNetworkClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Transient 503 on route 2 propagates immediately without trying route 3."""
        route1 = "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr/speedtest"
        route2 = "https://192.168.1.1/proxy/network/api/s/default/cmd/devmgr"
        route3 = "https://192.168.1.1/proxy/network/v2/api/site/default/speedtest"
        route3_called = False

        def mark_route3(url: Any, **kwargs: Any) -> CallbackResult:
            nonlocal route3_called
            route3_called = True
            return CallbackResult(status=200, payload={"meta": {"rc": "ok"}})

        mock_aioresponse.post(route1, status=404, body="Not Found")
        mock_aioresponse.post(route2, status=503, body="Service Unavailable")
        mock_aioresponse.post(route3, callback=mark_route3)

        with pytest.raises(UniFiResponseError) as exc_info:
            await network_client.speedtest.trigger(
                "default", "aa:bb:cc:dd:ee:ff", interface_name="eth8"
            )

        assert exc_info.value.status_code == 503
        assert route3_called is False

    @pytest.mark.parametrize(
        ("site_name", "device_mac", "interface_name", "match"),
        [
            ("", "aa:bb:cc:dd:ee:ff", None, "site_name is required"),
            ("../admin", "aa:bb:cc:dd:ee:ff", None, "Invalid site_name identifier"),
            ("default/x", "aa:bb:cc:dd:ee:ff", None, "Invalid site_name identifier"),
            ("default?q=1", "aa:bb:cc:dd:ee:ff", None, "Invalid site_name identifier"),
            ("default#frag", "aa:bb:cc:dd:ee:ff", None, "Invalid site_name identifier"),
            ("default", "   ", None, "device_mac is required"),
            ("default", "aa:bb:cc:dd:ee:ff\n", None, "Invalid device_mac identifier"),
            ("default", "aa:bb:cc:dd:ee:ff\x00", None, "Invalid device_mac identifier"),
            ("default", "a" * 65, None, "Invalid device_mac identifier"),
            ("default", "not/a/mac", None, "Invalid device_mac identifier"),
            ("default", "aa:bb:cc:dd:ee:ff", "  ", "interface_name must be a non-empty string"),
            ("default", "aa:bb:cc:dd:ee:ff", "eth8\n", "Invalid interface_name identifier"),
            ("default", "aa:bb:cc:dd:ee:ff", "eth8\x00", "Invalid interface_name identifier"),
            ("default", "aa:bb:cc:dd:ee:ff", "eth8/bad", "Invalid interface_name identifier"),
            ("default", "aa:bb:cc:dd:ee:ff", "e" * 65, "Invalid interface_name identifier"),
        ],
    )
    async def test_trigger_validates_arguments(
        self,
        network_client: UniFiNetworkClient,
        site_name: str,
        device_mac: str,
        interface_name: str | None,
        match: str,
    ) -> None:
        """Blank, overlong, or unsafe trigger arguments raise ValueError before HTTP calls."""
        with pytest.raises(ValueError, match=match):
            await network_client.speedtest.trigger(
                site_name, device_mac, interface_name=interface_name
            )
