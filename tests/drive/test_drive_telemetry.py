"""Tests for UniFi Drive system telemetry endpoints, models, and exports."""

from __future__ import annotations

from copy import deepcopy
from unittest.mock import create_autospec

import aiohttp
import pytest
from aioresponses import aioresponses

import unifi_official_api
from unifi_official_api import (
    ApiKeyAuth,
    DriveBaseModel,
    DriveDeviceInfo,
    DriveFanControl,
    DriveNetworkIO,
    DriveSystemInfo,
    StorageEndpoint,
    SystemEndpoint,
    UniFiAuthenticationError,
    UniFiConnectionError,
    UniFiDriveClient,
    UniFiResponseError,
)
from unifi_official_api.drive import (
    DriveBaseModel as DrivePkgBaseModel,
)
from unifi_official_api.drive import (
    DriveDeviceInfo as DrivePkgDeviceInfo,
)
from unifi_official_api.drive import (
    DriveFanControl as DrivePkgFanControl,
)
from unifi_official_api.drive import (
    DriveNetworkIO as DrivePkgNetworkIO,
)
from unifi_official_api.drive import (
    DriveSystemInfo as DrivePkgSystemInfo,
)
from unifi_official_api.drive import (
    StorageEndpoint as DrivePkgStorageEndpoint,
)
from unifi_official_api.drive import (
    SystemEndpoint as DrivePkgSystemEndpoint,
)
from unifi_official_api.drive import (
    UniFiDriveClient as DrivePkgClient,
)

BASE_URL = "https://192.168.1.50"
DEVICE_INFO_URL = f"{BASE_URL}/proxy/drive/api/v2/systems/device-info"
NETWORK_IO_URL = f"{BASE_URL}/proxy/drive/api/v2/systems/network-io"
FAN_CONTROL_URL = f"{BASE_URL}/proxy/drive/api/v2/systems/fan-control"


def test_top_level_and_drive_exports_and_autospec() -> None:
    """Package root and drive subpackage export client and all Drive models."""
    assert UniFiDriveClient is DrivePkgClient
    assert DriveBaseModel is DrivePkgBaseModel
    assert DriveSystemInfo is DrivePkgSystemInfo
    assert DriveDeviceInfo is DrivePkgDeviceInfo
    assert DriveNetworkIO is DrivePkgNetworkIO
    assert DriveFanControl is DrivePkgFanControl
    assert StorageEndpoint is DrivePkgStorageEndpoint
    assert SystemEndpoint is DrivePkgSystemEndpoint

    for model_cls in (DriveSystemInfo, DriveDeviceInfo, DriveNetworkIO, DriveFanControl):
        assert issubclass(model_cls, DriveBaseModel)

    for symbol in (
        "UniFiDriveClient",
        "StorageEndpoint",
        "SystemEndpoint",
        "DriveBaseModel",
        "DriveSystemInfo",
        "DriveDeviceInfo",
        "DriveNetworkIO",
        "DriveFanControl",
    ):
        assert symbol in unifi_official_api.__all__

    spec = create_autospec(UniFiDriveClient, instance=True)
    assert hasattr(spec, "get_system_info")
    assert hasattr(spec, "get_device_info")
    assert hasattr(spec, "get_network_io")
    assert hasattr(spec, "get_fan_control")


async def test_get_device_info_flat_payload_and_extra_fields() -> None:
    """GET /proxy/drive/api/v2/systems/device-info parses flat fields and extras."""
    payload = {
        "cpuUsage": 18.5,
        "cpuTemperature": 47.2,
        "memoryUsage": 42.1,
        "memoryTotalBytes": 17179869184,
        "memoryUsedBytes": 7232724992,
        "model": "UNAS Pro",
        "name": "  Studio UNAS  ",
        "firmwareVersion": "4.1.11",
        "driveVersion": "1.18.2",
        "nicLinkSpeed": 10000,
        "uptimeSeconds": 864000,
        "boardRevision": "rev-b",
    }

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(DEVICE_INFO_URL, status=200, payload=payload)
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=BASE_URL,
                session=session,
            ) as client:
                info = await client.get_device_info()

    assert info.cpu_usage == 18.5
    assert info.cpu_temperature == 47.2
    assert info.memory_usage == 42.1
    assert info.memory_total_bytes == 17179869184
    assert info.memory_used_bytes == 7232724992
    assert info.model == "UNAS Pro"
    assert info.name == "Studio UNAS"
    assert info.firmware_version == "4.1.11"
    assert info.drive_version == "1.18.2"
    assert info.nic_link_speed == 10000
    assert info.uptime_seconds == 864000
    assert info.model_extra == {"boardRevision": "rev-b"}


async def test_get_device_info_nested_shapes_and_zero_preservation() -> None:
    """Nested cpu/memory/nic dicts flatten defensively without mutating input or dropping 0."""
    nested_payload = {
        "cpu": {"usage": 0.0, "temperature": 39.5},
        "memory": {"usage": 0.0, "totalBytes": 8589934592, "usedBytes": 0},
        "nic": {"linkSpeed": "10GbE"},
        "unifiOsVersion": "4.1.9",
        "appVersion": "1.17.0",
        "uptime": 0,
    }
    original_snapshot = deepcopy(nested_payload)

    top_wins_payload = {
        "cpuUsage": 0.0,
        "cpu": {"usage": 99.0, "temperature": 51.0},
        "memory": {"percent": 65.0, "total": 4294967296, "used": 2791728742},
        "network": {"nicSpeedMbps": 2500},
    }

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(DEVICE_INFO_URL, status=200, payload=nested_payload)
            mocked.get(DEVICE_INFO_URL, status=200, payload={"data": top_wins_payload})
            mocked.get(DEVICE_INFO_URL, status=200, payload={})
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=BASE_URL,
                session=session,
            ) as client:
                nested = await client.system.get_device_info()
                assert nested_payload == original_snapshot
                assert nested.cpu_usage == 0.0
                assert nested.cpu_temperature == 39.5
                assert nested.memory_usage == 0.0
                assert nested.memory_total_bytes == 8589934592
                assert nested.memory_used_bytes == 0
                assert nested.nic_link_speed == "10GbE"
                assert nested.firmware_version == "4.1.9"
                assert nested.drive_version == "1.17.0"
                assert nested.uptime_seconds == 0

                top_wins = await client.get_device_info()
                assert top_wins.cpu_usage == 0.0
                assert top_wins.cpu_temperature == 51.0
                assert top_wins.memory_usage == 65.0
                assert top_wins.memory_total_bytes == 4294967296
                assert top_wins.memory_used_bytes == 2791728742
                assert top_wins.nic_link_speed == 2500

                sparse = await client.get_device_info()
                assert sparse.cpu_usage is None
                assert sparse.cpu_temperature is None
                assert sparse.memory_usage is None
                assert sparse.nic_link_speed is None
                assert sparse.uptime_seconds is None


async def test_get_device_info_ignores_non_mapping_nested_sections() -> None:
    """Non-mapping nested sections and empty nic mappings fall back cleanly."""
    payload = {
        "model": "UNAS",
        "cpu": None,
        "memory": "unavailable",
        "nic": ["eth0"],
        "network": None,
    }
    nic_fallback_payload = {
        "nic": {"mac": "aa:bb:cc:dd:ee:ff"},
        "network": {"linkSpeed": 2500},
    }
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(DEVICE_INFO_URL, status=200, payload=payload)
            mocked.get(DEVICE_INFO_URL, status=200, payload=nic_fallback_payload)
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=BASE_URL,
                session=session,
            ) as client:
                info = await client.get_device_info()
                fallback = await client.get_device_info()

    assert info.model == "UNAS"
    assert info.cpu_usage is None
    assert info.memory_usage is None
    assert info.nic_link_speed is None
    assert fallback.nic_link_speed == 2500


def test_telemetry_models_reject_non_mapping_via_parse_record() -> None:
    """Non-mapping inputs to telemetry models fail cleanly through parse_record."""
    from unifi_official_api.validation import parse_record

    for model_cls in (DriveDeviceInfo, DriveNetworkIO, DriveFanControl):
        with pytest.raises(UniFiResponseError):
            parse_record(model_cls, "not-a-mapping", model_cls.__name__)


async def test_get_network_io_aliases_partial_and_extra_fields() -> None:
    """GET /proxy/drive/api/v2/systems/network-io parses aliases, envelopes, and sparse data."""
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                NETWORK_IO_URL,
                status=200,
                payload={
                    "rxBytesPerSec": 1250000.5,
                    "txBytesPerSec": 0.0,
                    "timestamp": "2026-12-03T01:00:00Z",
                    "interface": "eth0",
                },
            )
            mocked.get(
                NETWORK_IO_URL,
                status=200,
                payload={"data": {"rxRate": 512.0, "txRate": 256.0, "timestamp": 1733187600}},
            )
            mocked.get(
                NETWORK_IO_URL,
                status=200,
                payload={"rx": 100, "txBytes": 200},
            )
            mocked.get(NETWORK_IO_URL, status=200, payload={})
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=BASE_URL,
                session=session,
            ) as client:
                full = await client.get_network_io()
                assert full.rx_bytes_per_sec == 1250000.5
                assert full.tx_bytes_per_sec == 0.0
                assert full.timestamp == "2026-12-03T01:00:00Z"
                assert full.model_extra == {"interface": "eth0"}

                enveloped = await client.system.get_network_io()
                assert enveloped.rx_bytes_per_sec == 512.0
                assert enveloped.tx_bytes_per_sec == 256.0
                assert enveloped.timestamp == 1733187600

                alt = await client.get_network_io()
                assert alt.rx_bytes_per_sec == 100.0
                assert alt.tx_bytes_per_sec == 200.0

                sparse = await client.get_network_io()
                assert sparse.rx_bytes_per_sec is None
                assert sparse.tx_bytes_per_sec is None
                assert sparse.timestamp is None


async def test_get_fan_control_profiles_null_coercion_and_extras() -> None:
    """GET /proxy/drive/api/v2/systems/fan-control handles profiles, null coercion, and extras."""
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                FAN_CONTROL_URL,
                status=200,
                payload={
                    "activeProfile": "balanced",
                    "availableProfiles": ["quiet", "balanced", "cooling"],
                    "fanRpm": 1420,
                },
            )
            mocked.get(
                FAN_CONTROL_URL,
                status=200,
                payload={"data": {"profile": "quiet", "availableProfiles": None}},
            )
            mocked.get(
                FAN_CONTROL_URL,
                status=200,
                payload={"mode": "cooling", "availableProfiles": None, "modes": ["cooling"]},
            )
            mocked.get(FAN_CONTROL_URL, status=200, payload={})
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=BASE_URL,
                session=session,
            ) as client:
                full = await client.get_fan_control()
                assert full.active_profile == "balanced"
                assert full.available_profiles == ["quiet", "balanced", "cooling"]
                assert full.model_extra == {"fanRpm": 1420}

                null_profiles = await client.system.get_fan_control()
                assert null_profiles.active_profile == "quiet"
                assert null_profiles.available_profiles == []

                fallback_modes = await client.get_fan_control()
                assert fallback_modes.active_profile == "cooling"
                assert fallback_modes.available_profiles == ["cooling"]

                sparse = await client.get_fan_control()
                assert sparse.active_profile is None
                assert sparse.available_profiles == []


async def test_telemetry_empty_string_optional_fields_coerce_cleanly() -> None:
    """Empty and whitespace-only strings in optional non-string telemetry fields coerce cleanly."""
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                DEVICE_INFO_URL,
                status=200,
                payload={
                    "cpuUsage": "",
                    "cpuTemperature": "  ",
                    "memoryUsage": "",
                    "memoryTotalBytes": "",
                    "memoryUsedBytes": " ",
                    "nicLinkSpeed": "",
                    "uptimeSeconds": "",
                },
            )
            mocked.get(
                DEVICE_INFO_URL,
                status=200,
                payload={
                    "cpu_usage": "",
                    "cpu": {"usage": 21.5, "temperature": ""},
                    "memory": {"usage": ""},
                },
            )
            mocked.get(
                NETWORK_IO_URL,
                status=200,
                payload={"rxBytesPerSec": "", "txBytesPerSec": "  ", "timestamp": ""},
            )
            mocked.get(
                FAN_CONTROL_URL,
                status=200,
                payload={"activeProfile": "quiet", "availableProfiles": "   "},
            )
            mocked.get(
                FAN_CONTROL_URL,
                status=200,
                payload={"activeProfile": "cooling", "availableProfiles": "", "modes": ["cooling"]},
            )
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=BASE_URL,
                session=session,
            ) as client:
                device_blank = await client.get_device_info()
                device_nested_fallback = await client.get_device_info()
                net_blank = await client.get_network_io()
                fan_blank = await client.get_fan_control()
                fan_fallback = await client.get_fan_control()

    assert device_blank.cpu_usage is None
    assert device_blank.cpu_temperature is None
    assert device_blank.memory_usage is None
    assert device_blank.memory_total_bytes is None
    assert device_blank.memory_used_bytes is None
    assert device_blank.nic_link_speed is None
    assert device_blank.uptime_seconds is None

    assert device_nested_fallback.cpu_usage == 21.5
    assert device_nested_fallback.cpu_temperature is None
    assert device_nested_fallback.memory_usage is None

    assert net_blank.rx_bytes_per_sec is None
    assert net_blank.tx_bytes_per_sec is None
    assert net_blank.timestamp is None

    assert fan_blank.active_profile == "quiet"
    assert fan_blank.available_profiles == []

    assert fan_fallback.active_profile == "cooling"
    assert fan_fallback.available_profiles == ["cooling"]


@pytest.mark.parametrize(
    ("method_name", "url", "invalid_payload"),
    [
        ("get_device_info", DEVICE_INFO_URL, '{"cpuUsage": "not-a-float"}'),
        ("get_network_io", NETWORK_IO_URL, '{"rxBytesPerSec": "not-a-float"}'),
        ("get_fan_control", FAN_CONTROL_URL, '{"availableProfiles": "not-a-list"}'),
    ],
)
@pytest.mark.parametrize(
    "body_override",
    [
        "",
        "null",
        "[]",
        '{"data": null}',
        '{"data": []}',
        None,
    ],
)
async def test_telemetry_invalid_and_empty_payloads_raise_response_error(
    method_name: str,
    url: str,
    invalid_payload: str,
    body_override: str | None,
) -> None:
    """Empty, null, list, or malformed telemetry payloads raise UniFiResponseError."""
    body = invalid_payload if body_override is None else body_override
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(url, status=200, body=body, content_type="application/json")
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=BASE_URL,
                session=session,
            ) as client:
                with pytest.raises(UniFiResponseError):
                    await getattr(client, method_name)()


@pytest.mark.parametrize(
    ("method_name", "url"),
    [
        ("get_device_info", DEVICE_INFO_URL),
        ("get_network_io", NETWORK_IO_URL),
        ("get_fan_control", FAN_CONTROL_URL),
    ],
)
@pytest.mark.parametrize(
    ("status", "body", "content_type", "expected_exc"),
    [
        (302, "", "text/plain", UniFiConnectionError),
        (200, "<html><body>Booting</body></html>", "text/html", UniFiConnectionError),
        (401, '{"error": "unauthorized"}', "application/json", UniFiAuthenticationError),
        (502, "bad gateway", "text/plain", UniFiResponseError),
        (503, "service unavailable", "text/plain", UniFiResponseError),
    ],
)
async def test_telemetry_proxy_and_http_error_paths(
    method_name: str,
    url: str,
    status: int,
    body: str,
    content_type: str,
    expected_exc: type[Exception],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Telemetry endpoints classify 3xx, 2xx HTML, 401, and 5xx through UniFiDriveClient."""
    api_key = "super-secret-drive-key"

    async def _no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("unifi_official_api.base.asyncio.sleep", _no_sleep)

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(url, status=status, body=body, content_type=content_type, repeat=True)
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key=api_key),
                base_url=BASE_URL,
                session=session,
            ) as client:
                with pytest.raises(expected_exc) as exc_info:
                    await getattr(client, method_name)()

    assert api_key not in str(exc_info.value)
    assert api_key not in repr(exc_info.value)
