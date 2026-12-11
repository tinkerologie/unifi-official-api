"""Tests for UniFi Drive client foundation, system identity, and proxy error handling."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import patch

import aiohttp
import pytest
from aioresponses import aioresponses
from pydantic import ValidationError

from unifi_official_api import (
    ApiKeyAuth,
    LocalAuth,
    StorageEndpoint,
    SystemEndpoint,
    UniFiAuthenticationError,
    UniFiConnectionError,
    UniFiDriveClient,
    UniFiNotFoundError,
    UniFiRateLimitError,
    UniFiResponseError,
    UniFiTimeoutError,
)
from unifi_official_api.const import DRIVE_API_PATH, DRIVE_SYSTEM_PATH
from unifi_official_api.drive import (
    DriveBaseModel,
    DriveSystemInfo,
)
from unifi_official_api.drive import (
    StorageEndpoint as DrivePkgStorageEndpoint,
)
from unifi_official_api.drive import (
    SystemEndpoint as DrivePkgSystemEndpoint,
)
from unifi_official_api.drive import (
    UniFiDriveClient as DrivePkgClient,
)


@contextmanager
def _spy_request_kwargs(session: aiohttp.ClientSession) -> Iterator[list[dict[str, Any]]]:
    """Capture keyword arguments passed to ``session.request``."""
    captured_kwargs: list[dict[str, Any]] = []
    original_request = session.request

    def spy_request(method: str, url: Any, **kwargs: Any) -> Any:
        captured_kwargs.append(kwargs)
        return original_request(method, url, **kwargs)

    with patch.object(session, "request", side_effect=spy_request):
        yield captured_kwargs


def test_drive_constants_and_exports() -> None:
    """Drive path constants and package exports match the settled v1 API contract."""
    assert DRIVE_API_PATH == "/proxy/drive/api/v2"
    assert DRIVE_SYSTEM_PATH == "/api/system"
    assert UniFiDriveClient is DrivePkgClient
    assert issubclass(DriveSystemInfo, DriveBaseModel)
    assert StorageEndpoint is DrivePkgStorageEndpoint
    assert SystemEndpoint is DrivePkgSystemEndpoint


def test_drive_client_requires_base_url() -> None:
    """UniFiDriveClient rejects an empty or whitespace-only base_url."""
    auth = ApiKeyAuth(api_key="test-drive-key")
    with pytest.raises(ValueError, match="base_url"):
        UniFiDriveClient(auth=auth, base_url="")
    with pytest.raises(ValueError, match="base_url"):
        UniFiDriveClient(auth=auth, base_url="   ")


def test_drive_client_build_api_path() -> None:
    """build_api_path prefixes endpoints with DRIVE_API_PATH."""
    client = UniFiDriveClient(
        auth=ApiKeyAuth(api_key="test-drive-key"),
        base_url="https://192.168.1.50",
    )
    assert client.build_api_path("storage") == "/proxy/drive/api/v2/storage"
    assert client.build_api_path("/systems/device-info") == (
        "/proxy/drive/api/v2/systems/device-info"
    )


async def test_drive_client_session_ownership_and_headers() -> None:
    """Injected sessions stay open on close; owned sessions close; X-API-Key is sent."""
    base_url = "https://192.168.1.50"
    api_key = "secret-drive-api-key"

    async with aiohttp.ClientSession() as injected_session:
        with aioresponses() as mocked:
            mocked.get(
                f"{base_url}{DRIVE_SYSTEM_PATH}",
                status=200,
                payload={"mac": "aa:bb:cc:dd:ee:ff", "name": "UNAS Pro"},
            )
            client = UniFiDriveClient(
                auth=ApiKeyAuth(api_key=api_key),
                base_url=base_url,
                session=injected_session,
            )
            info = await client.get_system_info()
            assert info.name == "UNAS Pro"
            assert api_key not in repr(client)

            requests = mocked.requests[
                ("GET", aiohttp.client.URL(f"{base_url}{DRIVE_SYSTEM_PATH}"))
            ]
            assert len(requests) == 1
            sent_headers = requests[0].kwargs["headers"]
            assert sent_headers["X-API-Key"] == api_key
            assert requests[0].kwargs["allow_redirects"] is False

            await client.close()
            assert not injected_session.closed

    owned_client = UniFiDriveClient(
        auth=LocalAuth(api_key=api_key, verify_ssl=False),
        base_url=base_url,
    )
    with aioresponses() as mocked:
        mocked.get(
            f"{base_url}{DRIVE_SYSTEM_PATH}",
            status=200,
            payload={"mac": "aa:bb:cc:dd:ee:ff"},
        )
        await owned_client.get_system_info()
        assert owned_client._session is not None
        owned_session = owned_client._session
        assert not owned_session.closed
        await owned_client.close()
        assert owned_session.closed


async def test_drive_client_disables_redirects_and_passes_local_ssl() -> None:
    """Requests pass allow_redirects=False and LocalAuth verify_ssl per request."""
    base_url = "https://192.168.1.50"

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                f"{base_url}{DRIVE_SYSTEM_PATH}",
                status=200,
                payload={"mac": "aa:bb:cc:dd:ee:ff"},
            )
            async with UniFiDriveClient(
                auth=LocalAuth(api_key="test-key", verify_ssl=False),
                base_url=base_url,
                session=session,
            ) as client:
                with _spy_request_kwargs(session) as captured_kwargs:
                    await client.get_system_info()

    assert len(captured_kwargs) == 1
    assert captured_kwargs[0]["allow_redirects"] is False
    assert captured_kwargs[0]["ssl"] is False


async def test_drive_client_apikey_auth_does_not_override_ssl() -> None:
    """ApiKeyAuth leaves per-request SSL override unset."""
    base_url = "https://192.168.1.50"

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                f"{base_url}{DRIVE_SYSTEM_PATH}",
                status=200,
                payload={"mac": "aa:bb:cc:dd:ee:ff"},
            )
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=base_url,
                session=session,
            ) as client:
                with _spy_request_kwargs(session) as captured_kwargs:
                    await client.get_system_info()

    assert len(captured_kwargs) == 1
    assert "ssl" not in captured_kwargs[0]
    assert captured_kwargs[0]["allow_redirects"] is False


async def test_system_info_happy_path_and_extra_fields() -> None:
    """GET /api/system parses typed fields and preserves unknown extra keys."""
    base_url = "https://192.168.1.50"
    payload = {
        "mac": "  AA:BB:CC:DD:EE:FF  ",
        "name": "  Studio UNAS Pro  ",
        "shortname": "UNASPRO",
        "deviceState": "ONLINE",
        "cloudConnected": True,
        "futureField": {"nested": 42},
    }

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(f"{base_url}{DRIVE_SYSTEM_PATH}", status=200, payload=payload)
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=base_url,
                session=session,
            ) as client:
                info = await client.system.get_info()

    assert info.mac == "AA:BB:CC:DD:EE:FF"
    assert info.normalized_mac == "aa:bb:cc:dd:ee:ff"
    assert info.name == "Studio UNAS Pro"
    assert info.shortname == "UNASPRO"
    assert info.device_state == "ONLINE"
    assert info.cloud_connected is True
    assert info.model_extra == {"futureField": {"nested": 42}}


async def test_system_info_hardware_extraction_and_sparse_payload() -> None:
    """Nested hardware mac/shortname populate when absent; sparse payload parses cleanly."""
    base_url = "https://192.168.1.50"

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                f"{base_url}{DRIVE_SYSTEM_PATH}",
                status=200,
                payload={
                    "name": "UNAS",
                    "hardware": {"mac": "11-22-33-44-55-66", "shortname": "UNAS-PRO-8"},
                },
            )
            mocked.get(f"{base_url}{DRIVE_SYSTEM_PATH}", status=200, payload={})
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=base_url,
                session=session,
            ) as client:
                nested_info = await client.get_system_info()
                assert nested_info.mac == "11-22-33-44-55-66"
                assert nested_info.normalized_mac == "11:22:33:44:55:66"
                assert nested_info.shortname == "UNAS-PRO-8"
                assert nested_info.hardware == {
                    "mac": "11-22-33-44-55-66",
                    "shortname": "UNAS-PRO-8",
                }

                sparse_info = await client.get_system_info()
                assert sparse_info.mac is None
                assert sparse_info.normalized_mac is None
                assert sparse_info.name is None
                assert sparse_info.shortname is None
                assert sparse_info.device_state is None
                assert sparse_info.cloud_connected is None


def test_system_info_top_level_wins_and_normalized_mac_variants() -> None:
    """Top-level mac/shortname take precedence over hardware; normalized_mac handles formats."""
    info = DriveSystemInfo.model_validate(
        {
            "mac": "AABBCCDDEEFF",
            "shortname": "TOP",
            "hardware": {"mac": "00:00:00:00:00:00", "shortname": "NESTED"},
        }
    )
    assert info.normalized_mac == "aa:bb:cc:dd:ee:ff"
    assert info.shortname == "TOP"

    assert DriveSystemInfo(mac="aabb.ccdd.eeff").normalized_mac == "aa:bb:cc:dd:ee:ff"
    assert DriveSystemInfo(mac="AA-BB-CC-DD-EE-FF").normalized_mac == "aa:bb:cc:dd:ee:ff"
    assert DriveSystemInfo(mac="UNAS-SERIAL-01").normalized_mac == "unas-serial-01"
    assert DriveSystemInfo(mac="   ").normalized_mac is None
    assert DriveSystemInfo(mac=None).normalized_mac is None
    assert DriveSystemInfo(hardware=None).mac is None
    blank_opt = DriveSystemInfo.model_validate({"cloudConnected": "", "hardware": "   "})
    assert blank_opt.cloud_connected is None
    assert blank_opt.hardware is None
    with pytest.raises(ValidationError):
        DriveSystemInfo.model_validate("not-a-mapping")


@pytest.mark.parametrize(
    ("status", "body", "content_type"),
    [
        (200, "", "application/json"),
        (200, "[]", "application/json"),
        (200, '{"deviceState": 123}', "application/json"),
        (200, "not valid json", "text/plain"),
    ],
)
async def test_system_info_invalid_payloads_raise_response_error(
    status: int,
    body: str,
    content_type: str,
) -> None:
    """Empty, list, non-JSON non-HTML, or invalid field responses raise UniFiResponseError."""
    base_url = "https://192.168.1.50"

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                f"{base_url}{DRIVE_SYSTEM_PATH}",
                status=status,
                body=body,
                content_type=content_type,
            )
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=base_url,
                session=session,
            ) as client:
                with pytest.raises(UniFiResponseError):
                    await client.get_system_info()


@pytest.mark.parametrize("status", [301, 302, 307])
@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        ("", "text/plain"),
        ("<html><body>Redirecting...</body></html>", "text/html"),
    ],
)
async def test_3xx_redirects_raise_connection_error_without_leakage(
    status: int,
    body: str,
    content_type: str,
) -> None:
    """3xx redirects classify as UniFiConnectionError without leaking secrets or query strings."""
    base_url = "https://192.168.1.50"
    api_key = "super-secret-api-key"
    secret_query = "redirect_secret_token=leaked-value"

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                f"{base_url}{DRIVE_SYSTEM_PATH}",
                status=status,
                body=body,
                content_type=content_type,
                headers={"Location": f"https://192.168.1.50/login?{secret_query}"},
            )
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key=api_key),
                base_url=base_url,
                session=session,
            ) as client:
                with pytest.raises(UniFiConnectionError) as exc_info:
                    await client.get_system_info()

    assert not isinstance(exc_info.value, UniFiAuthenticationError)
    assert api_key not in str(exc_info.value)
    assert api_key not in repr(exc_info.value)
    assert secret_query not in str(exc_info.value)


@pytest.mark.parametrize("status", [200, 401, 403])
@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        ("UniFi OS is booting", "text/html"),
        ("<html><body>Updating</body></html>", "text/html; charset=utf-8"),
        (
            "<?xml version='1.0'?><html xmlns='http://www.w3.org/1999/xhtml'/>",
            "application/xhtml+xml",
        ),
        ("   \n<!DOCTYPE html><html><body>Booting</body></html>", "text/plain"),
        ("\t<HTML><head></head><body>Updating</body></html>", "application/octet-stream"),
    ],
)
async def test_html_proxy_pages_raise_connection_error(
    status: int,
    body: str,
    content_type: str,
) -> None:
    """2xx, 401, and 403 HTML pages raise UniFiConnectionError, not auth or decode errors."""
    base_url = "https://192.168.1.50"
    api_key = "super-secret-api-key"

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                f"{base_url}{DRIVE_SYSTEM_PATH}",
                status=status,
                body=body,
                content_type=content_type,
            )
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key=api_key),
                base_url=base_url,
                session=session,
            ) as client:
                with pytest.raises(UniFiConnectionError) as exc_info:
                    await client.get_system_info()

    assert not isinstance(exc_info.value, UniFiAuthenticationError)
    assert api_key not in str(exc_info.value)
    assert api_key not in repr(exc_info.value)


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        ('{"error": "unauthorized"}', "application/json"),
        ("Unauthorized", "text/plain"),
    ],
)
async def test_401_and_403_non_html_raise_authentication_error_without_leakage(
    status: int,
    body: str,
    content_type: str,
) -> None:
    """HTTP 401 and 403 JSON/plain-text responses raise UniFiAuthenticationError without leakage."""
    base_url = "https://192.168.1.50"
    api_key = "super-secret-api-key"

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                f"{base_url}{DRIVE_SYSTEM_PATH}",
                status=status,
                body=body,
                content_type=content_type,
            )
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key=api_key),
                base_url=base_url,
                session=session,
            ) as client:
                with pytest.raises(UniFiAuthenticationError) as exc_info:
                    await client.get_system_info()

    assert exc_info.value.status_code == status
    assert api_key not in str(exc_info.value)
    assert api_key not in repr(exc_info.value)


@pytest.mark.parametrize(
    ("status", "expected_exc"),
    [
        (404, UniFiNotFoundError),
        (429, UniFiRateLimitError),
        (502, UniFiResponseError),
        (503, UniFiResponseError),
        (504, UniFiResponseError),
    ],
)
async def test_http_error_statuses_delegate_to_standard_exceptions(
    status: int,
    expected_exc: type[Exception],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """404, 429, and 5xx responses map to the standard library exception hierarchy."""
    base_url = "https://192.168.1.50"

    async def _no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("unifi_official_api.base.asyncio.sleep", _no_sleep)

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                f"{base_url}{DRIVE_SYSTEM_PATH}",
                status=status,
                body="error",
                repeat=True,
            )
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=base_url,
                session=session,
            ) as client:
                with pytest.raises(expected_exc):
                    await client.get_system_info()


@pytest.mark.parametrize(
    ("exc", "expected_exc"),
    [
        (TimeoutError(), UniFiTimeoutError),
        (
            aiohttp.ClientConnectorError(
                aiohttp.client_reqrep.ConnectionKey(
                    "192.168.1.50", 443, True, True, None, None, None
                ),
                OSError("connection refused"),
            ),
            UniFiConnectionError,
        ),
        (aiohttp.ClientError("socket dropped"), UniFiConnectionError),
    ],
)
async def test_transport_failures_raise_standard_exceptions(
    exc: Exception,
    expected_exc: type[Exception],
) -> None:
    """Timeouts and network drops map to UniFiTimeoutError and UniFiConnectionError."""
    base_url = "https://192.168.1.50"
    api_key = "super-secret-api-key"

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(f"{base_url}{DRIVE_SYSTEM_PATH}", exception=exc)
            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key=api_key),
                base_url=base_url,
                session=session,
            ) as client:
                with pytest.raises(expected_exc) as exc_info:
                    await client.get_system_info()

    assert api_key not in str(exc_info.value)


async def test_validate_connection_returns_bool() -> None:
    """validate_connection returns True on success and False on UniFiError."""
    base_url = "https://192.168.1.50"

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                f"{base_url}{DRIVE_SYSTEM_PATH}",
                status=200,
                payload={"mac": "aa:bb:cc:dd:ee:ff"},
            )
            mocked.get(f"{base_url}{DRIVE_SYSTEM_PATH}", status=401, payload={"error": "denied"})
            mocked.get(f"{base_url}{DRIVE_SYSTEM_PATH}", status=302)
            mocked.get(f"{base_url}{DRIVE_SYSTEM_PATH}", exception=TimeoutError())

            async with UniFiDriveClient(
                auth=ApiKeyAuth(api_key="test-key"),
                base_url=base_url,
                session=session,
            ) as client:
                assert await client.validate_connection() is True
                assert await client.validate_connection() is False
                assert await client.validate_connection() is False
                assert await client.validate_connection() is False
