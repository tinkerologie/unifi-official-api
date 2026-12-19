"""Network references 500s and Integration API error codes on HTTP errors (#139)."""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest
from aioresponses import aioresponses

import unifi_official_api
from unifi_official_api import (
    ApiKeyAuth,
    ConnectionType,
    UniFiAuthenticationError,
    UniFiNetworkReferencesUnavailableError,
    UniFiNotFoundError,
    UniFiRateLimitError,
    UniFiResponseError,
)
from unifi_official_api.base import BaseUniFiClient, _api_error_code
from unifi_official_api.network import UniFiNetworkClient
from unifi_official_api.protect import UniFiProtectClient

SITE = "88f7af54-98f8-306a-a1c7-c9349722b1f6"
NETWORK = "060c939b-53d2-45b5-8c88-5614cbc493fb"
REF_PATH = f"/sites/{SITE}/networks/{NETWORK}/references"
LOCAL_URL = f"https://192.168.1.1/proxy/network/integration/v1{REF_PATH}"
REMOTE_URL = f"https://api.ui.com/v1/connector/consoles/cid-123/network/integration/v1{REF_PATH}"

# The body UniFi Network 11.1.61 returns, as observed on a live console.
CONSOLE_500: dict[str, Any] = {
    "statusCode": 500,
    "statusName": "INTERNAL_SERVER_ERROR",
    "code": "api.unexpected-error",
    "message": "Unexpected error",
    "timestamp": "2026-12-19T00:00:00Z",
    "requestPath": f"/integration/v1{REF_PATH}",
    "requestId": "b7d1c3a0-0000-4000-8000-000000000000",
}


def _local() -> UniFiNetworkClient:
    return UniFiNetworkClient(
        auth=ApiKeyAuth(api_key="test-key"),
        base_url="https://192.168.1.1",
        connection_type=ConnectionType.LOCAL,
    )


def _remote() -> UniFiNetworkClient:
    return UniFiNetworkClient(
        auth=ApiKeyAuth(api_key="cloud-key"),
        connection_type=ConnectionType.REMOTE,
        console_id="cid-123",
    )


def _request_count(mock: aioresponses) -> int:
    return sum(len(calls) for calls in mock.requests.values())


# --- get_references -----------------------------------------------------------


def test_new_error_is_exported_and_is_a_response_error() -> None:
    """Existing ``except UniFiResponseError`` handlers keep catching the 500."""
    assert "UniFiNetworkReferencesUnavailableError" in unifi_official_api.__all__
    assert issubclass(UniFiNetworkReferencesUnavailableError, UniFiResponseError)


@pytest.mark.parametrize(("factory", "url"), [(_local, LOCAL_URL), (_remote, REMOTE_URL)])
async def test_console_500_raises_references_unavailable(
    mock_aioresponse: aioresponses,
    caplog: pytest.LogCaptureFixture,
    factory: Any,
    url: str,
) -> None:
    """The console's 500 becomes a typed error carrying its code, sent once."""
    caplog.set_level(logging.DEBUG, logger="unifi_official_api")
    mock_aioresponse.get(url, status=500, payload=CONSOLE_500)

    async with factory() as client:
        with pytest.raises(UniFiNetworkReferencesUnavailableError) as err:
            await client.networks.get_references(SITE, NETWORK)

    exc = err.value
    assert exc.status_code == 500
    assert exc.api_error_code == "api.unexpected-error"
    assert exc.response_body is not None
    assert json.loads(exc.response_body)["code"] == "api.unexpected-error"
    assert exc.message == (
        "Console could not list this network's references (status 500, api.unexpected-error)"
    )
    for identifier in (SITE, NETWORK, "cid-123"):
        assert identifier not in exc.message
        assert identifier not in str(exc)
    assert type(exc.__cause__) is UniFiResponseError
    assert exc.__cause__.status_code == 500
    # Deterministic console failure: no retry.
    assert _request_count(mock_aioresponse) == 1
    assert "networks/references" in caplog.text
    # The body's requestPath is redacted in debug logs, so no ID leaks.
    for identifier in (SITE, NETWORK):
        assert identifier not in caplog.text
    assert '"requestPath": "**REDACTED**"' in caplog.text


async def test_console_500_without_error_body(mock_aioresponse: aioresponses) -> None:
    """A 500 whose body is not the error envelope still gets the typed error."""
    mock_aioresponse.get(LOCAL_URL, status=500, body="<html>oops</html>")
    async with _local() as client:
        with pytest.raises(UniFiNetworkReferencesUnavailableError) as err:
            await client.networks.get_references(SITE, NETWORK)
    assert err.value.api_error_code is None
    assert err.value.message.endswith("(status 500, no error code)")


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (400, UniFiResponseError),
        (401, UniFiAuthenticationError),
        (404, UniFiNotFoundError),
        (501, UniFiResponseError),
    ],
)
async def test_other_errors_are_unchanged(
    mock_aioresponse: aioresponses, status: int, expected: type[Exception]
) -> None:
    """Only a 500 is translated; other failures keep their existing type."""
    mock_aioresponse.get(
        LOCAL_URL, status=status, payload={"statusCode": status, "code": "api.some-error"}
    )
    async with _local() as client:
        with pytest.raises(expected) as err:
            await client.networks.get_references(SITE, NETWORK)
    assert type(err.value) is expected
    assert getattr(err.value, "api_error_code", None) == "api.some-error"


async def test_success_is_unchanged(mock_aioresponse: aioresponses) -> None:
    """A 200 still returns the reference document."""
    payload = {"referenceResources": [{"resourceType": "WIFI", "referenceCount": 1}]}
    mock_aioresponse.get(LOCAL_URL, payload=payload)
    async with _local() as client:
        assert await client.networks.get_references(SITE, NETWORK) == payload


# --- api_error_code on HTTP errors -------------------------------------------


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (json.dumps({"statusCode": 500, "code": "api.unexpected-error"}), "api.unexpected-error"),
        (
            json.dumps({"statusCode": 500, "code": "api.authentication.missing-credentials"}),
            "api.authentication.missing-credentials",
        ),
        (json.dumps({"statusCode": 500, "code": "a" * 100}), "a" * 100),
        (json.dumps({"statusCode": 500, "code": "a" * 101}), None),
        (json.dumps({"statusCode": 500, "code": "API.Error"}), None),
        (json.dumps({"statusCode": 500, "code": "api error"}), None),
        (json.dumps({"statusCode": 500, "code": "api.x\nInjected: 1"}), None),
        (json.dumps({"statusCode": 500, "code": "-api"}), None),
        (json.dumps({"statusCode": 500, "code": 500}), None),
        (json.dumps({"message": "no code"}), None),
        (json.dumps({"code": "api.unexpected-error"}), None),
        (json.dumps({"statusCode": 200, "code": "12345"}), None),
        (json.dumps({"statusCode": 400, "code": "1234-5678"}), None),
        (json.dumps(["api.unexpected-error"]), None),
        ("not json", None),
        ("", None),
        (None, None),
        (json.dumps({"statusCode": 500, "code": "api.big", "pad": "x" * 70_000}), None),
    ],
)
def test_api_error_code_extraction(body: str | None, expected: str | None) -> None:
    """Only a short, dotted lowercase code from a JSON object body is kept."""
    assert _api_error_code(body) == expected


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, UniFiAuthenticationError),
        (403, UniFiAuthenticationError),
        (404, UniFiNotFoundError),
        (429, UniFiRateLimitError),
        (500, UniFiResponseError),
    ],
)
async def test_json_requests_carry_the_error_code(
    mock_aioresponse: aioresponses, status: int, expected: type[Exception]
) -> None:
    """Every HTTP error the JSON transport raises carries the console's code."""
    url = f"https://192.168.1.1/proxy/network/integration/v1/sites/{SITE}/devices"
    headers = {"Retry-After": "0"} if status == 429 else None
    for _ in range(2):  # 429 may be retried once
        mock_aioresponse.get(
            f"{url}?limit=200&offset=0",
            status=status,
            payload={"statusCode": 400, "code": "api.err"},
            headers=headers,
        )
    async with _local() as client:
        with pytest.raises(expected) as err:
            await client._get(
                f"/proxy/network/integration/v1/sites/{SITE}/devices",
                params={"limit": 200, "offset": 0},
            )
    assert getattr(err.value, "api_error_code", None) == "api.err"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, UniFiAuthenticationError),
        (403, UniFiAuthenticationError),
        (404, UniFiNotFoundError),
        (500, UniFiResponseError),
    ],
)
async def test_binary_requests_carry_the_error_code(
    mock_aioresponse: aioresponses, status: int, expected: type[Exception]
) -> None:
    """The binary transport fills in the code on the same errors."""
    path = "/proxy/protect/integration/v1/cameras/cam-1/snapshot"
    mock_aioresponse.get(
        f"https://192.168.1.1{path}", status=status, payload={"statusCode": 400, "code": "api.err"}
    )
    client = UniFiProtectClient(
        auth=ApiKeyAuth(api_key="test-key"),
        base_url="https://192.168.1.1",
        connection_type=ConnectionType.LOCAL,
    )
    async with client:
        with pytest.raises(expected) as err:
            await BaseUniFiClient._get_binary_with_content_type(client, path)
    assert getattr(err.value, "api_error_code", None) == "api.err"


async def test_binary_429_carries_the_error_code(mock_aioresponse: aioresponses) -> None:
    """A binary 429 that outlasts its retry carries the code."""
    path = "/proxy/protect/integration/v1/cameras/cam-1/snapshot"
    for _ in range(2):
        mock_aioresponse.get(
            f"https://192.168.1.1{path}",
            status=429,
            payload={"statusCode": 429, "code": "api.rate-limited"},
            headers={"Retry-After": "0"},
        )
    client = UniFiProtectClient(
        auth=ApiKeyAuth(api_key="test-key"),
        base_url="https://192.168.1.1",
        connection_type=ConnectionType.LOCAL,
    )
    async with client:
        with pytest.raises(UniFiRateLimitError) as err:
            await BaseUniFiClient._get_binary_with_content_type(client, path)
    assert err.value.api_error_code == "api.rate-limited"
