"""Base model for UniFi Drive API payloads."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class DriveBaseModel(BaseModel):
    """Base model for UniFi Drive API payloads."""

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        str_strip_whitespace=True,
    )


__all__ = ["DriveBaseModel"]
