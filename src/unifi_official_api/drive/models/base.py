"""Base model for UniFi Drive API payloads."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict


def is_blank_or_none(value: Any) -> bool:
    """Return True when a value is None or an empty/whitespace-only string."""
    return value is None or (isinstance(value, str) and not value.strip())


def _blank_str_to_none(value: Any) -> Any:
    """Coerce empty or whitespace-only strings to None."""
    if isinstance(value, str) and not value.strip():
        return None
    return value


BlankAsNoneInt = Annotated[int | None, BeforeValidator(_blank_str_to_none)]
BlankAsNoneFloat = Annotated[float | None, BeforeValidator(_blank_str_to_none)]
BlankAsNoneNumber = Annotated[float | int | None, BeforeValidator(_blank_str_to_none)]
BlankAsNoneBool = Annotated[bool | None, BeforeValidator(_blank_str_to_none)]
BlankAsNoneDict = Annotated[dict[str, Any] | None, BeforeValidator(_blank_str_to_none)]
BlankAsNoneIntOrStr = Annotated[int | str | None, BeforeValidator(_blank_str_to_none)]
BlankAsNoneNumberOrStr = Annotated[int | float | str | None, BeforeValidator(_blank_str_to_none)]


class DriveBaseModel(BaseModel):
    """Base model for UniFi Drive API payloads."""

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        str_strip_whitespace=True,
    )


__all__ = ["DriveBaseModel"]
