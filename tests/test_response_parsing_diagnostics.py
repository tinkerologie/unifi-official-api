"""Tests for mislabeled JSON decoding and safe parse-failure diagnostics (#122)."""

from __future__ import annotations

import json
import logging
from typing import Any, Self
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest
from yarl import URL

from unifi_official_api import (
    ApiKeyAuth,
    ConnectionType,
    LocalAuth,
    UniFiConnectionError,
    UniFiResponseError,
)
from unifi_official_api.access import UniFiAccessClient
from unifi_official_api.base import _ROUTE_TEMPLATES, _media_family, _route_label
from unifi_official_api.carrier_fabric import UniFiCarrierFabricClient
from unifi_official_api.network import UniFiNetworkClient
from unifi_official_api.protect import UniFiProtectClient


class _SyntheticResponse:
    """Minimal aiohttp.ClientResponse double for JSON/MIME/redirect/logging tests."""

    def __init__(
        self,
        *,
        status: int = 200,
        body: str = "",
        content_type: str = "application/json",
        method: str = "GET",
        url: str = "https://api.ui.com/v1/connector/consoles/CONSOLE-SECRET-123/network/api/s/site-secret/stat/sta",
        history: tuple[Any, ...] = (),
        json_side_effect: BaseException | None = None,
        text_side_effect: BaseException | None = None,
    ) -> None:
        self.status = status
        self._body = body
        self.content_type = content_type
        self.headers = {"Content-Type": content_type} if content_type else {}
        self.method = method
        self.url = URL(url)
        self.history = history
        self._json_side_effect = json_side_effect
        self._text_side_effect = text_side_effect

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass

    async def text(self) -> str:
        if self._text_side_effect is not None:
            raise self._text_side_effect
        return self._body

    async def json(self) -> Any:
        if self._json_side_effect is not None:
            raise self._json_side_effect
        if self.content_type != "application/json" and not self.content_type.endswith("+json"):
            raise aiohttp.ContentTypeError(MagicMock(), ())
        return json.loads(self._body)


class _OneShotSession:
    closed = False

    def __init__(self, response: _SyntheticResponse) -> None:
        self._response = response

    def request(self, _method: str, _url: object, **_kwargs: Any) -> _SyntheticResponse:
        return self._response


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/v1/connector/consoles/CONSOLE123:999/network/api/s/private-site/stat/sta", "stat/sta"),
        (
            "/proxy/network/integration/v1/sites/00000000-0000-4000-8000-000000000001/devices",
            "sites/devices",
        ),
        ("/proxy/network/integration/v1/sites/site-1/hotspot/vouchers/v-99", "hotspot/vouchers"),
        ("/proxy/network/v2/api/site/my-site/trafficroutes", "trafficroutes"),
        (
            "/proxy/protect/integration/v1/external/arm-profiles/prof-alpha",
            "external/arm-profiles",
        ),
        (
            "/proxy/protect/integration/v1/external/arm-profiles/devices",
            "external/arm-profiles",
        ),
        (
            "/proxy/network/integration/v1/sites/devices/devices/clients",
            "sites/devices",
        ),
        (
            "/v1/connector/consoles/sites/network/api/s/clients/stat/sta?limit=10",
            "stat/sta",
        ),
        ("/proxy/protect/integration/v1/link-stations", "link-stations"),
        ("/proxy/innerspace/integration/v1/project", "project"),
        ("/proxy/innerspace/integration/v1/v1/project", "project"),
        ("/v1/hosts/host-abc123", "hosts"),
        ("/api/v1/developer/doors/door-42", "doors"),
        ("/v1/connector/consoles/CONSOLE123:999", "unknown"),
        ("/unknown/custom-secret-id", "unknown"),
        ("/", "unknown"),
        ("", "unknown"),
        (None, "unknown"),
    ],
)
def test_route_label_strips_identifiers_and_prefixes(path: str | None, expected: str) -> None:
    """_route_label produces static route labels without console, site, or resource IDs."""
    assert _route_label(path) == expected


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("application/json; charset=utf-8", "json"),
        ("application/problem+json", "json"),
        ("text/html; charset=utf-8", "html"),
        ("application/xhtml+xml", "html"),
        ("text/plain", "text"),
        ("application/xml", "xml"),
        ("application/octet-stream", "binary"),
        ("image/jpeg", "binary"),
        ("application/x-custom", "other"),
        ("", "unknown"),
    ],
)
def test_media_family_classification(header: str, expected: str) -> None:
    """_media_family maps Content-Type values onto a fixed safe allowlist."""
    resp = MagicMock()
    resp.headers = {"Content-Type": header} if header else {}
    resp.content_type = ""
    assert _media_family(resp) == expected


@pytest.mark.parametrize(
    ("body", "content_type", "expected"),
    [
        (
            '{"meta":{"rc":"ok"},"data":[{"id":"1"}]}',
            "text/plain",
            {"meta": {"rc": "ok"}, "data": [{"id": "1"}]},
        ),
        ('  \n\t[{"id":"a"}]', "text/html; charset=utf-8", [{"id": "a"}]),
        ('\ufeff{"ok":true}', "application/octet-stream", {"ok": True}),
        ('  \t\ufeff{"ok":true}', "text/plain", {"ok": True}),
    ],
)
async def test_mislabeled_valid_json_decodes_without_warning(
    body: str,
    content_type: str,
    expected: dict[str, Any] | list[Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Valid JSON objects/arrays with mismatched Content-Type decode cleanly at DEBUG."""
    client = UniFiNetworkClient(
        auth=ApiKeyAuth(api_key="test-key"),
        console_id="CONSOLE-SECRET-123",
        connection_type=ConnectionType.REMOTE,
    )
    resp = _SyntheticResponse(status=200, body=body, content_type=content_type)
    path = "/v1/connector/consoles/CONSOLE-SECRET-123/network/api/s/site-secret/stat/sta"

    with caplog.at_level(logging.DEBUG, logger="unifi_official_api.base"):
        result = await client._handle_response(resp, request_path=path, log_body=False)  # type: ignore[arg-type]

    assert result == expected
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert "CONSOLE-SECRET-123" not in caplog.text
    assert "site-secret" not in caplog.text


@pytest.mark.parametrize("content_type", ["application/json", "text/plain"])
@pytest.mark.parametrize("expected_unsupported", [False, True])
async def test_truncated_json_raises_with_json_cause_and_warns_without_leakage(
    content_type: str,
    *,
    expected_unsupported: bool,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Truncated JSON always warns (even if expected_unsupported) with JSONDecodeError cause and zero leakage."""
    sentinel_body = '{"meta":{"rc":"ok"},"data":[{"hostname":"PRIVATE-CAM-99","user_id":"USER-777"'
    path = "/v1/connector/consoles/CONSOLE-SECRET-123/network/api/s/site-secret/stat/sta"
    resp = _SyntheticResponse(
        status=200,
        body=sentinel_body,
        content_type=content_type,
        url=f"https://api.ui.com{path}",
    )
    client = UniFiNetworkClient(
        auth=ApiKeyAuth(api_key="test-key"),
        console_id="CONSOLE-SECRET-123",
        connection_type=ConnectionType.REMOTE,
    )

    with (
        caplog.at_level(logging.WARNING, logger="unifi_official_api.base"),
        pytest.raises(UniFiResponseError) as exc_info,
    ):
        await client._handle_response(
            resp,  # type: ignore[arg-type]
            expected_unsupported=expected_unsupported,
            request_path=path,
        )

    assert exc_info.value.status_code == 200
    assert exc_info.value.response_body == sentinel_body
    assert isinstance(exc_info.value.__cause__, json.JSONDecodeError)

    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    msg = warnings[0]
    assert "GET stat/sta" in msg
    assert "status=200" in msg
    assert "reason=malformed_json" in msg
    assert "CONSOLE-SECRET-123" not in msg
    assert "site-secret" not in msg
    assert "PRIVATE-CAM-99" not in msg
    assert "USER-777" not in msg


async def test_redirected_html_warns_without_logging_redirect_path_or_body(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Redirected HTML logs WARNING using the original route label, omitting redirect path and body."""
    path = "/proxy/innerspace/integration/v1/project"
    resp = _SyntheticResponse(
        status=200,
        body="<!doctype html><html><body>SECRET-HTML-BODY</body></html>",
        content_type="text/html",
        url="https://192.168.1.1/secret-redirect-target/login",
        history=(MagicMock(),),
    )
    client = UniFiNetworkClient(
        auth=LocalAuth(api_key="k", verify_ssl=False),
        base_url="https://192.168.1.1",
        connection_type=ConnectionType.LOCAL,
    )

    with (
        caplog.at_level(logging.WARNING, logger="unifi_official_api.base"),
        pytest.raises(UniFiResponseError) as exc_info,
    ):
        await client._handle_response(
            resp,  # type: ignore[arg-type]
            expected_unsupported=True,
            request_path=path,
        )

    assert exc_info.value.status_code == 200
    assert (
        exc_info.value.response_body == "<!doctype html><html><body>SECRET-HTML-BODY</body></html>"
    )
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "GET project" in warnings[0]
    assert "media=html" in warnings[0]
    assert "reason=non_json" in warnings[0]
    assert "secret-redirect-target" not in warnings[0]
    assert "SECRET-HTML-BODY" not in warnings[0]


async def test_client_payload_error_keeps_connection_error_mapping() -> None:
    """aiohttp.ClientPayloadError during body read still raises UniFiConnectionError."""
    resp = _SyntheticResponse(
        status=200,
        text_side_effect=aiohttp.ClientPayloadError("incomplete chunked read"),
    )
    client = UniFiNetworkClient(
        auth=LocalAuth(api_key="k", verify_ssl=False),
        base_url="https://192.168.1.1",
        connection_type=ConnectionType.LOCAL,
        session=_OneShotSession(resp),  # type: ignore[arg-type]
    )

    with pytest.raises(UniFiConnectionError):
        await client._get("/proxy/network/integration/v1/sites")


async def test_get_active_legacy_suppresses_body_logging(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """ClientsEndpoint.get_active_legacy passes log_body=False so client payloads stay out of DEBUG logs."""
    payload = json.dumps(
        {
            "meta": {"rc": "ok"},
            "data": [{"hostname": "PRIVATE-CLIENT-HOST", "mac": "aa:bb:cc:dd:ee:ff"}],
        }
    )
    resp = _SyntheticResponse(
        status=200,
        body=payload,
        content_type="text/plain",
    )
    client = UniFiNetworkClient(
        auth=ApiKeyAuth(api_key="test-key"),
        console_id="CONSOLE-SECRET-123",
        connection_type=ConnectionType.REMOTE,
        session=_OneShotSession(resp),  # type: ignore[arg-type]
    )

    with caplog.at_level(logging.DEBUG, logger="unifi_official_api.base"):
        clients = await client.clients.get_active_legacy("default")

    assert len(clients) == 1
    assert clients[0]["hostname"] == "PRIVATE-CLIENT-HOST"
    assert "PRIVATE-CLIENT-HOST" not in caplog.text
    assert "aa:bb:cc:dd:ee:ff" not in caplog.text
    assert "<body omitted" in caplog.text


async def test_access_and_carrier_fabric_preserve_contracts_on_mislabeled_and_malformed_json() -> (
    None
):
    """Access and Carrier Fabric clients keep their exception-body and error-code contracts."""
    # Access: mislabeled JSON succeeds; malformed JSON drops body on exception
    access_client = UniFiAccessClient(token="tok", host="192.168.1.1", verify_ssl=False)
    ok_resp = _SyntheticResponse(
        status=200,
        body='{"code":"SUCCESS","data":[]}',
        content_type="text/plain",
        url="https://192.168.1.1:12445/api/v1/developer/doors",
    )
    assert await access_client._handle_response(
        ok_resp, request_path="/api/v1/developer/doors"
    ) == {  # type: ignore[arg-type]
        "code": "SUCCESS",
        "data": [],
    }
    bad_resp = _SyntheticResponse(
        status=200,
        body='{"code":"CODE_ERR","data":[',
        content_type="application/json",
        url="https://192.168.1.1:12445/api/v1/developer/doors",
    )
    with pytest.raises(UniFiResponseError) as access_err:
        await access_client._handle_response(bad_resp, request_path="/api/v1/developer/doors")  # type: ignore[arg-type]
    assert access_err.value.response_body is None
    assert isinstance(access_err.value.__cause__, json.JSONDecodeError)

    # Carrier Fabric: mislabeled JSON succeeds; malformed JSON preserves body and JSONDecodeError cause
    cf_client = UniFiCarrierFabricClient(auth=ApiKeyAuth(api_key="k"))
    cf_ok = _SyntheticResponse(
        status=200,
        body='{"data":[]}',
        content_type="text/plain",
        url="https://api.ui.com/v1/carrier/service-plans",
    )
    assert await cf_client._handle_response(cf_ok, request_path="/v1/carrier/service-plans") == {  # type: ignore[arg-type]
        "data": []
    }
    cf_bad = _SyntheticResponse(
        status=200,
        body='{"data":[',
        content_type="application/json",
        url="https://api.ui.com/v1/carrier/service-plans",
    )
    cf_bad_text = AsyncMock(return_value='{"data":[')
    assert cf_bad_text is not None
    with pytest.raises(UniFiResponseError) as cf_err:
        await cf_client._handle_response(cf_bad, request_path="/v1/carrier/service-plans")  # type: ignore[arg-type]
    assert cf_err.value.response_body == '{"data":['
    assert isinstance(cf_err.value.__cause__, json.JSONDecodeError)


async def test_truncated_json_scalar_warns_even_when_expected_unsupported(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Truncated JSON scalar served as application/json classifies as malformed_json at WARNING."""
    path = "/proxy/network/integration/v1/sites"
    resp = _SyntheticResponse(
        status=200,
        body='"unterminated-scalar-secret',
        content_type="application/json",
        url=f"https://192.168.1.1{path}",
    )
    client = UniFiNetworkClient(
        auth=LocalAuth(api_key="k", verify_ssl=False),
        base_url="https://192.168.1.1",
        connection_type=ConnectionType.LOCAL,
    )

    with (
        caplog.at_level(logging.DEBUG, logger="unifi_official_api.base"),
        pytest.raises(UniFiResponseError) as exc_info,
    ):
        await client._handle_response(
            resp,  # type: ignore[arg-type]
            expected_unsupported=True,
            request_path=path,
        )

    assert isinstance(exc_info.value.__cause__, json.JSONDecodeError)
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "reason=malformed_json" in warnings[0]
    assert "unterminated-scalar-secret" not in caplog.text


async def test_non_2xx_mislabeled_json_does_not_decode() -> None:
    """A 3xx response with a text/plain JSON body does not use the 2xx MIME fallback."""
    resp = _SyntheticResponse(
        status=302,
        body='{"ok": true}',
        content_type="text/plain",
        url="https://192.168.1.1/proxy/network/integration/v1/sites",
    )
    client = UniFiNetworkClient(
        auth=LocalAuth(api_key="k", verify_ssl=False),
        base_url="https://192.168.1.1",
        connection_type=ConnectionType.LOCAL,
    )

    with pytest.raises(UniFiResponseError) as exc_info:
        await client._handle_response(
            resp,  # type: ignore[arg-type]
            request_path="/proxy/network/integration/v1/sites",
        )
    assert exc_info.value.status_code == 302


async def test_request_debug_and_parse_failure_omit_ids_and_body(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Request DEBUG log and malformed-JSON parse failure omit console/site IDs and body."""
    path = "/v1/connector/consoles/CONSOLE-SECRET-123/network/api/s/site-secret/stat/sta"
    resp = _SyntheticResponse(
        status=200,
        body='{"data":[{"hostname":"PRIVATE-HOST-99"',
        content_type="application/json",
        url=f"https://api.ui.com{path}",
    )
    client = UniFiNetworkClient(
        auth=ApiKeyAuth(api_key="test-key"),
        console_id="CONSOLE-SECRET-123",
        connection_type=ConnectionType.REMOTE,
        session=_OneShotSession(resp),  # type: ignore[arg-type]
    )

    with (
        caplog.at_level(logging.DEBUG, logger="unifi_official_api.base"),
        pytest.raises(UniFiResponseError),
    ):
        await client._get(path)

    assert "CONSOLE-SECRET-123" not in caplog.text
    assert "site-secret" not in caplog.text
    assert "PRIVATE-HOST-99" not in caplog.text
    assert "Making GET request to stat/sta" in caplog.text


async def test_protect_external_arm_profile_id_matching_route_word_not_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An ID equal to a known route segment ('devices') is never echoed in DEBUG or WARNING logs."""
    resp = _SyntheticResponse(
        status=200,
        body='{"id":"devices","name":"truncated',
        content_type="application/json",
        url="https://192.168.1.1/proxy/protect/integration/v1/external/arm-profiles/devices",
    )
    client = UniFiProtectClient(
        auth=LocalAuth(api_key="k", verify_ssl=False),
        base_url="https://192.168.1.1",
        connection_type=ConnectionType.LOCAL,
        session=_OneShotSession(resp),  # type: ignore[arg-type]
    )

    with (
        caplog.at_level(logging.DEBUG, logger="unifi_official_api.base"),
        pytest.raises(UniFiResponseError),
    ):
        await client.external_arm_profiles.get("devices")

    assert "Making GET request to external/arm-profiles" in caplog.text
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "GET external/arm-profiles" in warnings[0]
    assert "devices" not in caplog.text


def test_route_templates_have_no_literal_over_wildcard_collisions() -> None:
    """No two equal-length route templates can overlap on a wildcard position."""
    for idx, (pattern_a, _label_a) in enumerate(_ROUTE_TEMPLATES):
        for pattern_b, _label_b in _ROUTE_TEMPLATES[idx + 1 :]:
            if len(pattern_a) != len(pattern_b):
                continue
            assert any(
                seg_a is not None and seg_b is not None and seg_a != seg_b
                for seg_a, seg_b in zip(pattern_a, pattern_b, strict=True)
            ), f"Overlapping route templates: {pattern_a!r} vs {pattern_b!r}"


async def test_colliding_static_subresource_ids_are_not_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """IDs equal to sibling static sub-routes ('enable', 'settings', 'ordering') never leak."""
    # Protect arm_profiles.delete("enable") and arm_profiles.update("settings", ...)
    for method_call, token in (
        ("delete", "enable"),
        ("update", "settings"),
    ):
        caplog.clear()
        resp = _SyntheticResponse(
            status=200,
            body='{"id":"bad',
            content_type="application/json",
            method="DELETE" if method_call == "delete" else "PATCH",
            url=f"https://192.168.1.1/proxy/protect/integration/v1/arm-profiles/{token}",
        )
        protect = UniFiProtectClient(
            auth=LocalAuth(api_key="k", verify_ssl=False),
            base_url="https://192.168.1.1",
            connection_type=ConnectionType.LOCAL,
            session=_OneShotSession(resp),  # type: ignore[arg-type]
        )
        with (
            caplog.at_level(logging.DEBUG, logger="unifi_official_api.base"),
            pytest.raises(UniFiResponseError),
        ):
            if method_call == "delete":
                await protect.arm_profiles.delete(token)
            else:
                await protect.arm_profiles.update(token, name="Test")
        assert "arm-profiles" in caplog.text
        assert token not in caplog.text

    # Network acl.delete(..., "ordering") and firewall.delete_rule(..., "ordering")
    for call_kind in ("acl", "firewall"):
        caplog.clear()
        resp = _SyntheticResponse(
            status=200,
            body='{"id":"bad',
            content_type="application/json",
            method="DELETE",
            url="https://192.168.1.1/proxy/network/integration/v1/sites/s1/acl-rules/ordering",
        )
        network = UniFiNetworkClient(
            auth=LocalAuth(api_key="k", verify_ssl=False),
            base_url="https://192.168.1.1",
            connection_type=ConnectionType.LOCAL,
            session=_OneShotSession(resp),  # type: ignore[arg-type]
        )
        with (
            caplog.at_level(logging.DEBUG, logger="unifi_official_api.base"),
            pytest.raises(UniFiResponseError),
        ):
            if call_kind == "acl":
                await network.acl.delete("s1", "ordering")
            else:
                await network.firewall.delete_rule("s1", "ordering")
        assert "ordering" not in caplog.text
