"""Shared fetch and envelope-unwrapping helpers for UniFi Drive endpoints."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from unifi_official_api.drive.models.base import DriveBaseModel
from unifi_official_api.exceptions import UniFiResponseError
from unifi_official_api.validation import parse_record

if TYPE_CHECKING:
    from unifi_official_api.drive.client import UniFiDriveClient


def _require_object(payload: object, what: str, *, unwrap_data: bool = False) -> dict[str, Any]:
    """Ensure ``payload`` (or its ``data`` envelope when enabled) is a JSON object."""
    if unwrap_data and isinstance(payload, dict) and "data" in payload:
        payload = payload["data"]
    if not isinstance(payload, dict):
        raise UniFiResponseError(
            f"{what} response must be a JSON object",
            status_code=200,
        )
    return payload


async def fetch_drive_record[ModelT: DriveBaseModel](
    client: UniFiDriveClient,
    path: str,
    model: type[ModelT],
    what: str,
    *,
    unwrap_data: bool = True,
) -> ModelT:
    """Fetch a UniFi Drive JSON record, optionally unwrap ``data``, and validate it."""
    payload = await client._get(path)
    record = _require_object(payload, what, unwrap_data=unwrap_data)
    return parse_record(model, record, what)
