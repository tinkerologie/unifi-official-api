"""Models for UniFi Drive API."""

from __future__ import annotations

from .base import DriveBaseModel
from .storage import (
    DriveCacheSlot,
    DrivePhysicalDisk,
    DriveStorageInfo,
    DriveStoragePool,
)
from .system import DriveSystemInfo

__all__ = [
    "DriveBaseModel",
    "DriveCacheSlot",
    "DrivePhysicalDisk",
    "DriveStorageInfo",
    "DriveStoragePool",
    "DriveSystemInfo",
]
