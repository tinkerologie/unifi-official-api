"""System identity and telemetry endpoints for UniFi Drive API."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from unifi_official_api.const import DRIVE_SYSTEM_PATH
from unifi_official_api.drive.models.base import DriveBaseModel
from unifi_official_api.drive.models.system import (
    DriveDeviceInfo,
    DriveFanControl,
    DriveNetworkIO,
    DriveSystemInfo,
)
from unifi_official_api.exceptions import UniFiResponseError
from unifi_official_api.validation import parse_record

if TYPE_CHECKING:
    from unifi_official_api.drive.client import UniFiDriveClient


def _require_object(payload: object, what: str, *, unwrap_data: bool = False) -> dict[str, Any]:
    """Ensure ``payload`` (or its ``data`` envelope when enabled) is a JSON object."""
    if unwrap_data and isinstance(payload, dict) and "data" in payload:
        payload = payload["data"]
    if not isinstance(payload, dict):
        raise UniFiResponseError(
            f"{what} response must be a JSON object",
            status_code=200,
        )
    return payload


class SystemEndpoint:
    """Endpoint for UniFi Drive console system identity and telemetry."""

    def __init__(self, client: UniFiDriveClient) -> None:
        """Initialize the system endpoint."""
        self._client = client

    async def _get_v2_record[ModelT: DriveBaseModel](
        self,
        endpoint: str,
        model: type[ModelT],
        what: str,
    ) -> ModelT:
        """Fetch a single v2 JSON record, unwrap an optional ``data`` envelope, and validate."""
        payload = await self._client._get(self._client.build_api_path(endpoint))
        record = _require_object(payload, what, unwrap_data=True)
        return parse_record(model, record, what)

    async def get_info(self) -> DriveSystemInfo:
        """Retrieve console system identity from ``GET /api/system``."""
        payload = await self._client._get(DRIVE_SYSTEM_PATH)
        record = _require_object(payload, "Drive system info")
        return parse_record(DriveSystemInfo, record, "Drive system info")

    async def get_device_info(self) -> DriveDeviceInfo:
        """Retrieve hardware telemetry from ``GET /proxy/drive/api/v2/systems/device-info``."""
        return await self._get_v2_record(
            "systems/device-info",
            DriveDeviceInfo,
            "Drive device info",
        )

    async def get_network_io(self) -> DriveNetworkIO:
        """Retrieve network throughput from ``GET /proxy/drive/api/v2/systems/network-io``."""
        return await self._get_v2_record(
            "systems/network-io",
            DriveNetworkIO,
            "Drive network IO",
        )

    async def get_fan_control(self) -> DriveFanControl:
        """Retrieve fan profile state from ``GET /proxy/drive/api/v2/systems/fan-control``."""
        return await self._get_v2_record(
            "systems/fan-control",
            DriveFanControl,
            "Drive fan control",
        )


__all__ = ["SystemEndpoint"]
