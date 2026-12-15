"""Storage pool, physical disk, and cache slot models for UniFi Drive API."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from pydantic import AliasChoices, Field, model_validator

from .base import (
    BlankAsNoneDict,
    BlankAsNoneInt,
    BlankAsNoneIntOrStr,
    BlankAsNoneNumber,
    DriveBaseModel,
    is_blank_or_none,
)

_SMART_FIELD_RULES: Final[tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...]] = (
    (
        "smart_status",
        ("smart_status", "smartStatus", "smartHealth"),
        ("smart_status", "smartStatus", "smartHealth", "status", "health"),
    ),
    (
        "temperature",
        ("temperature", "temp", "temperatureC"),
        ("temperature", "temp", "temperatureC"),
    ),
    (
        "power_on_hours",
        ("power_on_hours", "powerOnHours", "powerOnTime"),
        ("power_on_hours", "powerOnHours", "powerOnTime"),
    ),
    (
        "wear_level",
        ("wear_level", "wearLevel", "wearPercentage", "wear"),
        ("wear_level", "wearLevel", "wearPercentage", "wear"),
    ),
    (
        "bad_sectors",
        (
            "bad_sectors",
            "badSectors",
            "reallocatedSectors",
            "uncorrectableSectors",
            "badSectorCount",
        ),
        (
            "bad_sectors",
            "badSectors",
            "reallocatedSectors",
            "uncorrectableSectors",
            "badSectorCount",
        ),
    ),
)

_POOL_RAID_LEVEL_KEYS: Final[tuple[str, ...]] = (
    "raidLevel",
    "raid_level",
    "raidType",
    "raid",
)

_COLLECTION_ALIASES: Final[tuple[tuple[str, ...], ...]] = (
    ("pools", "storagePools"),
    ("disks", "drives", "physicalDisks"),
    ("cache_slots", "cacheSlots", "caches", "cache"),
)


class DriveStoragePool(DriveBaseModel):
    """Storage pool returned by ``GET /proxy/drive/api/v2/storage``."""

    id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("id", "poolId", "pool_id"),
    )
    number: BlankAsNoneInt = None
    name: str | None = None
    raid_level: str | None = Field(
        default=None,
        validation_alias=AliasChoices("raidLevel", "raid_level", "raidType", "raid"),
    )
    type: str | None = None
    status: str | None = None
    total_bytes: BlankAsNoneInt = Field(
        default=None,
        validation_alias=AliasChoices(
            "totalBytes",
            "total_bytes",
            "capacityBytes",
            "totalSize",
            "size",
            "capacity",
        ),
    )
    used_bytes: BlankAsNoneInt = Field(
        default=None,
        validation_alias=AliasChoices("usedBytes", "used_bytes", "usedSize", "used", "usage"),
    )
    free_bytes: BlankAsNoneInt = Field(
        default=None,
        validation_alias=AliasChoices(
            "freeBytes",
            "free_bytes",
            "availableBytes",
            "freeSize",
            "available",
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _resolve_raid_level(cls, data: Any) -> Any:
        """Resolve RAID level from raidGroups or preferLevel when explicit keys are absent."""
        if not isinstance(data, Mapping):
            return data
        if any(not is_blank_or_none(data.get(key)) for key in _POOL_RAID_LEVEL_KEYS):
            return data

        fallback: str | None = None
        raid_groups = data.get("raidGroups")
        if isinstance(raid_groups, list):
            for group in raid_groups:
                if not isinstance(group, Mapping) or group.get("isSSDCache") is True:
                    continue
                level = group.get("currentLevel")
                if isinstance(level, str) and level.strip():
                    fallback = level
                    break
        if fallback is None:
            prefer_level = data.get("preferLevel")
            if isinstance(prefer_level, str) and prefer_level.strip():
                fallback = prefer_level
        if fallback is None:
            return data

        copied = dict(data)
        for key in _POOL_RAID_LEVEL_KEYS:
            copied.pop(key, None)
        copied["raid_level"] = fallback
        return copied


class DrivePhysicalDisk(DriveBaseModel):
    """Physical drive bay / disk telemetry returned by ``GET /proxy/drive/api/v2/storage``."""

    bay: BlankAsNoneIntOrStr = Field(
        default=None,
        validation_alias=AliasChoices("bay", "slot", "bayNumber", "slotNumber", "slotId"),
    )
    id: str | None = None
    name: str | None = None
    model: str | None = None
    serial: str | None = None
    firmware: str | None = Field(
        default=None,
        validation_alias=AliasChoices("firmware", "firmwareVersion", "fwVersion"),
    )
    type: str | None = Field(
        default=None,
        validation_alias=AliasChoices("type", "diskType", "mediaType"),
    )
    status: str | None = Field(
        default=None,
        validation_alias=AliasChoices("status", "state"),
    )
    capacity_bytes: BlankAsNoneInt = Field(
        default=None,
        validation_alias=AliasChoices(
            "capacityBytes",
            "capacity_bytes",
            "sizeBytes",
            "size",
            "capacity",
        ),
    )
    temperature: BlankAsNoneNumber = Field(
        default=None,
        validation_alias=AliasChoices("temperature", "temp", "temperatureC"),
    )
    power_on_hours: BlankAsNoneInt = Field(
        default=None,
        validation_alias=AliasChoices("powerOnHours", "power_on_hours", "powerOnTime"),
    )
    smart_status: str | None = Field(
        default=None,
        validation_alias=AliasChoices("smartStatus", "smart_status", "smartHealth"),
    )
    wear_level: BlankAsNoneNumber = Field(
        default=None,
        validation_alias=AliasChoices("wearLevel", "wear_level", "wearPercentage", "wear"),
    )
    bad_sectors: BlankAsNoneInt = Field(
        default=None,
        validation_alias=AliasChoices(
            "badSectors",
            "bad_sectors",
            "reallocatedSectors",
            "uncorrectableSectors",
            "badSectorCount",
        ),
    )
    smart: BlankAsNoneDict = None

    @model_validator(mode="before")
    @classmethod
    def _flatten_smart(cls, data: Any) -> Any:
        """Flatten nested ``smart`` attributes and fallback ``state`` without mutating."""
        if not isinstance(data, Mapping):
            return data

        copied: dict[str, Any] | None = None
        if is_blank_or_none(data.get("status")) and not is_blank_or_none(data.get("state")):
            copied = dict(data)
            copied.pop("status", None)

        smart = data.get("smart")
        if not isinstance(smart, Mapping):
            return copied if copied is not None else data

        for target_key, top_keys, smart_keys in _SMART_FIELD_RULES:
            if any(not is_blank_or_none(data.get(key)) for key in top_keys):
                continue
            for smart_key in smart_keys:
                val = smart.get(smart_key)
                if not is_blank_or_none(val):
                    if copied is None:
                        copied = dict(data)
                    for key in top_keys:
                        copied.pop(key, None)
                    copied[target_key] = val
                    break
        return copied if copied is not None else data


class DriveCacheSlot(DriveBaseModel):
    """NVMe/SSD cache slot returned by ``GET /proxy/drive/api/v2/storage``."""

    slot: BlankAsNoneIntOrStr = Field(
        default=None,
        validation_alias=AliasChoices("slot", "bay", "slotNumber", "slotId"),
    )
    id: str | None = None
    model: str | None = None
    status: str | None = None
    capacity_bytes: BlankAsNoneInt = Field(
        default=None,
        validation_alias=AliasChoices("capacityBytes", "capacity_bytes", "sizeBytes", "size"),
    )
    temperature: BlankAsNoneNumber = Field(
        default=None,
        validation_alias=AliasChoices("temperature", "temp", "temperatureC"),
    )
    wear_level: BlankAsNoneNumber = Field(
        default=None,
        validation_alias=AliasChoices("wearLevel", "wear_level", "wear"),
    )
    type: str | None = None


class DriveStorageInfo(DriveBaseModel):
    """Top-level storage payload returned by ``GET /proxy/drive/api/v2/storage``."""

    pools: list[DriveStoragePool] = Field(
        default_factory=list,
        validation_alias=AliasChoices("pools", "storagePools"),
    )
    disks: list[DrivePhysicalDisk] = Field(
        default_factory=list,
        validation_alias=AliasChoices("disks", "drives", "physicalDisks"),
    )
    cache_slots: list[DriveCacheSlot] = Field(
        default_factory=list,
        validation_alias=AliasChoices("cacheSlots", "cache_slots", "caches", "cache"),
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize_collections(cls, data: Any) -> Any:
        """Coerce null/blank collection fields to empty lists and drop null entries in lists."""
        if not isinstance(data, Mapping):
            return data

        copied: dict[str, Any] | None = None
        for keys in _COLLECTION_ALIASES:
            has_non_missing = any(
                not is_blank_or_none(data.get(key)) for key in keys if key in data
            )
            for key in keys:
                if key not in data:
                    continue
                value = data[key]
                if is_blank_or_none(value):
                    if copied is None:
                        copied = dict(data)
                    if has_non_missing:
                        copied.pop(key, None)
                    else:
                        copied[key] = []
                elif isinstance(value, list) and any(item is None for item in value):
                    if copied is None:
                        copied = dict(data)
                    copied[key] = [item for item in value if item is not None]
        return copied if copied is not None else data


__all__ = [
    "DriveCacheSlot",
    "DrivePhysicalDisk",
    "DriveStorageInfo",
    "DriveStoragePool",
]
