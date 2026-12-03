"""Storage endpoint for UniFi Drive API."""

from __future__ import annotations

from typing import TYPE_CHECKING

from unifi_official_api.drive.models.storage import DriveStorageInfo
from unifi_official_api.exceptions import UniFiResponseError
from unifi_official_api.validation import parse_record

if TYPE_CHECKING:
    from unifi_official_api.drive.client import UniFiDriveClient


class StorageEndpoint:
    """Endpoint for UniFi Drive storage pools, physical disks, and cache slots."""

    def __init__(self, client: UniFiDriveClient) -> None:
        """Initialize the storage endpoint."""
        self._client = client

    async def get(self) -> DriveStorageInfo:
        """Retrieve storage pools, physical disks, and cache slots from ``GET /storage``."""
        response = await self._client._get(self._client.build_api_path("storage"))
        if not isinstance(response, dict):
            raise UniFiResponseError(
                "Drive storage response must be a JSON object",
                status_code=200,
            )
        payload = response.get("data") if "data" in response else response
        if not isinstance(payload, dict):
            raise UniFiResponseError(
                "Drive storage response must be a JSON object",
                status_code=200,
            )
        return parse_record(DriveStorageInfo, payload, "Drive storage")


__all__ = ["StorageEndpoint"]
