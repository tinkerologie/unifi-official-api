"""System identity endpoint for UniFi Drive API."""

from __future__ import annotations

from typing import TYPE_CHECKING

from unifi_official_api.const import DRIVE_SYSTEM_PATH
from unifi_official_api.drive.models.system import DriveSystemInfo
from unifi_official_api.exceptions import UniFiResponseError
from unifi_official_api.validation import parse_record

if TYPE_CHECKING:
    from unifi_official_api.drive.client import UniFiDriveClient


class SystemEndpoint:
    """Endpoint for UniFi Drive console system identity."""

    def __init__(self, client: UniFiDriveClient) -> None:
        """Initialize the system endpoint."""
        self._client = client

    async def get_info(self) -> DriveSystemInfo:
        """Retrieve console system identity from ``GET /api/system``."""
        payload = await self._client._get(DRIVE_SYSTEM_PATH)
        if not isinstance(payload, dict):
            raise UniFiResponseError(
                "Drive system info response must be a JSON object",
                status_code=200,
            )
        return parse_record(DriveSystemInfo, payload, "Drive system info")


__all__ = ["SystemEndpoint"]
