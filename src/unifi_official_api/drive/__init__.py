"""UniFi Drive API module."""

from __future__ import annotations

from .client import UniFiDriveClient
from .endpoints import StorageEndpoint, SystemEndpoint
from .models import (
    DriveBaseModel,
    DriveCacheSlot,
    DriveDeviceInfo,
    DriveFanControl,
    DriveNetworkIO,
    DrivePhysicalDisk,
    DriveStorageInfo,
    DriveStoragePool,
    DriveSystemInfo,
)

__all__ = [
    "DriveBaseModel",
    "DriveCacheSlot",
    "DriveDeviceInfo",
    "DriveFanControl",
    "DriveNetworkIO",
    "DrivePhysicalDisk",
    "DriveStorageInfo",
    "DriveStoragePool",
    "DriveSystemInfo",
    "StorageEndpoint",
    "SystemEndpoint",
    "UniFiDriveClient",
]
