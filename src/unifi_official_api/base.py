"""Base async client for UniFi APIs."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import random
import re
import time
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from hashlib import sha256
from http import HTTPStatus
from types import TracebackType
from typing import TYPE_CHECKING, Any, ClassVar, Final, Self, TypeVar

import aiohttp
from yarl import URL

from .auth import ApiKeyAuth, LocalAuth
from .const import (
    CONTENT_TYPE_JSON,
    DEFAULT_CONNECT_TIMEOUT,
    DEFAULT_RATE_LIMIT_RETRY_AFTER,
    DEFAULT_TIMEOUT,
    GATEWAY_RETRY_JITTER_MAX,
    GATEWAY_RETRY_JITTER_MIN,
    GATEWAY_RETRY_MAX_RETRY_AFTER,
    GATEWAY_RETRY_STATUSES,
    HEADER_ACCEPT,
    HEADER_CONTENT_TYPE,
    HEADER_USER_AGENT,
    RATE_LIMIT_MAX_RETRY_AFTER,
    RATE_LIMIT_WINDOW_MARGIN,
    SENSITIVE_CREDENTIAL_KEYS,
    USER_AGENT,
)
from .exceptions import (
    UniFiAuthenticationError,
    UniFiConnectionError,
    UniFiNotFoundError,
    UniFiRateLimitError,
    UniFiResponseError,
    UniFiTimeoutError,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping

    from .access.auth import AccessTokenAuth

_LOGGER = logging.getLogger(__name__)

_T = TypeVar("_T")

_TRANSPORT_ONLY_SENSITIVE_KEYS: Final[frozenset[str]] = frozenset(
    {
        "apikey",
        "credential",
        "x-api-key",
        "authorization",
        "code",
        "pin",
        "pin_code",
        "pin_codes",
    }
)

_SENSITIVE_KEYS: Final[frozenset[str]] = frozenset(
    {k.lower() for k in SENSITIVE_CREDENTIAL_KEYS} | _TRANSPORT_ONLY_SENSITIVE_KEYS
)

_REDACTED_MALFORMED_BODY: Final[str] = "<malformed body redacted>"

# Group 1 keeps the key and separator. The value pattern consumes escaped
# quotes, so a secret containing a colon or an escaped quote is replaced whole.
_SENSITIVE_KEYS_PATTERN: Final[str] = "|".join(
    re.escape(k) for k in sorted(_SENSITIVE_KEYS, key=lambda k: (-len(k), k))
)
_SENSITIVE_KEYS_RE: Final[re.Pattern[str]] = re.compile(
    rf'("(?:{_SENSITIVE_KEYS_PATTERN})"\s*:\s*)'
    r'"(?:[^"\\]|\\[\s\S])*(?:"(?=\s*(?:[,}\]]|<|$))|\\?$)',
    re.IGNORECASE,
)
# Start at a quote to avoid rescanning unmatched backslash runs.
_UNSAFE_SENSITIVE_KEY_RE: Final[re.Pattern[str]] = re.compile(
    rf'["\'](?:{_SENSITIVE_KEYS_PATTERN})(?:\\*["\'])\s*:',
    re.IGNORECASE,
)
# Decode each backslash run once when checking escaped credential keys.
_UNICODE_ESCAPE_RE: Final[re.Pattern[str]] = re.compile(
    r"(?<!\\)\\+u([0-9a-fA-F]{4})",
    re.IGNORECASE,
)


def _redact_json(value: Any) -> Any:
    """Redact credential keys recursively regardless of their JSON value type."""
    if isinstance(value, dict):
        return {
            key: "**REDACTED**" if key.lower() in _SENSITIVE_KEYS else _redact_json(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_json(item) for item in value]
    return value


def _redact(text: str) -> str:
    """Redact parsed JSON credentials, or fail closed on unsafe non-JSON text."""
    try:
        value = json.loads(text)
    except ValueError:
        # Keep removed fragments apart while checking for unsafe key prefixes.
        remainder = _UNICODE_ESCAPE_RE.sub(
            lambda match: chr(int(match.group(1), 16)),
            _SENSITIVE_KEYS_RE.sub("\x00", text),
        )
        if _UNSAFE_SENSITIVE_KEY_RE.search(remainder):
            return _REDACTED_MALFORMED_BODY
        return _SENSITIVE_KEYS_RE.sub(r'\1"**REDACTED**"', text)
    return json.dumps(_redact_json(value))


def _parse_optional_retry_after_seconds(value: str | None) -> float | None:
    """Parse an optional Retry-After delay or HTTP date, returning None if absent/invalid."""
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            deadline = parsedate_to_datetime(value)
        except TypeError, ValueError:
            return None
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=UTC)
        seconds = (deadline - datetime.now(UTC)).total_seconds()
    if not math.isfinite(seconds):
        return None
    return max(0.0, seconds)


def _retry_after_seconds(value: str | None) -> int:
    """Parse a Retry-After delay or HTTP date, with a safe fallback."""
    seconds = _parse_optional_retry_after_seconds(value)
    if seconds is None:
        return DEFAULT_RATE_LIMIT_RETRY_AFTER
    return max(0, math.ceil(seconds))


def parse_retry_after(headers: Mapping[str, str]) -> int:
    """
    Return a 429 response's Retry-After in seconds.

    Parses integer/fractional seconds or HTTP dates (RFC 9110) and falls back
    to DEFAULT_RATE_LIMIT_RETRY_AFTER when the header is missing or invalid.
    """
    return _retry_after_seconds(headers.get("Retry-After"))


def parse_optional_retry_after(headers: Mapping[str, str]) -> float | None:
    """Return an optional Retry-After delay in seconds, or None if missing/invalid."""
    return _parse_optional_retry_after_seconds(headers.get("Retry-After"))


def _gateway_retry_jitter() -> float:
    """Return uniform backoff jitter for transient gateway retries."""
    return random.uniform(GATEWAY_RETRY_JITTER_MIN, GATEWAY_RETRY_JITTER_MAX)  # nosec B311


def _rate_limit_cooldown(retry_after: float | None) -> float:
    """Cap the cooldown without altering retry metadata exposed to callers."""
    if retry_after is None:
        return RATE_LIMIT_MAX_RETRY_AFTER
    return min(retry_after, RATE_LIMIT_MAX_RETRY_AFTER)


type _BudgetScope = tuple[str, str, str, str | None]


class RequestBudget:
    """Limit request starts in a rolling window for clients on one event loop.

    A budget is in memory and serves waiters in arrival order. Share it only
    among clients that use the same credential scope and server quota.
    The application and origin binding stores no credentials. In-flight
    requests and other processes are outside this budget.
    """

    def __init__(self, max_requests: int, window: float) -> None:
        """Initialize an independent budget."""
        if type(max_requests) is not int or max_requests <= 0:
            msg = "max_requests must be a positive integer"
            raise ValueError(msg)
        if not math.isfinite(window) or window <= 0:
            msg = "window must be positive and finite"
            raise ValueError(msg)
        self._max_requests = max_requests
        self._window = window
        self._starts: list[float] = []
        self._blocked_until = 0.0
        self._lock = asyncio.Lock()
        self._binding: tuple[_BudgetScope, bytes] | None = None

    @property
    def scope(self) -> _BudgetScope | None:
        """Return the bound application, mode, origin and console identity."""
        return self._binding[0] if self._binding else None

    def _bind(self, scope: _BudgetScope, base_url: URL) -> None:
        """Keep a shared budget within one application, origin and route prefix."""
        # The path prefix can select a different console behind the same proxy.
        # Compare the effective prefix without retaining or exposing its text.
        prefix = (base_url / "").raw_path
        binding = (scope, sha256(prefix.encode()).digest())
        if self._binding is None:
            self._binding = binding
        elif self._binding != binding:
            msg = "Request budget is already bound to another client scope"
            raise ValueError(msg)

    async def acquire(self) -> None:
        """Wait until another request may start, then record it."""
        async with self._lock:
            while True:
                now = time.monotonic()
                cutoff = now - self._window
                self._starts = [t for t in self._starts if t > cutoff]
                if now < self._blocked_until:
                    wait = self._blocked_until - now
                elif len(self._starts) < self._max_requests:
                    self._starts.append(now)
                    return
                else:
                    wait = self._starts[0] - cutoff
                await asyncio.sleep(wait)

    def defer(self, seconds: float) -> None:
        """Hold every request for `seconds`, e.g. after a server 429."""
        if not math.isfinite(seconds) or seconds < 0:
            msg = "cooldown must be nonnegative and finite"
            raise ValueError(msg)
        self._blocked_until = max(self._blocked_until, time.monotonic() + seconds)


RequestRateLimiter = RequestBudget


class BaseUniFiClient(ABC):
    """
    Base async client for UniFi API interactions.

    This class provides common functionality across all UniFi API clients.
    """

    # (max requests, window seconds) the server enforces, or None if the
    # API is not rate limited. Subclasses set this; see `_throttle`.
    RATE_LIMIT: ClassVar[tuple[int, float] | None] = None
    # Follow HTTP 3xx redirects by default; proxy clients like Drive disable this.
    ALLOW_REDIRECTS: ClassVar[bool] = True

    def __init__(
        self,
        auth: ApiKeyAuth | LocalAuth | AccessTokenAuth,
        base_url: str,
        *,
        session: aiohttp.ClientSession | None = None,
        timeout: int = DEFAULT_TIMEOUT,
        connect_timeout: int = DEFAULT_CONNECT_TIMEOUT,
        request_budget: RequestBudget | None = None,
    ) -> None:
        """
        Initialize the base client.

        Args:
            auth: Authentication configuration.
            base_url: Base URL for the API.
            session: Optional aiohttp session to reuse.
            timeout: Request timeout in seconds.
            connect_timeout: Connection timeout in seconds.
            request_budget: Optional shared request-start budget.

        """
        self._auth = auth
        self._base_url = URL(base_url)
        self._session = session
        self._owns_session = session is None
        self._timeout = aiohttp.ClientTimeout(
            total=timeout,
            connect=connect_timeout,
        )
        self._closed = False
        if request_budget is not None:
            request_budget._bind(self._request_budget_scope(), self._base_url)
        elif self.RATE_LIMIT is not None:
            request_budget = self.create_request_budget()
        self._rate_limiter = request_budget

    @classmethod
    def create_request_budget(cls) -> RequestBudget:
        """Create a shareable budget with the application's default quota."""
        if cls.RATE_LIMIT is None:
            msg = "This application has no default request budget"
            raise ValueError(msg)
        max_requests, window = cls.RATE_LIMIT
        return RequestBudget(max_requests, window + RATE_LIMIT_WINDOW_MARGIN)

    def _request_budget_scope(self) -> _BudgetScope:
        """Return credential-free application and service origin information."""
        return (type(self).__qualname__, "", str(self.base_url.origin()), None)

    @property
    def base_url(self) -> URL:
        """Return the base URL."""
        return self._base_url

    @property
    def closed(self) -> bool:
        """Return whether the client is closed."""
        return self._closed

    async def _ensure_session(self) -> aiohttp.ClientSession:
        """
        Ensure an aiohttp session exists.

        Returns:
            The aiohttp session.

        """
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(
                ssl=self._get_ssl_context(),
            )
            self._session = aiohttp.ClientSession(
                connector=connector,
                timeout=self._timeout,
            )
            self._owns_session = True
        return self._session

    def _get_ssl_context(self) -> bool:
        """
        Get SSL context based on auth configuration.

        Returns:
            SSL verification setting.

        """
        if isinstance(self._auth, LocalAuth):
            return self._auth.verify_ssl
        return True

    def _ssl_for_request(self) -> bool | None:
        """
        Return a per-request TLS verification override, or None for the session's.

        A shared caller session keeps its own connector, so a client that
        verifies differently passes its setting on every request.
        """
        return None

    def _request_options(self) -> dict[str, Any]:
        """Build per-request aiohttp keyword options."""
        options: dict[str, Any] = {}
        ssl = self._ssl_for_request()
        if ssl is not None:
            options["ssl"] = ssl
        if not self.ALLOW_REDIRECTS:
            options["allow_redirects"] = False
        return options

    def _get_headers(self) -> dict[str, str]:
        """
        Get default headers for requests.

        Returns:
            Dictionary of headers.

        """
        headers = {
            HEADER_USER_AGENT: USER_AGENT,
            HEADER_CONTENT_TYPE: CONTENT_TYPE_JSON,
            HEADER_ACCEPT: CONTENT_TYPE_JSON,
        }
        headers.update(self._auth.get_headers())
        return headers

    def _build_url(self, path: str) -> URL:
        """
        Build full URL from path.

        Args:
            path: API path (should start with /).

        Returns:
            Full URL.

        """
        return self._base_url / path.lstrip("/")

    async def _throttle(self) -> None:
        """Wait for the client's rate limiter, if the API has one."""
        if self._rate_limiter is not None:
            await self._rate_limiter.acquire()

    def _defer_after_rate_limit(self, retry_after: float | None) -> None:
        """
        Hold all of this client's requests after the server sent a 429.

        Capped at RATE_LIMIT_MAX_RETRY_AFTER: a missing Retry-After defaults
        to a minute, which must not freeze every request on the client.
        """
        if self._rate_limiter is not None:
            self._rate_limiter.defer(_rate_limit_cooldown(retry_after))

    async def _retry_once(
        self,
        send: Callable[[], Awaitable[_T]],
        method: str,
        description: str,
    ) -> _T:
        """
        Run `send` with one shared retry budget across 429 and transient GET 5xx.

        Rate-limited APIs are paced by `_throttle`, so a 429 means another
        consumer of the same API key drained the allowance. A rejected
        request was not processed, so retrying it once after the server's
        own Retry-After is safe for every method. Every 429, including one
        on the retry, holds the client's other requests for the (capped)
        Retry-After, so they do not run into the allowance the server has
        just refused. A long or missing Retry-After is raised to the caller
        without a retry.

        Idempotent GET requests also retry at most once after a transient
        gateway failure (502, 503, 504) using uniform jitter (250-750 ms) or
        a valid `Retry-After` up to 5 seconds, without deferring the shared
        request budget. Any mixed 429/5xx sequence shares the single retry
        budget (at most two sends total).

        Raises:
            UniFiRateLimitError: If still rate limited after the retry, or the
                server asks for a wait longer than RATE_LIMIT_MAX_RETRY_AFTER.
            UniFiResponseError: If a gateway error is not eligible for retry,
                its Retry-After exceeds GATEWAY_RETRY_MAX_RETRY_AFTER, or the
                retry attempt also fails.

        """
        is_get = method.upper() == "GET"
        try:
            return await send()
        except UniFiRateLimitError as err:
            if self._rate_limiter is None:
                raise
            retry_after = err.retry_after
            self._defer_after_rate_limit(retry_after)
            if retry_after is None or retry_after > RATE_LIMIT_MAX_RETRY_AFTER:
                raise
            _LOGGER.debug("Rate limited on %s, retrying in %ss", description, retry_after)
        except UniFiResponseError as err:
            if not is_get or err.status_code not in GATEWAY_RETRY_STATUSES:
                raise
            retry_after = err.retry_after
            if retry_after is not None and retry_after > GATEWAY_RETRY_MAX_RETRY_AFTER:
                raise
            jitter = _gateway_retry_jitter()
            delay = max(retry_after, jitter) if retry_after is not None else jitter
            _LOGGER.debug(
                "Transient gateway error (%s) on %s, retrying in %.3fs",
                err.status_code,
                description,
                delay,
            )
            await asyncio.sleep(delay)
        try:
            return await send()
        except UniFiRateLimitError as err:
            self._defer_after_rate_limit(err.retry_after)
            raise

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_data: dict[str, Any] | None = None,
        body_factory: Callable[[], aiohttp.FormData] | None = None,
        headers: dict[str, str] | None = None,
        expected_unsupported: bool = False,
        log_body: bool = True,
    ) -> dict[str, Any] | list[Any] | None:
        """
        Make an HTTP request, retrying once after a short-lived 429 or GET 502/503/504.

        See `_retry_once`.

        Raises:
            UniFiRateLimitError: If still rate limited after the retry, or the
                server asks for a wait longer than RATE_LIMIT_MAX_RETRY_AFTER.

        """
        return await self._retry_once(
            lambda: self._request_once(
                method,
                path,
                params=params,
                json_data=json_data,
                body_factory=body_factory,
                headers=headers,
                expected_unsupported=expected_unsupported,
                log_body=log_body,
            ),
            method,
            f"{method} {path}",
        )

    async def _request_once(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_data: dict[str, Any] | None = None,
        body_factory: Callable[[], aiohttp.FormData] | None = None,
        headers: dict[str, str] | None = None,
        expected_unsupported: bool = False,
        log_body: bool = True,
    ) -> dict[str, Any] | list[Any] | None:
        """
        Make a single HTTP request to the API.

        Args:
            method: HTTP method.
            path: API path.
            params: Query parameters.
            json_data: JSON body data.
            body_factory: Build a fresh multipart body for this attempt
                (omits all Content-Type headers).
            headers: Additional headers.
            expected_unsupported: Whether a non-JSON 2xx response is an
                expected unsupported-endpoint signal.
            log_body: Whether redacted response body excerpts may be logged.

        Returns:
            Response data as dict, list, or None.

        Raises:
            UniFiAuthenticationError: If authentication fails.
            UniFiConnectionError: If connection fails.
            UniFiNotFoundError: If resource not found.
            UniFiRateLimitError: If rate limited.
            UniFiResponseError: If API returns an error.
            UniFiTimeoutError: If request times out.

        """
        await self._throttle()
        session = await self._ensure_session()
        url = self._build_url(path)

        request_headers = self._get_headers()
        if headers:
            request_headers.update(headers)
        if body_factory is not None:
            # Omit all Content-Type headers in any casing, letting aiohttp supply
            # the multipart boundary while retaining authentication and other
            # caller header overrides.
            request_headers = {
                key: value
                for key, value in request_headers.items()
                if key.lower() != HEADER_CONTENT_TYPE.lower()
            }

        _LOGGER.debug(
            "Making %s request to %s",
            method,
            url,
        )

        request_options = self._request_options()

        try:
            request_body: dict[str, Any] = (
                {"data": body_factory()} if body_factory is not None else {"json": json_data}
            )
            async with session.request(
                method,
                url,
                params=params,
                **request_body,
                headers=request_headers,
                **request_options,
            ) as response:
                return await self._handle_response(
                    response,
                    expected_unsupported=expected_unsupported,
                    request_path=path,
                    log_body=log_body,
                )

        except aiohttp.ClientConnectorError as err:
            msg = f"Failed to connect to {url}: {err}"
            raise UniFiConnectionError(msg) from err
        except TimeoutError as err:
            msg = f"Request to {url} timed out"
            raise UniFiTimeoutError(msg) from err
        except aiohttp.ClientError as err:
            msg = f"Request to {url} failed: {err}"
            raise UniFiConnectionError(msg) from err

    def _response_log_text(self, response_text: str, *, limit: int) -> str:
        """Return a bounded, credential-redacted response excerpt for logs."""
        return _redact(response_text)[:limit] if response_text else "empty"

    async def _handle_response(
        self,
        response: aiohttp.ClientResponse,
        *,
        expected_unsupported: bool = False,
        request_path: str | None = None,
        log_body: bool = True,
    ) -> dict[str, Any] | list[Any] | None:
        """
        Handle API response.

        Args:
            response: The aiohttp response.
            expected_unsupported: Log unredirected non-JSON 2xx responses at
                DEBUG as expected unsupported-endpoint signals.
            request_path: Original request path before any redirect.
            log_body: Whether redacted response body excerpts may be logged.

        Returns:
            Response data.

        Raises:
            UniFiAuthenticationError: If authentication fails.
            UniFiNotFoundError: If resource not found.
            UniFiRateLimitError: If rate limited.
            UniFiResponseError: If API returns an error.

        """
        status = response.status
        response_text = await response.text()

        if _LOGGER.isEnabledFor(logging.DEBUG):
            # Retain the override used by clients that omit response bodies.
            redacted_body = (
                self._response_log_text(response_text, limit=500)
                if log_body
                else f"<body omitted, {len(response_text.encode('utf-8'))} bytes>"
            )
            _LOGGER.debug(
                "Response status: %s, body: %s",
                status,
                redacted_body,
            )

        if status == HTTPStatus.UNAUTHORIZED:
            raise UniFiAuthenticationError(
                "Authentication failed. Check your API key.", status_code=status
            )

        if status == HTTPStatus.FORBIDDEN:
            raise UniFiAuthenticationError(
                "Access forbidden. Check your API key permissions.",
                status_code=status,
            )

        if status == HTTPStatus.NOT_FOUND:
            raise UniFiNotFoundError(
                "Resource not found",
                status_code=status,
                response_body=response_text,
            )

        if status == HTTPStatus.TOO_MANY_REQUESTS:
            raise UniFiRateLimitError(
                "Rate limited by API",
                status_code=status,
                response_body=response_text,
                retry_after=parse_retry_after(response.headers),
            )

        if status >= HTTPStatus.BAD_REQUEST:
            message = f"API error (status {status})"
            retry_after = (
                parse_optional_retry_after(response.headers)
                if status in GATEWAY_RETRY_STATUSES
                else None
            )
            raise UniFiResponseError(
                message,
                status_code=status,
                response_body=response_text,
                retry_after=retry_after,
            )

        if not response_text:
            return None

        try:
            data: dict[str, Any] | list[Any] = await response.json()
            return data
        except (ValueError, aiohttp.ContentTypeError) as err:
            # A 2xx status with a non-JSON body (e.g. an HTML login page from
            # a proxy/console that considers the request unauthenticated) is
            # not a successful empty response.
            redacted_response = (
                self._response_log_text(response_text, limit=200)
                if log_body
                else f"<body omitted, {len(response_text.encode('utf-8'))} bytes>"
            )
            expected_path = (
                self._build_url(request_path).path
                if request_path is not None
                else response.url.path
            )
            history = getattr(response, "history", ())
            is_unredirected = isinstance(history, (tuple, list)) and len(history) == 0
            if expected_unsupported and is_unredirected and response.url.path == expected_path:
                _LOGGER.debug(
                    "Expected unsupported-endpoint non-JSON response for %s %s: %s",
                    response.method,
                    response.url.path,
                    redacted_response,
                )
            else:
                # Log the request path: without it this warning names only the
                # body, so a console returning an HTML page on one of several
                # polled endpoints cannot be attributed to the endpoint that
                # actually failed. `url.path` deliberately omits the query
                # string, which can carry credentials.
                _LOGGER.warning(
                    "Response is not JSON for %s %s: %s",
                    response.method,
                    response.url.path,
                    redacted_response,
                )
            msg = f"API returned non-JSON response (status {status})"
            raise UniFiResponseError(
                msg,
                status_code=status,
                response_body=response_text,
            ) from err

    async def _get(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        expected_unsupported: bool = False,
        log_body: bool = True,
    ) -> dict[str, Any] | list[Any] | None:
        """
        Make a GET request.

        Args:
            path: API path.
            params: Query parameters.
            expected_unsupported: Whether a non-JSON 2xx response is an
                expected unsupported-endpoint signal.
            log_body: Whether redacted response body excerpts may be logged.

        Returns:
            Response data.

        """
        return await self._request(
            "GET",
            path,
            params=params,
            expected_unsupported=expected_unsupported,
            log_body=log_body,
        )

    async def _post(
        self,
        path: str,
        *,
        json_data: dict[str, Any] | None = None,
        body_factory: Callable[[], aiohttp.FormData] | None = None,
        params: dict[str, Any] | None = None,
        expected_unsupported: bool = False,
        log_body: bool = True,
    ) -> dict[str, Any] | list[Any] | None:
        """
        Make a POST request.

        Args:
            path: API path.
            json_data: JSON body data.
            body_factory: Build a fresh multipart body for each attempt
                (omits all Content-Type headers).
            params: Query parameters.
            expected_unsupported: Whether a non-JSON 2xx response is an
                expected unsupported-endpoint signal.
            log_body: Whether redacted response body excerpts may be logged.

        Returns:
            Response data.

        """
        return await self._request(
            "POST",
            path,
            json_data=json_data,
            body_factory=body_factory,
            params=params,
            expected_unsupported=expected_unsupported,
            log_body=log_body,
        )

    async def _put(
        self,
        path: str,
        *,
        json_data: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        log_body: bool = True,
    ) -> dict[str, Any] | list[Any] | None:
        """
        Make a PUT request.

        Args:
            path: API path.
            json_data: JSON body data.
            params: Query parameters.
            log_body: Whether redacted response body excerpts may be logged.

        Returns:
            Response data.

        """
        return await self._request(
            "PUT", path, json_data=json_data, params=params, log_body=log_body
        )

    async def _patch(
        self,
        path: str,
        *,
        json_data: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        log_body: bool = True,
    ) -> dict[str, Any] | list[Any] | None:
        """
        Make a PATCH request.

        Args:
            path: API path.
            json_data: JSON body data.
            params: Query parameters.
            log_body: Whether redacted response body excerpts may be logged.

        Returns:
            Response data.

        """
        return await self._request(
            "PATCH", path, json_data=json_data, params=params, log_body=log_body
        )

    async def _delete(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_data: dict[str, Any] | None = None,
        log_body: bool = True,
    ) -> dict[str, Any] | list[Any] | None:
        """
        Make a DELETE request.

        Args:
            path: API path.
            params: Query parameters.
            json_data: JSON body data.
            log_body: Whether redacted response body excerpts may be logged.

        Returns:
            Response data.

        """
        return await self._request(
            "DELETE", path, params=params, json_data=json_data, log_body=log_body
        )

    async def _get_binary_with_content_type(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> tuple[bytes, str]:
        """
        Make a GET request that returns binary data and its content type.

        Args:
            path: API path.
            params: Query parameters.

        Returns:
            Tuple of (binary_content, content_type).

        A 429 or transient gateway error (502, 503, 504) is retried at most
        once, like JSON GET requests: see `_retry_once`.

        Raises:
            UniFiAuthenticationError: If authentication fails.
            UniFiConnectionError: If connection fails.
            UniFiNotFoundError: If resource not found.
            UniFiRateLimitError: If rate limited.
            UniFiResponseError: If API returns an error.
            UniFiTimeoutError: If request times out.

        """
        return await self._retry_once(
            lambda: self._get_binary_once(path, params=params),
            "GET",
            f"GET {path}",
        )

    async def _get_binary_once(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> tuple[bytes, str]:
        """
        Make a single binary GET request.

        Raises:
            UniFiAuthenticationError: If authentication fails.
            UniFiConnectionError: If connection fails.
            UniFiNotFoundError: If resource not found.
            UniFiRateLimitError: If rate limited.
            UniFiResponseError: If API returns an error.
            UniFiTimeoutError: If request times out.

        """
        await self._throttle()
        session = await self._ensure_session()
        url = self._build_url(path)
        headers = self._get_headers()
        # Remove JSON content type for binary requests
        headers.pop(HEADER_CONTENT_TYPE, None)
        headers[HEADER_ACCEPT] = "*/*"

        _LOGGER.debug(
            "Making binary GET request to %s",
            url,
        )

        request_options = self._request_options()

        try:
            async with session.get(
                url,
                params=params,
                headers=headers,
                **request_options,
            ) as response:
                status = response.status
                if status >= HTTPStatus.BAD_REQUEST:
                    text = await response.text()
                    if status == HTTPStatus.UNAUTHORIZED:
                        msg = "Authentication failed. Check your API key."
                        raise UniFiAuthenticationError(msg, status_code=status)
                    if status == HTTPStatus.FORBIDDEN:
                        msg = "Access forbidden. Check your API key permissions."
                        raise UniFiAuthenticationError(msg, status_code=status)
                    if status == HTTPStatus.NOT_FOUND:
                        msg = "Resource not found"
                        raise UniFiNotFoundError(
                            msg,
                            status_code=status,
                            response_body=text,
                        )
                    if status == HTTPStatus.TOO_MANY_REQUESTS:
                        msg = "Rate limited by API"
                        raise UniFiRateLimitError(
                            msg,
                            status_code=status,
                            response_body=text,
                            retry_after=parse_retry_after(response.headers),
                        )
                    msg = f"API error (status {status})"
                    retry_after = (
                        parse_optional_retry_after(response.headers)
                        if status in GATEWAY_RETRY_STATUSES
                        else None
                    )
                    raise UniFiResponseError(
                        msg,
                        status_code=status,
                        response_body=text,
                        retry_after=retry_after,
                    )

                data = await response.read()
                content_type = response.content_type or response.headers.get(
                    HEADER_CONTENT_TYPE, "application/octet-stream"
                )
                return data, content_type

        except aiohttp.ClientConnectorError as err:
            msg = f"Failed to connect to {url}: {err}"
            raise UniFiConnectionError(msg) from err
        except TimeoutError as err:
            msg = f"Request to {url} timed out"
            raise UniFiTimeoutError(msg) from err
        except aiohttp.ClientError as err:
            msg = f"Request to {url} failed: {err}"
            raise UniFiConnectionError(msg) from err

    @abstractmethod
    async def validate_connection(self) -> bool:
        """
        Validate the connection to the API.

        Returns:
            True if connection is valid.

        """

    async def close(self) -> None:
        """Close the client session."""
        if self._session and self._owns_session and not self._session.closed:
            await self._session.close()
        self._closed = True

    async def __aenter__(self) -> Self:
        """Enter async context manager."""
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Exit async context manager."""
        await self.close()
