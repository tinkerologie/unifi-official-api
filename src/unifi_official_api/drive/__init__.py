"""UniFi Drive API module."""

from __future__ import annotations

from .client import UniFiDriveClient
from .endpoints import StorageEndpoint, SystemEndpoint
from .models import (
    DriveBaseModel,
    DriveCacheSlot,
    DrivePhysicalDisk,
    DriveStorageInfo,
    DriveStoragePool,
    DriveSystemInfo,
)

__all__ = [
    "DriveBaseModel",
    "DriveCacheSlot",
    "DrivePhysicalDisk",
    "DriveStorageInfo",
    "DriveStoragePool",
    "DriveSystemInfo",
    "StorageEndpoint",
    "SystemEndpoint",
    "UniFiDriveClient",
]
