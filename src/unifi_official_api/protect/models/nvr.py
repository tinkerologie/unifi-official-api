"""NVR models for UniFi Protect API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Final

from pydantic import (
    BaseModel,
    Field,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    model_serializer,
)


class StorageInfo(BaseModel):
    """NVR storage information."""

    total_size: int = Field(default=0, alias="totalSize", strict=True)
    used_size: int = Field(default=0, alias="usedSize", strict=True)
    available_size: int = Field(default=0, alias="availableSize", strict=True)
    device_type: str | None = Field(default=None, alias="deviceType")
    healthy: bool | None = Field(default=None, strict=True)

    model_config = {"populate_by_name": True, "extra": "allow"}

    @property
    def usage_percent(self) -> float:
        """Calculate storage usage percentage."""
        if self.total_size == 0:
            return 0.0
        return (self.used_size / self.total_size) * 100


class DoorbellCustomImage(BaseModel):
    """Custom doorbell LCD image entry returned on a Protect NVR."""

    preview: str
    sprite: str

    model_config = {"populate_by_name": True, "extra": "allow"}


class NvrDoorbellSettings(BaseModel):
    """Doorbell LCD defaults and custom assets configured on a Protect NVR."""

    default_message_text: str | None = Field(default=None, alias="defaultMessageText")
    default_message_reset_timeout_ms: int | float | None = Field(
        default=None, alias="defaultMessageResetTimeoutMs"
    )
    custom_messages: list[str] | None = Field(default=None, alias="customMessages")
    custom_images: list[DoorbellCustomImage] | None = Field(default=None, alias="customImages")

    model_config = {"populate_by_name": True, "extra": "allow"}

    @model_serializer(mode="wrap")
    def _serialize_unset(
        self, handler: SerializerFunctionWrapHandler, info: SerializationInfo
    ) -> dict[str, Any]:
        """Keep omitted doorbell settings out of serialized payloads."""
        result: dict[str, Any] = handler(self)
        allowed = set(self.model_fields_set)
        if info.by_alias:
            allowed = {_DOORBELL_SETTINGS_ALIASES.get(name, name) for name in allowed}
        return {field: value for field, value in result.items() if field in allowed}


_DOORBELL_SETTINGS_ALIASES: Final[dict[str, str]] = {
    "default_message_text": "defaultMessageText",
    "default_message_reset_timeout_ms": "defaultMessageResetTimeoutMs",
    "custom_messages": "customMessages",
    "custom_images": "customImages",
}


class NVR(BaseModel):
    """Model representing a UniFi Protect NVR."""

    id: str
    mac: str | None = None
    name: str | None = None
    type: str | None = None
    model: str | None = None
    host_type: str | None = Field(default=None, alias="hostType")
    firmware_version: str | None = Field(default=None, alias="firmwareVersion")
    hardware_revision: str | None = Field(default=None, alias="hardwareRevision")
    uptime: int | None = None
    last_seen: datetime | None = Field(default=None, alias="lastSeen")
    host: str | None = None
    version: str | None = None
    is_connected_to_cloud: bool = Field(default=False, alias="isConnectedToCloud")
    is_setup: bool = Field(default=False, alias="isSetup")
    is_recording_disabled: bool = Field(default=False, alias="isRecordingDisabled")
    is_recording_motion_only: bool = Field(default=False, alias="isRecordingMotionOnly")
    storage_info: StorageInfo | dict[str, Any] | None = Field(default=None, alias="storageInfo")
    timezone: str | None = None
    cpu_load: float | None = Field(default=None, alias="cpuLoad")
    memory_usage: float | None = Field(default=None, alias="memoryUsage")
    camera_count: int = Field(default=0, alias="cameraCount")
    recording_retention_days: int | None = Field(default=None, alias="recordingRetentionDays")
    enable_automatic_backups: bool = Field(default=False, alias="enableAutomaticBackups")
    feature_flags: dict[str, Any] | None = Field(default=None, alias="featureFlags")
    # Alarm Manager state (status, armProfileId, ...). Absent on firmware that
    # predates the Alarm Manager API, which reads as None.
    arm_mode: dict[str, Any] | None = Field(default=None, alias="armMode")
    doorbell_settings: NvrDoorbellSettings | None = Field(default=None, alias="doorbellSettings")

    model_config = {"populate_by_name": True, "extra": "allow"}

    @model_serializer(mode="wrap")
    def _serialize_storage(
        self, handler: SerializerFunctionWrapHandler, info: SerializationInfo
    ) -> dict[str, Any]:
        """Keep omitted StorageInfo defaults and unset doorbellSettings out of dumps."""
        result: dict[str, Any] = handler(self)
        if isinstance(self.storage_info, StorageInfo):
            key = "storageInfo" if info.by_alias else "storage_info"
            if key in result:
                supplied = self.storage_info.model_dump(by_alias=info.by_alias, exclude_unset=True)
                # Keep the handler's filtered values (including nested extras),
                # so include/exclude and exclude_none still apply to callers.
                result[key] = {
                    field: value for field, value in result[key].items() if field in supplied
                }
        if "doorbell_settings" not in self.model_fields_set:
            doorbell_key = "doorbellSettings" if info.by_alias else "doorbell_settings"
            result.pop(doorbell_key, None)
        return result

    @property
    def display_name(self) -> str:
        """Get the display name for the NVR."""
        return self.name or self.mac or self.id

    @property
    def use_external_alarm_manager(self) -> bool | None:
        """Return ``featureFlags.useExternalAlarmManager`` when it is a boolean.

        ``feature_flags`` stays an untyped dictionary so existing callers can
        index, mutate and dump it unchanged. The read-only property returns
        ``None`` when the flag is absent or is not a boolean, as on firmware
        that predates the external alarm manager.
        """
        flags = self.feature_flags
        if not isinstance(flags, dict):
            return None
        value = flags.get("useExternalAlarmManager")
        return value if isinstance(value, bool) else None
