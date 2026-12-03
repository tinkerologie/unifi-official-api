"""Endpoints for UniFi Drive API."""

from __future__ import annotations

from .storage import StorageEndpoint
from .system import SystemEndpoint

__all__ = [
    "StorageEndpoint",
    "SystemEndpoint",
]
