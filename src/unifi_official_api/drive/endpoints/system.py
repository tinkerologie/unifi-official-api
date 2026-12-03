"""System identity and telemetry endpoints for UniFi Drive API."""

from __future__ import annotations

from typing import TYPE_CHECKING

from unifi_official_api.const import DRIVE_SYSTEM_PATH
from unifi_official_api.drive.models.system import (
    DriveDeviceInfo,
    DriveFanControl,
    DriveNetworkIO,
    DriveSystemInfo,
)

from ._common import fetch_drive_record

if TYPE_CHECKING:
    from unifi_official_api.drive.client import UniFiDriveClient


class SystemEndpoint:
    """Endpoint for UniFi Drive console system identity and telemetry."""

    def __init__(self, client: UniFiDriveClient) -> None:
        """Initialize the system endpoint."""
        self._client = client

    async def get_info(self) -> DriveSystemInfo:
        """Retrieve console system identity from ``GET /api/system``."""
        return await fetch_drive_record(
            self._client,
            DRIVE_SYSTEM_PATH,
            DriveSystemInfo,
            "Drive system info",
            unwrap_data=False,
        )

    async def get_device_info(self) -> DriveDeviceInfo:
        """Retrieve hardware telemetry from ``GET /proxy/drive/api/v2/systems/device-info``."""
        return await fetch_drive_record(
            self._client,
            self._client.build_api_path("systems/device-info"),
            DriveDeviceInfo,
            "Drive device info",
        )

    async def get_network_io(self) -> DriveNetworkIO:
        """Retrieve network throughput from ``GET /proxy/drive/api/v2/systems/network-io``."""
        return await fetch_drive_record(
            self._client,
            self._client.build_api_path("systems/network-io"),
            DriveNetworkIO,
            "Drive network IO",
        )

    async def get_fan_control(self) -> DriveFanControl:
        """Retrieve fan profile state from ``GET /proxy/drive/api/v2/systems/fan-control``."""
        return await fetch_drive_record(
            self._client,
            self._client.build_api_path("systems/fan-control"),
            DriveFanControl,
            "Drive fan control",
        )


__all__ = ["SystemEndpoint"]
