"""Tests for UniFi Protect models."""

from __future__ import annotations

import json
from collections import UserDict
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from unifi_official_api.protect import (
    NVR,
    Camera,
    CameraLedSettings,
    CameraState,
    Chime,
    DoorbellCustomImage,
    Event,
    EventType,
    ExternalArmProfile,
    ExternalArmProfileState,
    LcdMessage,
    LcdMessageType,
    Light,
    LightMode,
    LiveView,
    NvrDoorbellSettings,
    RecordingMode,
    Sensor,
)


class TestCameraModel:
    """Tests for Camera model."""

    def test_create_camera(self) -> None:
        """Test creating a camera from dict."""
        data = {
            "id": "cam-123",
            "mac": "11:22:33:44:55:66",
            "name": "Front Door",
            "state": "CONNECTED",
            "isConnected": True,
            "isRecording": True,
            "recordingMode": "always",
        }
        camera = Camera.model_validate(data)
        assert camera.id == "cam-123"
        assert camera.name == "Front Door"
        assert camera.state == CameraState.CONNECTED
        assert camera.is_connected is True
        assert camera.is_recording is True
        assert camera.recording_mode == RecordingMode.ALWAYS

    def test_camera_display_name(self) -> None:
        """Test camera display_name property."""
        camera = Camera.model_validate(
            {
                "id": "1",
                "mac": "11:22:33:44:55:66",
                "name": "Backyard",
            }
        )
        assert camera.display_name == "Backyard"

        camera = Camera.model_validate(
            {
                "id": "2",
                "mac": "11:22:33:44:55:66",
            }
        )
        assert camera.display_name == "11:22:33:44:55:66"
        assert camera.lcd_message is None

    def test_camera_lcd_message_variants_and_unknown_type(self) -> None:
        """Camera parses all LcdMessage variants, omitted idle state, and unknown types."""
        timed = Camera.model_validate(
            {
                "id": "doorbell-1",
                "mac": "11:22:33:44:55:66",
                "type": "UVC G6 Pro Entry",
                "lcdMessage": {
                    "type": "CUSTOM_MESSAGE",
                    "text": "Hello",
                    "resetAt": 1797239714442,
                    "futureField": "kept",
                },
            }
        )
        assert timed.lcd_message is not None
        assert timed.lcd_message.type == LcdMessageType.CUSTOM_MESSAGE
        assert timed.lcd_message.text == "Hello"
        assert timed.lcd_message.reset_at == 1797239714442
        assert timed.lcd_message.model_extra == {"futureField": "kept"}

        persistent = Camera.model_validate(
            {
                "id": "doorbell-1",
                "mac": "11:22:33:44:55:66",
                "lcdMessage": {
                    "type": "DO_NOT_DISTURB",
                    "text": "DO NOT DISTURB",
                    "resetAt": None,
                },
            }
        )
        assert persistent.lcd_message is not None
        assert persistent.lcd_message.type == LcdMessageType.DO_NOT_DISTURB
        assert persistent.lcd_message.text == "DO NOT DISTURB"
        assert persistent.lcd_message.reset_at is None

        unknown_msg = LcdMessage.model_validate({"type": "FUTURE_MODE", "text": "Hi"})
        assert unknown_msg.type == LcdMessageType.UNKNOWN

        with pytest.raises(ValidationError):
            LcdMessage.model_validate({"type": "DO_NOT_DISTURB", "resetAt": True})

    @pytest.mark.parametrize("raw_lcd", [{}, {"type": None}, {"type": "   "}])
    def test_camera_empty_or_typeless_lcd_message_normalizes_to_none(
        self, raw_lcd: dict[str, Any]
    ) -> None:
        """Non-doorbell or idle cameras returning empty/typeless lcdMessage parse as None."""
        camera = Camera.model_validate(
            {
                "id": "cam-bullet-1",
                "mac": "11:22:33:44:55:66",
                "lcdMessage": raw_lcd,
            }
        )
        assert camera.lcd_message is None

    def test_camera_led_settings_all_keys_and_serialization(self) -> None:
        """Camera parses all ledSettings flags and preserves them cleanly in model_dump."""
        camera = Camera.model_validate(
            {
                "id": "doorbell-1",
                "mac": "11:22:33:44:55:66",
                "ledSettings": {
                    "isEnabled": True,
                    "welcomeLed": False,
                    "floodLed": True,
                    "futureLed": False,
                },
            }
        )
        assert isinstance(camera.led_settings, CameraLedSettings)
        assert camera.led_settings.is_enabled is True
        assert camera.led_settings.welcome_led is False
        assert camera.led_settings.flood_led is True
        assert camera.led_settings.model_extra == {"futureLed": False}

        assert camera.model_dump(by_alias=True)["ledSettings"] == {
            "isEnabled": True,
            "welcomeLed": False,
            "floodLed": True,
            "futureLed": False,
        }
        assert camera.model_dump()["led_settings"] == {
            "is_enabled": True,
            "welcome_led": False,
            "flood_led": True,
            "futureLed": False,
        }

    def test_camera_led_settings_partial_explicit_false_and_omitted(self) -> None:
        """Partial ledSettings preserves explicit False and never injects unset keys."""
        omitted = Camera.model_validate({"id": "cam-1", "mac": "11:22:33:44:55:66"})
        assert omitted.led_settings is None
        assert "ledSettings" not in omitted.model_dump(by_alias=True)

        partial = Camera.model_validate(
            {
                "id": "cam-2",
                "mac": "11:22:33:44:55:66",
                "ledSettings": {"welcomeLed": False},
            }
        )
        assert partial.led_settings is not None
        assert partial.led_settings.is_enabled is None
        assert partial.led_settings.welcome_led is False
        assert partial.led_settings.flood_led is None
        assert partial.model_dump(by_alias=True)["ledSettings"] == {"welcomeLed": False}
        assert partial.model_dump()["led_settings"] == {"welcome_led": False}
        assert partial.led_settings.model_dump(by_alias=True) == {"welcomeLed": False}
        assert partial.led_settings.model_dump() == {"welcome_led": False}

        empty_obj = Camera.model_validate(
            {
                "id": "cam-3",
                "mac": "11:22:33:44:55:66",
                "ledSettings": {},
            }
        )
        assert empty_obj.led_settings is not None
        assert empty_obj.led_settings.is_enabled is None
        assert empty_obj.model_dump(by_alias=True)["ledSettings"] == {}

        explicit_null = CameraLedSettings.model_validate({"floodLed": None})
        assert explicit_null.model_dump(by_alias=True) == {"floodLed": None}
        assert explicit_null.model_dump(by_alias=True, exclude_none=True) == {}

    def test_camera_led_settings_dump_preserves_presence_and_downstream_access(self) -> None:
        """Omitted ledSettings is not emitted; explicit null and partial objects round-trip."""
        omitted = Camera.model_validate({"id": "cam-1", "mac": "11:22:33:44:55:66"})
        assert "led_settings" not in omitted.model_dump()
        omitted_alias = omitted.model_dump(by_alias=True)
        assert "ledSettings" not in omitted_alias
        assert "led_settings" not in json.loads(omitted.model_dump_json())
        assert "ledSettings" not in json.loads(omitted.model_dump_json(by_alias=True))
        # Regression: ha-unifi-insights switch.py reads ledSettings with {} fallback.
        assert omitted_alias.get("ledSettings", {}).get("isEnabled", True) is True

        partial = Camera.model_validate(
            {
                "id": "cam-2",
                "mac": "11:22:33:44:55:66",
                "ledSettings": {"welcomeLed": False},
            }
        )
        partial_alias = partial.model_dump(by_alias=True)
        assert partial_alias["ledSettings"] == {"welcomeLed": False}
        assert partial_alias.get("ledSettings", {}).get("isEnabled", True) is True
        assert partial_alias.get("ledSettings", {}).get("welcomeLed", True) is False

        explicit_null_cam = Camera.model_validate(
            {
                "id": "cam-null",
                "mac": "11:22:33:44:55:66",
                "ledSettings": None,
            }
        )
        assert explicit_null_cam.led_settings is None
        assert explicit_null_cam.model_dump()["led_settings"] is None
        assert explicit_null_cam.model_dump(by_alias=True)["ledSettings"] is None
        assert json.loads(explicit_null_cam.model_dump_json(by_alias=True))["ledSettings"] is None
        assert "ledSettings" not in explicit_null_cam.model_dump(by_alias=True, exclude_none=True)

        nested_null_cam = Camera.model_validate(
            {
                "id": "cam-nested-null",
                "mac": "11:22:33:44:55:66",
                "ledSettings": {"floodLed": None},
            }
        )
        assert nested_null_cam.model_dump(by_alias=True)["ledSettings"] == {"floodLed": None}
        assert nested_null_cam.model_dump(by_alias=True, exclude_none=True)["ledSettings"] == {}

    @pytest.mark.parametrize(
        ("field_name", "bad_value"),
        [
            ("isEnabled", 1),
            ("isEnabled", 0),
            ("isEnabled", "true"),
            ("welcomeLed", "false"),
            ("welcomeLed", 1),
            ("floodLed", 0),
            ("floodLed", "yes"),
        ],
    )
    def test_camera_led_settings_strict_rejects_non_booleans(
        self, field_name: str, bad_value: Any
    ) -> None:
        """CameraLedSettings rejects truthy/falsy ints and strings without coercion."""
        with pytest.raises(ValidationError):
            CameraLedSettings.model_validate({field_name: bad_value})


class TestSensorModel:
    """Tests for Sensor model."""

    def test_create_sensor(self) -> None:
        """Test creating a sensor from dict."""
        data = {
            "id": "sensor-123",
            "mac": "AA:BB:CC:DD:EE:FF",
            "name": "Door Sensor",
            "type": "door",
            "isConnected": True,
            "isOpened": False,
            "batteryLevel": 85,
            "batteryStatus": {"percentage": 85, "isLow": False},
        }
        sensor = Sensor.model_validate(data)
        assert sensor.id == "sensor-123"
        assert sensor.name == "Door Sensor"
        assert sensor.is_opened is False
        assert sensor.battery_level == 85
        assert sensor.battery_status is not None
        assert sensor.battery_status.percentage == 85
        assert sensor.battery_status.is_low is False

    @pytest.mark.parametrize(
        ("payload_key", "value"),
        [
            ("isMountedIncorrectly", True),
            ("isMountedIncorrectly", False),
            ("isMountedIncorrectly", None),
            ("is_mounted_incorrectly", True),
            ("is_mounted_incorrectly", None),
            ("is_mounted_incorrectly", "omitted"),
        ],
    )
    def test_is_mounted_incorrectly(self, payload_key: str, value: bool | str | None) -> None:
        """The orientation flag reads through its alias or Python name."""
        base = {"id": "sensor-123", "mac": "AA:BB:CC:DD:EE:FF"}
        if value == "omitted":
            sensor = Sensor.model_validate(base)
            assert sensor.is_mounted_incorrectly is None
            return
        sensor = Sensor.model_validate({**base, payload_key: value})
        assert sensor.is_mounted_incorrectly is value
        assert "isMountedIncorrectly" in sensor.model_dump(by_alias=True)
        assert "is_mounted_incorrectly" in sensor.model_dump()


class TestLightModel:
    """Tests for Light model."""

    def test_create_light(self) -> None:
        """Test creating a light from dict."""
        data = {
            "id": "light-123",
            "mac": "AA:BB:CC:DD:EE:FF",
            "name": "Floodlight",
            "isConnected": True,
            "isLightOn": True,
            "lightMode": "motion",
            "brightness": 100,
        }
        light = Light.model_validate(data)
        assert light.id == "light-123"
        assert light.name == "Floodlight"
        assert light.is_light_on is True
        assert light.light_mode == LightMode.MOTION
        assert light.brightness == 100


class TestChimeModel:
    """Tests for Chime model."""

    def test_create_chime(self) -> None:
        """Test creating a chime from dict."""
        data = {
            "id": "chime-123",
            "mac": "AA:BB:CC:DD:EE:FF",
            "name": "Doorbell Chime",
            "isConnected": True,
            "volume": 80,
        }
        chime = Chime.model_validate(data)
        assert chime.id == "chime-123"
        assert chime.name == "Doorbell Chime"
        assert chime.volume == 80


class TestNVRModel:
    """Tests for NVR model."""

    def test_create_nvr(self) -> None:
        """Test creating an NVR from dict."""
        data = {
            "id": "nvr-123",
            "mac": "AA:BB:CC:DD:EE:FF",
            "name": "UniFi NVR",
            "version": "2.9.20",
            "isConnectedToCloud": True,
            "cameraCount": 8,
            "recordingRetentionDays": 30,
        }
        nvr = NVR.model_validate(data)
        assert nvr.id == "nvr-123"
        assert nvr.version == "2.9.20"
        assert nvr.camera_count == 8
        assert nvr.recording_retention_days == 30

    @pytest.mark.parametrize(
        ("feature_flags", "expected"),
        [
            ({"useExternalAlarmManager": True}, True),
            ({"useExternalAlarmManager": False}, False),
            ({}, None),
            ({"useExternalAlarmManager": "yes"}, None),
            ({"useExternalAlarmManager": 1}, None),
            (None, None),
        ],
    )
    def test_use_external_alarm_manager_reads_only_booleans(
        self, feature_flags: dict[str, Any] | None, expected: bool | None
    ) -> None:
        """The property returns the flag only when it is a real boolean."""
        nvr = NVR.model_validate({"id": "nvr-123", "featureFlags": feature_flags})
        assert nvr.use_external_alarm_manager is expected

    def test_use_external_alarm_manager_keeps_dictionary_access(self) -> None:
        """The flag stays readable through the unchanged ``feature_flags`` dict."""
        flags = {"useExternalAlarmManager": True, "futureFlag": 7}
        nvr = NVR.model_validate({"id": "nvr-123", "featureFlags": flags})

        assert nvr.feature_flags is not None
        assert nvr.feature_flags["useExternalAlarmManager"] is True
        assert nvr.feature_flags["futureFlag"] == 7
        assert nvr.model_dump(by_alias=True)["featureFlags"] == flags

    def test_nvr_doorbell_settings_populated_and_ordered(self) -> None:
        """NVR parses doorbellSettings while preserving message/image order and extras."""
        nvr = NVR.model_validate(
            {
                "id": "nvr-123",
                "doorbellSettings": {
                    "defaultMessageText": "WELCOME",
                    "defaultMessageResetTimeoutMs": 60000,
                    "customMessages": ["Second", "First", "Third"],
                    "customImages": [
                        {
                            "preview": "img-b.gif",
                            "sprite": "img-b.png",
                            "futureImgProp": 1,
                        },
                        {
                            "preview": "img-a.gif",
                            "sprite": "img-a.png",
                        },
                    ],
                    "futureDoorbellProp": "kept",
                },
            }
        )
        assert isinstance(nvr.doorbell_settings, NvrDoorbellSettings)
        assert nvr.doorbell_settings.default_message_text == "WELCOME"
        assert nvr.doorbell_settings.default_message_reset_timeout_ms == 60000
        assert nvr.doorbell_settings.custom_messages == ["Second", "First", "Third"]
        assert nvr.doorbell_settings.custom_images is not None
        assert len(nvr.doorbell_settings.custom_images) == 2
        assert isinstance(nvr.doorbell_settings.custom_images[0], DoorbellCustomImage)
        assert nvr.doorbell_settings.custom_images[0].preview == "img-b.gif"
        assert nvr.doorbell_settings.custom_images[0].sprite == "img-b.png"
        assert nvr.doorbell_settings.custom_images[0].model_extra == {"futureImgProp": 1}
        assert nvr.doorbell_settings.custom_images[1].preview == "img-a.gif"
        assert nvr.doorbell_settings.custom_images[1].sprite == "img-a.png"
        assert nvr.doorbell_settings.model_extra == {"futureDoorbellProp": "kept"}

    def test_nvr_doorbell_settings_empty_lists_vs_omitted(self) -> None:
        """Explicit empty lists stay [] while omitted fields and older NVRs stay None."""
        nvr_omitted = NVR.model_validate({"id": "nvr-old"})
        assert nvr_omitted.doorbell_settings is None

        nvr_partial = NVR.model_validate(
            {
                "id": "nvr-partial",
                "doorbellSettings": {
                    "defaultMessageResetTimeoutMs": 45000.5,
                },
            }
        )
        assert nvr_partial.doorbell_settings is not None
        assert nvr_partial.doorbell_settings.default_message_text is None
        assert nvr_partial.doorbell_settings.default_message_reset_timeout_ms == 45000.5
        assert nvr_partial.doorbell_settings.custom_messages is None
        assert nvr_partial.doorbell_settings.custom_images is None
        assert nvr_partial.model_dump(by_alias=True)["doorbellSettings"] == {
            "defaultMessageResetTimeoutMs": 45000.5
        }

        nvr_empty_lists = NVR.model_validate(
            {
                "id": "nvr-empty",
                "doorbellSettings": {
                    "customMessages": [],
                    "customImages": [],
                },
            }
        )
        assert nvr_empty_lists.doorbell_settings is not None
        assert nvr_empty_lists.doorbell_settings.custom_messages == []
        assert nvr_empty_lists.doorbell_settings.custom_images == []

    def test_nvr_doorbell_settings_dump_preserves_presence(self) -> None:
        """NVR and NvrDoorbellSettings dumps keep exact field presence and explicit nulls."""
        nvr_omitted = NVR.model_validate({"id": "nvr-old"})
        assert "doorbell_settings" not in nvr_omitted.model_dump()
        assert "doorbellSettings" not in nvr_omitted.model_dump(by_alias=True)
        assert "doorbell_settings" not in json.loads(nvr_omitted.model_dump_json())
        assert "doorbellSettings" not in json.loads(nvr_omitted.model_dump_json(by_alias=True))

        nvr_partial = NVR.model_validate(
            {
                "id": "nvr-partial",
                "doorbellSettings": {"customMessages": []},
            }
        )
        assert nvr_partial.model_dump(by_alias=True)["doorbellSettings"] == {"customMessages": []}
        assert nvr_partial.model_dump()["doorbell_settings"] == {"custom_messages": []}
        assert json.loads(nvr_partial.model_dump_json(by_alias=True))["doorbellSettings"] == {
            "customMessages": []
        }

        direct_partial = NvrDoorbellSettings.model_validate({"customMessages": []})
        assert direct_partial.model_dump(by_alias=True) == {"customMessages": []}
        assert direct_partial.model_dump() == {"custom_messages": []}

        nvr_images = NVR.model_validate(
            {
                "id": "nvr-img",
                "doorbellSettings": {
                    "customImages": [
                        {"preview": "img-a.gif", "sprite": "img-a.png", "extraTag": 1},
                    ],
                    "futureProp": "kept",
                },
            }
        )
        assert nvr_images.model_dump(by_alias=True)["doorbellSettings"] == {
            "customImages": [{"preview": "img-a.gif", "sprite": "img-a.png", "extraTag": 1}],
            "futureProp": "kept",
        }
        assert DoorbellCustomImage.model_validate(
            {"preview": "p.gif", "sprite": "s.png"}
        ).model_dump(by_alias=True) == {"preview": "p.gif", "sprite": "s.png"}

        nvr_null = NVR.model_validate({"id": "nvr-null", "doorbellSettings": None})
        assert nvr_null.doorbell_settings is None
        assert nvr_null.model_dump()["doorbell_settings"] is None
        assert nvr_null.model_dump(by_alias=True)["doorbellSettings"] is None
        assert json.loads(nvr_null.model_dump_json(by_alias=True))["doorbellSettings"] is None
        assert "doorbellSettings" not in nvr_null.model_dump(by_alias=True, exclude_none=True)

        nvr_nested_null = NVR.model_validate(
            {
                "id": "nvr-nested-null",
                "doorbellSettings": {"defaultMessageText": None},
            }
        )
        assert nvr_nested_null.model_dump(by_alias=True)["doorbellSettings"] == {
            "defaultMessageText": None
        }
        assert (
            nvr_nested_null.model_dump(by_alias=True, exclude_none=True)["doorbellSettings"] == {}
        )


class TestLiveViewModel:
    """Tests for LiveView model."""

    def test_create_liveview(self) -> None:
        """Test creating a live view from dict."""
        data = {
            "id": "lv-123",
            "name": "Main View",
            "layout": 4,
            "isDefault": True,
            "slots": [
                {"cameraId": "cam-1"},
                {"cameraId": "cam-2"},
            ],
        }
        liveview = LiveView.model_validate(data)
        assert liveview.id == "lv-123"
        assert liveview.name == "Main View"
        assert liveview.layout == 4
        assert len(liveview.slots) == 2


class TestEventModel:
    """Tests for Event model."""

    def test_create_event(self) -> None:
        """Test creating an event from dict."""
        data = {
            "id": "event-123",
            "type": "motion",
            "cameraId": "cam-123",
            "smartDetectTypes": ["person"],
        }
        event = Event.model_validate(data)
        assert event.id == "event-123"
        assert event.type == EventType.MOTION
        assert event.camera_id == "cam-123"
        assert "person" in event.smart_detect_types

    def test_event_duration(self) -> None:
        """Test event duration calculation."""
        event = Event.model_validate(
            {
                "id": "event-123",
                "type": "motion",
                "start": datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC),
                "end": datetime(2024, 1, 1, 12, 0, 30, tzinfo=UTC),
            }
        )
        assert event.duration == 30.0

    def test_event_duration_no_end(self) -> None:
        """Test event duration when no end time."""
        event = Event.model_validate(
            {
                "id": "event-123",
                "type": "motion",
                "start": datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC),
            }
        )
        assert event.duration is None


_PIN_MARKER = "915273"


def _texts(profile: ExternalArmProfile) -> list[str]:
    """Return every profile representation that can reach a caller or a log."""
    return [repr(profile), str(profile), str(profile.model_dump()), profile.model_dump_json()]


def _error_texts(exc: BaseException) -> list[str]:
    """Return the text and error payloads of every exception in the chain."""
    texts: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        texts.extend((str(current), repr(current)))
        errors = getattr(current, "errors", None)
        if callable(errors):
            texts.append(repr(errors()))
        current = current.__cause__ or current.__context__
    return texts


def _assert_no_pin(*texts: str) -> None:
    for text in texts:
        assert _PIN_MARKER not in text


_FULL_PROFILE: dict[str, Any] = {
    "id": "profile-1",
    "title": "Home",
    "state": "armed",
    "state_set_at": "2026-11-01T00:00:00.000Z",
    "state_promotion_due_at": "2026-11-01T00:00:30.000Z",
    "created_at": "2026-10-01T00:00:00.000Z",
    "created_by": "user-1",
    "updated_at": "2026-11-01T00:00:00.000Z",
    "updated_by": "user-2",
    "activation_delay": 30,
    "deactivation_delay": 15.5,
    "active_breach_id": 12,
    "alarm_ids": ["alarm-1", "alarm-2"],
    "has_pin": True,
    "arms_without_pin": False,
    "skips_pin_lockout": True,
    "schedule": {"mon": {"type": "all_day"}},
}


class TestExternalArmProfileModel:
    """Tests for the external alarm manager arm profile model."""

    def test_full_payload(self) -> None:
        """Every documented snake_case field parses."""
        profile = ExternalArmProfile.model_validate(_FULL_PROFILE)

        assert profile.id == "profile-1"
        assert profile.title == "Home"
        assert profile.state is ExternalArmProfileState.ARMED
        assert profile.state_set_at == "2026-11-01T00:00:00.000Z"
        assert profile.state_promotion_due_at == "2026-11-01T00:00:30.000Z"
        assert profile.activation_delay == 30
        assert profile.deactivation_delay == 15.5
        assert profile.active_breach_id == 12
        assert profile.alarm_ids == ["alarm-1", "alarm-2"]
        assert profile.has_pin is True
        assert profile.schedule == {"mon": {"type": "all_day"}}
        assert profile.arms_without_pin is False
        assert profile.skips_pin_lockout is True
        assert profile.model_dump(by_alias=True) == _FULL_PROFILE

    def test_minimal_payload(self) -> None:
        """Only ``id`` is required, as for the other arm profile models."""
        profile = ExternalArmProfile.model_validate({"id": "profile-1"})

        assert profile.id == "profile-1"
        assert profile.state is None
        assert profile.model_dump(exclude_none=True) == {"id": "profile-1"}

    def test_unknown_state_and_extras_follow_forward_compatibility(self) -> None:
        """A newer state stays a plain string and unknown extras are kept."""
        profile = ExternalArmProfile.model_validate(
            {"id": "profile-1", "state": "futureState", "futureField": {"a": 1}}
        )

        assert type(profile.state) is str
        assert profile.state == "futureState"
        assert profile.model_extra == {"futureField": {"a": 1}}

    @pytest.mark.parametrize(
        "pin_payload",
        [
            {"pin_code": _PIN_MARKER},
            {"pinCode": _PIN_MARKER},
            {"PIN": _PIN_MARKER},
            {"pin_codes": [_PIN_MARKER]},
            {"schedule": {"mon": {"pin": _PIN_MARKER}}},
            {"extra": [{"pin_code": _PIN_MARKER}, {"pinCode": _PIN_MARKER}]},
            {"extra": UserDict({"pinCode": _PIN_MARKER, "futureField": True})},
            {"tuple_extra": ({"pin_code": _PIN_MARKER}, {"PIN": _PIN_MARKER})},
            {"pin_code": _PIN_MARKER, "pinCode": _PIN_MARKER, "pin": _PIN_MARKER},
        ],
    )
    def test_pin_keys_never_reach_the_model(self, pin_payload: dict[str, Any]) -> None:
        """No PIN spelling survives into any representation or dump."""
        profile = ExternalArmProfile.model_validate(
            {"id": "profile-1", "has_pin": True, **pin_payload}
        )

        rendered = (repr(profile), str(profile.model_dump()), profile.model_dump_json())
        for text in rendered:
            assert _PIN_MARKER not in text
        assert profile.has_pin is True

    def test_container_values_are_stripped_and_preserved(self) -> None:
        """Tuples, sets and frozensets keep their type while PIN keys go."""
        profile = ExternalArmProfile.model_validate(
            {
                "id": "profile-1",
                "tuple_extra": ({"pin_codes": _PIN_MARKER},),
                "set_extra": {1, 2},
                "frozenset_extra": frozenset({3}),
            }
        )

        assert profile.model_extra == {
            "tuple_extra": ({},),
            "set_extra": {1, 2},
            "frozenset_extra": frozenset({3}),
        }
        assert _PIN_MARKER not in repr(profile) + profile.model_dump_json()

    def test_model_copy_drops_pin_spellings(self) -> None:
        """Copy updates cannot put a PIN on the copied profile."""
        profile = ExternalArmProfile.model_validate({"id": "profile-1", "has_pin": True})

        copied = profile.model_copy(
            update={
                "pin_code": _PIN_MARKER,
                "PIN": _PIN_MARKER,
                "extra": [{"pin": _PIN_MARKER}, {"pinCode": _PIN_MARKER}],
                "tuple_extra": ({"pin_codes": _PIN_MARKER},),
            }
        )

        assert copied.model_extra == {"extra": [{}, {}], "tuple_extra": ({},)}
        assert copied.has_pin is True
        _assert_no_pin(*_texts(copied))

    def test_model_copy_without_update_keeps_the_profile(self) -> None:
        """A plain copy keeps every value."""
        profile = ExternalArmProfile.model_validate(_FULL_PROFILE)

        assert profile.model_copy() == profile

    def test_assignment_drops_pin_spellings(self) -> None:
        """Attribute assignment cannot put a PIN on the profile either."""
        profile = ExternalArmProfile.model_validate({"id": "profile-1"})

        profile.pin_code = _PIN_MARKER
        profile.pinCode = _PIN_MARKER
        profile.extra = [{"pin": _PIN_MARKER}]
        profile.schedule = {"mon": {"pin": _PIN_MARKER}}

        assert profile.model_extra == {"extra": [{}]}
        assert profile.schedule == {"mon": {}}
        _assert_no_pin(*_texts(profile))

    def test_representations_hide_a_pin_injected_into_the_extra_store(self) -> None:
        """A key written past the mutators still never reaches repr or a dump."""
        profile = ExternalArmProfile.model_validate({"id": "profile-1"})
        assert profile.__pydantic_extra__ is not None
        profile.__pydantic_extra__["pin_code"] = _PIN_MARKER
        profile.__pydantic_extra__["extra"] = [{"pinCode": _PIN_MARKER}]

        _assert_no_pin(*_texts(profile))

    def test_validation_errors_quote_no_input(self) -> None:
        """A rejected non-mapping input is not echoed in the error."""
        with pytest.raises(ValidationError) as caught:
            ExternalArmProfile.model_validate(_PIN_MARKER)

        _assert_no_pin(*_error_texts(caught.value))
        assert caught.value.__cause__ is None
        assert caught.value.__context__ is None

    def test_malformed_json_error_quotes_no_input(self) -> None:
        """An unparsable body is not echoed in the error."""
        with pytest.raises(ValidationError) as caught:
            ExternalArmProfile.model_validate_json(f'{{"pin_code":"{_PIN_MARKER}",')

        _assert_no_pin(*_error_texts(caught.value))
        assert caught.value.__cause__ is None
        assert caught.value.__context__ is None

    def test_valid_json_parses_and_drops_the_pin(self) -> None:
        """A valid JSON body parses like a dict and the PIN never reaches the model."""
        body = json.dumps({**_FULL_PROFILE, "pin_code": _PIN_MARKER})

        profile = ExternalArmProfile.model_validate_json(body)

        assert profile == ExternalArmProfile.model_validate(_FULL_PROFILE)
        assert profile.model_dump(by_alias=True) == _FULL_PROFILE
        assert profile.model_extra == {}
        _assert_no_pin(repr(profile), str(profile), profile.model_dump_json())

    def test_wrong_type_pin_error_quotes_no_input(self) -> None:
        """A field error keeps its location but drops every input value."""
        with pytest.raises(ValidationError) as caught:
            ExternalArmProfile.model_validate_json(f'{{"id": 123, "pin_code": "{_PIN_MARKER}"}}')

        _assert_no_pin(*_error_texts(caught.value))
        assert caught.value.errors()[0]["loc"] == ("id",)
        assert caught.value.__cause__ is None
        assert caught.value.__context__ is None
