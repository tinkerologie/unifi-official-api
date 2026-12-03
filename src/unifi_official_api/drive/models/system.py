"""System identity model for UniFi Drive API."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Final

from pydantic import Field, model_validator

from .base import DriveBaseModel

_MAC_SEPARATOR_RE: Final[re.Pattern[str]] = re.compile(r"[:\-.\s]+")
_HEX_12_RE: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{12}")


class DriveSystemInfo(DriveBaseModel):
    """Console system identity returned by ``GET /api/system``."""

    mac: str | None = None
    name: str | None = None
    shortname: str | None = None
    device_state: str | None = Field(default=None, alias="deviceState")
    cloud_connected: bool | None = Field(default=None, alias="cloudConnected")
    hardware: dict[str, Any] | None = None

    @model_validator(mode="before")
    @classmethod
    def _extract_hardware_fields(cls, data: Any) -> Any:
        """Populate top-level ``mac`` and ``shortname`` from nested ``hardware`` when absent."""
        if not isinstance(data, Mapping):
            return data
        hardware = data.get("hardware")
        if not isinstance(hardware, Mapping):
            return data
        copied = dict(data)
        if copied.get("mac") in (None, "") and hardware.get("mac") not in (None, ""):
            copied["mac"] = hardware["mac"]
        if copied.get("shortname") in (None, "") and hardware.get("shortname") not in (None, ""):
            copied["shortname"] = hardware["shortname"]
        return copied

    @property
    def normalized_mac(self) -> str | None:
        """Return lowercase colon-separated MAC when 12 hex digits, else cleaned lowercase."""
        stripped = (self.mac or "").strip()
        if not stripped:
            return None
        compact = _MAC_SEPARATOR_RE.sub("", stripped).lower()
        if _HEX_12_RE.fullmatch(compact):
            return ":".join(compact[i : i + 2] for i in range(0, 12, 2))
        return stripped.lower()


__all__ = ["DriveSystemInfo"]
