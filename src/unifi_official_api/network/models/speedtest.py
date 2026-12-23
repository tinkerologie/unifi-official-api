"""Pydantic models for UniFi Network gateway speedtest operations."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

type SpeedtestTriggerRoute = Literal[
    "devmgr",
    "devmgr_speedtest",
    "devmgr_targeted",
    "v2_speedtest",
]

_EPOCH_MS_THRESHOLD = 10_000_000_000

_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "id": ("id", "_id", "oid"),
    "site_id": ("site_id", "siteId"),
    "wan_networkgroup": (
        "wan_networkgroup",
        "wanNetworkgroup",
        "wanNetworkGroup",
        "networkgroup",
        "network_group",
        "networkGroup",
        "wan_group",
        "wanGroup",
    ),
    "interface_name": (
        "interface_name",
        "interfaceName",
        "source_interface",
        "sourceInterface",
        "interface",
    ),
    "download_mbps": (
        "download_mbps",
        "downloadMbps",
        "xput_download",
        "xput_down",
        "xputDownload",
        "download",
    ),
    "upload_mbps": (
        "upload_mbps",
        "uploadMbps",
        "xput_upload",
        "xput_up",
        "xputUpload",
        "upload",
    ),
    "latency_ms": (
        "latency_ms",
        "latencyMs",
        "latency",
        "ping",
    ),
    "timestamp": (
        "timestamp",
        "time",
        "rundate",
        "run_date",
        "runDate",
    ),
}


def _coerce_optional_non_negative_float(value: object) -> float | None:
    """Coerce a speedtest metric to a finite non-negative float, or None."""
    if isinstance(value, bool):
        return None
    raw: int | float | str
    if isinstance(value, str):
        text = value.strip()
        if not text or not text.isascii() or "_" in text:
            return None
        raw = text
    elif isinstance(value, (int, float)):
        raw = value
    else:
        return None
    try:
        numeric = float(raw)
    except ValueError, OverflowError:
        return None
    if not math.isfinite(numeric) or numeric < 0:
        return None
    return 0.0 if numeric == 0 else numeric


def _coerce_optional_timestamp(value: object) -> datetime | None:
    """Normalize epoch seconds/milliseconds, ISO strings, or datetimes to UTC."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
    if isinstance(value, (int, float)):
        try:
            numeric = float(value)
        except OverflowError:
            return None
        if not math.isfinite(numeric) or numeric <= 0:
            return None
        seconds = numeric / 1000.0 if numeric >= _EPOCH_MS_THRESHOLD else numeric
        try:
            return datetime.fromtimestamp(seconds, tz=UTC)
        except OverflowError, OSError, ValueError:
            return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    return None


def _coerce_optional_str(value: object) -> str | None:
    """Strip a non-empty string or return None."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def _is_populated_alias_value(value: object) -> bool:
    """Return True when a raw alias candidate is neither None nor a blank string."""
    if value is None:
        return False
    return not (isinstance(value, str) and not value.strip())


class SpeedtestResult(BaseModel):
    """
    One gateway speedtest history record from ``/v2/api/site/{site}/speedtest``.

    Normalizes firmware field variants for throughput (Mbps), latency (ms),
    timestamp (epoch milliseconds, epoch seconds, or ISO-8601), WAN network
    group, and interface name while keeping unrecognized fields in
    ``model_extra`` for forward compatibility.
    """

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    id: str | None = Field(default=None, description="Record identifier if present")
    site_id: str | None = Field(default=None, description="Classic site identifier if present")
    wan_networkgroup: str | None = Field(
        default=None,
        description="Normalized WAN network group identifier (for example WAN or WAN2)",
    )
    interface_name: str | None = Field(
        default=None,
        description="Gateway WAN interface name if reported by firmware",
    )
    download_mbps: float | None = Field(
        default=None,
        description="Measured download throughput in Mbit/s",
    )
    upload_mbps: float | None = Field(
        default=None,
        description="Measured upload throughput in Mbit/s",
    )
    latency_ms: float | None = Field(
        default=None,
        description="Measured latency / ping in milliseconds",
    )
    timestamp: datetime | None = Field(
        default=None,
        description="UTC timestamp when the speedtest ran",
    )
    server: dict[str, Any] | None = Field(
        default=None,
        description="Optional speedtest server metadata sub-object",
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize_aliases(cls, value: object) -> object:
        """Map firmware field variants onto canonical fields without losing extra keys."""
        if not isinstance(value, dict):
            return value

        normalized = dict(value)
        for canonical, candidates in _FIELD_ALIASES.items():
            for key in candidates:
                if key in normalized and _is_populated_alias_value(normalized[key]):
                    if key != canonical:
                        normalized[canonical] = normalized.pop(key)
                    break
        return normalized

    @field_validator("id", "site_id", "interface_name", mode="before")
    @classmethod
    def _validate_optional_str(cls, value: object) -> str | None:
        """Coerce blank or non-string identifiers to None."""
        return _coerce_optional_str(value)

    @field_validator("wan_networkgroup", mode="before")
    @classmethod
    def _validate_wan_networkgroup(cls, value: object) -> str | None:
        """Normalize non-empty WAN network group labels to uppercase."""
        cleaned = _coerce_optional_str(value)
        return cleaned.upper() if cleaned is not None else None

    @field_validator("download_mbps", "upload_mbps", "latency_ms", mode="before")
    @classmethod
    def _validate_optional_metric(cls, value: object) -> float | None:
        """Preserve zero and positive finite floats; coerce invalid values to None."""
        return _coerce_optional_non_negative_float(value)

    @field_validator("timestamp", mode="before")
    @classmethod
    def _validate_timestamp(cls, value: object) -> datetime | None:
        """Normalize millisecond/second epochs and ISO strings to UTC datetime."""
        return _coerce_optional_timestamp(value)

    @field_validator("server", mode="before")
    @classmethod
    def _validate_server(cls, value: object) -> dict[str, Any] | None:
        """Keep dict server metadata; coerce non-dict values to None."""
        return value if isinstance(value, dict) else None

    @property
    def timestamp_ms(self) -> int | None:
        """Return the speedtest timestamp in epoch milliseconds, or None."""
        if self.timestamp is None:
            return None
        return round(self.timestamp.timestamp() * 1000)


class SpeedtestTriggerResult(BaseModel):
    """Typed acknowledgement describing which speedtest trigger route succeeded."""

    model_config = ConfigDict(frozen=True)

    route: SpeedtestTriggerRoute = Field(
        description="Route identifier that accepted the speedtest trigger"
    )
    targeted: bool = Field(description="True when a specific WAN interface was targeted")
    interface_name: str | None = Field(
        default=None,
        description="Target WAN interface name when targeted is True",
    )
