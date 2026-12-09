"""Tests for transient gateway (502/503/504) retry behavior on GET requests."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any, Self
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from yarl import URL

from unifi_official_api import (
    ApiKeyAuth,
    ConnectionType,
    LocalAuth,
    UniFiConnectionError,
    UniFiRateLimitError,
    UniFiResponseError,
    UniFiTimeoutError,
)
from unifi_official_api.base import (
    BaseUniFiClient,
    RequestBudget,
    _gateway_retry_jitter,
    parse_optional_retry_after,
)
from unifi_official_api.const import (
    GATEWAY_RETRY_JITTER_MAX,
    GATEWAY_RETRY_JITTER_MIN,
)
from unifi_official_api.network import UniFiNetworkClient
from unifi_official_api.protect import UniFiProtectClient


class _FakeResponse:
    """Minimal async context manager response that tracks context exit order."""

    def __init__(
        self,
        *,
        status: int = 200,
        text_body: str = "{}",
        json_body: Any = None,
        raw_bytes: bytes = b"PNGDATA",
        content_type: str = "application/json",
        headers: dict[str, str] | None = None,
        events: list[str] | None = None,
        label: str = "resp",
    ) -> None:
        self.status = status
        self._text = text_body
        self._json = {} if json_body is None else json_body
        self._raw = raw_bytes
        self.content_type = content_type
        self.headers = headers or {}
        self.url = URL("https://192.168.1.1/proxy/network/integration/v1/sites")
        self.method = "GET"
        self.history = ()
        self._events = events
        self._label = label

    async def __aenter__(self) -> Self:
        if self._events is not None:
            self._events.append(f"enter:{self._label}")
        return self

    async def __aexit__(self, *args: object) -> None:
        if self._events is not None:
            self._events.append(f"exit:{self._label}")

    async def text(self) -> str:
        return self._text

    async def json(self) -> Any:
        return self._json

    async def read(self) -> bytes:
        return self._raw


class _FakeSession:
    """Session serving queued responses or exceptions for request() and get()."""

    closed = False

    def __init__(self, responses: list[Any]) -> None:
        self._responses = iter(responses)
        self.calls: list[tuple[str, str]] = []

    def request(self, method: str, url: object, **_kwargs: Any) -> Any:
        self.calls.append((method, str(url)))
        nxt = next(self._responses)
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt

    def get(self, url: object, **_kwargs: Any) -> Any:
        self.calls.append(("GET", str(url)))
        nxt = next(self._responses)
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt


class _RateLimitedDummyClient(BaseUniFiClient):
    """Concrete client with an explicit RequestBudget for mixed retry tests."""

    RATE_LIMIT = (10, 1.0)

    async def validate_connection(self) -> bool:
        return True


def test_parse_optional_retry_after_handles_numbers_dates_and_invalid() -> None:
    """parse_optional_retry_after returns float seconds or None when absent/invalid."""
    assert parse_optional_retry_after({}) is None
    assert parse_optional_retry_after({"Retry-After": ""}) is None
    assert parse_optional_retry_after({"Retry-After": "not-a-date"}) is None
    assert parse_optional_retry_after({"Retry-After": "inf"}) is None
    assert parse_optional_retry_after({"Retry-After": "nan"}) is None
    assert parse_optional_retry_after({"Retry-After": "0"}) == 0.0
    assert parse_optional_retry_after({"Retry-After": "-2"}) == 0.0
    assert parse_optional_retry_after({"Retry-After": "2.5"}) == 2.5

    with patch("unifi_official_api.base.datetime") as mock_dt:
        mock_dt.now.return_value = datetime(2026, 12, 9, 12, 0, 0, tzinfo=UTC)
        assert parse_optional_retry_after({"Retry-After": "Wed, 09 Dec 2026 12:00:03 GMT"}) == 3.0
        # Naive HTTP date treated as UTC
        assert parse_optional_retry_after({"Retry-After": "Wed, 09 Dec 2026 12:00:04"}) == 4.0
        # Past HTTP date clamped to 0.0
        assert parse_optional_retry_after({"Retry-After": "Wed, 09 Dec 2026 11:59:50 GMT"}) == 0.0


def test_gateway_retry_jitter_within_bounds() -> None:
    """Default jitter helper stays strictly inside [0.25, 0.75] seconds."""
    for _ in range(25):
        val = _gateway_retry_jitter()
        assert GATEWAY_RETRY_JITTER_MIN <= val <= GATEWAY_RETRY_JITTER_MAX


@pytest.mark.parametrize("status", [502, 503, 504])
@pytest.mark.parametrize("connection_type", [ConnectionType.LOCAL, ConnectionType.REMOTE])
async def test_get_json_retries_once_on_transient_gateway_status(
    status: int,
    connection_type: ConnectionType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """JSON GET retries once after 502/503/504 across both local and remote clients."""
    events: list[str] = []
    sleeps: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        events.append(f"sleep:{delay:.3f}")
        sleeps.append(delay)

    monkeypatch.setattr("unifi_official_api.base.asyncio.sleep", _fake_sleep)
    monkeypatch.setattr("unifi_official_api.base._gateway_retry_jitter", lambda: 0.42)

    session = _FakeSession(
        [
            _FakeResponse(status=status, text_body="upstream blip", events=events, label="1"),
            _FakeResponse(status=200, json_body={"data": [{"id": "s1"}]}, events=events, label="2"),
        ]
    )
    client = UniFiNetworkClient(
        auth=LocalAuth(api_key="k", verify_ssl=False)
        if connection_type is ConnectionType.LOCAL
        else ApiKeyAuth(api_key="k"),
        base_url="https://192.168.1.1" if connection_type is ConnectionType.LOCAL else None,
        console_id="c1" if connection_type is ConnectionType.REMOTE else None,
        connection_type=connection_type,
        session=session,  # type: ignore[arg-type]
    )

    result = await client._get(client.build_api_path("/sites"))
    assert result == {"data": [{"id": "s1"}]}
    assert len(session.calls) == 2
    assert sleeps == [0.42]
    # Backoff sleep happens strictly after the first response context has exited.
    assert events == ["enter:1", "exit:1", "sleep:0.420", "enter:2", "exit:2"]


@pytest.mark.parametrize("status", [502, 503, 504])
async def test_get_binary_retries_once_on_transient_gateway_status(
    status: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Binary GET retries once after 502/503/504 using the shared retry wrapper."""
    sleeps: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("unifi_official_api.base.asyncio.sleep", _fake_sleep)
    monkeypatch.setattr("unifi_official_api.base._gateway_retry_jitter", lambda: 0.35)

    session = _FakeSession(
        [
            _FakeResponse(status=status, text_body="gateway unavailable"),
            _FakeResponse(status=200, raw_bytes=b"\xff\xd8\xff", content_type="image/jpeg"),
        ]
    )
    client = UniFiProtectClient(
        auth=LocalAuth(api_key="k", verify_ssl=False),
        base_url="https://192.168.1.1",
        connection_type=ConnectionType.LOCAL,
        session=session,  # type: ignore[arg-type]
    )

    data, content_type = await client._get_binary_with_content_type(
        "/proxy/protect/integration/v1/cameras/cam-1/snapshot"
    )
    assert data == b"\xff\xd8\xff"
    assert content_type == "image/jpeg"
    assert len(session.calls) == 2
    assert sleeps == [0.35]


async def test_gateway_retry_exhaustion_preserves_response_error_and_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exhausted GET 503 surfaces the second attempt's UniFiResponseError and body."""
    sleeps: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("unifi_official_api.base.asyncio.sleep", _fake_sleep)
    monkeypatch.setattr("unifi_official_api.base._gateway_retry_jitter", lambda: 0.5)

    session = _FakeSession(
        [
            _FakeResponse(status=503, text_body="first-503"),
            _FakeResponse(status=504, text_body="second-504", headers={"Retry-After": "2"}),
        ]
    )
    client = UniFiNetworkClient(
        auth=LocalAuth(api_key="k", verify_ssl=False),
        base_url="https://192.168.1.1",
        connection_type=ConnectionType.LOCAL,
        session=session,  # type: ignore[arg-type]
    )

    with pytest.raises(UniFiResponseError) as exc_info:
        await client._get("/proxy/network/integration/v1/sites")

    assert type(exc_info.value) is UniFiResponseError
    assert exc_info.value.status_code == 504
    assert exc_info.value.response_body == "second-504"
    assert exc_info.value.retry_after == 2.0
    assert len(session.calls) == 2
    assert sleeps == [0.5]


@pytest.mark.parametrize(
    ("header", "jitter", "expected_sleep", "should_retry"),
    [
        ("2", 0.4, 2.0, True),
        ("0.1", 0.4, 0.4, True),
        ("0", 0.3, 0.3, True),
        ("5", 0.6, 5.0, True),
        ("5.1", 0.3, None, False),
        ("60", 0.3, None, False),
        ("garbage", 0.45, 0.45, True),
        (None, 0.55, 0.55, True),
    ],
)
async def test_gateway_retry_after_header_and_cap(
    header: str | None,
    jitter: float,
    expected_sleep: float | None,
    *,
    should_retry: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retry-After <= 5s waits max(hint, jitter); > 5s raises immediately without retry."""
    sleeps: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("unifi_official_api.base.asyncio.sleep", _fake_sleep)
    monkeypatch.setattr("unifi_official_api.base._gateway_retry_jitter", lambda: jitter)

    headers = {"Retry-After": header} if header is not None else {}
    session = _FakeSession(
        [
            _FakeResponse(status=503, text_body="busy", headers=headers),
            _FakeResponse(status=200, json_body={"ok": True}),
        ]
    )
    client = UniFiNetworkClient(
        auth=LocalAuth(api_key="k", verify_ssl=False),
        base_url="https://192.168.1.1",
        connection_type=ConnectionType.LOCAL,
        session=session,  # type: ignore[arg-type]
    )

    if should_retry:
        assert await client._get("/proxy/network/integration/v1/sites") == {"ok": True}
        assert len(session.calls) == 2
        assert sleeps == [expected_sleep]
    else:
        with pytest.raises(UniFiResponseError) as exc_info:
            await client._get("/proxy/network/integration/v1/sites")
        assert exc_info.value.status_code == 503
        assert exc_info.value.response_body == "busy"
        assert len(session.calls) == 1
        assert sleeps == []


async def test_gateway_retry_after_http_date_within_and_above_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HTTP-date Retry-After headers are honored up to 5s and rejected above 5s."""
    sleeps: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("unifi_official_api.base.asyncio.sleep", _fake_sleep)
    monkeypatch.setattr("unifi_official_api.base._gateway_retry_jitter", lambda: 0.3)

    fixed_now = datetime(2026, 12, 9, 12, 0, 0, tzinfo=UTC)
    with patch("unifi_official_api.base.datetime") as mock_dt:
        mock_dt.now.return_value = fixed_now

        # 3s ahead -> retries after 3.0s
        s1 = _FakeSession(
            [
                _FakeResponse(status=503, headers={"Retry-After": "Wed, 09 Dec 2026 12:00:03 GMT"}),
                _FakeResponse(status=200, json_body={"ok": 1}),
            ]
        )
        c1 = UniFiNetworkClient(
            auth=LocalAuth(api_key="k", verify_ssl=False),
            base_url="https://192.168.1.1",
            connection_type=ConnectionType.LOCAL,
            session=s1,  # type: ignore[arg-type]
        )
        assert await c1._get("/sites") == {"ok": 1}
        assert sleeps == [3.0]

        # 8s ahead -> exceeds 5s cap -> no retry
        sleeps.clear()
        s2 = _FakeSession(
            [_FakeResponse(status=503, headers={"Retry-After": "Wed, 09 Dec 2026 12:00:08 GMT"})]
        )
        c2 = UniFiNetworkClient(
            auth=LocalAuth(api_key="k", verify_ssl=False),
            base_url="https://192.168.1.1",
            connection_type=ConnectionType.LOCAL,
            session=s2,  # type: ignore[arg-type]
        )
        with pytest.raises(UniFiResponseError) as exc_info:
            await c2._get("/sites")
        assert exc_info.value.status_code == 503
        assert len(s2.calls) == 1
        assert sleeps == []


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_non_get_gateway_errors_do_not_retry(
    method: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mutating methods never retry 502/503/504."""
    sleeps: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("unifi_official_api.base.asyncio.sleep", _fake_sleep)

    session = _FakeSession([_FakeResponse(status=503, text_body="unavailable")])
    client = UniFiNetworkClient(
        auth=LocalAuth(api_key="k", verify_ssl=False),
        base_url="https://192.168.1.1",
        connection_type=ConnectionType.LOCAL,
        session=session,  # type: ignore[arg-type]
    )

    with pytest.raises(UniFiResponseError) as exc_info:
        await client._request(method, "/proxy/network/integration/v1/items")
    assert exc_info.value.status_code == 503
    assert len(session.calls) == 1
    assert sleeps == []


async def test_500_timeout_and_connection_errors_do_not_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HTTP 500, timeouts, and connection errors get no new gateway retry."""
    sleeps: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("unifi_official_api.base.asyncio.sleep", _fake_sleep)

    for outcome, expected_exc in [
        (_FakeResponse(status=500, text_body="internal"), UniFiResponseError),
        (TimeoutError(), UniFiTimeoutError),
        (aiohttp.ClientError("dropped"), UniFiConnectionError),
    ]:
        session = _FakeSession([outcome])
        client = UniFiNetworkClient(
            auth=LocalAuth(api_key="k", verify_ssl=False),
            base_url="https://192.168.1.1",
            connection_type=ConnectionType.LOCAL,
            session=session,  # type: ignore[arg-type]
        )
        with pytest.raises(expected_exc):
            await client._get("/proxy/network/integration/v1/sites")
        assert len(session.calls) == 1
    assert sleeps == []


async def test_gateway_retry_reacquires_budget_without_deferring_and_shares_attempt_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mixed 429/5xx share one retry budget; 5xx reacquires budget without deferring."""
    sleeps: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("unifi_official_api.base.asyncio.sleep", _fake_sleep)
    monkeypatch.setattr("unifi_official_api.base._gateway_retry_jitter", lambda: 0.3)

    # 1. 503 -> 200: acquires twice, never defers budget
    budget1 = MagicMock(spec=RequestBudget)
    budget1.acquire = AsyncMock()
    budget1.defer = MagicMock()
    budget1._bind = MagicMock()
    s1 = _FakeSession(
        [
            _FakeResponse(status=503, text_body="blip"),
            _FakeResponse(status=200, json_body={"ok": True}),
        ]
    )
    c1 = _RateLimitedDummyClient(
        auth=ApiKeyAuth(api_key="k"),
        base_url="https://192.168.1.1",
        session=s1,  # type: ignore[arg-type]
        request_budget=budget1,
    )
    assert await c1._get("/items") == {"ok": True}
    assert budget1.acquire.await_count == 2
    budget1.defer.assert_not_called()

    # 2. 503 -> 429: max 2 sends total, and second-attempt 429 STILL defers budget
    budget2 = MagicMock(spec=RequestBudget)
    budget2.acquire = AsyncMock()
    budget2.defer = MagicMock()
    budget2._bind = MagicMock()
    s2 = _FakeSession(
        [
            _FakeResponse(status=503, text_body="blip"),
            _FakeResponse(status=429, text_body="slow down", headers={"Retry-After": "2"}),
            _FakeResponse(status=200, json_body={"unreachable": True}),
        ]
    )
    c2 = _RateLimitedDummyClient(
        auth=ApiKeyAuth(api_key="k"),
        base_url="https://192.168.1.1",
        session=s2,  # type: ignore[arg-type]
        request_budget=budget2,
    )
    with pytest.raises(UniFiRateLimitError) as exc_429:
        await c2._get("/items")
    assert exc_429.value.retry_after == 2
    assert len(s2.calls) == 2
    assert budget2.acquire.await_count == 2
    budget2.defer.assert_called_once_with(2)

    # 3. 429 -> 503: max 2 sends total, raises 503 without a third attempt
    budget3 = MagicMock(spec=RequestBudget)
    budget3.acquire = AsyncMock()
    budget3.defer = MagicMock()
    budget3._bind = MagicMock()
    s3 = _FakeSession(
        [
            _FakeResponse(status=429, text_body="limit", headers={"Retry-After": "1"}),
            _FakeResponse(status=503, text_body="blip"),
            _FakeResponse(status=200, json_body={"unreachable": True}),
        ]
    )
    c3 = _RateLimitedDummyClient(
        auth=ApiKeyAuth(api_key="k"),
        base_url="https://192.168.1.1",
        session=s3,  # type: ignore[arg-type]
        request_budget=budget3,
    )
    with pytest.raises(UniFiResponseError) as exc_503:
        await c3._get("/items")
    assert exc_503.value.status_code == 503
    assert len(s3.calls) == 2
    assert budget3.acquire.await_count == 2
    budget3.defer.assert_called_once_with(1)


async def test_gateway_retry_propagates_cancellation_during_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task cancellation during gateway backoff sleep cancels immediately without retry."""

    async def _cancel_sleep(_delay: float) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr("unifi_official_api.base.asyncio.sleep", _cancel_sleep)
    monkeypatch.setattr("unifi_official_api.base._gateway_retry_jitter", lambda: 0.4)

    session = _FakeSession(
        [
            _FakeResponse(status=503, text_body="blip"),
            _FakeResponse(status=200, json_body={"should_not_run": True}),
        ]
    )
    client = UniFiNetworkClient(
        auth=LocalAuth(api_key="k", verify_ssl=False),
        base_url="https://192.168.1.1",
        connection_type=ConnectionType.LOCAL,
        session=session,  # type: ignore[arg-type]
    )

    with pytest.raises(asyncio.CancelledError):
        await client._get("/proxy/network/integration/v1/sites")
    assert len(session.calls) == 1
