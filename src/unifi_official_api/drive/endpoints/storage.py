"""Storage endpoint for UniFi Drive API."""

from __future__ import annotations

from typing import TYPE_CHECKING

from unifi_official_api.drive.models.storage import DriveStorageInfo

from ._common import fetch_drive_record

if TYPE_CHECKING:
    from unifi_official_api.drive.client import UniFiDriveClient


class StorageEndpoint:
    """Endpoint for UniFi Drive storage pools, physical disks, and cache slots."""

    def __init__(self, client: UniFiDriveClient) -> None:
        """Initialize the storage endpoint."""
        self._client = client

    async def get(self) -> DriveStorageInfo:
        """Retrieve storage pools, physical disks, and cache slots from ``GET /storage``."""
        return await fetch_drive_record(
            self._client,
            self._client.build_api_path("storage"),
            DriveStorageInfo,
            "Drive storage",
        )


__all__ = ["StorageEndpoint"]
