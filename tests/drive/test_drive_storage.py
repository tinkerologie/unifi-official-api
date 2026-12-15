"""Tests for UniFi Drive storage pools, physical disks, and SMART models."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import aiohttp
import pytest
from aioresponses import aioresponses

from unifi_official_api import (
    ApiKeyAuth,
    DriveCacheSlot,
    DrivePhysicalDisk,
    DriveStorageInfo,
    DriveStoragePool,
    StorageEndpoint,
    UniFiAuthenticationError,
    UniFiConnectionError,
    UniFiDriveClient,
    UniFiResponseError,
)
from unifi_official_api.const import DRIVE_API_PATH
from unifi_official_api.drive import (
    DriveBaseModel,
)
from unifi_official_api.drive import (
    DriveCacheSlot as DrivePkgCacheSlot,
)
from unifi_official_api.drive import (
    DrivePhysicalDisk as DrivePkgPhysicalDisk,
)
from unifi_official_api.drive import (
    DriveStorageInfo as DrivePkgStorageInfo,
)
from unifi_official_api.drive import (
    DriveStoragePool as DrivePkgStoragePool,
)
from unifi_official_api.drive import (
    StorageEndpoint as DrivePkgStorageEndpoint,
)
from unifi_official_api.validation import parse_record

STORAGE_PATH = f"{DRIVE_API_PATH}/storage"


def test_drive_storage_exports() -> None:
    """Storage models and endpoint are exported from drive and top-level packages."""
    assert DriveStoragePool is DrivePkgStoragePool
    assert DrivePhysicalDisk is DrivePkgPhysicalDisk
    assert DriveCacheSlot is DrivePkgCacheSlot
    assert DriveStorageInfo is DrivePkgStorageInfo
    assert StorageEndpoint is DrivePkgStorageEndpoint
    assert issubclass(DriveStoragePool, DriveBaseModel)
    assert issubclass(DrivePhysicalDisk, DriveBaseModel)
    assert issubclass(DriveCacheSlot, DriveBaseModel)
    assert issubclass(DriveStorageInfo, DriveBaseModel)


async def test_get_storage_healthy_payload() -> None:
    """GET /proxy/drive/api/v2/storage parses healthy pools, disks, and cache slots."""
    base_url = "https://192.168.1.50"
    payload = {
        "pools": [
            {
                "id": "pool-1",
                "number": 1,
                "name": "Main Storage",
                "raidLevel": "raid5",
                "type": "storage",
                "status": "HEALTHY",
                "totalBytes": 24000000000000,
                "usedBytes": 8000000000000,
                "freeBytes": 16000000000000,
            }
        ],
        "disks": [
            {
                "bay": 1,
                "id": "disk-1",
                "name": "Drive 1",
                "model": "WDC WD80EFZX",
                "serial": "SERIAL001",
                "firmware": "83.00A83",
                "type": "HDD",
                "status": "ONLINE",
                "capacityBytes": 8000000000000,
                "temperature": 34,
                "powerOnHours": 12450,
                "smartStatus": "PASSED",
                "wearLevel": 0,
                "badSectors": 0,
            }
        ],
        "cacheSlots": [
            {
                "slot": 1,
                "id": "cache-1",
                "model": "Samsung 990 PRO",
                "status": "ONLINE",
                "capacityBytes": 1000000000000,
                "temperature": 41.5,
                "wearLevel": 3,
                "type": "NVMe",
            }
        ],
    }

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(f"{base_url}{STORAGE_PATH}", status=200, payload=payload)
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=base_url,
                session=session,
            ) as client:
                storage = await client.get_storage()

    assert isinstance(storage, DriveStorageInfo)
    assert len(storage.pools) == 1
    pool = storage.pools[0]
    assert pool.id == "pool-1"
    assert pool.number == 1
    assert pool.name == "Main Storage"
    assert pool.raid_level == "raid5"
    assert pool.type == "storage"
    assert pool.status == "HEALTHY"
    assert pool.total_bytes == 24000000000000
    assert pool.used_bytes == 8000000000000
    assert pool.free_bytes == 16000000000000

    assert len(storage.disks) == 1
    disk = storage.disks[0]
    assert disk.bay == 1
    assert disk.id == "disk-1"
    assert disk.name == "Drive 1"
    assert disk.model == "WDC WD80EFZX"
    assert disk.serial == "SERIAL001"
    assert disk.firmware == "83.00A83"
    assert disk.type == "HDD"
    assert disk.status == "ONLINE"
    assert disk.capacity_bytes == 8000000000000
    assert disk.temperature == 34
    assert disk.power_on_hours == 12450
    assert disk.smart_status == "PASSED"
    assert disk.wear_level == 0
    assert disk.bad_sectors == 0

    assert len(storage.cache_slots) == 1
    cache = storage.cache_slots[0]
    assert cache.slot == 1
    assert cache.id == "cache-1"
    assert cache.model == "Samsung 990 PRO"
    assert cache.status == "ONLINE"
    assert cache.capacity_bytes == 1000000000000
    assert cache.temperature == pytest.approx(41.5)
    assert cache.wear_level == 3
    assert cache.type == "NVMe"


async def test_get_storage_data_envelope_aliases_and_extra_fields() -> None:
    """Storage endpoint unwraps ``data`` envelopes, handles aliases, and keeps extras."""
    base_url = "https://192.168.1.50"
    payload = {
        "data": {
            "storagePools": [
                {
                    "poolId": "pool-alt",
                    "raidType": "raid10",
                    "status": "DEGRADED",
                    "totalSize": 16000000000000,
                    "usedSize": 12000000000000,
                    "freeSize": 4000000000000,
                    "rebuildProgress": 42,
                }
            ],
            "drives": [
                {
                    "bayNumber": "bay-2",
                    "firmwareVersion": "FW-2.1",
                    "diskType": "SSD",
                    "status": "WARNING",
                    "sizeBytes": 4000000000000,
                    "temp": 52.3,
                    "powerOnTime": 25000,
                    "smartHealth": "WARNING",
                    "wearPercentage": 88.5,
                    "uncorrectableSectors": 14,
                    "vendorSpecific": "extra-disk-val",
                }
            ],
            "caches": [
                {
                    "slotNumber": "nvme0",
                    "size": 500000000000,
                    "temperatureC": 49,
                    "wear": 19,
                    "cacheExtra": True,
                }
            ],
            "futureStorageField": {"version": 2},
        }
    }

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(f"{base_url}{STORAGE_PATH}", status=200, payload=payload)
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=base_url,
                session=session,
            ) as client:
                storage = await client.storage.get()

    assert storage.model_extra == {"futureStorageField": {"version": 2}}
    pool = storage.pools[0]
    assert pool.id == "pool-alt"
    assert pool.raid_level == "raid10"
    assert pool.status == "DEGRADED"
    assert pool.total_bytes == 16000000000000
    assert pool.used_bytes == 12000000000000
    assert pool.free_bytes == 4000000000000
    assert pool.model_extra == {"rebuildProgress": 42}

    disk = storage.disks[0]
    assert disk.bay == "bay-2"
    assert disk.firmware == "FW-2.1"
    assert disk.type == "SSD"
    assert disk.status == "WARNING"
    assert disk.capacity_bytes == 4000000000000
    assert disk.temperature == pytest.approx(52.3)
    assert disk.power_on_hours == 25000
    assert disk.smart_status == "WARNING"
    assert disk.wear_level == pytest.approx(88.5)
    assert disk.bad_sectors == 14
    assert disk.model_extra == {"vendorSpecific": "extra-disk-val"}

    cache = storage.cache_slots[0]
    assert cache.slot == "nvme0"
    assert cache.capacity_bytes == 500000000000
    assert cache.temperature == 49
    assert cache.wear_level == 19
    assert cache.model_extra == {"cacheExtra": True}


async def test_get_storage_degraded_pools_and_smart_failing_disks() -> None:
    """Degraded/failed pools and SMART-failing disks flatten nested SMART data cleanly."""
    base_url = "https://192.168.1.50"
    raw_payload: dict[str, Any] = {
        "pools": [
            {"id": "pool-fail", "status": "FAILED", "raid": "raid5"},
        ],
        "disks": [
            {
                "slot": 1,
                "status": "FAILED",
                "smart": {
                    "health": "FAILED",
                    "temperature": 67,
                    "powerOnHours": 54321,
                    "wear": 99,
                    "reallocatedSectors": 128,
                },
            },
            {
                "bay": 2,
                "status": "ONLINE",
                "smartStatus": "PASSED",
                "temperature": 0,
                "wearLevel": 0,
                "badSectors": 0,
                "smart": {
                    "status": "FAILED",
                    "temperature": 99,
                    "wearLevel": 50,
                    "badSectors": 12,
                    "power_on_hours": 888,
                },
            },
            {
                "bay": 3,
                "smartStatus": "   ",
                "smart": {
                    "status": "WARNING",
                    "temp": 55,
                    "powerOnTime": 10200,
                },
            },
        ],
    }
    snapshot_before = deepcopy(raw_payload)

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(f"{base_url}{STORAGE_PATH}", status=200, payload=raw_payload)
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=base_url,
                session=session,
            ) as client:
                storage = await client.get_storage()

    # Caller input dictionary must never be mutated.
    assert raw_payload == snapshot_before

    assert storage.pools[0].status == "FAILED"
    assert storage.pools[0].raid_level == "raid5"

    failing_disk = storage.disks[0]
    assert failing_disk.bay == 1
    assert failing_disk.status == "FAILED"
    assert failing_disk.smart_status == "FAILED"
    assert failing_disk.temperature == 67
    assert failing_disk.power_on_hours == 54321
    assert failing_disk.wear_level == 99
    assert failing_disk.bad_sectors == 128
    assert failing_disk.smart == snapshot_before["disks"][0]["smart"]

    # Top-level non-None values (including 0) must not be overwritten by nested smart.
    zero_disk = storage.disks[1]
    assert zero_disk.smart_status == "PASSED"
    assert zero_disk.temperature == 0
    assert zero_disk.wear_level == 0
    assert zero_disk.bad_sectors == 0
    assert zero_disk.power_on_hours == 888

    # Whitespace-only smartStatus falls back to nested smart.status.
    blank_status_disk = storage.disks[2]
    assert blank_status_disk.smart_status == "WARNING"
    assert blank_status_disk.temperature == 55
    assert blank_status_disk.power_on_hours == 10200


async def test_get_storage_empty_bays_null_fields_and_absent_cache_slots() -> None:
    """Empty drive bays, null optional fields, null lists, and absent cache slots parse cleanly."""
    base_url = "https://192.168.1.50"
    payload_nulls: dict[str, Any] = {
        "pools": None,
        "disks": [
            None,
            {"bay": 4, "status": "EMPTY", "model": None, "smart": None},
            {},
        ],
        "cacheSlots": None,
    }
    payload_empty: dict[str, Any] = {}
    payload_null_disk_entry: dict[str, Any] = {
        "disks": [None, {"bay": 1, "status": "ONLINE"}],
    }

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(f"{base_url}{STORAGE_PATH}", status=200, payload=payload_nulls)
            mocked.get(f"{base_url}{STORAGE_PATH}", status=200, payload=payload_empty)
            mocked.get(f"{base_url}{STORAGE_PATH}", status=200, payload=payload_null_disk_entry)
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=base_url,
                session=session,
            ) as client:
                storage_nulls = await client.get_storage()
                storage_empty = await client.get_storage()
                storage_null_entry = await client.get_storage()

    assert storage_nulls.pools == []
    assert storage_nulls.cache_slots == []
    assert len(storage_nulls.disks) == 2
    assert storage_nulls.disks[0].bay == 4
    assert storage_nulls.disks[0].status == "EMPTY"
    assert storage_nulls.disks[0].model is None
    assert storage_nulls.disks[0].smart is None
    assert storage_nulls.disks[1].bay is None
    assert storage_nulls.disks[1].smart_status is None

    assert storage_empty.pools == []
    assert storage_empty.disks == []
    assert storage_empty.cache_slots == []

    assert len(storage_null_entry.disks) == 1
    assert storage_null_entry.disks[0].bay == 1


async def test_get_storage_empty_string_optional_fields_coerce_cleanly() -> None:
    """Empty and whitespace-only strings in optional non-string storage fields coerce cleanly."""
    base_url = "https://192.168.1.50"
    payload_blank_fields: dict[str, Any] = {
        "pools": [
            {
                "id": "pool-blank",
                "number": "",
                "totalBytes": "  ",
                "usedBytes": "",
                "freeBytes": "",
            }
        ],
        "disks": [
            {
                "bay": "",
                "capacityBytes": "",
                "temperature": "",
                "powerOnHours": "  ",
                "wearLevel": "",
                "badSectors": "",
                "smart": "",
            },
            {
                "bay": 2,
                "temperature": "",
                "powerOnHours": "   ",
                "smart": {
                    "status": "PASSED",
                    "temperature": 41,
                    "powerOnHours": "",
                    "wear": "  ",
                    "badSectors": "",
                },
            },
        ],
        "cacheSlots": [
            {
                "slot": "  ",
                "capacityBytes": "",
                "temperature": "",
                "wearLevel": " ",
            }
        ],
    }
    payload_blank_collections: dict[str, Any] = {
        "pools": "",
        "disks": "   ",
        "cacheSlots": "",
    }
    payload_blank_alias_fallback: dict[str, Any] = {
        "pools": "",
        "storagePools": [{"id": "pool-real", "number": 1}],
    }

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(f"{base_url}{STORAGE_PATH}", status=200, payload=payload_blank_fields)
            mocked.get(f"{base_url}{STORAGE_PATH}", status=200, payload=payload_blank_collections)
            mocked.get(
                f"{base_url}{STORAGE_PATH}", status=200, payload=payload_blank_alias_fallback
            )
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=base_url,
                session=session,
            ) as client:
                storage = await client.get_storage()
                blank_collections = await client.get_storage()
                alias_fallback = await client.get_storage()

    pool = storage.pools[0]
    assert pool.id == "pool-blank"
    assert pool.number is None
    assert pool.total_bytes is None
    assert pool.used_bytes is None
    assert pool.free_bytes is None

    blank_disk = storage.disks[0]
    assert blank_disk.bay is None
    assert blank_disk.capacity_bytes is None
    assert blank_disk.temperature is None
    assert blank_disk.power_on_hours is None
    assert blank_disk.wear_level is None
    assert blank_disk.bad_sectors is None
    assert blank_disk.smart is None

    smart_disk = storage.disks[1]
    assert smart_disk.bay == 2
    assert smart_disk.smart_status == "PASSED"
    assert smart_disk.temperature == 41
    assert smart_disk.power_on_hours is None
    assert smart_disk.wear_level is None
    assert smart_disk.bad_sectors is None

    cache = storage.cache_slots[0]
    assert cache.slot is None
    assert cache.capacity_bytes is None
    assert cache.temperature is None
    assert cache.wear_level is None

    assert blank_collections.pools == []
    assert blank_collections.disks == []
    assert blank_collections.cache_slots == []

    assert len(alias_fallback.pools) == 1
    assert alias_fallback.pools[0].id == "pool-real"
    assert alias_fallback.pools[0].number == 1


def test_storage_validators_reject_non_mapping_via_parse_record() -> None:
    """Non-mapping payloads fail validation cleanly through parse_record."""
    with pytest.raises(UniFiResponseError):
        parse_record(DriveStorageInfo, "not-a-mapping", "Drive storage")
    with pytest.raises(UniFiResponseError):
        parse_record(DrivePhysicalDisk, ["not-a-mapping"], "Drive disk")


@pytest.mark.parametrize(
    ("status", "body", "content_type"),
    [
        (200, "", "application/json"),
        (200, "null", "application/json"),
        (200, "[]", "application/json"),
        (200, '{"data": null}', "application/json"),
        (200, '{"data": []}', "application/json"),
        (200, '{"pools": "not-a-list"}', "application/json"),
        (200, '{"disks": [{"temperature": "hot"}]}', "application/json"),
    ],
)
async def test_get_storage_malformed_payloads_raise_response_error(
    status: int,
    body: str,
    content_type: str,
) -> None:
    """Empty, null, non-dict, or invalid storage payloads raise UniFiResponseError."""
    base_url = "https://192.168.1.50"

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                f"{base_url}{STORAGE_PATH}",
                status=status,
                body=body,
                content_type=content_type,
            )
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=base_url,
                session=session,
            ) as client:
                with pytest.raises(UniFiResponseError):
                    await client.get_storage()


async def test_get_storage_propagates_proxy_and_http_errors() -> None:
    """3xx redirects, 2xx HTML pages, 401, and 5xx propagate through UniFiDriveClient."""
    base_url = "https://192.168.1.50"
    api_key = "super-secret-drive-key"

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(f"{base_url}{STORAGE_PATH}", status=302, headers={"Location": "/login"})
            mocked.get(
                f"{base_url}{STORAGE_PATH}",
                status=200,
                body="<html><body>Booting</body></html>",
                content_type="text/html",
            )
            mocked.get(f"{base_url}{STORAGE_PATH}", status=401, payload={"error": "unauthorized"})
            mocked.get(f"{base_url}{STORAGE_PATH}", status=503, body="unavailable")
            mocked.get(f"{base_url}{STORAGE_PATH}", status=503, body="unavailable")

            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key=api_key),
                base_url=base_url,
                session=session,
            ) as client:
                with pytest.raises(UniFiConnectionError) as redirect_exc:
                    await client.get_storage()
                assert api_key not in str(redirect_exc.value)

                with pytest.raises(UniFiConnectionError) as html_exc:
                    await client.get_storage()
                assert api_key not in str(html_exc.value)

                with pytest.raises(UniFiAuthenticationError) as auth_exc:
                    await client.get_storage()
                assert auth_exc.value.status_code == 401
                assert api_key not in str(auth_exc.value)

                with pytest.raises(UniFiResponseError) as server_exc:
                    await client.get_storage()
                assert server_exc.value.status_code == 503


def test_unas_pro_4_firmware_618_storage_aliases_and_fallbacks() -> None:
    """UNAS Pro 4 firmware 6.1.8 disk, cache slot, and LVM pool keys map cleanly."""
    raw_payload: dict[str, Any] = {
        "pools": [
            {
                "number": 1,
                "id": "00000000-0000-4000-8000-000000000001",
                "preferLevel": "raid5",
                "type": "lvm",
                "status": "fullyOperational",
                "capacity": 7680000000000,
                "usage": 1920000000000,
                "raidGroups": [
                    {
                        "number": 0,
                        "isSSDCache": True,
                        "currentLevel": "raid1",
                    },
                    {
                        "number": 1,
                        "isSSDCache": False,
                        "currentLevel": "raid6",
                    },
                ],
            }
        ],
        "disks": [
            {
                "slotId": "1",
                "type": "HDD",
                "state": "optimal",
                "model": "MODEL-A",
                "size": 4000000000000,
                "firmware": "FW1",
                "serial": "REDACT01",
                "temperature": 44,
                "powerOnHours": 3918,
                "badSectorCount": 0,
                "healthScore": 5,
            }
        ],
        "cacheSlots": [
            {
                "slotId": "1",
                "type": "NVMe",
            }
        ],
    }
    original = deepcopy(raw_payload)

    storage = DriveStorageInfo.model_validate(raw_payload)
    assert raw_payload == original

    pool = storage.pools[0]
    assert pool.total_bytes == 7680000000000
    assert pool.used_bytes == 1920000000000
    assert pool.free_bytes is None
    assert pool.raid_level == "raid6"

    disk = storage.disks[0]
    assert disk.bay == "1"
    assert disk.status == "optimal"
    assert disk.bad_sectors == 0
    assert disk.capacity_bytes == 4000000000000
    assert disk.temperature == 44
    assert disk.power_on_hours == 3918

    cache = storage.cache_slots[0]
    assert cache.slot == "1"


def test_unas_pro_4_alias_precedence_zero_values_and_raid_fallbacks() -> None:
    """Existing alias precedence, zero byte counts, preferLevel, and nested SMART badSectorCount work."""
    # Zero capacity/usage and preferLevel fallback when no non-cache raidGroup has currentLevel
    pool_zero = DriveStoragePool.model_validate(
        {
            "capacity": 0,
            "usage": 0,
            "preferLevel": "raid5",
            "raidGroups": [
                "not-a-mapping",
                {"isSSDCache": True, "currentLevel": "raid1"},
                {"isSSDCache": False, "currentLevel": "  "},
            ],
        }
    )
    assert pool_zero.total_bytes == 0
    assert pool_zero.used_bytes == 0
    assert pool_zero.raid_level == "raid5"

    # Explicit aliases win over new fallbacks
    pool_explicit = DriveStoragePool.model_validate(
        {
            "totalBytes": 1000,
            "capacity": 2000,
            "usedBytes": 400,
            "usage": 900,
            "raidLevel": "raid10",
            "preferLevel": "raid5",
            "raidGroups": [{"isSSDCache": False, "currentLevel": "raid6"}],
        }
    )
    assert pool_explicit.total_bytes == 1000
    assert pool_explicit.used_bytes == 400
    assert pool_explicit.raid_level == "raid10"

    # Blank explicit raidLevel falls back to raidGroups / preferLevel
    pool_blank_raid = DriveStoragePool.model_validate(
        {
            "raidLevel": "   ",
            "preferLevel": "raid1",
        }
    )
    assert pool_blank_raid.raid_level == "raid1"

    # Disk alias precedence + blank status fallback to state + nested smart badSectorCount
    disk_precedence = DrivePhysicalDisk.model_validate(
        {
            "bay": 2,
            "slotId": "9",
            "status": "ONLINE",
            "state": "degraded",
            "badSectors": 3,
            "badSectorCount": 99,
        }
    )
    assert disk_precedence.bay == 2
    assert disk_precedence.status == "ONLINE"
    assert disk_precedence.bad_sectors == 3

    disk_blank_status = DrivePhysicalDisk.model_validate(
        {
            "slotId": "3",
            "status": "  ",
            "state": "degraded",
            "smart": {"badSectorCount": 7},
        }
    )
    assert disk_blank_status.bay == "3"
    assert disk_blank_status.status == "degraded"
    assert disk_blank_status.bad_sectors == 7

    # Cache slot precedence: slot > slotId
    cache_precedence = DriveCacheSlot.model_validate({"slot": 2, "slotId": "9"})
    assert cache_precedence.slot == 2

    # Non-mapping input to DriveStoragePool passes cleanly to Pydantic error
    with pytest.raises(UniFiResponseError):
        parse_record(DriveStoragePool, "not-a-mapping", "Storage pool")
