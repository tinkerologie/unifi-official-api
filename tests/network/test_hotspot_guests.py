"""Tests for HotspotGuestsEndpoint and the hotspot guest models (Network 11.1.61, #132)."""

from __future__ import annotations

import logging
import re
from typing import Any

import pytest
from aioresponses import aioresponses
from yarl import URL

from unifi_official_api import (
    ApiKeyAuth,
    ConnectionType,
    UniFiAuthenticationError,
    UniFiNotFoundError,
    UniFiResponseError,
    UniFiValidationError,
)
from unifi_official_api.base import _route_label
from unifi_official_api.network import UniFiNetworkClient
from unifi_official_api.network.endpoints import HotspotGuestsEndpoint
from unifi_official_api.network.models import (
    GuestAuthorizationDetails,
    GuestAuthorizationMethod,
    HotspotGuest,
    HotspotGuestDetails,
    HotspotGuestPersonalWifiPassword,
    HotspotGuestUnauthorizationResult,
)

SITE = "88f7af54-98f8-306a-a1c7-c9349722b1f6"
GUEST = "0e6c5a8e-6e4f-4ab5-9b8c-2f0b8b7f1c11"
VOUCHER = "5b3a7d38-0d6c-4f8d-9b5e-1f61c1d2e3f4"
LOCAL_BASE = f"https://192.168.1.1/proxy/network/integration/v1/sites/{SITE}/hotspot/guests"
REMOTE_BASE = (
    "https://api.ui.com/v1/connector/consoles/cid-123/network/integration/v1"
    f"/sites/{SITE}/hotspot/guests"
)
PASSWORD = "s3cret-guest-wifi-password"
EMAIL = "jane.doe@example.com"

GUEST_DOC: dict[str, Any] = {
    "id": GUEST,
    "macAddress": "ba:42:8b:0d:f4:9c",
    "authorization": {
        "authorizationMethod": "VOUCHER",
        "authorizedAt": "2026-12-19T10:00:00Z",
        "expiresAt": "2026-12-20T10:00:00Z",
        "dataUsageLimitMBytes": 1024,
        "rxRateLimitKbps": 1000,
        "txRateLimitKbps": 500,
        "usage": {"bytes": 300, "durationSec": 60, "rxBytes": 200, "txBytes": 100},
        "voucherId": VOUCHER,
    },
    "guestDetails": {
        "email": EMAIL,
        "firstName": "Jane",
        "lastName": "Doe",
        "roomNumber": "101",
    },
    "personalWifiPassword": {"chosenByGuest": False, "ssid": "Hotel Guests", "password": PASSWORD},
}


def _local() -> UniFiNetworkClient:
    return UniFiNetworkClient(
        auth=ApiKeyAuth(api_key="test-key"),
        base_url="https://192.168.1.1",
        connection_type=ConnectionType.LOCAL,
    )


def _remote() -> UniFiNetworkClient:
    return UniFiNetworkClient(
        auth=ApiKeyAuth(api_key="cloud-key"),
        connection_type=ConnectionType.REMOTE,
        console_id="cid-123",
    )


def _only_request(mock: aioresponses) -> tuple[str, URL, dict[str, Any]]:
    """Return the single request the mock received."""
    assert len(mock.requests) == 1
    (method, url), calls = next(iter(mock.requests.items()))
    assert len(calls) == 1
    return method, url, calls[0].kwargs


# --- Models ---------------------------------------------------------------


def test_hotspot_guest_parses_the_spec_document() -> None:
    """Every field of the 11.1.61 Hotspot guest schema reaches a typed attribute."""
    guest = HotspotGuest.model_validate(GUEST_DOC)

    assert guest.id == GUEST
    assert guest.mac_address == "ba:42:8b:0d:f4:9c"
    auth = guest.authorization
    assert auth.authorization_method is GuestAuthorizationMethod.VOUCHER
    assert auth.authorized_at.isoformat() == "2026-12-19T10:00:00+00:00"
    assert auth.data_usage_limit_mbytes == 1024
    assert auth.rx_rate_limit_kbps == 1000
    assert auth.tx_rate_limit_kbps == 500
    assert auth.voucher_id == VOUCHER
    assert auth.usage is not None
    assert (auth.usage.bytes, auth.usage.duration_sec) == (300, 60)
    assert (auth.usage.rx_bytes, auth.usage.tx_bytes) == (200, 100)
    assert guest.guest_details is not None
    assert guest.guest_details.email == EMAIL
    assert guest.guest_details.room_number == "101"
    assert guest.personal_wifi_password is not None
    assert guest.personal_wifi_password.password == PASSWORD
    assert guest.personal_wifi_password.chosen_by_guest is False


def test_hotspot_guest_optional_parts_may_be_absent() -> None:
    """guestDetails, personalWifiPassword, usage and voucherId are optional."""
    guest = HotspotGuest.model_validate(
        {
            "id": GUEST,
            "macAddress": "ba:42:8b:0d:f4:9c",
            "authorization": {
                "authorizationMethod": "API",
                "authorizedAt": "2026-12-19T10:00:00Z",
                "expiresAt": "2026-12-20T10:00:00Z",
            },
        }
    )
    assert guest.guest_details is None
    assert guest.personal_wifi_password is None
    assert guest.authorization.usage is None
    assert guest.authorization.voucher_id is None


def test_unknown_authorization_method_stays_a_string() -> None:
    """A method a later console adds does not fail the read."""
    auth = GuestAuthorizationDetails.model_validate(
        {
            "authorizationMethod": "RADIUS",
            "authorizedAt": "2026-12-19T10:00:00Z",
            "expiresAt": "2026-12-20T10:00:00Z",
        }
    )
    assert auth.authorization_method == "RADIUS"
    assert not isinstance(auth.authorization_method, GuestAuthorizationMethod)


def test_repr_hides_password_and_personal_data() -> None:
    """Neither the WiFi password nor what the guest entered appears in repr()."""
    guest = HotspotGuest.model_validate(
        {**GUEST_DOC, "guestDetails": {**GUEST_DOC["guestDetails"], "phone": "+15550100"}}
    )
    text = repr(guest)
    for secret in (PASSWORD, EMAIL, "Jane", "Doe", "101", "+15550100"):
        assert secret not in text
    assert "Hotel Guests" in text
    assert repr(HotspotGuestDetails(email=EMAIL)) == "HotspotGuestDetails()"


def test_model_dump_round_trips_by_alias() -> None:
    """Dumping by alias gives back the console's keys, so callers can re-serialise."""
    dumped = HotspotGuest.model_validate(GUEST_DOC).model_dump(
        by_alias=True, exclude_none=True, mode="json"
    )
    assert dumped["authorization"]["voucherId"] == VOUCHER
    assert dumped["guestDetails"]["roomNumber"] == "101"
    assert dumped["personalWifiPassword"]["chosenByGuest"] is False


# --- Route labels -----------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (f"/proxy/network/integration/v1/sites/{SITE}/hotspot/guests", "hotspot/guests"),
        (f"/proxy/network/integration/v1/sites/{SITE}/hotspot/guests/{GUEST}", "hotspot/guests"),
        (
            f"/v1/connector/consoles/cid-123/network/integration/v1/sites/{SITE}"
            f"/hotspot/guests/{GUEST}/personal-wifi-password",
            "guests/personal-wifi-password",
        ),
    ],
)
def test_route_labels_drop_site_and_guest_ids(path: str, expected: str) -> None:
    """Diagnostic route labels name the route without the site or guest ID."""
    assert _route_label(path) == expected


# --- Endpoint: wiring and listing --------------------------------------------


def test_client_exposes_the_endpoint() -> None:
    """The client builds one HotspotGuestsEndpoint."""
    client = _local()
    assert isinstance(client.hotspot_guests, HotspotGuestsEndpoint)
    assert client.hotspot_guests is client.hotspot_guests


async def test_get_all_local(mock_aioresponse: aioresponses) -> None:
    """get_all auto-paginates with limit=100 and filter and parses the page's data."""
    mock_aioresponse.get(
        re.compile(re.escape(LOCAL_BASE) + r"\?.*"),
        payload={"offset": 0, "limit": 100, "count": 1, "totalCount": 1, "data": [GUEST_DOC]},
    )
    async with _local() as client:
        guests = await client.hotspot_guests.get_all(
            SITE, filter_str="guestDetails.roomNumber.eq('101')"
        )

    assert [g.id for g in guests] == [GUEST]
    method, url, kwargs = _only_request(mock_aioresponse)
    assert method == "GET"
    assert url.with_query(None) == URL(LOCAL_BASE)
    assert kwargs["params"] == {
        "offset": 0,
        "limit": 100,
        "filter": "guestDetails.roomNumber.eq('101')",
    }


async def test_get_all_remote(mock_aioresponse: aioresponses) -> None:
    """get_all routes through the Site Manager connector without /proxy."""
    mock_aioresponse.get(re.compile(re.escape(REMOTE_BASE) + r"\?.*"), payload={"data": []})
    async with _remote() as client:
        assert await client.hotspot_guests.get_all(SITE, offset=50, limit=200) == []

    _, url, kwargs = _only_request(mock_aioresponse)
    assert url.with_query(None) == URL(REMOTE_BASE)
    assert kwargs["params"] == {"offset": 50, "limit": 200}


async def test_get_all_non_list_data_is_empty(mock_aioresponse: aioresponses) -> None:
    """A body without a data list yields no guests."""
    mock_aioresponse.get(re.compile(re.escape(LOCAL_BASE) + r"\?.*"), payload={"data": {}})
    async with _local() as client:
        assert await client.hotspot_guests.get_all(SITE) == []


async def test_get_all_invalid_record_fails_without_leaking(
    mock_aioresponse: aioresponses,
) -> None:
    """A malformed guest fails the read; the error names fields, not values."""
    bad = {**GUEST_DOC, "macAddress": None}
    mock_aioresponse.get(re.compile(re.escape(LOCAL_BASE) + r"\?.*"), payload={"data": [bad]})
    async with _local() as client:
        with pytest.raises(UniFiResponseError) as err:
            await client.hotspot_guests.get_all(SITE)

    message = err.value.message
    assert "macAddress" in message or "mac_address" in message
    for secret in (PASSWORD, EMAIL, "Jane"):
        assert secret not in message
    assert err.value.__cause__ is None
    assert err.value.__context__ is None


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"offset": -1}, "offset"),
        ({"offset": True}, "offset"),
        ({"offset": 1.5}, "offset"),
        ({"limit": 201}, "limit"),
        ({"limit": -1}, "limit"),
        ({"limit": False}, "limit"),
    ],
)
async def test_get_all_rejects_bad_paging_before_io(
    mock_aioresponse: aioresponses, kwargs: dict[str, Any], match: str
) -> None:
    """Out-of-range paging is rejected without sending a request."""
    async with _local() as client:
        with pytest.raises(UniFiValidationError, match=match):
            await client.hotspot_guests.get_all(SITE, **kwargs)
    assert not mock_aioresponse.requests


# --- Endpoint: single guest ---------------------------------------------------


async def test_get_local_and_remote(mock_aioresponse: aioresponses) -> None:
    """get reads one guest over both connection types."""
    mock_aioresponse.get(f"{LOCAL_BASE}/{GUEST}", payload=GUEST_DOC)
    mock_aioresponse.get(f"{REMOTE_BASE}/{GUEST}", payload={"data": GUEST_DOC})
    async with _local() as client:
        assert (await client.hotspot_guests.get(SITE, GUEST)).id == GUEST
    async with _remote() as client:
        assert (await client.hotspot_guests.get(SITE, GUEST)).id == GUEST


async def test_get_empty_body_is_not_found(mock_aioresponse: aioresponses) -> None:
    """A body without a guest raises UniFiNotFoundError."""
    mock_aioresponse.get(f"{LOCAL_BASE}/{GUEST}", payload={})
    async with _local() as client:
        with pytest.raises(UniFiNotFoundError):
            await client.hotspot_guests.get(SITE, GUEST)


async def test_get_propagates_http_errors(mock_aioresponse: aioresponses) -> None:
    """Auth failures are raised, not swallowed."""
    mock_aioresponse.get(f"{LOCAL_BASE}/{GUEST}", status=401, payload={"message": "no"})
    async with _local() as client:
        with pytest.raises(UniFiAuthenticationError):
            await client.hotspot_guests.get(SITE, GUEST)


@pytest.mark.parametrize(
    "bad_id",
    ["", "   ", "a/b", "..", ".", "a\\b", "a\x00b", "a?b=1", "a#b", "a%2Fb", "x" * 257, 123],
)
async def test_bad_ids_are_rejected_before_io(mock_aioresponse: aioresponses, bad_id: str) -> None:
    """IDs that would change the path are rejected, and never echoed in the error."""
    async with _local() as client:
        with pytest.raises(UniFiValidationError) as err:
            await client.hotspot_guests.get(SITE, bad_id)
        with pytest.raises(UniFiValidationError):
            await client.hotspot_guests.get_all(bad_id)
    if isinstance(bad_id, str) and len(bad_id.strip()) > 2:
        assert bad_id not in err.value.message
    assert not mock_aioresponse.requests


async def test_non_uuid_ids_in_the_allowed_set_pass(mock_aioresponse: aioresponses) -> None:
    """IDs are not limited to UUIDs: any unreserved URL characters are sent as-is."""
    mock_aioresponse.get(f"{LOCAL_BASE}/guest_1.a~b-c", payload=GUEST_DOC)
    async with _local() as client:
        await client.hotspot_guests.get(SITE, "guest_1.a~b-c")
    _, url, _ = _only_request(mock_aioresponse)
    assert url.raw_path.endswith("/hotspot/guests/guest_1.a~b-c")


# --- Endpoint: unauthorize ----------------------------------------------------


async def test_unauthorize_one_guest(mock_aioresponse: aioresponses) -> None:
    """unauthorize sends DELETE for the guest and returns the typed count."""
    mock_aioresponse.delete(f"{LOCAL_BASE}/{GUEST}", payload={"unauthorizedGuestDeviceCount": 1})
    async with _local() as client:
        result = await client.hotspot_guests.unauthorize(SITE, GUEST)

    assert isinstance(result, HotspotGuestUnauthorizationResult)
    assert result.unauthorized_guest_device_count == 1
    method, _, _ = _only_request(mock_aioresponse)
    assert method == "DELETE"


async def test_unauthorize_by_filter_remote(mock_aioresponse: aioresponses) -> None:
    """unauthorize_by_filter sends the filter as a query parameter."""
    mock_aioresponse.delete(
        re.compile(re.escape(REMOTE_BASE) + r"\?.*"),
        payload={"data": {"unauthorizedGuestDeviceCount": 3}},
    )
    filter_str = f"authorization.voucherId.eq({VOUCHER})"
    async with _remote() as client:
        result = await client.hotspot_guests.unauthorize_by_filter(SITE, filter_str)

    assert result.unauthorized_guest_device_count == 3
    _, url, kwargs = _only_request(mock_aioresponse)
    assert url.with_query(None) == URL(REMOTE_BASE)
    assert kwargs["params"] == {"filter": filter_str}


@pytest.mark.parametrize("bad_filter", ["", "  ", None])
async def test_unauthorize_by_filter_requires_a_filter(
    mock_aioresponse: aioresponses, bad_filter: Any
) -> None:
    """A blank filter never reaches the console."""
    async with _local() as client:
        with pytest.raises(UniFiValidationError, match="filter"):
            await client.hotspot_guests.unauthorize_by_filter(SITE, bad_filter)
    assert not mock_aioresponse.requests


async def test_unauthorize_malformed_response(mock_aioresponse: aioresponses) -> None:
    """A response without the count is reported, not guessed."""
    mock_aioresponse.delete(f"{LOCAL_BASE}/{GUEST}", payload={})
    async with _local() as client:
        with pytest.raises(UniFiResponseError) as err:
            await client.hotspot_guests.unauthorize(SITE, GUEST)
    assert "unauthorizedGuestDeviceCount" in err.value.message


# --- Endpoint: personal WiFi password ---------------------------------------


async def test_create_personal_wifi_password(
    mock_aioresponse: aioresponses, caplog: pytest.LogCaptureFixture
) -> None:
    """The POST returns the typed password, and the password is never logged."""
    caplog.set_level(logging.DEBUG, logger="unifi_official_api")
    mock_aioresponse.post(
        f"{LOCAL_BASE}/{GUEST}/personal-wifi-password",
        status=201,
        payload={"chosenByGuest": False, "ssid": "Hotel Guests", "password": PASSWORD},
    )
    async with _local() as client:
        result = await client.hotspot_guests.create_personal_wifi_password(SITE, GUEST)

    assert isinstance(result, HotspotGuestPersonalWifiPassword)
    assert result.password == PASSWORD
    assert result.ssid == "Hotel Guests"
    method, _, kwargs = _only_request(mock_aioresponse)
    assert method == "POST"
    assert kwargs.get("json") is None
    assert PASSWORD not in caplog.text
    assert GUEST not in caplog.text
    assert "guests/personal-wifi-password" in caplog.text


async def test_create_personal_wifi_password_empty_response(
    mock_aioresponse: aioresponses,
) -> None:
    """An empty 201 is reported as malformed: the password may still exist."""
    mock_aioresponse.post(f"{REMOTE_BASE}/{GUEST}/personal-wifi-password", status=201, payload={})
    async with _remote() as client:
        with pytest.raises(UniFiResponseError) as err:
            await client.hotspot_guests.create_personal_wifi_password(SITE, GUEST)
    assert "may have been created" in err.value.message


async def test_delete_personal_wifi_password(mock_aioresponse: aioresponses) -> None:
    """The DELETE succeeds on the spec's empty 200 body."""
    mock_aioresponse.delete(f"{LOCAL_BASE}/{GUEST}/personal-wifi-password", payload={})
    async with _local() as client:
        assert await client.hotspot_guests.delete_personal_wifi_password(SITE, GUEST) is True
    method, _, _ = _only_request(mock_aioresponse)
    assert method == "DELETE"


async def test_list_never_logs_personal_data(
    mock_aioresponse: aioresponses, caplog: pytest.LogCaptureFixture
) -> None:
    """Debug logging of a guest listing carries neither PII nor passwords."""
    caplog.set_level(logging.DEBUG, logger="unifi_official_api")
    mock_aioresponse.get(re.compile(re.escape(LOCAL_BASE) + r"\?.*"), payload={"data": [GUEST_DOC]})
    async with _local() as client:
        await client.hotspot_guests.get_all(SITE, filter_str=f"guestDetails.email.eq('{EMAIL}')")
    for secret in (PASSWORD, EMAIL, "Jane", "Doe", SITE):
        assert secret not in caplog.text


# --- Network 11.1.61 changed schemas ----------------------------------------


def test_firewall_policy_accepts_domain_source_filter() -> None:
    """A DOMAIN source traffic filter (with a 10,000-domain list) passes through intact."""
    from unifi_official_api.network.models import FirewallRule

    domains = [f"host{i}.example.com" for i in range(10_000)]
    source = {
        "zoneId": "zone-1",
        "trafficFilter": {
            "type": "DOMAIN",
            "domainFilter": {"type": "SPECIFIC", "domains": domains},
            "portFilter": {"type": "PORTS", "items": [{"type": "PORT_NUMBER", "value": 443}]},
        },
    }
    rule = FirewallRule.model_validate({"id": "policy-1", "name": "Block", "source": source})
    assert rule.source == source
    assert (
        rule.model_dump(by_alias=True)["source"]["trafficFilter"]["domainFilter"]["domains"]
        == domains
    )


async def test_network_references_accept_wan_resource_type(
    mock_aioresponse: aioresponses,
) -> None:
    """A WAN reference group is returned as-is."""
    network = "a1b2c3d4-0000-4000-8000-000000000001"
    payload = {"referenceResources": [{"resourceType": "WAN", "referenceCount": 1}]}
    mock_aioresponse.get(
        f"https://192.168.1.1/proxy/network/integration/v1/sites/{SITE}"
        f"/networks/{network}/references",
        payload=payload,
    )
    async with _local() as client:
        assert await client.networks.get_references(SITE, network) == payload


def test_voucher_id_reaches_guest_authorization() -> None:
    """voucherId is typed on GuestAuthorizationDetails and optional."""
    auth = GuestAuthorizationDetails.model_validate(GUEST_DOC["authorization"])
    assert auth.voucher_id == VOUCHER
    assert "voucher_id" not in (auth.model_extra or {})


def test_authorization_method_rejects_non_strings() -> None:
    """Only strings are matched case-insensitively."""
    assert GuestAuthorizationMethod("other") is GuestAuthorizationMethod.OTHER
    with pytest.raises(ValueError):
        GuestAuthorizationMethod(5)  # type: ignore[arg-type]
