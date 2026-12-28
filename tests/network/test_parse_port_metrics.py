"""Tests for the pure parse_port_metrics helper and DevicesEndpoint.get_port_metrics parity."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

import pytest
from aioresponses import aioresponses

from unifi_official_api.network import LegacyPortMetrics, UniFiNetworkClient, parse_port_metrics
from unifi_official_api.network import parse_port_metrics as network_parse_port_metrics
from unifi_official_api.network.models import PortBytesMetrics
from unifi_official_api.network.models import parse_port_metrics as models_parse_port_metrics
from unifi_official_api.network.models.device import (
    parse_port_metrics as device_parse_port_metrics,
)

DEVICE_MAC = "aa:bb:cc:dd:ee:ff"
DEVICE_URL = f"https://192.168.1.1/proxy/network/api/s/default/stat/device/{DEVICE_MAC}"


def test_exports_are_the_same_function() -> None:
    """parse_port_metrics is exported from network, network.models and models.device."""
    assert network_parse_port_metrics is device_parse_port_metrics
    assert models_parse_port_metrics is device_parse_port_metrics
    assert parse_port_metrics is device_parse_port_metrics


class TestEmptyInput:
    """None, non-mappings and empty mappings give an empty result."""

    @pytest.mark.parametrize(
        "legacy",
        [None, {}, MappingProxyType({}), "port_table", 5, ["port_table"], b"x"],
        ids=["none", "empty-dict", "empty-mapping", "str", "int", "list", "bytes"],
    )
    def test_returns_empty_metrics(self, legacy: Any) -> None:
        """Input that is not a populated mapping returns a fresh empty LegacyPortMetrics."""
        metrics = parse_port_metrics(legacy)

        assert metrics == LegacyPortMetrics()
        assert metrics.poe_total_w is None
        assert metrics.poe_ports == {}
        assert metrics.port_bytes == {}
        assert metrics.cpu_utilization_pct is None
        assert metrics.memory_utilization_pct is None
        assert metrics.uptime_sec is None

    def test_accepts_non_dict_mapping(self) -> None:
        """Any Mapping is parsed, not only dict."""
        legacy: Mapping[str, Any] = MappingProxyType(
            {"port_table": [{"port_idx": 1, "rx_bytes": 5, "tx_bytes": 6}], "uptime": 12}
        )

        metrics = parse_port_metrics(legacy)

        assert metrics.port_bytes == {1: PortBytesMetrics(rx_bytes=5, tx_bytes=6)}
        assert metrics.uptime_sec == 12

    def test_returns_new_instance_each_call(self) -> None:
        """Empty results are independent, so a caller cannot mutate a shared default."""
        first = parse_port_metrics(None)
        second = parse_port_metrics(None)

        assert first is not second
        first.poe_ports[1] = 1.0
        assert second.poe_ports == {}


class TestPortTable:
    """Port table handling."""

    @pytest.mark.parametrize(
        "legacy",
        [
            {"cpu": 7},
            {"port_table": None, "cpu": 7},
            {"port_table": "not-a-list", "cpu": 7},
            {"port_table": {"port_idx": 1}, "cpu": 7},
        ],
        ids=["missing", "none", "string", "dict"],
    )
    def test_missing_or_non_list_port_table_gives_no_ports(self, legacy: dict[str, Any]) -> None:
        """A missing or non-list port_table yields no ports but system stats still parse."""
        metrics = parse_port_metrics(legacy)

        assert metrics.poe_ports == {}
        assert metrics.port_bytes == {}
        assert metrics.poe_total_w is None
        assert metrics.cpu_utilization_pct == 7.0

    def test_non_poe_port_reporting_zero_poe_power_is_excluded(self) -> None:
        """A port without PoE hardware that reports poe_power 0.00 gets no PoE entry."""
        metrics = parse_port_metrics(
            {
                "port_table": [
                    {
                        "port_idx": 1,
                        "port_poe": False,
                        "poe_power": "0.00",
                        "rx_bytes": 1,
                        "tx_bytes": 2,
                    },
                    {"port_idx": 2, "poe_power": "0.00", "rx_bytes": 3, "tx_bytes": 4},
                    {"port_idx": 3, "port_poe": True, "poe_power": "0.00"},
                ]
            }
        )

        assert metrics.poe_ports == {3: 0.0}
        assert set(metrics.port_bytes) == {1, 2}

    def test_camel_case_aliases(self) -> None:
        """camelCase port and total keys are read like their snake_case forms."""
        metrics = parse_port_metrics(
            {
                "port_table": [
                    {
                        "portIdx": "4",
                        "portPoe": True,
                        "poePower": "2.5",
                        "rxBytes": "10",
                        "txBytes": 20,
                    }
                ],
                "totalUsedPower": "9.0",
            }
        )

        assert metrics.poe_ports == {4: 2.5}
        assert metrics.port_bytes == {4: PortBytesMetrics(rx_bytes=10, tx_bytes=20)}
        assert metrics.poe_total_w == 9.0

    def test_snake_case_wins_over_camel_case(self) -> None:
        """snake_case keys take priority when a record carries both spellings."""
        metrics = parse_port_metrics(
            {
                "port_table": [
                    {
                        "port_idx": 1,
                        "portIdx": 9,
                        "port_poe": True,
                        "poe_power": "1.0",
                        "poePower": "8.0",
                        "rx_bytes": 1,
                        "rxBytes": 7,
                        "tx_bytes": 2,
                        "txBytes": 7,
                    }
                ]
            }
        )

        assert metrics.poe_ports == {1: 1.0}
        assert metrics.port_bytes == {1: PortBytesMetrics(rx_bytes=1, tx_bytes=2)}

    @pytest.mark.parametrize(
        "port",
        [
            {"rx_bytes": 1},
            {"port_idx": None, "portIdx": None, "rx_bytes": 1},
            {"port_idx": "abc", "rx_bytes": 1},
            {"port_idx": [1], "rx_bytes": 1},
            "not-a-dict",
            None,
            7,
        ],
        ids=["absent", "none", "non-numeric", "list", "str-port", "none-port", "int-port"],
    )
    def test_ports_without_numeric_index_are_skipped(self, port: Any) -> None:
        """Entries that are not dicts, or lack a numeric port index, are ignored."""
        metrics = parse_port_metrics(
            {"port_table": [port, {"port_idx": 2, "rx_bytes": 5, "tx_bytes": 6}]}
        )

        assert metrics.port_bytes == {2: PortBytesMetrics(rx_bytes=5, tx_bytes=6)}
        assert metrics.poe_ports == {}

    def test_one_sided_and_unparseable_byte_counters(self) -> None:
        """A missing counter counts as 0 when the other is present; none present keeps no entry."""
        metrics = parse_port_metrics(
            {
                "port_table": [
                    {"port_idx": 1, "rx_bytes": 11},
                    {"port_idx": 2, "tx_bytes": 22},
                    {"port_idx": 3, "rx_bytes": "x", "tx_bytes": None},
                    {"port_idx": 4},
                ]
            }
        )

        assert metrics.port_bytes == {
            1: PortBytesMetrics(rx_bytes=11, tx_bytes=0),
            2: PortBytesMetrics(rx_bytes=0, tx_bytes=22),
        }

    def test_unparseable_poe_power_is_ignored(self) -> None:
        """A PoE port whose poe_power is missing or not a number gets no PoE entry."""
        metrics = parse_port_metrics(
            {
                "port_table": [
                    {"port_idx": 1, "port_poe": True},
                    {"port_idx": 2, "port_poe": True, "poe_power": "n/a"},
                    {"port_idx": 3, "portPoe": True, "poe_power": "1.5"},
                ]
            }
        )

        assert metrics.poe_ports == {3: 1.5}


class TestPoeTotal:
    """Device PoE total."""

    @pytest.mark.parametrize(
        "key", ["total_used_power", "totalUsedPower", "total_poe_power", "poe_total_power"]
    )
    def test_reported_total_keys(self, key: str) -> None:
        """Each supported total key is used as reported, even when ports sum differently."""
        metrics = parse_port_metrics(
            {
                "port_table": [{"port_idx": 1, "port_poe": True, "poe_power": "1.0"}],
                key: "12.5",
            }
        )

        assert metrics.poe_total_w == 12.5

    def test_total_key_priority(self) -> None:
        """total_used_power wins over the later alternatives."""
        metrics = parse_port_metrics(
            {"total_used_power": 1, "totalUsedPower": 2, "total_poe_power": 3, "poe_total_power": 4}
        )

        assert metrics.poe_total_w == 1.0

    def test_zero_total_is_kept(self) -> None:
        """A reported 0 total is kept and does not fall back to the port sum."""
        metrics = parse_port_metrics(
            {
                "port_table": [{"port_idx": 1, "port_poe": True, "poe_power": "4.0"}],
                "total_used_power": 0,
            }
        )

        assert metrics.poe_total_w == 0.0

    def test_summed_fallback_when_no_total(self) -> None:
        """Without a total, the PoE port draws are summed."""
        metrics = parse_port_metrics(
            {
                "port_table": [
                    {"port_idx": 1, "port_poe": True, "poe_power": "1.25"},
                    {"port_idx": 2, "portPoe": True, "poePower": "2.75"},
                ]
            }
        )

        assert metrics.poe_total_w == 4.0

    def test_unparseable_total_falls_back_to_sum(self) -> None:
        """A total that is not a number is treated as absent, so the ports are summed."""
        metrics = parse_port_metrics(
            {
                "port_table": [{"port_idx": 1, "port_poe": True, "poe_power": "2.0"}],
                "total_used_power": "n/a",
            }
        )

        assert metrics.poe_total_w == 2.0

    def test_no_total_and_no_poe_ports_is_none(self) -> None:
        """No total and no PoE port draw leaves poe_total_w unset."""
        metrics = parse_port_metrics({"port_table": [{"port_idx": 1, "rx_bytes": 1}]})

        assert metrics.poe_total_w is None


class TestSystemStats:
    """CPU, memory and uptime resolve across system-stats, sys_stats and the root."""

    def test_system_stats_first(self) -> None:
        """system-stats wins over sys_stats and the device root."""
        metrics = parse_port_metrics(
            {
                "system-stats": {"cpu": "10", "mem": "20", "uptime": "30"},
                "sys_stats": {"cpu": 11, "mem": 21, "uptime": 31},
                "cpu": 12,
                "mem": 22,
                "uptime": 32,
            }
        )

        assert metrics.cpu_utilization_pct == 10.0
        assert metrics.memory_utilization_pct == 20.0
        assert metrics.uptime_sec == 30

    def test_sys_stats_second(self) -> None:
        """Keys absent from system-stats come from sys_stats before the root."""
        metrics = parse_port_metrics(
            {
                "system-stats": {"cpu": 10},
                "sys_stats": {"mem": 21, "uptime": 31},
                "cpu": 12,
                "mem": 22,
                "uptime": 32,
            }
        )

        assert metrics.cpu_utilization_pct == 10.0
        assert metrics.memory_utilization_pct == 21.0
        assert metrics.uptime_sec == 31

    def test_root_last(self) -> None:
        """The device root is the last source."""
        metrics = parse_port_metrics(
            {"system-stats": {}, "sys_stats": {"loadavg_1": "0.5"}, "cpu": 12, "mem": 22}
        )

        assert metrics.cpu_utilization_pct == 12.0
        assert metrics.memory_utilization_pct == 22.0
        assert metrics.uptime_sec is None

    def test_zero_values_are_kept(self) -> None:
        """0 is a reading: it is not skipped for a later source."""
        metrics = parse_port_metrics(
            {
                "system-stats": {"cpu": 0, "mem": 0.0, "uptime": 0},
                "sys_stats": {"cpu": 50, "mem": 50, "uptime": 50},
                "cpu": 60,
            }
        )

        assert metrics.cpu_utilization_pct == 0.0
        assert metrics.memory_utilization_pct == 0.0
        assert metrics.uptime_sec == 0

    def test_non_dict_stat_sources_are_ignored(self) -> None:
        """A system-stats or sys_stats value that is not a dict is skipped."""
        metrics = parse_port_metrics({"system-stats": "bad", "sys_stats": [1], "cpu": 3})

        assert metrics.cpu_utilization_pct == 3.0

    def test_unparseable_stats_are_none(self) -> None:
        """Values that are not numbers parse to None."""
        metrics = parse_port_metrics({"cpu": "high", "mem": [], "uptime": "soon"})

        assert metrics.cpu_utilization_pct is None
        assert metrics.memory_utilization_pct is None
        assert metrics.uptime_sec is None


PARITY_RECORDS: list[dict[str, Any]] = [
    {
        "port_table": [
            {
                "port_idx": 1,
                "port_poe": True,
                "poe_power": "3.50",
                "rx_bytes": 100,
                "tx_bytes": 200,
            },
            {"port_idx": 2, "port_poe": False, "poe_power": "0.00", "rx_bytes": 1},
            {"portIdx": "3", "portPoe": True, "poePower": "1.25", "txBytes": 9},
            {"port_idx": "bad"},
            "not-a-dict",
        ],
        "total_used_power": "4.75",
        "system-stats": {"cpu": "0", "mem": "41.5", "uptime": 1234},
    },
    {
        "port_table": [{"port_idx": 1, "port_poe": True, "poe_power": "2.0"}],
        "sys_stats": {"loadavg_1": "0.1", "mem_total": 10},
        "cpu": 5,
        "uptime": "77",
    },
    {"port_table": "nope", "cpu": 1},
    {"unrelated": True},
]


@pytest.mark.parametrize("record", PARITY_RECORDS, ids=lambda r: ",".join(sorted(r)))
async def test_get_port_metrics_matches_parse_port_metrics(
    record: dict[str, Any], network_client: UniFiNetworkClient, mock_aioresponse: aioresponses
) -> None:
    """get_port_metrics returns exactly parse_port_metrics of the fetched record."""
    mock_aioresponse.get(DEVICE_URL, status=200, payload={"data": [record]})

    metrics = await network_client.devices.get_port_metrics("default", DEVICE_MAC)

    assert metrics == parse_port_metrics(record)


@pytest.mark.parametrize(
    "payload",
    [{"data": []}, {"data": None}, {"data": [{}]}, {}, []],
    ids=["empty-list", "null", "empty-record", "empty-dict", "bare-list"],
)
async def test_get_port_metrics_empty_response_matches_empty_parse(
    payload: Any, network_client: UniFiNetworkClient, mock_aioresponse: aioresponses
) -> None:
    """An empty or malformed device response gives the same result as parsing nothing."""
    mock_aioresponse.get(DEVICE_URL, status=200, payload=payload)

    metrics = await network_client.devices.get_port_metrics("default", DEVICE_MAC)

    assert metrics == parse_port_metrics(None) == LegacyPortMetrics()
