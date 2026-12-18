"""Camera models for UniFi Protect API."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import Any, Final

from pydantic import (
    BaseModel,
    Field,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
)

_LOGGER = logging.getLogger(__name__)


class _TolerantStrEnum(StrEnum):
    """String enum that maps unknown values to ``UNKNOWN`` instead of raising.

    UniFi Protect periodically introduces new camera states, models, and modes
    (for example with the 7.1 release). Without this fallback a single
    unrecognized value would raise a ``ValidationError`` and cause the whole
    camera/list response to fail parsing, silently hiding every device.
    """

    @classmethod
    def _missing_(cls, value: object) -> _TolerantStrEnum:
        _LOGGER.debug("Unknown %s value %r; mapping to UNKNOWN", cls.__name__, value)
        return cls.UNKNOWN  # type: ignore[attr-defined,no-any-return]


class CameraType(_TolerantStrEnum):
    """Types of UniFi cameras."""

    UVC_G3 = "UVC G3"
    UVC_G3_DOME = "UVC G3 Dome"
    UVC_G3_FLEX = "UVC G3 Flex"
    UVC_G3_PRO = "UVC G3 Pro"
    UVC_G3_BULLET = "UVC G3 Bullet"
    UVC_G4_BULLET = "UVC G4 Bullet"
    UVC_G4_PRO = "UVC G4 Pro"
    UVC_G4_DOME = "UVC G4 Dome"
    UVC_G4_DOORBELL = "UVC G4 Doorbell"
    UVC_G4_DOORBELL_PRO = "UVC G4 Doorbell Pro"
    UVC_G4_DOORBELL_PRO_POE = "UVC G4 Doorbell Pro PoE"
    UVC_G4_INSTANT = "UVC G4 Instant"
    UVC_G5_BULLET = "UVC G5 Bullet"
    UVC_G5_DOME = "UVC G5 Dome"
    UVC_G5_FLEX = "UVC G5 Flex"
    UVC_G5_PRO = "UVC G5 Pro"
    UVC_G6_ENTRY = "UVC G6 Entry"
    UVC_G6_PRO_ENTRY = "UVC G6 Pro Entry"
    UVC_AI_360 = "UVC AI 360"
    UVC_AI_BULLET = "UVC AI Bullet"
    UVC_AI_PRO = "UVC AI Pro"
    UNKNOWN = "Unknown"


class CameraState(_TolerantStrEnum):
    """Camera connection states."""

    CONNECTED = "CONNECTED"
    DISCONNECTED = "DISCONNECTED"
    CONNECTING = "CONNECTING"
    ADOPTING = "ADOPTING"
    UPDATING = "UPDATING"
    UNKNOWN = "UNKNOWN"


class RecordingMode(StrEnum):
    """Recording modes for cameras."""

    ALWAYS = "always"
    MOTION = "motion"
    SMART = "smart"
    SCHEDULE = "schedule"
    NEVER = "never"


class VideoMode(StrEnum):
    """Video modes for cameras."""

    DEFAULT = "default"
    HIGH_FPS = "highFps"
    SPORT = "sport"
    SLOW_SHUTTER = "slowShutter"
    # Anti-flicker avoids banding under non-fluorescent-free lighting (7.4.96).
    ANTI_FLICKER = "antiFlicker"
    # LPR (License Plate Recognition) related modes
    LPR_NONE_REFLEX = "lprNoneReflex"
    LPR_SLOW_SHUTTER = "lprSlowShutter"


LCD_MESSAGE_MAX_TEXT_LENGTH: Final = 40


class LcdMessageType(_TolerantStrEnum):
    """Doorbell LCD message types supported by the UniFi Protect API."""

    DO_NOT_DISTURB = "DO_NOT_DISTURB"
    LEAVE_PACKAGE_AT_DOOR = "LEAVE_PACKAGE_AT_DOOR"
    CUSTOM_MESSAGE = "CUSTOM_MESSAGE"
    IMAGE = "IMAGE"
    UNKNOWN = "UNKNOWN"


class LcdMessage(BaseModel):
    """Doorbell LCD message returned on a Protect camera record."""

    type: LcdMessageType
    text: str | None = None
    reset_at: int | None = Field(default=None, alias="resetAt")

    model_config = {"populate_by_name": True, "extra": "allow"}

    @field_validator("reset_at", mode="before")
    @classmethod
    def _reject_bool_reset_at(cls, value: Any) -> Any:
        """Reject boolean values for millisecond Unix timestamps."""
        if isinstance(value, bool):
            raise ValueError("resetAt must be an integer Unix millisecond timestamp or null")
        return value


_LED_SETTINGS_ALIASES: Final[dict[str, str]] = {
    "is_enabled": "isEnabled",
    "welcome_led": "welcomeLed",
    "flood_led": "floodLed",
}


class CameraLedSettings(BaseModel):
    """Camera LED settings returned by Protect."""

    is_enabled: bool | None = Field(default=None, alias="isEnabled", strict=True)
    welcome_led: bool | None = Field(default=None, alias="welcomeLed", strict=True)
    flood_led: bool | None = Field(default=None, alias="floodLed", strict=True)

    model_config = {"populate_by_name": True, "extra": "allow"}

    @model_serializer(mode="wrap")
    def _serialize_unset(
        self, handler: SerializerFunctionWrapHandler, info: SerializationInfo
    ) -> dict[str, Any]:
        """Keep omitted LED flags out of serialized payloads."""
        result: dict[str, Any] = handler(self)
        allowed = set(self.model_fields_set)
        if info.by_alias:
            allowed = {_LED_SETTINGS_ALIASES.get(name, name) for name in allowed}
        return {field: value for field, value in result.items() if field in allowed}


class CameraChannel(BaseModel):
    """Camera video channel configuration."""

    id: int
    name: str | None = None
    enabled: bool = True
    width: int | None = None
    height: int | None = None
    fps: int | None = None
    bitrate: int | None = None
    is_rtsp_enabled: bool = Field(default=False, alias="isRtspEnabled")
    rtsp_url: str | None = Field(default=None, alias="rtspUrl")

    model_config = {"populate_by_name": True, "extra": "allow"}


class Camera(BaseModel):
    """Model representing a UniFi Protect camera."""

    id: str
    mac: str
    name: str | None = None
    type: str | None = None
    model: str | None = None
    state: CameraState = CameraState.UNKNOWN
    host: str | None = None
    connection_host: str | None = Field(default=None, alias="connectionHost")
    firmware_version: str | None = Field(default=None, alias="firmwareVersion")
    hardware_revision: str | None = Field(default=None, alias="hardwareRevision")
    uptime: int | None = None
    last_seen: datetime | None = Field(default=None, alias="lastSeen")
    connected_since: datetime | None = Field(default=None, alias="connectedSince")
    is_connected: bool = Field(default=False, alias="isConnected")
    is_dark: bool = Field(default=False, alias="isDark")
    is_recording: bool = Field(default=False, alias="isRecording")
    is_motion_detected: bool = Field(default=False, alias="isMotionDetected")
    is_smart_detected: bool = Field(default=False, alias="isSmartDetected")
    recording_mode: RecordingMode | str | None = Field(
        default=None, alias="recordingMode", union_mode="left_to_right"
    )
    video_mode: VideoMode | str | None = Field(
        default=None, alias="videoMode", union_mode="left_to_right"
    )
    hdr_mode: bool = Field(default=False, alias="hdrMode")
    mic_volume: int = Field(default=100, alias="micVolume")
    speaker_volume: int = Field(default=100, alias="speakerVolume")
    channels: list[CameraChannel] = Field(default_factory=list)
    feature_flags: dict[str, Any] = Field(default_factory=dict, alias="featureFlags")
    is_ptz: bool = Field(default=False, alias="isPtz")
    has_speaker: bool = Field(default=False, alias="hasSpeaker")
    has_microphone: bool = Field(default=False, alias="hasMicrophone")
    has_led_ir: bool = Field(default=False, alias="hasLedIr")
    has_led_status: bool = Field(default=False, alias="hasLedStatus")
    motion_zones: list[dict[str, Any]] = Field(default_factory=list, alias="motionZones")
    privacy_zones: list[dict[str, Any]] = Field(default_factory=list, alias="privacyZones")
    smart_detect_zones: list[dict[str, Any]] = Field(default_factory=list, alias="smartDetectZones")
    smart_detect_types: list[str] = Field(default_factory=list, alias="smartDetectTypes")
    led_settings: CameraLedSettings | None = Field(default=None, alias="ledSettings")
    lcd_message: LcdMessage | None = Field(default=None, alias="lcdMessage")

    model_config = {"populate_by_name": True, "extra": "allow"}

    @model_serializer(mode="wrap")
    def _serialize_led_settings(
        self, handler: SerializerFunctionWrapHandler, info: SerializationInfo
    ) -> dict[str, Any]:
        """Keep omitted ``ledSettings`` out of serialized payloads."""
        result: dict[str, Any] = handler(self)
        if "led_settings" not in self.model_fields_set:
            key = "ledSettings" if info.by_alias else "led_settings"
            result.pop(key, None)
        return result

    @field_validator("lcd_message", mode="before")
    @classmethod
    def _normalize_empty_lcd_message(cls, value: Any) -> Any:
        """Treat empty or typeless ``lcdMessage`` objects (e.g. ``{}``) as idle ``None``."""
        if isinstance(value, Mapping):
            msg_type = value.get("type")
            if msg_type is None or (isinstance(msg_type, str) and not msg_type.strip()):
                return None
        return value

    @property
    def display_name(self) -> str:
        """Get the display name for the camera."""
        return self.name or self.mac

    def construct_rtsp_url(
        self,
        nvr_host: str,
        port: int = 7441,
        channel: int = 0,
        *,
        use_srtp: bool = True,
    ) -> str:
        """
        Construct an RTSP URL for this camera using the static format.

        WARNING: This constructs a static URL that may not work with all setups.
        The recommended approach is to use `cameras.create_rtsps_stream()` which
        provides dynamic, token-based URLs that are more secure and reliable.

        The integration API does not provide RTSP URLs directly in the camera
        response. This helper constructs a URL based on the standard UniFi
        Protect static format (camera_id + channel index).

        Args:
            nvr_host: The NVR/Protect device IP or hostname.
            port: RTSPS port (default 7441 for RTSPS).
            channel: Video channel index (0 for high quality, 1 for medium, 2 for low).
            use_srtp: Whether to use SRTP encryption (default True for secure streams).

        Returns:
            Constructed RTSPS URL string.

        Example:
            # Preferred method - dynamic URL
            stream = await client.cameras.create_rtsps_stream(camera.id)
            url = stream.high  # e.g., rtsps://192.168.1.1:7441/abc123?enableSrtp

            # Alternative - static URL construction
            url = camera.construct_rtsp_url('192.168.1.1')

        """
        scheme = "rtsps" if use_srtp else "rtsp"
        srtp_param = "?enableSrtp" if use_srtp else ""
        return f"{scheme}://{nvr_host}:{port}/{self.id}_{channel}{srtp_param}"
