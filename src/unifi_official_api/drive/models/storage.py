"""Storage pool, physical disk, and cache slot models for UniFi Drive API."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from pydantic import AliasChoices, Field, model_validator

from .base import DriveBaseModel

_SMART_FIELD_RULES: Final[tuple[tuple[str, tuple[str, ...], tuple[str, ...], bool], ...]] = (
    (
        "smart_status",
        ("smart_status", "smartStatus", "smartHealth"),
        ("smart_status", "smartStatus", "smartHealth", "status", "health"),
        True,
    ),
    (
        "temperature",
        ("temperature", "temp", "temperatureC"),
        ("temperature", "temp", "temperatureC"),
        False,
    ),
    (
        "power_on_hours",
        ("power_on_hours", "powerOnHours", "powerOnTime"),
        ("power_on_hours", "powerOnHours", "powerOnTime"),
        False,
    ),
    (
        "wear_level",
        ("wear_level", "wearLevel", "wearPercentage", "wear"),
        ("wear_level", "wearLevel", "wearPercentage", "wear"),
        False,
    ),
    (
        "bad_sectors",
        ("bad_sectors", "badSectors", "reallocatedSectors", "uncorrectableSectors"),
        ("bad_sectors", "badSectors", "reallocatedSectors", "uncorrectableSectors"),
        False,
    ),
)

_COLLECTION_ALIASES: Final[tuple[tuple[str, ...], ...]] = (
    ("pools", "storagePools"),
    ("disks", "drives", "physicalDisks"),
    ("cache_slots", "cacheSlots", "caches", "cache"),
)


def _is_missing(value: Any, *, blank_is_missing: bool) -> bool:
    """Return True when a field value is None or an empty string (when requested)."""
    if value is None:
        return True
    return blank_is_missing and isinstance(value, str) and not value.strip()


class DriveStoragePool(DriveBaseModel):
    """Storage pool returned by ``GET /proxy/drive/api/v2/storage``."""

    id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("id", "poolId", "pool_id"),
    )
    number: int | None = None
    name: str | None = None
    raid_level: str | None = Field(
        default=None,
        validation_alias=AliasChoices("raidLevel", "raid_level", "raidType", "raid"),
    )
    type: str | None = None
    status: str | None = None
    total_bytes: int | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "totalBytes",
            "total_bytes",
            "capacityBytes",
            "totalSize",
            "size",
        ),
    )
    used_bytes: int | None = Field(
        default=None,
        validation_alias=AliasChoices("usedBytes", "used_bytes", "usedSize", "used"),
    )
    free_bytes: int | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "freeBytes",
            "free_bytes",
            "availableBytes",
            "freeSize",
            "available",
        ),
    )


class DrivePhysicalDisk(DriveBaseModel):
    """Physical drive bay / disk telemetry returned by ``GET /proxy/drive/api/v2/storage``."""

    bay: int | str | None = Field(
        default=None,
        validation_alias=AliasChoices("bay", "slot", "bayNumber", "slotNumber"),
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
    status: str | None = None
    capacity_bytes: int | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "capacityBytes",
            "capacity_bytes",
            "sizeBytes",
            "size",
            "capacity",
        ),
    )
    temperature: float | int | None = Field(
        default=None,
        validation_alias=AliasChoices("temperature", "temp", "temperatureC"),
    )
    power_on_hours: int | None = Field(
        default=None,
        validation_alias=AliasChoices("powerOnHours", "power_on_hours", "powerOnTime"),
    )
    smart_status: str | None = Field(
        default=None,
        validation_alias=AliasChoices("smartStatus", "smart_status", "smartHealth"),
    )
    wear_level: float | int | None = Field(
        default=None,
        validation_alias=AliasChoices("wearLevel", "wear_level", "wearPercentage", "wear"),
    )
    bad_sectors: int | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "badSectors",
            "bad_sectors",
            "reallocatedSectors",
            "uncorrectableSectors",
        ),
    )
    smart: dict[str, Any] | None = None

    @model_validator(mode="before")
    @classmethod
    def _flatten_smart(cls, data: Any) -> Any:
        """Flatten nested ``smart`` attributes into absent top-level fields without mutating."""
        if not isinstance(data, Mapping):
            return data
        smart = data.get("smart")
        if not isinstance(smart, Mapping):
            return data

        copied: dict[str, Any] | None = None
        for target_key, top_keys, smart_keys, blank_is_missing in _SMART_FIELD_RULES:
            if any(
                not _is_missing(data.get(key), blank_is_missing=blank_is_missing)
                for key in top_keys
            ):
                continue
            for smart_key in smart_keys:
                val = smart.get(smart_key)
                if not _is_missing(val, blank_is_missing=blank_is_missing):
                    if copied is None:
                        copied = dict(data)
                    for key in top_keys:
                        copied.pop(key, None)
                    copied[target_key] = val
                    break
        return copied if copied is not None else data


class DriveCacheSlot(DriveBaseModel):
    """NVMe/SSD cache slot returned by ``GET /proxy/drive/api/v2/storage``."""

    slot: int | str | None = Field(
        default=None,
        validation_alias=AliasChoices("slot", "bay", "slotNumber"),
    )
    id: str | None = None
    model: str | None = None
    status: str | None = None
    capacity_bytes: int | None = Field(
        default=None,
        validation_alias=AliasChoices("capacityBytes", "capacity_bytes", "sizeBytes", "size"),
    )
    temperature: float | int | None = Field(
        default=None,
        validation_alias=AliasChoices("temperature", "temp", "temperatureC"),
    )
    wear_level: float | int | None = Field(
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
        """Coerce null collection fields to empty lists and drop null entries in lists."""
        if not isinstance(data, Mapping):
            return data

        copied: dict[str, Any] | None = None
        for keys in _COLLECTION_ALIASES:
            for key in keys:
                if key not in data:
                    continue
                value = data[key]
                if value is None:
                    if copied is None:
                        copied = dict(data)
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
