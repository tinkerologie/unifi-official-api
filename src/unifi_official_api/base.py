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
from collections.abc import Mapping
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
    UniFiAPIError,
    UniFiAuthenticationError,
    UniFiConnectionError,
    UniFiNotFoundError,
    UniFiRateLimitError,
    UniFiResponseError,
    UniFiTimeoutError,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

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
        # Integration API error bodies echo the request path, which carries
        # site and resource IDs that route labels keep out of logs.
        "requestpath",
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


_ROUTE_PREFIXES: Final[tuple[tuple[str | None, ...], ...]] = (
    ("proxy", "network", "v2", "api", "site", None),
    ("proxy", "network", "v2", "api"),
    ("proxy", "network", "api", "s", None),
    ("proxy", "network", "api"),
    ("proxy", "network", "integration", "v1"),
    ("proxy", "protect", "integration", "v1"),
    ("proxy", "innerspace", "integration", "v1"),
    ("proxy", "drive", "api", "v2"),
    ("network", "v2", "api", "site", None),
    ("network", "v2", "api"),
    ("network", "api", "s", None),
    ("network", "api"),
    ("network", "integration", "v1"),
    ("protect", "integration", "v1"),
    ("innerspace", "integration", "v1"),
    ("drive", "api", "v2"),
    ("api", "v1", "developer"),
    ("v2", "api", "site", None),
    ("v2", "api"),
    ("api", "s", None),
    ("v1", "carrier"),
    ("v1", "mobility"),
    ("s", None),
    ("site", None),
    ("api",),
    ("v1",),
)

# Exact positional route templates: None matches a single dynamic identifier
# segment without copying it; static labels are always compile-time constants.
_ROUTE_TEMPLATES: Final[tuple[tuple[tuple[str | None, ...], str], ...]] = (
    # Network Integration API v1
    (("info",), "info"),
    (("sites",), "sites"),
    (("pending-devices",), "pending-devices"),
    (("countries",), "countries"),
    (("dpi", "categories"), "dpi/categories"),
    (("dpi", "applications"), "dpi/applications"),
    (("sites", None, "devices"), "sites/devices"),
    (("sites", None, "devices", None), "sites/devices"),
    (("sites", None, "devices", None, "actions"), "devices/actions"),
    (("sites", None, "devices", None, "statistics", "latest"), "statistics/latest"),
    (
        ("sites", None, "devices", None, "interfaces", "ports", None, "actions"),
        "ports/actions",
    ),
    (("sites", None, "clients"), "sites/clients"),
    (("sites", None, "clients", None), "sites/clients"),
    (("sites", None, "clients", None, "actions"), "clients/actions"),
    (("sites", None, "networks"), "sites/networks"),
    (("sites", None, "networks", None), "sites/networks"),
    (("sites", None, "networks", None, "references"), "networks/references"),
    (("sites", None, "wifi", "broadcasts"), "wifi/broadcasts"),
    (("sites", None, "wifi", "broadcasts", None), "wifi/broadcasts"),
    (("sites", None, "firewall", "zones"), "firewall/zones"),
    (("sites", None, "firewall", "zones", None), "firewall/zones"),
    (("sites", None, "firewall", "policies"), "firewall/policies"),
    (("sites", None, "firewall", "policies", None), "firewall/policies"),
    (("sites", None, "acl-rules"), "sites/acl-rules"),
    (("sites", None, "acl-rules", None), "sites/acl-rules"),
    (("sites", None, "dns", "policies"), "dns/policies"),
    (("sites", None, "dns", "policies", None), "dns/policies"),
    (("sites", None, "hotspot", "vouchers"), "hotspot/vouchers"),
    (("sites", None, "hotspot", "vouchers", None), "hotspot/vouchers"),
    (("sites", None, "hotspot", "guests"), "hotspot/guests"),
    (("sites", None, "hotspot", "guests", None), "hotspot/guests"),
    (
        ("sites", None, "hotspot", "guests", None, "personal-wifi-password"),
        "guests/personal-wifi-password",
    ),
    (("sites", None, "switching", "lags"), "switching/lags"),
    (("sites", None, "switching", "lags", None), "switching/lags"),
    (("sites", None, "switching", "mc-lag-domains"), "switching/mc-lag-domains"),
    (("sites", None, "switching", "mc-lag-domains", None), "switching/mc-lag-domains"),
    (("sites", None, "switching", "switch-stacks"), "switching/switch-stacks"),
    (("sites", None, "switching", "switch-stacks", None), "switching/switch-stacks"),
    (("sites", None, "traffic-matching-lists"), "sites/traffic-matching-lists"),
    (("sites", None, "traffic-matching-lists", None), "sites/traffic-matching-lists"),
    (("sites", None, "vpn", "servers"), "vpn/servers"),
    (("sites", None, "vpn", "site-to-site-tunnels"), "vpn/site-to-site-tunnels"),
    (("sites", None, "wans"), "sites/wans"),
    (("sites", None, "radius", "profiles"), "radius/profiles"),
    (("sites", None, "device-tags"), "sites/device-tags"),
    # Network Legacy & v2 API
    (("self", "sites"), "self/sites"),
    (("stat", "sta"), "stat/sta"),
    (("stat", "alluser"), "stat/alluser"),
    (("stat", "device"), "stat/device"),
    (("stat", "device", None), "stat/device"),
    (("stat", "report", None), "stat/report"),
    (("cmd", "stamgr"), "cmd/stamgr"),
    (("cmd", "devmgr"), "cmd/devmgr"),
    (("cmd", "devmgr", "speedtest"), "cmd/devmgr/speedtest"),
    (("rest", "device", None), "rest/device"),
    (("rest", "wlanconf"), "rest/wlanconf"),
    (("rest", "networkconf"), "rest/networkconf"),
    (("rest", "networkconf", None), "rest/networkconf"),
    (("rest", "portforward"), "rest/portforward"),
    (("rest", "portforward", None), "rest/portforward"),
    (("rest", "routing"), "rest/routing"),
    (("rest", "routing", None), "rest/routing"),
    (("trafficroutes",), "trafficroutes"),
    (("trafficroutes", None), "trafficroutes"),
    (("trafficrules",), "trafficrules"),
    (("trafficrules", None), "trafficrules"),
    (("nat",), "nat"),
    (("nat", None), "nat"),
    (("vpn", "connections"), "vpn/connections"),
    (("speedtest",), "speedtest"),
    (("stats", "source"), "stats/source"),
    (("stats", "recent", "series"), "recent/series"),
    # Protect Integration API
    (("meta", "info"), "meta/info"),
    (("nvrs",), "nvrs"),
    (("cameras",), "cameras"),
    (("cameras", None), "cameras"),
    (("cameras", None, "snapshot"), "cameras/snapshot"),
    (("cameras", None, "rtsps-stream"), "cameras/rtsps-stream"),
    (("cameras", None, "talkback-session"), "cameras/talkback-session"),
    (("cameras", None, "disable-mic-permanently"), "cameras/disable-mic-permanently"),
    (("cameras", None, "ptz", "goto", None), "ptz/goto"),
    (("cameras", None, "ptz", "patrol", "start", None), "patrol/start"),
    (("cameras", None, "ptz", "patrol", "stop"), "patrol/stop"),
    (("lights",), "lights"),
    (("lights", None), "lights"),
    (("sensors",), "sensors"),
    (("sensors", None), "sensors"),
    (("chimes",), "chimes"),
    (("chimes", None), "chimes"),
    (("viewers",), "viewers"),
    (("viewers", None), "viewers"),
    (("liveviews",), "liveviews"),
    (("liveviews", None), "liveviews"),
    (("bridges",), "bridges"),
    (("bridges", None), "bridges"),
    (("fobs",), "fobs"),
    (("fobs", None), "fobs"),
    (("link-stations",), "link-stations"),
    (("link-stations", None), "link-stations"),
    (("relays",), "relays"),
    (("relays", None), "relays"),
    (("relays", None, "outputs", None, "activate"), "outputs/activate"),
    (("sirens",), "sirens"),
    (("sirens", None), "sirens"),
    (("sirens", None, "play"), "sirens/play"),
    (("sirens", None, "stop"), "sirens/stop"),
    (("sirens", None, "test-sound"), "sirens/test-sound"),
    (("speakers",), "speakers"),
    (("speakers", None), "speakers"),
    (("speakers", None, "test-sound"), "speakers/test-sound"),
    (("speakers", None, "stop-siren"), "speakers/stop-siren"),
    (("alarm-hubs",), "alarm-hubs"),
    (("alarm-hubs", None), "alarm-hubs"),
    (("alarm-hubs", None, "outputs", None, "trigger"), "outputs/trigger"),
    (("alarm-manager", "webhook", None), "alarm-manager/webhook"),
    (("arm-profiles",), "arm-profiles"),
    (("arm-profiles", None), "arm-profiles"),
    (("external", "arm-profiles"), "external/arm-profiles"),
    (("external", "arm-profiles", None), "external/arm-profiles"),
    (("external", "arm-profiles", None, "actions", None), "arm-profiles/actions"),
    (("pos", "cameras", None, "transactions"), "cameras/transactions"),
    (("files", None), "files"),
    (("ulp-users",), "ulp-users"),
    (("ulp-users", None), "ulp-users"),
    (("users",), "users"),
    (("users", None), "users"),
    (("subscribe", None), "subscribe"),
    # Access Developer API
    (("devices",), "devices"),
    (("devices", "notifications"), "devices/notifications"),
    (("doors",), "doors"),
    (("doors", None), "doors"),
    (("doors", None, "unlock"), "doors/unlock"),
    (("doors", None, "lock_rule"), "doors/lock_rule"),
    (("doors", "settings", "emergency"), "settings/emergency"),
    (("users", None, "pin_codes"), "users/pin_codes"),
    (("webhooks", "endpoints"), "webhooks/endpoints"),
    (("webhooks", "endpoints", None), "webhooks/endpoints"),
    # Drive API
    (("system",), "system"),
    (("storage",), "storage"),
    (("systems", "device-info"), "systems/device-info"),
    (("systems", "network-io"), "systems/network-io"),
    (("systems", "fan-control"), "systems/fan-control"),
    # InnerSpace API
    (("project",), "project"),
    (("assets", None, None), "assets"),
    # Carrier Fabric API
    (("service-plans",), "service-plans"),
    (("service-plans", None), "service-plans"),
    (("subscribers",), "subscribers"),
    (("subscribers", None), "subscribers"),
    (("subscribers", None, "suspend"), "subscribers/suspend"),
    (("subscribers", None, "resume"), "subscribers/resume"),
    (("subscribers", None, "host"), "subscribers/host"),
    (("subscribers", None, "plan"), "subscribers/plan"),
    # Mobility API
    (("workspaces",), "workspaces"),
    (("workspaces", None, "admins"), "workspaces/admins"),
    (("workspaces", None, "devices"), "workspaces/devices"),
    (("workspaces", None, "devices", None), "workspaces/devices"),
    (("workspaces", None, "devices", None, "network"), "devices/network"),
    (("workspaces", None, "devices", None, "wireless"), "devices/wireless"),
    (("workspaces", None, "devices", None, "clients"), "devices/clients"),
    # Site Manager API
    (("hosts",), "hosts"),
    (("hosts", None), "hosts"),
    (("isp-metrics", None), "isp-metrics"),
    (("isp-metrics", None, "query"), "isp-metrics/query"),
    (("sd-wan-configs",), "sd-wan-configs"),
    (("sd-wan-configs", None), "sd-wan-configs"),
    (("sd-wan-configs", None, "status"), "sd-wan-configs/status"),
)


def _group_route_templates() -> dict[int, tuple[tuple[tuple[str | None, ...], str], ...]]:
    """Index positional route templates by segment length."""
    grouped: dict[int, list[tuple[tuple[str | None, ...], str]]] = {}
    for pattern, label in _ROUTE_TEMPLATES:
        grouped.setdefault(len(pattern), []).append((pattern, label))
    return {length: tuple(items) for length, items in grouped.items()}


_ROUTE_TEMPLATES_BY_LEN: Final[dict[int, tuple[tuple[tuple[str | None, ...], str], ...]]] = (
    _group_route_templates()
)


def _match_segments(
    segments: tuple[str, ...],
    pattern: tuple[str | None, ...],
) -> bool:
    """Return True if segments match pattern by exact position (None = wildcard)."""
    return all(
        expected is None or actual == expected
        for actual, expected in zip(segments, pattern, strict=True)
    )


def _media_family(response: aiohttp.ClientResponse) -> str:
    """Classify response Content-Type into a fixed, safe media-family label."""
    headers = getattr(response, "headers", None)
    raw = headers.get(HEADER_CONTENT_TYPE) if isinstance(headers, Mapping) else None
    if not isinstance(raw, str) or not raw.strip():
        raw_ct = getattr(response, "content_type", None)
        raw = raw_ct if isinstance(raw_ct, str) else ""
    media = raw.split(";", 1)[0].strip().lower()
    if not media:
        return "unknown"
    if media == CONTENT_TYPE_JSON or media.endswith("+json"):
        return "json"
    if media in {"text/html", "application/xhtml+xml"}:
        return "html"
    if media in {"application/xml", "text/xml"} or media.endswith("+xml"):
        return "xml"
    if media.startswith("text/"):
        return "text"
    if media == "application/octet-stream" or media.startswith(("image/", "audio/", "video/")):
        return "binary"
    return "other"


def _route_label(path: str | None) -> str:
    """Derive a static route label (e.g. 'stat/sta') via positional template matching."""
    if not isinstance(path, str) or not path:
        return "unknown"
    clean_path = path.split("?", 1)[0]
    segments = tuple(seg.lower() for seg in clean_path.split("/") if seg)
    if not segments:
        return "unknown"
    if len(segments) >= 4 and segments[:3] == ("v1", "connector", "consoles"):
        segments = segments[4:]
    for prefix in _ROUTE_PREFIXES:
        prefix_len = len(prefix)
        if len(segments) >= prefix_len and _match_segments(segments[:prefix_len], prefix):
            segments = segments[prefix_len:]
            break
    if segments[:1] == ("v1",):
        segments = segments[1:]
    for pattern, label in _ROUTE_TEMPLATES_BY_LEN.get(len(segments), ()):
        if _match_segments(segments, pattern):
            return label
    return "unknown"


def _normalize_json_prefix(text: str) -> str:
    """Strip leading UTF-8 BOM and ASCII whitespace once for JSON inspection/decoding."""
    return text.lstrip("\ufeff \t\r\n")


def _looks_like_json_container(normalized: str) -> bool:
    """Return True if normalized text begins with a JSON object or array."""
    return normalized.startswith(("{", "["))


def _gateway_retry_jitter() -> float:
    """Return uniform backoff jitter for transient gateway retries."""
    return random.uniform(GATEWAY_RETRY_JITTER_MIN, GATEWAY_RETRY_JITTER_MAX)  # nosec B311


def _rate_limit_cooldown(retry_after: float | None) -> float:
    """Cap the cooldown without altering retry metadata exposed to callers."""
    if retry_after is None:
        return RATE_LIMIT_MAX_RETRY_AFTER
    return min(retry_after, RATE_LIMIT_MAX_RETRY_AFTER)


def _should_check_classic_meta(route_label: str) -> bool:
    """Return True for Classic API command and speedtest routes."""
    return route_label == "speedtest" or route_label.startswith("cmd/")


def _check_classic_meta_error(
    data: dict[str, Any] | list[Any] | None,
    *,
    status_code: int,
) -> None:
    """Raise UniFiAPIError when a Classic API 2xx payload reports meta.rc == 'error'."""
    if not isinstance(data, dict):
        return
    meta = data.get("meta")
    if not isinstance(meta, dict):
        return
    rc = meta.get("rc")
    if isinstance(rc, str) and rc.lower() == "error":
        raw_msg = meta.get("msg")
        cleaned_msg = raw_msg.strip() if isinstance(raw_msg, str) else ""
        meta_msg = cleaned_msg or None
        message = meta_msg or "UniFi Classic API returned an error"
        raise UniFiAPIError(
            message,
            status_code=status_code,
            response_body=json.dumps(_redact_json(meta)),
            api_error_code=meta_msg,
        )


# An Integration API error body: {"statusCode": 500, "code": "api.unexpected-error", ...}.
# ``code`` is only read from such an envelope (it must carry ``statusCode``), and
# only a short lowercase code that starts with a letter is kept, so a voucher code
# or PIN in some other body never becomes an attribute.
_API_ERROR_CODE: Final = re.compile(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+){0,15}")
_API_ERROR_CODE_MAX_LENGTH: Final = 100
_API_ERROR_BODY_MAX_LENGTH: Final = 65_536


def _api_error_code(body: str | None) -> str | None:
    """Return the validated ``code`` of an Integration API error body, else None."""
    if not body or len(body) > _API_ERROR_BODY_MAX_LENGTH:
        return None
    try:
        data = json.loads(body)
    except ValueError:
        return None
    if not isinstance(data, dict) or "statusCode" not in data:
        return None
    code = data.get("code")
    if (
        isinstance(code, str)
        and len(code) <= _API_ERROR_CODE_MAX_LENGTH
        and _API_ERROR_CODE.fullmatch(code)
    ):
        return code
    return None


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
            f"{method} {_route_label(path)}",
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
            _route_label(path),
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

    def _log_debug_response_body(self, status: int, response_text: str, *, log_body: bool) -> None:
        """Log bounded redacted response body at DEBUG for non-parse-failure outcomes."""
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

        if status >= HTTPStatus.BAD_REQUEST:
            self._log_debug_response_body(status, response_text, log_body=log_body)
            error_body = response_text if log_body else None
            if status == HTTPStatus.UNAUTHORIZED:
                raise UniFiAuthenticationError(
                    "Authentication failed. Check your API key.",
                    status_code=status,
                    api_error_code=_api_error_code(response_text),
                )

            if status == HTTPStatus.FORBIDDEN:
                raise UniFiAuthenticationError(
                    "Access forbidden. Check your API key permissions.",
                    status_code=status,
                    api_error_code=_api_error_code(response_text),
                )

            if status == HTTPStatus.NOT_FOUND:
                raise UniFiNotFoundError(
                    "Resource not found",
                    status_code=status,
                    response_body=error_body,
                    api_error_code=_api_error_code(response_text),
                )

            if status == HTTPStatus.TOO_MANY_REQUESTS:
                raise UniFiRateLimitError(
                    "Rate limited by API",
                    status_code=status,
                    response_body=error_body,
                    retry_after=parse_retry_after(response.headers),
                    api_error_code=_api_error_code(response_text),
                )

            message = f"API error (status {status})"
            retry_after = (
                parse_optional_retry_after(response.headers)
                if status in GATEWAY_RETRY_STATUSES
                else None
            )
            raise UniFiResponseError(
                message,
                status_code=status,
                response_body=error_body,
                api_error_code=_api_error_code(response_text),
                retry_after=retry_after,
            )

        if not response_text:
            self._log_debug_response_body(status, response_text, log_body=log_body)
            return None

        parse_error: Exception
        failure_category: str
        route_label = _route_label(
            request_path if request_path is not None else getattr(response.url, "path", None)
        )
        media_family = _media_family(response)
        normalized = _normalize_json_prefix(response_text)
        is_2xx = HTTPStatus.OK <= status < HTTPStatus.MULTIPLE_CHOICES

        decoded_json: dict[str, Any] | list[Any] | None = None
        has_decoded_json = False

        try:
            decoded_json = await response.json()
            has_decoded_json = True
            self._log_debug_response_body(status, response_text, log_body=log_body)
        except aiohttp.ContentTypeError as err:
            if is_2xx and _looks_like_json_container(normalized):
                try:
                    decoded_json = json.loads(normalized)
                except json.JSONDecodeError as json_err:
                    parse_error = json_err
                    failure_category = "malformed_json"
                else:
                    has_decoded_json = True
                    self._log_debug_response_body(status, response_text, log_body=log_body)
                    _LOGGER.debug(
                        "Decoded mislabeled JSON response for %s %s (status=%s, media=%s)",
                        response.method,
                        route_label,
                        status,
                        media_family,
                    )
            else:
                parse_error = err
                failure_category = "non_json"
        except ValueError as err:
            parse_error = err
            is_html = media_family == "html" or normalized.startswith("<")
            failure_category = (
                "malformed_json"
                if (
                    _looks_like_json_container(normalized)
                    or (isinstance(err, json.JSONDecodeError) and not is_html)
                )
                else "non_json"
            )

        if has_decoded_json:
            if is_2xx and _should_check_classic_meta(route_label):
                _check_classic_meta_error(decoded_json, status_code=status)
            return decoded_json

        # A 2xx status with a non-JSON or malformed JSON body (e.g. an HTML
        # login page or a truncated proxy response) is not a successful empty
        # response. Malformed JSON always warrants WARNING even on optional
        # endpoints; expected unredirected HTML/non-JSON drops to DEBUG.
        expected_path = (
            self._build_url(request_path).path if request_path is not None else response.url.path
        )
        history = getattr(response, "history", ())
        is_unredirected = isinstance(history, (tuple, list)) and len(history) == 0
        if (
            failure_category == "non_json"
            and expected_unsupported
            and is_unredirected
            and response.url.path == expected_path
        ):
            _LOGGER.debug(
                "Expected unsupported-endpoint non-JSON response for %s %s "
                "(status=%s, media=%s, reason=%s)",
                response.method,
                route_label,
                status,
                media_family,
                failure_category,
            )
        else:
            _LOGGER.warning(
                "Response is not JSON for %s %s (status=%s, media=%s, reason=%s)",
                response.method,
                route_label,
                status,
                media_family,
                failure_category,
            )
        msg = f"API returned non-JSON response (status {status})"
        raise UniFiResponseError(
            msg,
            status_code=status,
            response_body=response_text,
        ) from parse_error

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
            f"GET {_route_label(path)}",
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
            _route_label(path),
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
                        raise UniFiAuthenticationError(
                            msg, status_code=status, api_error_code=_api_error_code(text)
                        )
                    if status == HTTPStatus.FORBIDDEN:
                        msg = "Access forbidden. Check your API key permissions."
                        raise UniFiAuthenticationError(
                            msg, status_code=status, api_error_code=_api_error_code(text)
                        )
                    if status == HTTPStatus.NOT_FOUND:
                        msg = "Resource not found"
                        raise UniFiNotFoundError(
                            msg,
                            status_code=status,
                            response_body=text,
                            api_error_code=_api_error_code(text),
                        )
                    if status == HTTPStatus.TOO_MANY_REQUESTS:
                        msg = "Rate limited by API"
                        raise UniFiRateLimitError(
                            msg,
                            status_code=status,
                            response_body=text,
                            retry_after=parse_retry_after(response.headers),
                            api_error_code=_api_error_code(text),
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
                        api_error_code=_api_error_code(text),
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
