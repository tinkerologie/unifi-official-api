"""Cameras endpoint for UniFi Protect API."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, Literal, get_args

from ...validation import created_record, require_record, written_record
from ..models import LCD_MESSAGE_MAX_TEXT_LENGTH, Camera, LcdMessageType, RecordingMode
from ..models.files import RTSPSStream, TalkbackSession
from ._listing import ProtectListResult, parse_listing

if TYPE_CHECKING:
    from ..client import UniFiProtectClient

_LOGGER = logging.getLogger(__name__)

SnapshotChannel = Literal["main", "package"]
_SNAPSHOT_CHANNELS: frozenset[str] = frozenset(get_args(SnapshotChannel))
_VALID_LCD_MESSAGE_TYPES: Final[frozenset[LcdMessageType]] = frozenset(
    {
        LcdMessageType.DO_NOT_DISTURB,
        LcdMessageType.LEAVE_PACKAGE_AT_DOOR,
        LcdMessageType.CUSTOM_MESSAGE,
        LcdMessageType.IMAGE,
    }
)


class _UnsetType:
    """Sentinel distinguishing an omitted optional argument from ``None``."""

    __slots__ = ()


_UNSET: Final = _UnsetType()


def _build_lcd_message_payload(
    message_type: LcdMessageType | str,
    *,
    text: str | None = None,
    reset_at: int | datetime | _UnsetType | None = _UNSET,
) -> dict[str, Any]:
    """Validate and serialize a Protect ``lcdMessage`` PATCH payload."""
    resolved_type = (
        message_type if isinstance(message_type, LcdMessageType) else LcdMessageType(message_type)
    )
    if resolved_type not in _VALID_LCD_MESSAGE_TYPES:
        raise ValueError(f"Unsupported LCD message type: {message_type!r}")

    payload: dict[str, Any] = {"type": resolved_type.value}

    if resolved_type is LcdMessageType.CUSTOM_MESSAGE:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("CUSTOM_MESSAGE requires non-empty text")
        if len(text) > LCD_MESSAGE_MAX_TEXT_LENGTH:
            raise ValueError(
                f"CUSTOM_MESSAGE text must be at most {LCD_MESSAGE_MAX_TEXT_LENGTH} characters"
            )
        payload["text"] = text
    elif resolved_type is LcdMessageType.IMAGE:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("IMAGE requires a non-empty animation asset ID")
        payload["text"] = text
    elif text is not None:
        raise ValueError(f"{resolved_type.value} does not accept custom text")

    if not isinstance(reset_at, _UnsetType):
        if reset_at is None:
            payload["resetAt"] = None
        elif isinstance(reset_at, datetime):
            if reset_at.tzinfo is None or reset_at.utcoffset() is None:
                raise ValueError("reset_at datetime must be timezone-aware")
            ms = int(reset_at.timestamp() * 1000)
            if ms < 0:
                raise ValueError("reset_at must not be before the Unix epoch")
            payload["resetAt"] = ms
        elif isinstance(reset_at, int) and not isinstance(reset_at, bool):
            if reset_at < 0:
                raise ValueError("reset_at must be a non-negative Unix millisecond timestamp")
            payload["resetAt"] = reset_at
        else:
            raise ValueError(
                "reset_at must be None, an integer Unix millisecond timestamp, "
                "or a timezone-aware datetime"
            )

    return payload


def _build_led_settings_payload(
    *,
    is_enabled: bool | None = None,
    welcome_led: bool | None = None,
    flood_led: bool | None = None,
) -> dict[str, bool]:
    """Validate and serialize a Protect ``ledSettings`` PATCH payload."""
    payload: dict[str, bool] = {}
    for key, value in (
        ("isEnabled", is_enabled),
        ("welcomeLed", welcome_led),
        ("floodLed", flood_led),
    ):
        if value is None:
            continue
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be a boolean")
        payload[key] = value
    if not payload:
        raise ValueError("At least one of is_enabled, welcome_led, or flood_led must be provided")
    return payload


class CamerasEndpoint:
    """Endpoint for managing UniFi Protect cameras."""

    def __init__(self, client: UniFiProtectClient) -> None:
        """
        Initialize the cameras endpoint.

        Args:
            client: The UniFi Protect client.

        """
        self._client = client
        # False when the most recent get_all() silently dropped an item on a
        # ValidationError. Callers need to tell a complete listing from a short
        # one: a device absent because its payload would not parse is still
        # adopted, and must not be treated as removed.
        self.last_result_complete: bool = True

    async def get_all(
        self,
        site_id: str | None = None,
        *,
        expected_unsupported: bool = False,
    ) -> list[Camera]:
        """
        List all cameras.

        Args:
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).
            expected_unsupported: Whether a non-JSON 2xx response is an
                expected unsupported-endpoint signal.

        Returns:
            List of cameras.

        """
        path = self._client.build_api_path("/cameras", site_id)
        self.last_result_complete = True
        response = await self._client._get(path, expected_unsupported=expected_unsupported)
        return list(parse_listing(Camera, response, "camera", _LOGGER, legacy_state=self).records)

    async def get_all_result(
        self, site_id: str | None = None, *, expected_unsupported: bool = False
    ) -> ProtectListResult[Camera]:
        """Return parsed records and completeness from this request."""
        path = self._client.build_api_path("/cameras", site_id)
        response = await self._client._get(path, expected_unsupported=expected_unsupported)
        return parse_listing(Camera, response, "camera", _LOGGER)

    async def get(self, camera_id: str, site_id: str | None = None) -> Camera:
        """
        Get a specific camera.

        Args:
            camera_id: The camera ID.
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).

        Returns:
            The camera.

        Raises:
            UniFiNotFoundError: If the response holds no camera with an ``id``.
            UniFiResponseError: If the camera in the response fails validation.

        """
        path = self._client.build_api_path(f"/cameras/{camera_id}", site_id)
        return require_record(await self._client._get(path), Camera, f"Camera {camera_id}")

    async def update(
        self,
        camera_id: str,
        site_id: str | None = None,
        **kwargs: Any,
    ) -> Camera:
        """
        Update camera settings.

        Args:
            camera_id: The camera ID.
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).
            **kwargs: Settings to update.

        Returns:
            The updated camera.

        Raises:
            UniFiNotFoundError: If the follow-up ``get()`` finds no camera.
            UniFiResponseError: If the follow-up ``get()`` response fails validation.

        """
        path = self._client.build_api_path(f"/cameras/{camera_id}", site_id)
        written = written_record(await self._client._patch(path, json_data=kwargs), Camera)
        if written is not None:
            return written
        return await self.get(camera_id, site_id)

    async def set_recording_mode(
        self,
        camera_id: str,
        mode: RecordingMode,
        site_id: str | None = None,
    ) -> Camera:
        """
        Set camera recording mode.

        Args:
            camera_id: The camera ID.
            mode: The recording mode.
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).

        Returns:
            The updated camera.

        """
        return await self.update(camera_id, site_id, recordingMode=mode.value)

    async def get_snapshot(
        self,
        camera_id: str,
        site_id: str | None = None,
        *,
        high_quality: bool = False,
        channel: SnapshotChannel | None = None,
    ) -> bytes:
        """
        Get a snapshot from the camera.

        Args:
            camera_id: The camera ID.
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).
            high_quality: Request a 1080p or higher snapshot (only supported on
                some cameras; ignored by the API when unsupported).
            channel: Camera channel to capture, ``"main"`` or ``"package"``.
                Use ``"package"`` for cameras with a package camera
                (``hasPackageCamera``). Not sent when None.

        Returns:
            The raw snapshot image bytes.

        Raises:
            ValueError: If the channel is not ``"main"`` or ``"package"``.
            UniFiAuthenticationError: If the console answers 401 or 403.
            UniFiNotFoundError: If the console answers 404.
            UniFiRateLimitError: If the console still answers 429 after one retry.
            UniFiResponseError: If the console answers any other 4xx or 5xx status,
                e.g. 400 when the camera cannot take the requested snapshot.
            UniFiConnectionError: If the console cannot be reached.

        """
        if channel is not None and channel not in _SNAPSHOT_CHANNELS:
            raise ValueError("Snapshot channel must be 'main' or 'package'")
        params: dict[str, Any] = {}
        if high_quality:
            params["highQuality"] = "true"
        if channel is not None:
            params["channel"] = channel

        path = self._client.build_api_path(f"/cameras/{camera_id}/snapshot", site_id)
        return await self._client._get_binary(path, params=params or None)

    async def set_microphone_volume(
        self,
        camera_id: str,
        volume: int,
        site_id: str | None = None,
    ) -> Camera:
        """
        Set camera microphone volume.

        Args:
            camera_id: The camera ID.
            volume: Volume level (0-100).
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).

        Returns:
            The updated camera.

        """
        if not 1 <= volume <= 100:
            raise ValueError("Volume must be between 1 and 100")
        return await self.update(camera_id, site_id, micVolume=volume)

    async def set_speaker_volume(
        self,
        camera_id: str,
        volume: int,
        site_id: str | None = None,
    ) -> Camera:
        """
        Set camera speaker volume.

        Args:
            camera_id: The camera ID.
            volume: Volume level (0-100).
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).

        Returns:
            The updated camera.

        """
        if not 0 <= volume <= 100:
            raise ValueError("Volume must be between 0 and 100")
        return await self.update(camera_id, site_id, speakerVolume=volume)

    async def ptz_goto_preset(
        self,
        camera_id: str,
        preset_id: str,
        site_id: str | None = None,
    ) -> bool:
        """
        Move PTZ camera to a preset position.

        Args:
            camera_id: The camera ID.
            preset_id: The preset position ID.
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).

        Returns:
            True if successful.

        """
        path = self._client.build_api_path(f"/cameras/{camera_id}/ptz/goto/{preset_id}", site_id)
        await self._client._post(path)
        return True

    async def ptz_patrol_start(
        self,
        camera_id: str,
        slot: int,
        site_id: str | None = None,
    ) -> bool:
        """
        Start PTZ patrol.

        Args:
            camera_id: The camera ID.
            slot: Patrol slot number (0-4).
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).

        Returns:
            True if successful.

        """
        if not 0 <= slot <= 4:
            raise ValueError("Slot must be between 0 and 4")
        path = self._client.build_api_path(f"/cameras/{camera_id}/ptz/patrol/start/{slot}", site_id)
        await self._client._post(path)
        return True

    async def ptz_patrol_stop(
        self,
        camera_id: str,
        site_id: str | None = None,
    ) -> bool:
        """
        Stop active PTZ patrol.

        Args:
            camera_id: The camera ID.
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).

        Returns:
            True if successful.

        """
        path = self._client.build_api_path(f"/cameras/{camera_id}/ptz/patrol/stop", site_id)
        await self._client._post(path)
        return True

    async def create_rtsps_stream(
        self,
        camera_id: str,
        qualities: list[str] | None = None,
        site_id: str | None = None,
    ) -> RTSPSStream:
        """
        Create RTSPS stream for camera.

        Args:
            camera_id: The camera ID.
            qualities: List of stream qualities to enable (e.g., ["high"], ["medium", "low"]).
                      Valid values are typically "high", "medium", "low".
                      Defaults to ["high"] if not specified.
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).

        Returns:
            RTSPS stream configuration.

        Raises:
            UniFiNotFoundError: If the response holds no stream configuration and
                the follow-up ``get_rtsps_stream()`` finds none either.
            UniFiResponseError: If the follow-up response fails validation.

        """
        path = self._client.build_api_path(f"/cameras/{camera_id}/rtsps-stream", site_id)
        body = {"qualities": qualities or ["high"]}
        written = written_record(
            await self._client._post(path, json_data=body), RTSPSStream, id_key=None
        )
        if written is not None:
            return written
        return await self.get_rtsps_stream(camera_id, site_id)

    async def get_rtsps_stream(
        self,
        camera_id: str,
        site_id: str | None = None,
    ) -> RTSPSStream:
        """
        Get RTSPS stream configuration.

        Args:
            camera_id: The camera ID.
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).

        Returns:
            RTSPS stream configuration.

        Raises:
            UniFiNotFoundError: If the response holds no stream configuration.
            UniFiResponseError: If the stream configuration fails validation.

        """
        path = self._client.build_api_path(f"/cameras/{camera_id}/rtsps-stream", site_id)
        return require_record(
            await self._client._get(path),
            RTSPSStream,
            f"RTSPS stream for camera {camera_id}",
            id_key=None,
        )

    async def delete_rtsps_stream(
        self,
        camera_id: str,
        qualities: list[str] | None = None,
        site_id: str | None = None,
    ) -> bool:
        """
        Delete RTSPS stream.

        Args:
            camera_id: The camera ID.
            qualities: List of stream qualities to delete (e.g., ["high"], ["medium", "low"]).
                      Defaults to ["high"] if not specified.
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).

        Returns:
            True if successful.

        """
        path = self._client.build_api_path(f"/cameras/{camera_id}/rtsps-stream", site_id)
        params = {"qualities": qualities or ["high"]}
        await self._client._delete(path, params=params)
        return True

    async def create_talkback_session(
        self,
        camera_id: str,
        site_id: str | None = None,
    ) -> TalkbackSession:
        """
        Create a talkback (two-way audio) session.

        Args:
            camera_id: The camera ID.
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).

        Returns:
            Talkback session configuration with URL and audio settings.

        Raises:
            UniFiResponseError: If the console accepted the request but the response
                holds no valid talkback session.

        """
        path = self._client.build_api_path(f"/cameras/{camera_id}/talkback-session", site_id)
        response = await self._client._post(path)
        return created_record(
            response, TalkbackSession, f"Talkback session for camera {camera_id}", id_key=None
        )

    async def disable_mic_permanently(
        self,
        camera_id: str,
        site_id: str | None = None,
    ) -> Camera:
        """
        Permanently disable camera microphone.

        This action cannot be undone.

        Args:
            camera_id: The camera ID.
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).

        Returns:
            The updated camera with microphone disabled.

        Raises:
            UniFiNotFoundError: If the follow-up ``get()`` finds no camera.
            UniFiResponseError: If the follow-up ``get()`` response fails validation.

        """
        path = self._client.build_api_path(f"/cameras/{camera_id}/disable-mic-permanently", site_id)
        written = written_record(await self._client._post(path), Camera)
        if written is not None:
            return written
        return await self.get(camera_id, site_id)

    async def set_hdr_mode(
        self,
        camera_id: str,
        mode: str,
        site_id: str | None = None,
    ) -> Camera:
        """
        Set camera HDR mode.

        Args:
            camera_id: The camera ID.
            mode: HDR mode (auto, on, off).
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).

        Returns:
            The updated camera.

        """
        if mode not in ("auto", "on", "off"):
            raise ValueError("HDR mode must be 'auto', 'on', or 'off'")
        return await self.update(camera_id, site_id, hdrType=mode)

    async def set_video_mode(
        self,
        camera_id: str,
        mode: str,
        site_id: str | None = None,
    ) -> Camera:
        """
        Set camera video mode.

        Args:
            camera_id: The camera ID.
            mode: Video mode (default, highFps, sport, slowShutter, etc).
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).

        Returns:
            The updated camera.

        """
        return await self.update(camera_id, site_id, videoMode=mode)

    async def set_lcd_message(
        self,
        camera_id: str,
        message_type: LcdMessageType | str,
        *,
        text: str | None = None,
        reset_at: int | datetime | _UnsetType | None = _UNSET,
        site_id: str | None = None,
    ) -> Camera:
        """
        Set a doorbell LCD message on a supported Protect camera.

        Args:
            camera_id: The camera ID.
            message_type: One of ``DO_NOT_DISTURB``, ``LEAVE_PACKAGE_AT_DOOR``,
                ``CUSTOM_MESSAGE``, or ``IMAGE``.
            text: Message text for ``CUSTOM_MESSAGE`` (1-40 chars) or animation
                file ID for ``IMAGE``. Must be omitted for built-in presets.
            reset_at: Expiration control:
                - Omit to let the console apply its default timeout.
                - Pass ``None`` to send JSON ``null`` (display indefinitely).
                - Pass a non-negative integer Unix millisecond timestamp or a
                  timezone-aware ``datetime`` (serialized to Unix milliseconds).
            site_id: The site ID (required for REMOTE connections, ignored for LOCAL).

        Returns:
            The updated camera.

        Raises:
            ValueError: If ``message_type``, ``text``, or ``reset_at`` violates
                the Protect LCD wire contract.

        """
        payload = _build_lcd_message_payload(message_type, text=text, reset_at=reset_at)
        return await self.update(camera_id, site_id, lcdMessage=payload)

    async def set_led_settings(
        self,
        camera_id: str,
        *,
        is_enabled: bool | None = None,
        welcome_led: bool | None = None,
        flood_led: bool | None = None,
        site_id: str | None = None,
    ) -> Camera:
        """
        Update camera LED settings without overwriting omitted sibling flags.

        Args:
            camera_id: The camera ID.
            is_enabled: Optional status LED toggle.
            welcome_led: Optional doorbell welcome LED toggle.
            flood_led: Optional floodlight LED toggle.
            site_id: Optional site ID accepted for compatibility with other Protect
                endpoints; it is currently ignored (remote connections route by
                console ID).

        Returns:
            The updated camera.

        Raises:
            ValueError: If all LED arguments are ``None`` or any value is not a ``bool``.

        """
        payload = _build_led_settings_payload(
            is_enabled=is_enabled,
            welcome_led=welcome_led,
            flood_led=flood_led,
        )
        return await self.update(camera_id, site_id, ledSettings=payload)
