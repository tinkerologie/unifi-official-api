"""Tests for UniFi Protect endpoint methods."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from aioresponses import aioresponses
from yarl import URL

from unifi_official_api import ApiKeyAuth, ConnectionType
from unifi_official_api.exceptions import UniFiResponseError, UniFiUnsupportedError
from unifi_official_api.protect import UniFiProtectClient
from unifi_official_api.protect.models import LcdMessageType, LightMode, RecordingMode


class TestCamerasEndpoint:
    """Tests for cameras endpoint methods."""

    async def test_cameras_update(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
        sample_camera: dict[str, Any],
    ) -> None:
        """Test updating a camera."""
        camera_id = sample_camera["id"]
        mock_aioresponse.patch(
            f"https://192.168.1.1/proxy/protect/integration/v1/cameras/{camera_id}",
            payload={"data": {**sample_camera, "name": "Updated Name"}},
        )

        camera = await protect_client.cameras.update(camera_id, name="Updated Name")
        assert camera.name == "Updated Name"

    async def test_cameras_set_recording_mode(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
        sample_camera: dict[str, Any],
    ) -> None:
        """Test setting camera recording mode."""
        camera_id = sample_camera["id"]
        mock_aioresponse.patch(
            f"https://192.168.1.1/proxy/protect/integration/v1/cameras/{camera_id}",
            payload={"data": {**sample_camera, "recordingMode": "motion"}},
        )

        camera = await protect_client.cameras.set_recording_mode(camera_id, RecordingMode.MOTION)
        assert camera is not None

    async def test_cameras_get_snapshot(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
        sample_camera: dict[str, Any],
    ) -> None:
        """Test getting camera snapshot."""
        camera_id = sample_camera["id"]
        mock_aioresponse.get(
            f"https://192.168.1.1/proxy/protect/integration/v1/cameras/{camera_id}/snapshot",
            body=b"fake_image_data",
        )

        snapshot = await protect_client.cameras.get_snapshot(camera_id)
        assert snapshot == b"fake_image_data"

    async def test_cameras_set_lcd_message_omitted_reset_at(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
        sample_camera: dict[str, Any],
    ) -> None:
        """Omitting reset_at omits resetAt from the PATCH payload."""
        camera_id = sample_camera["id"]
        url = f"https://192.168.1.1/proxy/protect/integration/v1/cameras/{camera_id}"
        mock_aioresponse.patch(
            url,
            payload={
                **sample_camera,
                "lcdMessage": {
                    "type": "DO_NOT_DISTURB",
                    "text": "DO NOT DISTURB",
                    "resetAt": 1797239714442,
                },
            },
        )

        camera = await protect_client.cameras.set_lcd_message(
            camera_id,
            LcdMessageType.DO_NOT_DISTURB,
        )
        assert camera.lcd_message is not None
        assert camera.lcd_message.type == LcdMessageType.DO_NOT_DISTURB
        assert camera.lcd_message.reset_at == 1797239714442
        sent = mock_aioresponse.requests[("PATCH", URL(url))][0]
        assert sent.kwargs["json"] == {"lcdMessage": {"type": "DO_NOT_DISTURB"}}
        assert "resetAt" not in sent.kwargs["json"]["lcdMessage"]

    async def test_cameras_set_lcd_message_explicit_null_and_timed_datetime(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
        sample_camera: dict[str, Any],
    ) -> None:
        """Explicit None sends JSON null; aware datetime serializes to Unix milliseconds."""
        camera_id = sample_camera["id"]
        url = f"https://192.168.1.1/proxy/protect/integration/v1/cameras/{camera_id}"
        mock_aioresponse.patch(
            url,
            payload={
                **sample_camera,
                "lcdMessage": {"type": "LEAVE_PACKAGE_AT_DOOR", "resetAt": None},
            },
        )
        camera_forever = await protect_client.cameras.set_lcd_message(
            camera_id,
            "LEAVE_PACKAGE_AT_DOOR",
            reset_at=None,
        )
        assert camera_forever.lcd_message is not None
        assert camera_forever.lcd_message.type == LcdMessageType.LEAVE_PACKAGE_AT_DOOR
        assert camera_forever.lcd_message.reset_at is None

        deadline = datetime(2026, 12, 14, 9, 15, 14, 442000, tzinfo=UTC)
        expected_ms = int(deadline.timestamp() * 1000)
        mock_aioresponse.patch(
            url,
            payload={
                **sample_camera,
                "lcdMessage": {
                    "type": "CUSTOM_MESSAGE",
                    "text": "Line 1\nLine 2",
                    "resetAt": expected_ms,
                },
            },
        )
        camera_timed = await protect_client.cameras.set_lcd_message(
            camera_id,
            LcdMessageType.CUSTOM_MESSAGE,
            text="Line 1\nLine 2",
            reset_at=deadline,
        )
        assert camera_timed.lcd_message is not None
        assert camera_timed.lcd_message.text == "Line 1\nLine 2"
        assert camera_timed.lcd_message.reset_at == expected_ms

        calls = next(iter(mock_aioresponse.requests.values()))
        assert calls[0].kwargs["json"] == {
            "lcdMessage": {"type": "LEAVE_PACKAGE_AT_DOOR", "resetAt": None}
        }
        assert calls[1].kwargs["json"] == {
            "lcdMessage": {
                "type": "CUSTOM_MESSAGE",
                "text": "Line 1\nLine 2",
                "resetAt": expected_ms,
            }
        }

    async def test_cameras_set_lcd_message_image_remote_and_fallback_get(
        self,
        mock_aioresponse: aioresponses,
        sample_camera: dict[str, Any],
    ) -> None:
        """IMAGE supports remote routing and falls back to GET when PATCH returns empty."""
        camera_id = sample_camera["id"]
        image_id = "34225b30-fe6a-11af-1690-29424bd911c2.png"
        url = (
            "https://api.ui.com/v1/connector/consoles/console-1"
            f"/protect/integration/v1/cameras/{camera_id}"
        )
        mock_aioresponse.patch(url, payload={})
        mock_aioresponse.get(
            url,
            payload={
                **sample_camera,
                "lcdMessage": {"type": "IMAGE", "text": image_id, "resetAt": 1797239950459},
            },
        )

        async with UniFiProtectClient(
            auth=ApiKeyAuth(api_key="cloud-key"),
            connection_type=ConnectionType.REMOTE,
            console_id="console-1",
        ) as remote_client:
            camera = await remote_client.cameras.set_lcd_message(
                camera_id,
                LcdMessageType.IMAGE,
                text=image_id,
                reset_at=1797239950459,
                site_id="ignored-site",
            )

        assert camera.lcd_message is not None
        assert camera.lcd_message.type == LcdMessageType.IMAGE
        assert camera.lcd_message.text == image_id
        assert camera.lcd_message.reset_at == 1797239950459

    @pytest.mark.parametrize(
        ("message_type", "kwargs"),
        [
            (LcdMessageType.UNKNOWN, {}),
            ("NOT_A_TYPE", {}),
            (LcdMessageType.CUSTOM_MESSAGE, {}),
            (LcdMessageType.CUSTOM_MESSAGE, {"text": "   "}),
            (LcdMessageType.CUSTOM_MESSAGE, {"text": "x" * 41}),
            (LcdMessageType.IMAGE, {}),
            (LcdMessageType.IMAGE, {"text": "  "}),
            (LcdMessageType.DO_NOT_DISTURB, {"text": "Unexpected"}),
            (LcdMessageType.LEAVE_PACKAGE_AT_DOOR, {"text": "Unexpected"}),
            (
                LcdMessageType.DO_NOT_DISTURB,
                {"reset_at": datetime(2026, 12, 14, 9, 0, 0)},  # naive
            ),
            (
                LcdMessageType.DO_NOT_DISTURB,
                {"reset_at": datetime(1969, 12, 31, 23, 59, 59, tzinfo=UTC)},  # pre-epoch
            ),
            (LcdMessageType.DO_NOT_DISTURB, {"reset_at": True}),
            (LcdMessageType.DO_NOT_DISTURB, {"reset_at": -1}),
            (LcdMessageType.DO_NOT_DISTURB, {"reset_at": "1797239714442"}),
        ],
    )
    async def test_cameras_set_lcd_message_validation_errors(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
        message_type: Any,
        kwargs: dict[str, Any],
    ) -> None:
        """Invalid LCD inputs raise ValueError before sending any HTTP request."""
        with pytest.raises(ValueError):
            await protect_client.cameras.set_lcd_message("cam-1", message_type, **kwargs)
        assert mock_aioresponse.requests == {}

    async def test_cameras_set_lcd_message_data_envelope_and_http_error(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
        sample_camera: dict[str, Any],
    ) -> None:
        """set_lcd_message unwraps data envelopes and propagates HTTP errors."""
        camera_id = sample_camera["id"]
        url = f"https://192.168.1.1/proxy/protect/integration/v1/cameras/{camera_id}"
        mock_aioresponse.patch(
            url,
            payload={
                "data": {
                    **sample_camera,
                    "lcdMessage": {"type": "CUSTOM_MESSAGE", "text": "Hi"},
                }
            },
        )
        camera = await protect_client.cameras.set_lcd_message(
            camera_id, LcdMessageType.CUSTOM_MESSAGE, text="Hi"
        )
        assert camera.lcd_message is not None
        assert camera.lcd_message.text == "Hi"

        mock_aioresponse.patch(url, status=400, payload={"error": "bad request"})
        with pytest.raises(UniFiResponseError) as err:
            await protect_client.cameras.set_lcd_message(
                camera_id, LcdMessageType.CUSTOM_MESSAGE, text="Hi"
            )
        assert err.value.status_code == 400

    @pytest.mark.parametrize(
        ("kwargs", "expected_led_payload"),
        [
            ({"welcome_led": False}, {"welcomeLed": False}),
            ({"flood_led": True}, {"floodLed": True}),
            ({"is_enabled": False}, {"isEnabled": False}),
            (
                {"is_enabled": True, "welcome_led": False, "flood_led": True},
                {"isEnabled": True, "welcomeLed": False, "floodLed": True},
            ),
        ],
    )
    async def test_cameras_set_led_settings_partial_and_multi_key(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
        sample_camera: dict[str, Any],
        kwargs: dict[str, Any],
        expected_led_payload: dict[str, bool],
    ) -> None:
        """set_led_settings sends only the explicitly supplied ledSettings keys."""
        camera_id = sample_camera["id"]
        url = f"https://192.168.1.1/proxy/protect/integration/v1/cameras/{camera_id}"
        mock_aioresponse.patch(
            url,
            payload={
                **sample_camera,
                "ledSettings": {
                    "isEnabled": True,
                    "welcomeLed": False,
                    "floodLed": True,
                    **expected_led_payload,
                },
            },
        )

        camera = await protect_client.cameras.set_led_settings(camera_id, **kwargs)
        assert camera.led_settings is not None
        sent = mock_aioresponse.requests[("PATCH", URL(url))][0]
        assert sent.kwargs["json"] == {"ledSettings": expected_led_payload}

    async def test_cameras_set_led_settings_remote_and_data_envelope(
        self,
        mock_aioresponse: aioresponses,
        sample_camera: dict[str, Any],
    ) -> None:
        """set_led_settings routes remote requests and unwraps data/fallback responses."""
        camera_id = sample_camera["id"]
        url = (
            "https://api.ui.com/v1/connector/consoles/console-1"
            f"/protect/integration/v1/cameras/{camera_id}"
        )
        mock_aioresponse.patch(url, payload={})
        mock_aioresponse.get(
            url,
            payload={
                "data": {
                    **sample_camera,
                    "ledSettings": {"isEnabled": True, "welcomeLed": False},
                }
            },
        )

        async with UniFiProtectClient(
            auth=ApiKeyAuth(api_key="cloud-key"),
            connection_type=ConnectionType.REMOTE,
            console_id="console-1",
        ) as remote_client:
            camera = await remote_client.cameras.set_led_settings(
                camera_id,
                welcome_led=False,
                site_id="ignored-site",
            )

        assert camera.led_settings is not None
        assert camera.led_settings.is_enabled is True
        assert camera.led_settings.welcome_led is False
        assert camera.led_settings.flood_led is None
        sent = mock_aioresponse.requests[("PATCH", URL(url))][0]
        assert sent.kwargs["json"] == {"ledSettings": {"welcomeLed": False}}

    @pytest.mark.parametrize(
        "kwargs",
        [
            {},
            {"is_enabled": None, "welcome_led": None, "flood_led": None},
            {"is_enabled": 1},
            {"is_enabled": 0},
            {"welcome_led": "false"},
            {"flood_led": "true"},
            {"is_enabled": True, "flood_led": 0},
        ],
    )
    async def test_cameras_set_led_settings_validation_errors(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
        kwargs: dict[str, Any],
    ) -> None:
        """Empty or non-boolean LED inputs raise ValueError before sending any HTTP call."""
        with pytest.raises(ValueError):
            await protect_client.cameras.set_led_settings("cam-1", **kwargs)
        assert mock_aioresponse.requests == {}

    async def test_cameras_set_led_settings_http_error_and_legacy_update_compat(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
        sample_camera: dict[str, Any],
    ) -> None:
        """set_led_settings propagates HTTP errors; update(ledSettings=...) stays compatible."""
        camera_id = sample_camera["id"]
        url = f"https://192.168.1.1/proxy/protect/integration/v1/cameras/{camera_id}"
        mock_aioresponse.patch(url, status=400, payload={"error": "bad request"})

        with pytest.raises(UniFiResponseError) as err:
            await protect_client.cameras.set_led_settings(camera_id, is_enabled=False)
        assert err.value.status_code == 400

        mock_aioresponse.patch(
            url,
            payload={
                "data": {
                    **sample_camera,
                    "ledSettings": {"isEnabled": False},
                }
            },
        )
        camera = await protect_client.cameras.update(camera_id, ledSettings={"isEnabled": False})
        assert camera.led_settings is not None
        assert camera.led_settings.is_enabled is False
        sent = mock_aioresponse.requests[("PATCH", URL(url))][1]
        assert sent.kwargs["json"] == {"ledSettings": {"isEnabled": False}}


class TestSensorsEndpoint:
    """Tests for sensors endpoint methods."""

    async def test_sensors_get(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
        sample_sensor: dict[str, Any],
    ) -> None:
        """Test getting sensor."""
        sensor_id = sample_sensor["id"]
        mock_aioresponse.get(
            f"https://192.168.1.1/proxy/protect/integration/v1/sensors/{sensor_id}",
            payload={"data": sample_sensor},
        )

        sensor = await protect_client.sensors.get(sensor_id)
        assert sensor.id == sensor_id

    async def test_sensors_update(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
        sample_sensor: dict[str, Any],
    ) -> None:
        """Test updating sensor."""
        sensor_id = sample_sensor["id"]
        mock_aioresponse.patch(
            f"https://192.168.1.1/proxy/protect/integration/v1/sensors/{sensor_id}",
            payload={"data": {**sample_sensor, "name": "Updated"}},
        )

        sensor = await protect_client.sensors.update(sensor_id, name="Updated")
        assert sensor.name == "Updated"

    async def test_sensors_set_status_led(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
        sample_sensor: dict[str, Any],
    ) -> None:
        """Test setting sensor status LED."""
        sensor_id = sample_sensor["id"]
        mock_aioresponse.patch(
            f"https://192.168.1.1/proxy/protect/integration/v1/sensors/{sensor_id}",
            payload={"data": {**sample_sensor, "openStatusLedEnabled": True}},
        )

        sensor = await protect_client.sensors.set_status_led(sensor_id, True)
        assert sensor is not None

    async def test_sensors_set_motion_sensitivity(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
        sample_sensor: dict[str, Any],
    ) -> None:
        """Test setting sensor motion sensitivity."""
        sensor_id = sample_sensor["id"]
        mock_aioresponse.patch(
            f"https://192.168.1.1/proxy/protect/integration/v1/sensors/{sensor_id}",
            payload={"data": {**sample_sensor, "motionSensitivity": 75}},
        )

        sensor = await protect_client.sensors.set_motion_sensitivity(sensor_id, 75)
        assert sensor is not None


class TestLightsEndpoint:
    """Tests for lights endpoint methods."""

    async def test_lights_get_all(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test listing lights."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/protect/integration/v1/lights",
            payload={"data": [{"id": "light-1", "mac": "AA:BB:CC:DD:EE:FF", "name": "Test Light"}]},
        )

        lights = await protect_client.lights.get_all()
        assert len(lights) == 1

    async def test_lights_get(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test getting a light."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/protect/integration/v1/lights/light-1",
            payload={"data": {"id": "light-1", "mac": "AA:BB:CC:DD:EE:FF", "name": "Test Light"}},
        )

        light = await protect_client.lights.get("light-1")
        assert light.id == "light-1"

    async def test_lights_turn_on(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test turning on a light."""
        mock_aioresponse.patch(
            "https://192.168.1.1/proxy/protect/integration/v1/lights/light-1",
            payload={"data": {"id": "light-1", "mac": "AA:BB:CC:DD:EE:FF", "lightMode": "on"}},
        )

        light = await protect_client.lights.turn_on("light-1")
        assert light is not None

    async def test_lights_turn_off(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test turning off a light."""
        mock_aioresponse.patch(
            "https://192.168.1.1/proxy/protect/integration/v1/lights/light-1",
            payload={"data": {"id": "light-1", "mac": "AA:BB:CC:DD:EE:FF", "lightMode": "off"}},
        )

        light = await protect_client.lights.turn_off("light-1")
        assert light is not None

    async def test_lights_set_mode(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test setting light mode."""
        mock_aioresponse.patch(
            "https://192.168.1.1/proxy/protect/integration/v1/lights/light-1",
            payload={"data": {"id": "light-1", "mac": "AA:BB:CC:DD:EE:FF", "lightMode": "motion"}},
        )

        light = await protect_client.lights.set_mode("light-1", LightMode.MOTION)
        assert light is not None

    async def test_lights_set_brightness(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test setting light brightness."""
        mock_aioresponse.patch(
            "https://192.168.1.1/proxy/protect/integration/v1/lights/light-1",
            payload={
                "data": {
                    "id": "light-1",
                    "mac": "AA:BB:CC:DD:EE:FF",
                    "lightDeviceSettings": {"ledLevel": 5},
                }
            },
        )

        light = await protect_client.lights.set_brightness("light-1", 5)
        assert light is not None


class TestChimesEndpoint:
    """Tests for chimes endpoint methods."""

    async def test_chimes_get_all(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test listing chimes."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/protect/integration/v1/chimes",
            payload={"data": [{"id": "chime-1", "mac": "AA:BB:CC:DD:EE:FF", "name": "Door Chime"}]},
        )

        chimes = await protect_client.chimes.get_all()
        assert len(chimes) == 1

    async def test_chimes_get(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test getting a chime."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/protect/integration/v1/chimes/chime-1",
            payload={"data": {"id": "chime-1", "mac": "AA:BB:CC:DD:EE:FF", "name": "Door Chime"}},
        )

        chime = await protect_client.chimes.get("chime-1")
        assert chime.id == "chime-1"

    async def test_chimes_update(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test updating a chime."""
        mock_aioresponse.patch(
            "https://192.168.1.1/proxy/protect/integration/v1/chimes/chime-1",
            payload={"data": {"id": "chime-1", "mac": "AA:BB:CC:DD:EE:FF", "name": "Updated"}},
        )

        chime = await protect_client.chimes.update("chime-1", name="Updated")
        assert chime.name == "Updated"

    async def test_chimes_set_volume(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test setting chime volume."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/protect/integration/v1/chimes/chime-1",
            payload={
                "data": {
                    "id": "chime-1",
                    "mac": "AA:BB:CC:DD:EE:FF",
                    "name": "Door Chime",
                    "ringSettings": [
                        {
                            "cameraId": "cam-1",
                            "ringtoneId": "rt-1",
                            "repeatTimes": 1,
                            "volume": 30,
                        }
                    ],
                }
            },
        )
        mock_aioresponse.patch(
            "https://192.168.1.1/proxy/protect/integration/v1/chimes/chime-1",
            payload={
                "data": {
                    "id": "chime-1",
                    "mac": "AA:BB:CC:DD:EE:FF",
                    "name": "Door Chime",
                    "ringSettings": [
                        {
                            "cameraId": "cam-1",
                            "ringtoneId": "rt-1",
                            "repeatTimes": 1,
                            "volume": 50,
                        }
                    ],
                }
            },
        )

        chime = await protect_client.chimes.set_volume("chime-1", 50)
        assert chime is not None

    async def test_chimes_play(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test playing chime raises UniFiUnsupportedError."""
        with pytest.raises(UniFiUnsupportedError, match="does not support chime playback"):
            await protect_client.chimes.play("chime-1")


class TestNVREndpoint:
    """Tests for NVR endpoint methods."""

    async def test_nvr_get(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test getting NVR."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/protect/integration/v1/nvrs",
            payload={"data": {"id": "nvr-1", "mac": "AA:BB:CC:DD:EE:FF", "name": "NVR"}},
        )

        nvr = await protect_client.nvr.get()
        assert nvr.id == "nvr-1"


class TestLiveViewsEndpoint:
    """Tests for liveviews endpoint methods."""

    async def test_liveviews_get_all(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test listing liveviews."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/protect/integration/v1/liveviews",
            payload={"data": [{"id": "lv-1", "name": "Main View", "layout": 4}]},
        )

        liveviews = await protect_client.liveviews.get_all()
        assert len(liveviews) == 1

    async def test_liveviews_get(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test getting a liveview."""
        mock_aioresponse.get(
            "https://192.168.1.1/proxy/protect/integration/v1/liveviews/lv-1",
            payload={"data": {"id": "lv-1", "name": "Main View", "layout": 4}},
        )

        liveview = await protect_client.liveviews.get("lv-1")
        assert liveview.id == "lv-1"

    async def test_liveviews_create(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test creating a liveview."""
        mock_aioresponse.post(
            "https://192.168.1.1/proxy/protect/integration/v1/liveviews",
            payload={"data": {"id": "lv-1", "name": "New View", "layout": 4}},
        )

        liveview = await protect_client.liveviews.create(name="New View", layout=4)
        assert liveview.name == "New View"

    async def test_liveviews_update(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
    ) -> None:
        """Test updating a liveview."""
        mock_aioresponse.patch(
            "https://192.168.1.1/proxy/protect/integration/v1/liveviews/lv-1",
            payload={"data": {"id": "lv-1", "name": "Updated", "layout": 4}},
        )

        liveview = await protect_client.liveviews.update("lv-1", name="Updated")
        assert liveview.name == "Updated"


class TestProtectClientBinary:
    """Tests for binary response handling."""

    async def test_get_binary(
        self,
        protect_client: UniFiProtectClient,
        mock_aioresponse: aioresponses,
        sample_camera: dict[str, Any],
    ) -> None:
        """Test binary data retrieval."""
        camera_id = sample_camera["id"]
        mock_aioresponse.get(
            f"https://192.168.1.1/proxy/protect/integration/v1/cameras/{camera_id}/snapshot",
            body=b"fake_binary_data",
            content_type="image/jpeg",
        )

        data = await protect_client.cameras.get_snapshot(camera_id)
        assert data == b"fake_binary_data"
