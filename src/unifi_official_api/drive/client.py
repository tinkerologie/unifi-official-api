"""UniFi Drive API client."""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, ClassVar, Final

from unifi_official_api.auth import LocalAuth
from unifi_official_api.base import BaseUniFiClient
from unifi_official_api.const import (
    DEFAULT_CONNECT_TIMEOUT,
    DEFAULT_TIMEOUT,
    DRIVE_API_PATH,
    HEADER_CONTENT_TYPE,
)
from unifi_official_api.drive.endpoints import StorageEndpoint, SystemEndpoint
from unifi_official_api.drive.models import (
    DriveDeviceInfo,
    DriveFanControl,
    DriveNetworkIO,
    DriveStorageInfo,
    DriveSystemInfo,
)
from unifi_official_api.exceptions import UniFiConnectionError, UniFiError

if TYPE_CHECKING:
    import aiohttp

    from unifi_official_api.auth import ApiKeyAuth

_LOGGER = logging.getLogger(__name__)

_HTML_CONTENT_TYPES: Final[frozenset[str]] = frozenset({"text/html", "application/xhtml+xml"})
_HTML_BODY_PREFIXES: Final[tuple[str, ...]] = ("<!doctype html", "<html")


class UniFiDriveClient(BaseUniFiClient):
    """Async client for the read-only local UniFi Drive REST API."""

    ALLOW_REDIRECTS: ClassVar[bool] = False

    def __init__(
        self,
        auth: ApiKeyAuth | LocalAuth,
        *,
        base_url: str,
        session: aiohttp.ClientSession | None = None,
        timeout: int = DEFAULT_TIMEOUT,
        connect_timeout: int = DEFAULT_CONNECT_TIMEOUT,
    ) -> None:
        """Initialize the UniFi Drive client."""
        if not base_url or not base_url.strip():
            msg = "base_url is required"
            raise ValueError(msg)

        super().__init__(
            auth=auth,
            base_url=base_url,
            session=session,
            timeout=timeout,
            connect_timeout=connect_timeout,
        )
        self.storage = StorageEndpoint(self)
        self.system = SystemEndpoint(self)

    def _ssl_for_request(self) -> bool | None:
        """Return the SSL verify flag for local connections."""
        if isinstance(self._auth, LocalAuth):
            return self._auth.verify_ssl
        return None

    def build_api_path(self, endpoint: str) -> str:
        """Build the full local proxy path for a UniFi Drive v2 endpoint."""
        return f"{DRIVE_API_PATH}/{endpoint.lstrip('/')}"

    async def _handle_response(
        self,
        response: aiohttp.ClientResponse,
        *,
        expected_unsupported: bool = False,
        request_path: str | None = None,
        log_body: bool = True,
    ) -> dict[str, Any] | list[Any] | None:
        """Classify UniFi OS proxy 3xx redirects and 2xx HTML pages as connection errors."""
        status = response.status

        if HTTPStatus.MULTIPLE_CHOICES <= status < HTTPStatus.BAD_REQUEST:
            await response.release()
            _LOGGER.debug(
                "UniFi Drive proxy redirected %s %s (status %s)",
                response.method,
                response.url.path,
                status,
            )
            msg = (
                f"UniFi Drive proxy returned redirect (status {status}); "
                "console may be booting or updating"
            )
            raise UniFiConnectionError(msg)

        if HTTPStatus.OK <= status < HTTPStatus.MULTIPLE_CHOICES:
            raw_content_type = (
                response.content_type or response.headers.get(HEADER_CONTENT_TYPE, "")
            ).lower()
            media_type = raw_content_type.split(";", 1)[0].strip()
            if media_type in _HTML_CONTENT_TYPES:
                await response.release()
                _LOGGER.debug(
                    "UniFi Drive proxy returned %s for %s %s (status %s)",
                    media_type,
                    response.method,
                    response.url.path,
                    status,
                )
                msg = (
                    f"UniFi Drive proxy returned HTML response (status {status}); "
                    "console may be booting or updating"
                )
                raise UniFiConnectionError(msg)

            response_text = await response.text()
            if response_text.lstrip().lower().startswith(_HTML_BODY_PREFIXES):
                _LOGGER.debug(
                    "UniFi Drive proxy returned HTML body for %s %s (status %s)",
                    response.method,
                    response.url.path,
                    status,
                )
                msg = (
                    f"UniFi Drive proxy returned HTML response (status {status}); "
                    "console may be booting or updating"
                )
                raise UniFiConnectionError(msg)

        return await super()._handle_response(
            response,
            expected_unsupported=expected_unsupported,
            request_path=request_path,
            log_body=log_body,
        )

    async def get_storage(self) -> DriveStorageInfo:
        """Retrieve storage pools, disks, and cache slots from ``GET /storage``."""
        return await self.storage.get()

    async def get_system_info(self) -> DriveSystemInfo:
        """Retrieve console system identity from ``GET /api/system``."""
        return await self.system.get_info()

    async def get_device_info(self) -> DriveDeviceInfo:
        """Retrieve hardware telemetry from ``GET /proxy/drive/api/v2/systems/device-info``."""
        return await self.system.get_device_info()

    async def get_network_io(self) -> DriveNetworkIO:
        """Retrieve network throughput from ``GET /proxy/drive/api/v2/systems/network-io``."""
        return await self.system.get_network_io()

    async def get_fan_control(self) -> DriveFanControl:
        """Retrieve fan profile state from ``GET /proxy/drive/api/v2/systems/fan-control``."""
        return await self.system.get_fan_control()

    async def validate_connection(self) -> bool:
        """Return True if the UniFi Drive console responds with valid system info."""
        try:
            await self.get_system_info()
        except UniFiError:
            return False
        return True


__all__ = ["UniFiDriveClient"]
