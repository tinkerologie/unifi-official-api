"""Models for UniFi Drive API."""

from __future__ import annotations

from .base import DriveBaseModel
from .storage import (
    DriveCacheSlot,
    DrivePhysicalDisk,
    DriveStorageInfo,
    DriveStoragePool,
)
from .system import (
    DriveDeviceInfo,
    DriveFanControl,
    DriveNetworkIO,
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
]
