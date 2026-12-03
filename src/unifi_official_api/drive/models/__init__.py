"""Models for UniFi Drive API."""

from __future__ import annotations

from .base import DriveBaseModel
from .system import DriveSystemInfo

__all__ = [
    "DriveBaseModel",
    "DriveSystemInfo",
]
