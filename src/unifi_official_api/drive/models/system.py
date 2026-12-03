"""System identity and telemetry models for UniFi Drive API."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Final

from pydantic import AliasChoices, Field, model_validator

from .base import (
    BlankAsNoneBool,
    BlankAsNoneDict,
    BlankAsNoneFloat,
    BlankAsNoneInt,
    BlankAsNoneNumber,
    BlankAsNoneNumberOrStr,
    DriveBaseModel,
    is_blank_or_none,
)

_MAC_SEPARATOR_RE: Final[re.Pattern[str]] = re.compile(r"[:\-.\s]+")
_HEX_12_RE: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{12}")

_FAN_PROFILES_KEYS: Final[tuple[str, ...]] = (
    "availableProfiles",
    "available_profiles",
    "profiles",
    "modes",
)

_DEVICE_INFO_NESTED_FIELDS: Final[
    tuple[tuple[tuple[str, ...], str, tuple[str, ...], tuple[str, ...]], ...]
] = (
    (
        ("cpu",),
        "cpuUsage",
        ("cpuUsage", "cpu_usage", "cpuPercent", "cpuUtilization"),
        ("usage", "percent", "utilization", "cpuUsage", "cpuPercent", "cpuUtilization"),
    ),
    (
        ("cpu",),
        "cpuTemperature",
        ("cpuTemperature", "cpu_temperature", "cpuTemp"),
        ("temperature", "temp", "cpuTemperature", "cpuTemp"),
    ),
    (
        ("memory",),
        "memoryUsage",
        ("memoryUsage", "memory_usage", "memoryPercent"),
        ("usage", "percent", "usagePercent", "memoryUsage", "memoryPercent"),
    ),
    (
        ("memory",),
        "memoryTotalBytes",
        ("memoryTotalBytes", "memory_total_bytes", "totalMemoryBytes", "totalMemory"),
        ("totalBytes", "total", "memoryTotalBytes", "totalMemoryBytes", "totalMemory"),
    ),
    (
        ("memory",),
        "memoryUsedBytes",
        ("memoryUsedBytes", "memory_used_bytes", "usedMemoryBytes", "usedMemory"),
        ("usedBytes", "used", "memoryUsedBytes", "usedMemoryBytes", "usedMemory"),
    ),
    (
        ("nic", "network"),
        "nicLinkSpeed",
        ("nicLinkSpeed", "nic_link_speed", "linkSpeed", "nicSpeedMbps"),
        ("linkSpeed", "link_speed", "speed", "nicLinkSpeed", "nicSpeedMbps"),
    ),
)


def _first_present(mapping: Mapping[str, Any], keys: tuple[str, ...]) -> Any:
    """Return the first non-None and non-blank value found for ``keys`` in ``mapping``."""
    for key in keys:
        value = mapping.get(key)
        if not is_blank_or_none(value):
            return value
    return None


class DriveSystemInfo(DriveBaseModel):
    """Console system identity returned by ``GET /api/system``."""

    mac: str | None = None
    name: str | None = None
    shortname: str | None = None
    device_state: str | None = Field(default=None, alias="deviceState")
    cloud_connected: BlankAsNoneBool = Field(default=None, alias="cloudConnected")
    hardware: BlankAsNoneDict = None

    @model_validator(mode="before")
    @classmethod
    def _extract_hardware_fields(cls, data: Any) -> Any:
        """Populate top-level ``mac`` and ``shortname`` from nested ``hardware`` when absent."""
        if not isinstance(data, Mapping):
            return data
        hardware = data.get("hardware")
        if not isinstance(hardware, Mapping):
            return data
        copied = dict(data)
        if is_blank_or_none(copied.get("mac")) and not is_blank_or_none(hardware.get("mac")):
            copied["mac"] = hardware["mac"]
        if is_blank_or_none(copied.get("shortname")) and not is_blank_or_none(
            hardware.get("shortname")
        ):
            copied["shortname"] = hardware["shortname"]
        return copied

    @property
    def normalized_mac(self) -> str | None:
        """Return lowercase colon-separated MAC when 12 hex digits, else cleaned lowercase."""
        stripped = (self.mac or "").strip()
        if not stripped:
            return None
        compact = _MAC_SEPARATOR_RE.sub("", stripped).lower()
        if _HEX_12_RE.fullmatch(compact):
            return ":".join(compact[i : i + 2] for i in range(0, 12, 2))
        return stripped.lower()


class DriveDeviceInfo(DriveBaseModel):
    """Hardware telemetry returned by ``GET /proxy/drive/api/v2/systems/device-info``."""

    cpu_usage: BlankAsNoneFloat = Field(
        default=None,
        validation_alias=AliasChoices("cpuUsage", "cpu_usage", "cpuPercent", "cpuUtilization"),
    )
    cpu_temperature: BlankAsNoneFloat = Field(
        default=None,
        validation_alias=AliasChoices("cpuTemperature", "cpu_temperature", "cpuTemp"),
    )
    memory_usage: BlankAsNoneFloat = Field(
        default=None,
        validation_alias=AliasChoices("memoryUsage", "memory_usage", "memoryPercent"),
    )
    memory_total_bytes: BlankAsNoneInt = Field(
        default=None,
        validation_alias=AliasChoices(
            "memoryTotalBytes",
            "memory_total_bytes",
            "totalMemoryBytes",
            "totalMemory",
        ),
    )
    memory_used_bytes: BlankAsNoneInt = Field(
        default=None,
        validation_alias=AliasChoices(
            "memoryUsedBytes",
            "memory_used_bytes",
            "usedMemoryBytes",
            "usedMemory",
        ),
    )
    model: str | None = None
    name: str | None = None
    firmware_version: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "firmwareVersion",
            "firmware_version",
            "unifiOsVersion",
            "osVersion",
            "version",
        ),
    )
    drive_version: str | None = Field(
        default=None,
        validation_alias=AliasChoices("driveVersion", "drive_version", "appVersion"),
    )
    nic_link_speed: BlankAsNoneNumberOrStr = Field(
        default=None,
        validation_alias=AliasChoices(
            "nicLinkSpeed",
            "nic_link_speed",
            "linkSpeed",
            "nicSpeedMbps",
        ),
    )
    uptime_seconds: BlankAsNoneNumber = Field(
        default=None,
        validation_alias=AliasChoices("uptimeSeconds", "uptime_seconds", "uptime"),
    )

    @model_validator(mode="before")
    @classmethod
    def _flatten_nested_sections(cls, data: Any) -> Any:
        """Flatten nested ``cpu``, ``memory``, and ``nic``/``network`` dicts when absent."""
        if not isinstance(data, Mapping):
            return data
        copied: dict[str, Any] | None = None
        for section_keys, target_key, top_keys, nested_keys in _DEVICE_INFO_NESTED_FIELDS:
            if _first_present(data, top_keys) is not None:
                continue
            for section_key in section_keys:
                section = data.get(section_key)
                if isinstance(section, Mapping):
                    value = _first_present(section, nested_keys)
                    if value is not None:
                        if copied is None:
                            copied = dict(data)
                        for key in top_keys:
                            copied.pop(key, None)
                        copied[target_key] = value
                        break
        return copied if copied is not None else data


class DriveNetworkIO(DriveBaseModel):
    """Network throughput returned by ``GET /proxy/drive/api/v2/systems/network-io``."""

    rx_bytes_per_sec: BlankAsNoneFloat = Field(
        default=None,
        validation_alias=AliasChoices(
            "rxBytesPerSec",
            "rx_bytes_per_sec",
            "rxRate",
            "rx",
            "rxBytes",
        ),
    )
    tx_bytes_per_sec: BlankAsNoneFloat = Field(
        default=None,
        validation_alias=AliasChoices(
            "txBytesPerSec",
            "tx_bytes_per_sec",
            "txRate",
            "tx",
            "txBytes",
        ),
    )
    timestamp: BlankAsNoneNumberOrStr = None


class DriveFanControl(DriveBaseModel):
    """Fan profile state returned by ``GET /proxy/drive/api/v2/systems/fan-control``."""

    active_profile: str | None = Field(
        default=None,
        validation_alias=AliasChoices("activeProfile", "active_profile", "profile", "mode"),
    )
    available_profiles: list[str] = Field(
        default_factory=list,
        validation_alias=AliasChoices(
            "availableProfiles",
            "available_profiles",
            "profiles",
            "modes",
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce_null_profiles(cls, data: Any) -> Any:
        """Coerce explicit null or blank available fan profile lists to ``[]``."""
        if not isinstance(data, Mapping):
            return data
        if not any(key in data and is_blank_or_none(data[key]) for key in _FAN_PROFILES_KEYS):
            return data
        copied = dict(data)
        has_non_missing = any(not is_blank_or_none(copied.get(key)) for key in _FAN_PROFILES_KEYS)
        for key in _FAN_PROFILES_KEYS:
            if key in copied and is_blank_or_none(copied[key]):
                if has_non_missing:
                    del copied[key]
                else:
                    copied[key] = []
        return copied


__all__ = [
    "DriveDeviceInfo",
    "DriveFanControl",
    "DriveNetworkIO",
    "DriveSystemInfo",
]
