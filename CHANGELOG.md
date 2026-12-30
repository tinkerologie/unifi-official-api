# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [3.11.1] - 2026-12-30

### Security

- Never log the body of a classic `rest/networkconf` response: `list_vpn_clients()`, `list_site_to_site_vpns()`, `get_vpn_client()`, `update_vpn_client()`, and `get_legacy_all()` now pass `log_body=False` so VPN passwords, private keys, and configuration files cannot appear in DEBUG logs.
- Keep only the console's validated `api.err.*` error code (and drop the raw response body) when `VpnClientsEndpoint` raises `UniFiResponseError` for a rejected request.
- Omit raw `response_body` from HTTP 4xx/5xx exceptions (`UniFiNotFoundError`, `UniFiRateLimitError`, `UniFiResponseError`) whenever a request specifies `log_body=False`, while still extracting validated `api_error_code`.
- Add VPN, IPsec, RADIUS, and WAN credential field names (`openvpn_username`, `x_openvpn_password`, `openvpn_configuration`, `wireguard_client_configuration_file`, `x_wireguard_private_key`, `wireguard_client_preshared_key`, `x_ipsec_pre_shared_key`, `x_radius_secret`, `x_wan_password`) to `SENSITIVE_CREDENTIAL_KEYS` for transport log redaction and downstream diagnostics.
- Restrict `VpnClient.__repr_args__()` to declared fields so `repr()` / `str()` never prints extra VPN credential fields.

## [3.11.0] - 2026-12-29

### Added

- Add the pure `parse_port_metrics(legacy_device)` helper (exported from `unifi_official_api.network` and `unifi_official_api.network.models` next to `parse_outlet_metrics`) so consumers that already hold `/stat/device` data can normalize per-port PoE, byte and system metrics without the extra per-device request; `DevicesEndpoint.get_port_metrics()` now delegates to it with identical results (#149).
- Add `NetworksEndpoint.get_legacy_network_config_bundle(site_name)` and the frozen `LegacyNetworkConfigBundle` dataclass: one `rest/networkconf` read (with `log_body=False`) returns the VPN clients, site-to-site VPNs and WAN configurations that `list_vpn_clients()`, `list_site_to_site_vpns()` and `get_legacy_wan_configs()` return from three; its VPN clients hold only the fields `VpnClient` declares, so no password or private key is kept; an invalid WAN record sets `wan_configs=None` and `wan_error` without failing the VPN views (#149).

## [3.10.2] - 2026-12-27

### Fixed

- Auto-paginate `DevicesEndpoint.get_all()` and `DevicesEndpoint.get_pending_adoption()` across all pages (`page_size=100`) when `offset` and `limit` are omitted so sites with more than 25 adopted or pending Network devices are no longer truncated at the Network Integration API's default 25-item limit (#146, tinkerologie/ha-unifi-insights#638).
- Auto-paginate the remaining 16 Network Integration API list methods (`SitesEndpoint.get_all`, `WifiEndpoint.get_all`, `NetworksEndpoint.get_all`, `FirewallEndpoint.list_zones`, `ACLEndpoint.get_all`, `DNSEndpoint.get_all`, `HotspotGuestsEndpoint.get_all`, `ResourcesEndpoint.get_wan_interfaces` / `get_vpn_tunnels` / `get_vpn_servers` / `get_radius_profiles` / `get_device_tags`, and `TrafficEndpoint.get_all_lists` / `get_dpi_categories` / `get_dpi_applications` / `get_countries`) via a shared `list_paginated` helper while preserving single-page manual pagination when `offset` or `limit` is supplied, per-endpoint ADR-0004 validation, transport flags, and explicit `limit` clamping/validation (#147).
- Preserve parsed items from unwrapped list responses during auto-pagination and guard loop termination against missing/non-integer/boolean `totalCount` and non-positive/boolean `count` while continuing past controller-enforced page caps smaller than `page_size` (#146, #147).

### Changed

- Unify `ACLEndpoint.get_all`, `DNSEndpoint.get_all`, and `HotspotGuestsEndpoint.get_all` pagination parameter defaults from `offset=0, limit=25` to `offset=None, limit=None` so bare calls auto-paginate consistently with all other Network list methods while keeping explicit single-page calls and `HotspotGuestsEndpoint` bounds validation intact (#147).
- Document the Network Integration API pagination contract in `docs/adr/0008-automatic-pagination-for-network-list-endpoints.md` and define `Page envelope` and `Page method` in `GLOSSARY.md` (#147).

## [3.10.1] - 2026-12-23

### Fixed

- Parse finite non-negative numeric strings (including `"0"`, `"0.0"`, and whitespace-padded values) for `SpeedtestResult.download_mbps`, `upload_mbps`, and `latency_ms` (and their firmware aliases), preserving `0.0` while continuing to coerce blanks, booleans, non-numeric, negative, non-finite, and overflow values to `None` (#144).
- Include `"cmd": "speedtest"` alongside `"interface_name"` in the targeted per-WAN speedtest route 1 (`devmgr_speedtest`, `POST /cmd/devmgr/speedtest`) JSON payload in `SpeedtestEndpoint.trigger()` (keeping `mac` omitted and leaving routes 2, 3, and whole-gateway triggers unchanged) to match UniFi Network 11.1.61+ web UI requests (#144).

## [3.10.0] - 2026-12-19

### Added

- Add `UniFiNetworkReferencesUnavailableError` (a `UniFiResponseError`, exported from `unifi_official_api`), raised by `NetworksEndpoint.get_references` when the console answers HTTP 500. UniFi Network 11.1.61 does this for some networks with `api.unexpected-error`; the error keeps `status_code`, `response_body` and `api_error_code` and chains the original error, so existing `except UniFiResponseError` handlers are unaffected (#139).

### Changed

- HTTP error responses now set `api_error_code` on `UniFiResponseError`, `UniFiNotFoundError`, `UniFiRateLimitError` and `UniFiAuthenticationError` from the Integration API error envelope's `code` (for example `api.unexpected-error`), for both JSON and binary requests. Only a short lowercase code from a body that also carries `statusCode` is kept; it was always `None` before (#139).

### Security

- Redact `requestPath` in logged response bodies: Integration API error bodies echo the request path, which carries site and resource IDs that route labels keep out of debug logs (#139).

## [3.9.0] - 2026-12-19

### Added

- Add `NetworksEndpoint.get_legacy_wan_configs(site_name)`, `LegacyWanConfig`, and `WanLoadBalanceType` (exported from `unifi_official_api.network` and `unifi_official_api.network.models`) to read allowlisted non-secret WAN identity and load-balancing configuration from Classic `rest/networkconf` across local and remote connections while stripping sensitive credential fields (#133, tinkerologie/ha-unifi-insights#607).
- Add typed Protect NVR doorbell settings (`DoorbellCustomImage`, `NvrDoorbellSettings`, `NVR.doorbell_settings` aliased to `doorbellSettings`) preserving ordered `customMessages` / `customImages`, empty lists (`[]`), and omitted `None` values (#134, tinkerologie/ha-unifi-insights#609).
- Add strict `CameraLedSettings` (`Camera.led_settings` aliased to `ledSettings`) without injecting unset keys into `model_dump()`, and `CamerasEndpoint.set_led_settings()` for partial single- or multi-key `ledSettings` `PATCH` updates across local and remote connections (#134, tinkerologie/ha-unifi-insights#609).
- Add `UniFiNetworkClient.hotspot_guests` (`HotspotGuestsEndpoint`) for the Network 11.1.61 Hotspot Guests API: `get_all` (offset, limit up to 200, filter), `get`, `unauthorize`, `unauthorize_by_filter` (rejects a blank filter before sending), `create_personal_wifi_password` and `delete_personal_wifi_password`, over local and remote connections. New models `HotspotGuest`, `HotspotGuestDetails`, `HotspotGuestPersonalWifiPassword`, `HotspotGuestUnauthorizationResult`, `GuestAuthorizationDetails` (with `voucher_id`), `GuestAuthorizationUsage` and `GuestAuthorizationMethod`. Guest IDs and site IDs are checked against unreserved URL characters before any request; bodies are never logged, and the WiFi password and the guest's portal details are left out of `repr()` (#132).

### Changed

- Pin the Network Integration API spec to 11.1.61 (`NETWORK_SPEC_VERSION`), replacing the vendored 11.0.97 OpenAPI fixture. Firewall policy `DOMAIN` source traffic filters and `WAN` network reference groups already pass through unchanged (#132).
- The previously untyped extras `Camera.ledSettings` and `NVR.doorbellSettings` are now the typed fields `Camera.led_settings` and `NVR.doorbell_settings` (aliases `ledSettings` / `doorbellSettings`), following the same pattern as `Camera.lcd_message` in 3.8.0; attribute or subscript access to the old extras must move to the typed fields, while `model_dump(by_alias=True)` output keeps the same keys and original field presence. `include` / `exclude` filters for these fields must now use the field names (`led_settings`, `doorbell_settings`) even with `by_alias=True`; the camelCase key is no longer matched (#134, tinkerologie/ha-unifi-insights#609).

## [3.8.0] - 2026-12-15

### Added

- Add typed Protect doorbell LCD message support: `LcdMessageType`, `LcdMessage`, `LCD_MESSAGE_MAX_TEXT_LENGTH`, `Camera.lcd_message` (aliased to `lcdMessage`), new `CameraType` entries (`UVC G4 Doorbell Pro PoE`, `UVC G6 Entry`, `UVC G6 Pro Entry`), and `CamerasEndpoint.set_lcd_message()` supporting `DO_NOT_DISTURB`, `LEAVE_PACKAGE_AT_DOOR`, `CUSTOM_MESSAGE`, and `IMAGE` with three-state `resetAt` serialization (omitted, explicit JSON `null`, or Unix milliseconds from `int` / timezone-aware `datetime`) (tinkerologie/ha-unifi-insights#497).

### Fixed

- Map UNAS Pro 4 firmware 6.1.8 Drive storage keys in `DrivePhysicalDisk` (`slotId` -> `bay`, `state` fallback -> `status`, `badSectorCount` -> `bad_sectors` including nested `smart`), `DriveCacheSlot` (`slotId` -> `slot`), and `DriveStoragePool` (`capacity` -> `total_bytes`, `usage` -> `used_bytes`, and non-cache `raidGroups[].currentLevel` / `preferLevel` fallback -> `raid_level`) while preserving existing alias precedence and `0` byte counts (tinkerologie/ha-unifi-insights#579, tinkerologie/ha-unifi-insights#580).

## [3.7.0] - 2026-12-14

### Added

- Add `UniFiNetworkClient.speedtest` (`SpeedtestEndpoint`) with `get_history(site_name)` for per-WAN v2 speedtest history (`GET /v2/api/site/{site}/speedtest`) and `trigger(site_name, device_mac, *, interface_name=None)` supporting whole-gateway `cmd/devmgr` speedtests and a 3-endpoint targeted per-WAN fallback chain across local and remote Site Manager connector connections (#125, #126).
- Add typed `SpeedtestResult` and `SpeedtestTriggerResult` Pydantic models normalizing throughput (Mbps), latency (ms), millisecond/second/ISO timestamps, WAN network group, and interface fields with `extra="allow"` forward compatibility (#125, #126).
- Add `UniFiAPIError` (subclass of `UniFiResponseError`) and detect HTTP 200 Classic API `meta.rc == "error"` envelopes on Classic command and speedtest routes, preserving the controller's `meta.msg` (#125, #126).

## [3.6.0] - 2026-12-12

### Added

- Retry idempotent `GET` requests (both JSON and binary reads) at most once after transient HTTP `502`, `503`, or `504` gateway responses using 250–750 ms jitter (or a valid `Retry-After` up to 5 seconds), sharing the single retry attempt budget with `429` handling without deferring the shared request budget (#121).

### Fixed

- Decode valid JSON object/array payloads returned on `2xx` responses with mismatched `Content-Type` headers, distinguish malformed/truncated JSON from non-JSON HTML responses (preserving `json.JSONDecodeError` as the exception cause and warning even on `expected_unsupported` endpoints), omit raw paths, redirect targets, and response bodies from parse-failure diagnostics in favor of safe route labels and media-family metadata, and suppress response body logging on `ClientsEndpoint.get_active_legacy` (#122).

## [3.5.0] - 2026-12-03

### Added

- `UniFiDriveClient` (exported as `unifi_official_api.UniFiDriveClient` and `unifi_official_api.drive.UniFiDriveClient`) for read-only local UniFi Drive monitoring using device `X-API-Key` authentication and an injected `aiohttp.ClientSession` (#106, #107, #109).
- UniFi Drive endpoints and defensive Pydantic v2 models (`DriveBaseModel`, `DriveSystemInfo`, `DriveDeviceInfo`, `DriveNetworkIO`, `DriveFanControl`, and storage pool/disk/SMART models) covering `GET /api/system`, `GET /proxy/drive/api/v2/storage`, `GET /proxy/drive/api/v2/systems/device-info`, `GET /proxy/drive/api/v2/systems/network-io`, and `GET /proxy/drive/api/v2/systems/fan-control` (#106, #107, #108, #109).
- UniFi OS reverse-proxy transport handling with `allow_redirects=False` that classifies `3xx` UI redirects and `2xx` HTML boot/update pages as retryable `UniFiConnectionError` while reserving `UniFiAuthenticationError` for `401`/`403` refusals (#106, #107).

### Notes

- The v1 UniFi Drive endpoints and models were verified against sanitized fixtures rather than live UNAS hardware (#106).

## [3.4.0] - 2026-12-03

### Added

- `ExternalArmProfilesEndpoint.create()` and `update()` accept `pin_codes`, a list of at most 50 PINs (Protect 7.4.112). Each item is an `ExternalArmProfilePinCode` with a `title` of 1 to 100 characters and a `code` of 4 digits. Titles must be unique, ignoring case, and codes must be unique. On `update()`, the list replaces every PIN of the profile, and `None` or `[]` clears them. A malformed list, or `pin_code` and `pin_codes` together, raises `ValueError` before a request. The error never quotes a PIN (#104).
- `ExternalArmProfile.arms_without_pin` and `skips_pin_lockout` (Protect 7.4.112). Older consoles leave them `None` (#104).
- `FobKeypadSettings` reads the Arm and Night key indicator settings (Protect 7.4.112): `arm_indicator_enabled`, `arm_indicator_interval`, `arm_indicator_brightness`, `night_indicator_enabled`, `night_indicator_interval` and `night_indicator_brightness`. The fields are optional and have no range checks, so an out-of-range value does not cause the fob to be dropped (#104).

### Changed

- Set `PROTECT_SPEC_VERSION` to `7.4.114` and replace the vendored Protect OpenAPI fixture. The 7.4.114 document is byte-identical to 7.4.112, which added the PIN and keypad fields above. It adds no operations and removes none (#104).

### Deprecated

- The `pin_code` parameter of `ExternalArmProfilesEndpoint.create()` and `update()`. Protect 7.4.112 deprecates `pin_code` in favour of `pin_codes`. The parameter still works. Per the spec, Protect stores it as one PIN titled "PIN 1", and `update()` with `pin_code` fails with a conflict when the profile has more than one PIN. The library does not issue a `DeprecationWarning` (#104).

### Notes

- The 7.4.112 changes were checked against the published OpenAPI document only. They were not verified on a live console, because writing PINs changes a live security system (#104).

## [3.3.1] - 2026-11-30

### Added

- `DevicesEndpoint.set_led_brightness(site_name, device_id, brightness)` sets the status LED brightness percentage (`0..100`) on a Network device, for status LED brightness control in `ha-unifi-insights` (tinkerologie/ha-unifi-insights#523). Sends `PUT` to the classic `rest/device/{_id}` route with `{"led_override_color_brightness": brightness}` only. Booleans, non-integers, and out-of-range values raise `ValueError` before a request. `device_id` is the legacy `_id` from `/stat/device` (#102).

## [3.3.0] - 2026-11-12

### Added

- `DevicesEndpoint.set_led_override(site_name, device_id, mode)` sets the status LED override on a Network device, for status LED control in `ha-unifi-insights` (tinkerologie/ha-unifi-insights#504). The Integration API has no LED setting, so the method sends `PUT` to the classic `rest/device/{_id}` route with `{"led_override": mode}` only. `mode` is `"on"`, `"off"`, or `"default"`. Other values raise `ValueError` before a request. `device_id` is the legacy `_id` from `/stat/device` (#92).

## [3.2.0] - 2026-11-11

### Added

- Add controller-wide Network 11 statistics support through `client.stats.get_source()` and `get_recent_series()` on local and remote connections. Typed series report additive byte totals and the actual duration of each bucket (#90).
- `SpeakersEndpoint.stop_siren(speaker_id, site_id=None)` stops a siren playing on a speaker (`POST /speakers/{id}/stop-siren`) and returns `True` after the documented 204. An offline speaker or firmware too old for siren raises `UniFiResponseError` (#87).
- `ExternalArmProfilesEndpoint`, exposed as `client.external_arm_profiles`, manages arm profiles owned by the external alarm manager: `get_all`, `get_all_result`, `get`, `create`, `update`, `arm`, `disarm` and `delete` under `/external/arm-profiles`. `update` keeps an omitted field distinct from an explicit `null`, and every request sends `log_body=False` (#87).
- `ProtectWebSocket.subscribe_updates(model_keys)` sends one `modelKeys` query pair per key to `/subscribe/updates`. Pass each key as a separate item. The subscription yields raw add, update and remove messages (#87).
- `ExternalArmProfile` and `ExternalArmProfileState` model the external alarm manager response. Only `id` is required, extras are kept, and PIN-spelled keys (`pin`, `pin_code`, `pinCode`, `pincodes`) are removed from nested mappings, lists, tuples and sets on validation, assignment and `model_copy()`. Representations, dumps and validation errors never quote a PIN (#87).
- `VideoMode.ANTI_FLICKER` (`antiFlicker`), `Sensor.is_mounted_incorrectly` (`isMountedIncorrectly`) and the read-only `NVR.use_external_alarm_manager` property (`featureFlags.useExternalAlarmManager`) (#87).
- Site Manager ISP metrics models expose host and site records, timestamped periods, and WAN measurements. Typed ISP requests accept timezone-aware timestamps and per-site queries. Query results expose `status` and `message`. (#86)
- Mobility `devices.get_all()` accepts `limit` and `offset` for a single typed page. (#86)

### Changed

- Complete the ASD-STE100 Issue 9 review of the core technical guides.
- Correct the Python requirement, API inventory, and quick-start examples. (#81)
- Site Manager `hosts.get_all()` sends the Python `limit` argument as `pageSize`. The typed sites and devices pages and the connection validation probe still send `limit`. (#86)
- Mobility typed reads raise `UniFiValidationError` before the request when a workspace or device ID is unsafe. (#86)
- Typed Site Manager ISP reads raise a sanitized `UniFiResponseError` for malformed period samples. The ISP documentation describes the `5m` and `1h` aggregation intervals. (#86)

### Documentation

- Add ASD-STE100 Issue 9 to the contributor guide. Update the glossary and the API usage guidance. (#81)

### Notes

- Read the external alarm manager flag through `nvr.use_external_alarm_manager`, not `nvr.feature_flags.use_external_alarm_manager`. `feature_flags` remains a dictionary so existing indexing, mutation and dumps do not change (#87).
- `Sensor.model_dump()` now includes `is_mounted_incorrectly` (`isMountedIncorrectly` with `by_alias=True`, or with no alias in a plain dump) (#87).
- Verified read-only against a live Protect 7.4.96 NVR: `nvr.use_external_alarm_manager`, sensor and camera parsing, `external_arm_profiles.get_all_result()` and `get()` (no PIN in output), and the `subscribe_updates` handshake with `modelKeys`. Not verified live: `speakers.stop_siren` (the test system has no speakers), external profile `arm`/`disarm`/`create`/`update`/`delete` (they change a live security system), and the payloads of `subscribe_updates` messages (no message arrived in the test window) (#87).

## [3.1.0] - 2026-11-07

### Added

- Protect and Mobility clients can share an explicit request budget across clients that use the same server quota. The budget coordinates request starts and short rate-limit cooldowns (#77).

- Protect listing endpoints can return a `ProtectListResult` from `get_all_result()`. Each result contains a tuple of records, the number of rejected records, and completeness for that request (#76).

- Added a domain glossary and six retrospective architecture decision records, with source and test references, covering transport ownership, application routing, typed models, response validation, rate limiting, and optional talkback workers. Contributor entry points link to both. Runtime behavior is unchanged (#73).

### Changed

- Changing `__version__` on `main` now releases that version automatically, unless PyPI already has it.

### Fixed

- Protect listing warnings report the item position and declared field names when a record fails validation. Returned records and completeness keep their existing behavior (#75).

## [3.0.1] - 2026-11-01

### Added

- `FirewallRule.report_flow_enabled` (`reportFlowEnabled`, Network 11.0.97): whether Insights Flows reports traffic matched by the policy. It is `None` when the console does not report it, as on Network before 11.0.97. `rule.reportFlowEnabled` keeps working as a read-only alias; `model_dump()` now writes the key as `report_flow_enabled` (pass `by_alias=True` for `reportFlowEnabled`), as it does for `logging_enabled` (#66).
- `FirewallEndpoint.patch_rule()` takes `report_flow_enabled`. Pass `reportFlowEnabled=...` to `create_rule()` and `update_rule()` as before; `create_rule()` leaves it to the console, which defaults it to true (#66).
- A scheduled workflow checks developer.ui.com on the 1st and 15th of each month for Network, Protect, InnerSpace, Mobility, Site Manager and Carrier Fabric API versions newer than the pinned `*_SPEC_VERSION` constants. It opens an issue labeled `bug` or `enhancement` only when the new OpenAPI spec differs in more than documentation, and never reports the same version twice (#64).

### Changed

- The Network spec pin moves to 11.0.97: `NETWORK_SPEC_VERSION` is `"11.0.97"` and the conformance test checks against the vendored 11.0.97 document. No operation changed; the radio changes (`txPowerMode`, 0.9 GHz, `802.11ah`) pass through the untyped radio dictionaries unchanged (#66).
- `FirewallEndpoint.patch_rule()`'s `logging_enabled` is now optional. Only the fields you pass are sent, and calling it with neither field raises `ValueError` before any request (#66).
- One `SwitchStack` model now serves both `/switching/switch-stacks` endpoints: `network.models.switching` re-exports the classes from `network.models.stack`, so `switching.SwitchStack` and `stack.SwitchStack` are the same class. `switching.SwitchStack.lags` is now `list[SwitchStackLag]` instead of `list[dict[str, Any]]` (#68).

### Deprecated

- `SwitchStack.members` is the Network 10.4.57 shape. It still parses and defaults to an empty list, and it will be removed in the next major release; read `SwitchStack.units` instead (#68).

### Fixed

- Switch stack models follow the Network 11.0.97 `IntegrationSwitchStackDto` shape: `SwitchStack.device_id` (`deviceId`) and the `units` list are typed by `SwitchStackUnit` (`id`, `mac_address`, `order`, `role` as `SwitchStackUnitRole`), and stack LAG members carry `unitId` / `unitMacAddress` beside `portIdxs`. A v11 response no longer leaves those fields as untyped extras (#68).
- Enum-or-`str` model fields now validate known values into their `StrEnum` member instead of always keeping the plain string: a `Device.state` of `"ONLINE"` is a `DeviceState.ONLINE`, and unknown values still parse as `str` so newer firmware keeps working. The case-normalising `_missing_` hooks on `DNSPolicyType`, `ClientType`, `FirewallAction`, `InnerSpaceMountType` and `SwitchStackUnitRole` now run during validation, so `"a_record"` becomes `DNSPolicyType.A_RECORD`, which equals `"A_RECORD"`; code comparing a raw lowercase string to one of those fields sees the canonical value. `model_dump()` returns the enum member (equal to its string value), while `model_dump(mode="json")` and `model_dump_json()` still write plain strings. `FirewallRule.action` keeps its `dict` / `FirewallActionConfig` handling unchanged (#70).

## [3.0.0] - 2026-10-22

A breaking release (#44, #45, #46, #47). Upgrading from 2.x:

- Drop calls to the Protect methods that never worked against a console (listed under **Removed**); use `ptz_goto_preset()` / `ptz_patrol_*()` for PTZ and `websocket.subscribe_events()` for events.
- Drop `width=` / `height=` from `cameras.get_snapshot()`; pass `channel="main"` or `channel="package"` instead.
- Catch `UniFiNotFoundError` / `UniFiResponseError` / `UniFiError` where you caught `ValueError` or pydantic `ValidationError` from an API call, and `UniFiResponseError` plus `UniFiAuthenticationError` (or simply `UniFiError`) where you caught `UniFiConnectionError` for an HTTP error on a snapshot or download: a 401 or 403 raises `UniFiAuthenticationError`, which is not a `UniFiResponseError`.
- Pass device, alarm hub and arm profile settings as keyword arguments, never as a dict in the `site_id` position.
- Create `TalkbackStream(session, url, loop=...)` or `executor=...` by keyword, and read `media_source` instead of `media_url`.

### Added

- A test vendors the Protect 7.3.70 OpenAPI spec and fails when any public Protect method sends an operation the spec does not document, or when a `build_api_path` call site is not exercised (#44).
- `CamerasEndpoint.get_snapshot()` takes a `channel` argument (`"main"` or `"package"`) and sends it as the spec's `channel` query parameter, so the package camera of a doorbell with `hasPackageCamera` can be captured (#45).
- A test vendors the Network 10.6.106 OpenAPI spec and fails when any public Network method sends an Integration API operation the spec does not document, when a method outside an explicit list calls the legacy controller API (`/api`, `/v2/api`), or when a path-builder call site is not exercised. Every current Integration API call is in the spec, so no Network method is removed.

### Changed

- `TalkbackStream` documents its `loop` and `executor` keywords: the worker runs in a dedicated daemon thread unless `executor` (an awaitable-returning callable such as `hass.async_add_executor_job`) is given (#47).
- `pre-commit run --all-files` passes again on Python 3.14: every hook is updated to its current release, mypy checks the whole package like CI, pyupgrade targets 3.13 so it keeps `from __future__ import annotations`, and `tests/fixtures/` is no longer checked as test modules.
- **Breaking:** `CamerasEndpoint.get_snapshot()` no longer accepts `width` and `height`; it ignored them, because the Protect API cannot resize snapshots. Remove the arguments and resize the returned image yourself if needed (#45).
- **Breaking:** `get()` on the shared Protect device endpoints raises `UniFiNotFoundError` (status 200) when the response holds no resource with an `id`, and `UniFiResponseError` (status 200, field names only) when the resource fails validation, instead of `ValueError` or a raw pydantic `ValidationError` (#46). Migration: catch `UniFiNotFoundError` / `UniFiError` instead of `ValueError`.
- `get()` and `update()` on the shared Protect device endpoints also read a response that is a bare JSON list, not only a `data`-wrapped one (#46).
- `update()` on the shared Protect device endpoints no longer raises "Failed to update" after a successful `PATCH` whose body holds no resource with an `id` or fails validation: the write has been applied, so the resource is re-fetched with `get()` and returned. A body with a valid resource is returned as is (#46). Migration: none; errors from the re-fetch are `UniFiError` subclasses.
- **Breaking:** single-record reads across the package raise `UniFiNotFoundError` (status 200) when a successful response holds no record (for Protect, Site Manager, Mobility and `switching` reads: no record with an `id`), instead of `ValueError`: Protect `cameras`, `chimes`, `lights`, `liveviews`, `nvr`, `sensors`, `users`, `ulp_users`, `viewers`, `alarm_hubs` `get()`, `cameras.get_rtsps_stream()`, `application.get_info()`; Network `devices`, `clients`, `networks`, `wifi`, `dns`, `acl`, `lags`, `stacks`, `vouchers` `get()`, `acl.get_ordering()`, `firewall.get_zone()` / `get_rule()` / `get_policy_ordering()`, `traffic.get_list()`, `lags.get_mc_lag_domain()`, `switching.get_lag()` / `get_mc_lag_domain()` / `get_switch_stack()`, `routes.get_route()`, `vpn_clients.get_vpn_client()`, `UniFiNetworkClient.get_application_info()`; Site Manager `hosts.get()`, `sd_wan.get_config()` / `get_status()`; Mobility `devices.get()`; InnerSpace `application.get_info()`. Read-modify-writes whose read finds nothing (`wifi.update()`, `firewall.update_rule()`, `routes.update_route()`, `vpn_clients.update_vpn_client()`) raise the same. Migration: catch `UniFiNotFoundError` / `UniFiError` instead of `ValueError`.
- **Breaking:** a record that fails validation in any of those reads, or in a create response, raises `UniFiResponseError` (status 200) whose message names the failing fields only, with no chained pydantic `ValidationError`, instead of a raw `ValidationError` or `ValueError("Invalid voucher data ...")`. A record wrapped in a one-item list is read like a bare one. Migration: catch `UniFiResponseError` / `UniFiError` instead of `ValueError` / `ValidationError`.
- **Breaking:** creates whose response holds no valid record (Protect `arm_profiles.create()`, `liveviews.create()`, `cameras.create_talkback_session()`, `pos.ingest_transaction()`, `application.upload_file()`; Network `acl.create()`, `firewall.create_zone()` / `create_rule()`, `dns.create()`, `networks.create()`, `traffic.create_list()`, `wifi.create()`, `vouchers.create()`) raise `UniFiResponseError` (status 200, "may have been created") instead of `ValueError`; without the new ID the record cannot be re-fetched. Migration: catch `UniFiResponseError` / `UniFiError` instead of `ValueError`, and do not blindly retry: the resource may exist.
- Writes acknowledged with an empty, partial or invalid body no longer raise `ValueError("Failed to update ...")`: the write was applied, so the resource is re-fetched and returned. Protect `cameras` / `chimes` / `lights` / `liveviews` / `sensors` / `viewers` / `alarm_hubs` `update()` and `cameras.disable_mic_permanently()` re-fetch with `get()`, `cameras.create_rtsps_stream()` with `get_rtsps_stream()`, and `arm_profiles.update()` searches the arm profile listing; `arm_profiles.update_settings()` returns `True`. Network `acl.update()` / `update_ordering()`, `firewall.update_zone()` / `patch_rule()` / `update_policy_ordering()`, `dns.update()`, `networks.update()` and `traffic.update_list()` re-fetch with their getter. Migration: none; a re-fetch that finds nothing raises `UniFiNotFoundError`.
- **Breaking:** listings that cannot report a skipped item fail on a malformed one with `UniFiResponseError` (status 200, field names only) instead of a raw pydantic `ValidationError`: Network `wifi` / `dns` / `networks` / `acl` / `lags` `get_all()`, `lags.get_mc_lag_domains()`, `firewall.list_zones()`, `traffic.get_all_lists()` / `get_dpi_categories()` / `get_dpi_applications()` / `get_countries()`, `resources.get_wan_interfaces()` / `get_vpn_tunnels()` / `get_vpn_servers()` / `get_radius_profiles()` / `get_device_tags()`, `switching.get_lags()` / `get_mc_lag_domains()` / `get_switch_stacks()`; Protect `liveviews.get_all()`, `application.get_files()`; Site Manager `hosts` / `sites` / `devices` `get_all()`, `sd_wan.get_configs()`, `isp_metrics.get_metrics()` / `query()`; Mobility `workspaces.get_all()` / `get_admins()`, `devices.get_all()`, `clients.get_all()`. `firewall.list_rules()` without `strict` now skips a malformed rule and logs its field names at debug level, like the other lenient rule listings. Migration: catch `UniFiResponseError` / `UniFiError` instead of `ValidationError` / `ValueError`.
- **Breaking:** a malformed record read by `routes.get_route()`, `vpn_clients.get_vpn_client()`, Carrier Fabric `service_plans.get()` / `subscribers.get()` or InnerSpace `project.get()` raises `UniFiResponseError` (status 200, field names only) instead of a raw `ValidationError`. On a miss, `get_route()` and `get_vpn_client()` search the raw listing, so a route or client that fails validation is reported as malformed, not missing. Migration: catch `UniFiResponseError` / `UniFiError`.
- `wifi.update()`, `firewall.update_rule()`, `routes.update_route()` and `vpn_clients.update_vpn_client()` re-fetch the record with their getter when the `PUT` response holds no valid record, instead of returning the payload they sent or raising a raw `ValidationError` for a malformed echo. `static_routes.update_static_route()`, `nat_rules.update_nat_rule()`, `traffic_rules.update_traffic_rule()` and `port_forwards.update_port_forward()` still return the record they sent, but ignore a malformed echo, and raise `UniFiResponseError` (status 200) when the sent record fails validation. After an empty `PATCH`, `arm_profiles.update()` validates the raw listed profile, so one that fails validation raises `UniFiResponseError` instead of `UniFiNotFoundError`. Migration: none; errors are `UniFiError` subclasses.
- **Breaking:** `chimes.set_volume()` / `set_repeat_times()` / `set_ringtone()` raise `UniFiValidationError` when the chime has no paired doorbell, and `UniFiResponseError` (status 200) when its ring settings are incomplete, instead of `ValueError`. Migration: catch `UniFiValidationError` / `UniFiResponseError` / `UniFiError`. `ValueError` is now raised only for invalid arguments before any request (out-of-range volumes, empty IDs, unsupported actions or intervals, invalid UUIDs, inconsistent WiFi/firewall/traffic create arguments).
- **Breaking:** an HTTP error answer to a binary download (Protect `cameras.get_snapshot()` and `UniFiProtectClient._get_binary()`; InnerSpace `get_binary()` and `assets.download()`) is no longer wrapped in `UniFiConnectionError`. It raises what the JSON requests raise: `UniFiAuthenticationError` (401/403), `UniFiNotFoundError` (404), `UniFiRateLimitError` (429 after one retry) or `UniFiResponseError` with `status_code` (any other 4xx/5xx, e.g. 400 for a snapshot the camera cannot take), and the message names the status only. `UniFiConnectionError` / `UniFiTimeoutError` now mean the console could not be reached. Migration: catch `UniFiResponseError` / `UniFiError` instead of `UniFiConnectionError` for HTTP errors.
- The legacy NAT rule, port forward, static route and traffic rule toggles raise `UniFiNotFoundError` with `status_code=200` (was 404) when the listing does not contain the rule: the console answered successfully, as for every other not-found read (#46).

### Removed

- **Breaking:** `TalkbackStream` no longer takes the unused third positional argument; everything after `media_source` is keyword-only, so `TalkbackStream(session, url, hass)` raises `TypeError` (#47). Migration: `TalkbackStream(session, url, loop=hass.loop)` or `TalkbackStream(session, url, executor=hass.async_add_executor_job)`.
- **Breaking:** the `TalkbackStream.media_url` compatibility alias is removed (#47). Migration: read `media_source`.
- **Breaking:** Protect methods that called operations missing from the pinned Protect 7.3.70 OpenAPI spec are removed; a console answered them with 404 (#44):
  - `CamerasEndpoint.restart()` (`POST /cameras/{id}/restart`). The official API cannot restart a camera; drop the call.
  - `CamerasEndpoint.ptz_move()` (`POST /cameras/{id}/ptz/move`). Use `ptz_goto_preset()`, `ptz_patrol_start()` or `ptz_patrol_stop()`.
  - `NVREndpoint.update()` and `NVREndpoint.set_recording_retention()` (`PATCH /nvr`). The spec only reads the NVR; keep using `nvr.get()`.
  - `NVREndpoint.restart()` (`POST /nvr/restart`). Drop the call.
  - `LiveViewsEndpoint.delete()` (`DELETE /liveviews/{id}`). The spec has no live view delete; drop the call.
  - `UniFiProtectClient.get_sites()` (`GET /sites`). Protect paths are not site-scoped; pass `"default"` as the WebSocket `site_id` for local consoles.
  - `UniFiProtectClient.events` and `EventsEndpoint` with all its methods (`get_all`, `get`, `get_thumbnail`, `get_heatmap`, `list_motion_events`, `list_smart_detect_events`; `/events/...`). Use `client.websocket.subscribe_events()`, which reads `GET /v1/subscribe/events`. The `Event`, `EventType` and `SmartDetectType` models stay.
- **Breaking:** `update()` on the shared Protect device endpoints (`bridges`, `fobs`, `link_stations`, `relays`, `sirens`, `speakers`) no longer accepts a dict of settings in the `site_id` position; `site_id` is `str | None` and anything else raises `TypeError` (#46). Migration: pass settings as keyword arguments, `update("br-1", name="x")` instead of `update("br-1", {"name": "x"})`.
- **Breaking:** `UniFiNotFoundError()` no longer accepts and drops unknown keyword arguments, so a misspelling such as `respones_body=` raises `TypeError` (#46). Migration: pass only `status_code`, `response_body` and `api_error_code`.
- **Breaking:** `alarm_hubs.update()` and `arm_profiles.create()` / `update()` / `update_settings()` (Protect) no longer accept a dict of settings in the `site_id` position; `site_id` is `str | None` and anything else raises `TypeError` before any request. Migration: pass settings as keyword arguments, `arm_profiles.create(name="Away")` instead of `arm_profiles.create({"name": "Away"})`.

### Fixed

- Every public function and method can be introspected again: `inspect.signature()`, `unittest.mock.create_autospec` and `patch(..., autospec=True)` raised `NameError` for annotations naming a type imported only under `TYPE_CHECKING` (such as the endpoints' client parameter), because modules no longer kept their annotations as strings. All modules use `from __future__ import annotations` again, ruff requires it, and `tests/test_introspection.py` checks every public signature. `CamerasEndpoint` already had this problem in 2.0.0.

### Security

- `uv.lock` moves certifi to 2026.10.19, which drops the emSign root CAs whose intermediate CA keys were compromised (GHSA for certifi < 2026.10.19, Dependabot alert #36). The lock is regenerated against the package's own `requires-python = ">=3.14"` (it still said `>=3.11`), so it now includes the `talkback` extra's `av` and no longer carries `tomli` or the markers for older Pythons.

## [2.0.0] - 2026-10-18

### Added

- **v2.0.0 Architecture & Endpoint Uplift (Issue #41)**:
  - Full Python ≥ 3.14 compatibility with strict static typing across all 173 source modules (`mypy src/ --strict`).
  - Protect API expansion: cameras (with backward-compatible snapshot endpoint), alarm hubs, bridges, chimes, door locks, fobs, lights, link stations, live views, NVR, POS, relays, sensors, sirens, speakers, users, ULP users, viewers, talkback transcode/streaming, and WebSocket subscriptions.
  - Network API expansion: firewall policies, static routes, LAGs, NAT rules, port forwards, traffic rules, vouchers, and VPN clients.
  - Innerspace, Carrier Fabric, Mobility, and Site Manager client and endpoint additions.
  - Strict ≥ 95% per-file branch coverage enforcement (`script/check_coverage_per_file.py`) with 3,263 tests passing at 100.00% total branch and statement coverage across all 173 source files with zero `# pragma: no cover` additions.

### Fixed

- Fixed release workflow tag validation f-string syntax in `.github/workflows/release.yml`.
- Updated `.pre-commit-config.yaml` pyupgrade hook to `--py312-plus`.

### Security

- Requires aiohttp 3.14.3 or later (was capped below 3.14.0), fixing the aiohttp advisories that affected every version the old range allowed. The lock file also moves to multidict 7.1.0, urllib3 2.8.0 and virtualenv 21.14.7, clearing their advisories. Home Assistant core already ships aiohttp 3.14.5.
- The test suite works with aiohttp 3.14 through a small shim for aioresponses 0.7.9, whose response builder does not pass aiohttp 3.14's new `stream_writer` argument (pnuckowski/aioresponses#288). The Dependabot rule that ignored aiohttp 3.14 is removed.

### Changed

- Pull requests get path labels and at most one type label, `bug` or `enhancement`, from the shared tinkerologie PR labeler. Dependabot pull requests whose largest update is a patch or minor version merge automatically once the checks and commit statuses on their head commit have finished without a failure (a Codecov check that is still pending is not waited for; a Codecov failure blocks); majors, and pull requests with open review threads, stay for review.
- Dependabot updates `uv.lock` (the `uv` ecosystem instead of `pip`), so version and security updates reach the lock file.
- Release workflows hardened (least-privilege job permissions, no expressions in shell scripts, no persisted checkout credentials, no dependency caches); scheduled workflows run on Australia/Brisbane time. Relicensed from MIT to the Apache License 2.0; NOTICE retains the MIT notice for earlier releases.
- Tinkerologie-Bot governance report updated to v1.4.3: an older run can no longer post a stale report after a newer run passed. Workflow formatting tidied.
- Repository standardised to the tinkerologie layout (STANDARDS.md in tinkerologie/.github): workflows renamed to the standard set (CI, Validate, Release, PR Governance, ...), every action pinned to a commit SHA, shared Dependabot, `.editorconfig`, `.gitattributes` and `CODEOWNERS` files, and organization-wide labels and community files.
- Tinkerologie-Bot's comment is now a readable "Pull request checklist": each problem is a numbered heading with plain-English guidance and its items listed underneath, and report updates for a pull request are serialised so an older run can never overwrite a newer one.
- Contribution governance: issues without a `bug` or `enhancement` label are labeled automatically when their type can be determined (issues labeled `question`, `duplicate`, `invalid`, `wontfix`, or `no-type` are skipped), so CodeRabbit can plan them. Pull requests that conflict with the default branch are labeled, and their authors are notified in a comment. Stale issues and pull requests are labeled after 14 days without activity and closed 30 days later. PR governance now re-validates a human-authored, non-draft PR when a bot such as CodeRabbit edits its description, instead of skipping the check and reporting a pass, only maintainers with write access may use `None` instead of linking an issue, and a link to an issue that does not exist now fails the check. Codecov patch coverage must now reach 90%.
- Tinkerologie-Bot now posts one comment on pull requests that fail PR governance, listing every problem to fix, and updates it once they are fixed. PR governance runs from the default branch's workflow (`pull_request_target`), so a pull request cannot change its own check.
- Configured Codecov GitHub Actions workflow for tokenless coverage uploads

## [1.4.0] - 2026-08-26

### Added

#### Full Official UniFi API Coverage (6 Suites)

- **UniFi Network API**:
  - **Switching**: Complete switching management (`client.switching`)
    - `get_lags()` / `get_lag()`: List and retrieve Link Aggregation Groups (LAGs)
    - `get_mc_lag_domains()` / `get_mc_lag_domain()`: List and retrieve Multi-Chassis LAG (MC-LAG) domains
    - `get_switch_stacks()` / `get_switch_stack()`: List and retrieve Switch Stacks and member units
    - Models: `Lag`, `LagMember`, `LagType`, `LagPage`, `McLagDomain`, `McLagPeer`, `McLagDomainPage`, `SwitchStack`, `SwitchStackMember`, `SwitchStackPage`

- **UniFi Protect API**:
  - **Sirens**: `client.sirens` for managing siren devices (`get_all`, `get`, `update`, `play`, `stop`, `test_sound`)
  - **Key Fobs**: `client.fobs` for managing key fobs (`get_all`, `get`, `update`)
  - **Relays**: `client.relays` for managing relay devices and output activation (`get_all`, `get`, `update`, `activate_output`)
  - **Speakers**: `client.speakers` for managing Protect speakers and test sounds (`get_all`, `get`, `update`, `test_sound`)
  - **Bridges & Link Stations**: `client.bridges` and `client.link_stations` for managing bridges and link stations
  - **Alarm Hubs & Alarm Manager**: `client.alarm_hubs` for alarm hub devices and output triggers, and `client.alarm_manager` for alarm manager webhook dispatch
  - **Arm Profiles**: `client.arm_profiles` for arm profile lifecycle, global arm settings, enable, and disable
  - **Users**: `client.users` for local Protect users and UniFi Identity (ULP) users (`get_users`, `get_user`, `get_ulp_users`, `get_ulp_user`)
  - **Point of Sale (POS)**: `client.pos` for ingesting POS transactions overlaid onto camera footage (`ingest_transaction`)
  - Models: `Siren`, `Fob`, `Relay`, `Speaker`, `Bridge`, `LinkStation`, `AlarmHub`, `ArmProfile`, `ArmProfileSettings`, `ProtectUser`, `ULPUser`, `POSTransactionRequest`, `POSLineItem`, `POSLocation`

- **UniFi InnerSpace API (`UniFiInnerSpaceClient`)**:
  - New dedicated client supporting direct `LOCAL` and cloud `REMOTE` connections
  - **Project**: `client.project.get()` for full RF geometry, wall types, and attenuation shapes
  - **Floor Plans**: `client.floor_plans.get_all()` for floor plan definitions and scale
  - **Placed APs & Switches**: `client.access_points.get_all()` and `client.switches.get_all()` for placed network hardware coordinates
  - **Inventory**: `client.inventory.get_all()` for unplaced hardware devices
  - **Blueprint Assets**: `client.assets.download()` for downloading floor plan raster blueprint images
  - Models: `ProjectData`, `ProjectMeta`, `FloorPlan`, `InnerSpaceAccessPoint`, `InnerSpaceMountType`, `InnerSpaceSwitch`, `InventoryDevice`

- **UniFi Site Manager API (`UniFiSiteManagerClient`)**:
  - New dedicated client for cloud-level console management via `https://api.ui.com`
  - **Hosts**: `client.hosts.get_all()`, `client.hosts.get()` for registered console hosts
  - **Sites**: `client.sites.get_all()` for cross-console site aggregation
  - **Devices**: `client.devices.get_all()` for cross-console device inventories
  - **ISP Metrics**: `client.isp_metrics.get_metrics()`, `client.isp_metrics.query()` for WAN performance telemetry
  - **SD-WAN**: `client.sd_wan.get_configs()`, `client.sd_wan.get_config()`, `client.sd_wan.get_status()` for SD-WAN topologies and tunnel health
  - **Cloud Connector**: `client.connector.proxy()` for proxying arbitrary HTTP requests to remote consoles
  - Models: `Host`, `HostUserData`, `HostReportedState`, `HostListResponse`, `SiteManagerSite`, `SiteListResponse`, `SiteManagerDevice`, `SiteManagerHostDevices`, `DeviceListResponse`, `ISPMetric`, `ISPMetricQuery`, `ISPMetricQueryResult`, `SDWanConfig`, `SDWanConfigDetail`, `SDWanStatus`

- **UniFi Mobility API (`UniFiMobilityClient`)**:
  - New dedicated client for UMR cellular gateway router fleets via `https://api.ui.com`
  - **Workspaces & Admins**: `client.workspaces.get_all()`, `client.workspaces.get_admins()`
  - **Device Gateways**: `client.devices.get_all()`, `client.devices.get()`, `client.devices.update_name()` with GPS location coordinates
  - **Connected Clients**: `client.clients.get_all()` for connected wireless and wired client monitoring
  - **Remote Network & Wireless**: `client.network.update()` for LAN/DHCP settings and `client.wireless.update()` for WiFi SSIDs/passwords
  - Models: `WorkspaceSummary`, `AdminSummary`, `AdminPermission`, `MobilityDeviceSummary`, `MobilityDeviceDetail`, `DeviceLocation`, `MobilityDeviceClient`, `UpdateDeviceNameReq`, `UpdateNetworkReq`, `UpdateWirelessReq`

- **UniFi Carrier Fabric API (`UniFiCarrierFabricClient`)**:
  - New dedicated client for ISP subscriber provisioning via `https://api.ui.com`
  - **Subscribers**: `client.subscribers.get_all()`, `create()`, `get()`, `update()`, `attach_host()`, `detach_host()`, `assign_plan()`, `suspend()`, `resume()`
  - **Service Plans**: `client.service_plans.get_all()`, `get()` for bandwidth and QoS plans
  - Models: `Subscriber`, `SubscriberCreate`, `SubscriberPatch`, `HostLinkResponse`, `SubscriberListResponse`, `ServicePlan`, `ServicePlanListResponse`, `Meta`

### Changed

- Update repository URLs and documentation references to tinkerologie organization.

- Modernized `(str, Enum)` definitions across all network and protect models to standard Python 3.11+ `StrEnum`
- Exported all 6 official clients (`UniFiNetworkClient`, `UniFiProtectClient`, `UniFiInnerSpaceClient`, `UniFiSiteManagerClient`, `UniFiMobilityClient`, `UniFiCarrierFabricClient`) from root `unifi_official_api` package
- Updated `pyproject.toml` dependency constraint `aiohttp>=3.9.0,<3.14.0` for `aioresponses` mock compatibility
- Expanded unit test suite to 657 tests with 96% overall code coverage

## [1.3.0] - 2026-03-30

### Added

#### Network API

- **Sites**: `get_legacy_all()` method for retrieving raw legacy site dictionaries from `/self/sites`
- **Auto-pagination**: `clients.get_all()` and `firewall.list_rules()` now automatically paginate to retrieve all results when called without explicit `offset`/`limit` parameters
- **Device model**: Added `DeviceState.GETTING_READY` state and flexible `state`/`type` fields accepting raw strings for forward compatibility with new device states

### Changed

- Update repository URLs and documentation references to tinkerologie organization.

#### Network API

- **REMOTE URL paths**: Removed `/proxy/` prefix from REMOTE connector URLs — the connector now adds this during forwarding
- **Lazy console_id validation**: Network client no longer raises at `__init__` when `console_id` is missing for REMOTE connections; validation deferred to when API paths are built, allowing `get_hosts()` without a console_id
- **`firewall.update_rule()`**: Changed from PATCH to GET+PUT pattern for compatibility with current UniFi controller versions
- **`firewall.patch_rule()`**: **Breaking behavioral change** — no longer performs an HTTP PATCH / partial update. `patch_rule()` now delegates to `update_rule()`, which fetches the full rule via GET and writes it back via PUT. Fields not included in the call may be overwritten with server defaults. Callers relying on partial-update semantics should switch to `update_rule()` with all desired fields, or implement a custom read-modify-write workflow
- **`wifi.update()`**: Changed from PATCH to GET+PUT pattern for compatibility with current UniFi controller versions
- **PoE port metrics**: `get_port_metrics()` now requires `port_poe` flag on port data before including PoE metrics

#### Protect API

- **REMOTE URL paths**: Removed `/proxy/` prefix from REMOTE connector URLs
- **REMOTE site paths**: REMOTE Protect API paths no longer include `/sites/{site_id}/` segments; all Protect endpoints now use site-agnostic paths

### Removed

- **`devices.execute_port_action()`**: Removed non-functional method

## [1.2.0] - 2026-02-17

### Added

#### Network API

- **DNS Policies**: DNS policy management
  - `get_all()`: List all DNS policies with pagination and filtering
  - `get()`: Get specific DNS policy
  - `create()`: Create DNS record (A, AAAA, CNAME, MX, TXT, SRV, forward domain)
  - `update()`: Update existing DNS policy
  - `delete()`: Remove DNS policy

- **Firewall Policy**: Advanced firewall policy operations
  - `patch_rule()`: Partial update of firewall policy fields
  - `get_policy_ordering()`: Get user-defined policy ordering for zone pair
  - `update_policy_ordering()`: Reorder policies (before/after system-defined)

- **ACL Rule Ordering**: ACL rule priority management
  - `get_ordering()`: Get current ACL rule order
  - `update_ordering()`: Reorder user-defined ACL rules

### Changed

- Update repository URLs and documentation references to tinkerologie organization.

- `FirewallRule.action` now accepts both dict format (`{"type": "ALLOW", "allowReturnTraffic": true}`) and legacy string format for API v10+ compatibility
- Added `FirewallActionConfig` model to parse structured firewall action responses from newer API versions

### Fixed

- **Protect API**: Fixed `Sensor.battery_status` field type - now correctly parses as `BatteryStatus` model with `percentage` and `is_low` fields instead of string
- **Network API**: Added missing `params` parameter support to `_put()` method in base client (required for firewall policy ordering endpoints)
- DNS endpoint now properly handles both `DNSRecordType` enum and string values for `record_type` parameter

## [1.1.0] - 2025-01-22

### Added

#### Network API

- **Vouchers**: Hotspot voucher management
  - `get_all()`: List vouchers with pagination and filtering
  - `get()`: Get specific voucher details
  - `create()`: Generate new vouchers with rate limits and time restrictions
  - `delete()`: Delete single voucher
  - `delete_multiple()`: Bulk delete vouchers

- **ACL Rules**: Access control list management
  - `get_all()`: List ACL rules
  - `get()`: Get specific rule
  - `create()`: Create new rule with source/destination filters
  - `update()`: Modify existing rule
  - `delete()`: Remove rule

- **Traffic Matching**: Traffic matching lists and DPI
  - `get_all_lists()`: List traffic matching lists
  - `get_list()`: Get specific list details
  - `create_list()`: Create IP/port/domain lists
  - `update_list()`: Modify list entries
  - `delete_list()`: Remove list
  - `get_dpi_categories()`: Get DPI categories
  - `get_dpi_applications()`: Get DPI applications
  - `get_countries()`: Get countries for geo-blocking

- **Resources**: Supporting network resources
  - `get_wan_interfaces()`: List WAN interfaces with filter support
  - `get_vpn_tunnels()`: List site-to-site VPN tunnels with filter support
  - `get_vpn_servers()`: List VPN servers (WireGuard, OpenVPN, L2TP) with filter support
  - `get_radius_profiles()`: List RADIUS profiles with filter support
  - `get_device_tags()`: List device tags with filter support

- **Firewall Enhancements**:
  - `get_zone()`: Get specific firewall zone
  - `create_zone()`: Create custom firewall zone
  - `update_zone()`: Update firewall zone
  - `delete_zone()`: Delete custom firewall zone
  - Added pagination and filter support to `list_zones()` and `list_rules()`

- **Networks Enhancements**:
  - `get_references()`: Get references to a network (what uses a network)

- **Device Actions**: Device management operations
  - `execute_port_action()`: Control device ports (enable/disable PoE, speed)
  - `execute_action()`: Device actions (restart, locate, adopt, forget)
  - `get_pending_adoption()`: List devices pending adoption
  - `get_statistics()`: Get device statistics

- **Client Actions**: Client management operations
  - `execute_action()`: Client actions (block, unblock, reconnect, forget)

- **Application Info**: `get_application_info()` method on client

- **Filter Query Support**: All list endpoints now support the UniFi filter query syntax
  - Property expressions: `id.eq(123)`, `name.like('guest*')`
  - Compound expressions: `and(name.isNull(), createdAt.gt(2025-01-01))`
  - Negation expressions: `not(name.like('guest*'))`

#### Protect API

- **Viewers**: Viewport device management
  - `get_all()`: List all viewers
  - `get()`: Get specific viewer
  - `update()`: Modify viewer settings
  - `set_liveview()`: Set viewer's current liveview

- **Application**: System management
  - `get_info()`: Get Protect application info
  - `get_files()`: List device asset files
  - `upload_file()`: Upload animation/asset files
  - `trigger_alarm_webhook()`: Trigger alarm manager webhook

- **Camera Enhancements**:
  - `ptz_patrol_start()`: Start PTZ patrol on slot
  - `ptz_patrol_stop()`: Stop PTZ patrol
  - `ptz_goto_preset()`: Move camera to PTZ preset position
  - `create_rtsps_stream()`: Create RTSPS stream for camera (requires `qualities` parameter)
  - `get_rtsps_stream()`: Get existing RTSPS stream info
  - `delete_rtsps_stream()`: Remove RTSPS stream
  - `create_talkback_session()`: Create two-way audio session
  - `disable_mic_permanently()`: Permanently disable camera microphone
  - `set_hdr_mode()`: Set HDR mode (off, auto, always)
  - `set_video_mode()`: Set video mode (default, highFps, sport)
  - `get_snapshot()`: Retrieve camera snapshot image
  - `construct_rtsp_url()`: Helper method to construct RTSP URLs for cameras

- **WebSocket Subscriptions**: Real-time event streaming
  - `subscribe_devices()`: Subscribe to device state updates
  - `subscribe_events()`: Subscribe to Protect events
  - `get_host_id()`: Helper method to get host ID for WebSocket subscriptions

### Changed

- Update repository URLs and documentation references to tinkerologie organization.

- Renamed `list()` methods to `get_all()` to avoid shadowing Python built-in
- Standardized filter parameter naming to `filter_str` across all endpoints
- Fixed `create_rtsps_stream()` to require `qualities` parameter per API spec
- Fixed `delete_rtsps_stream()` to pass qualities as query parameters
- Fixed WAN interfaces endpoint path from `/wan` to `/wans`
- Fixed `ClientType` enum serialization to return string values instead of enum objects
- Made WAN/VPN model fields optional for better API compatibility

### Fixed

- RTSPS stream creation now properly sends `qualities` in request body
- Client type field now returns string ("WIRED"/"WIRELESS") instead of enum object
- WAN interfaces API now uses correct endpoint path

## [1.0.0] - 2025-01-17

### Added

- Initial release with async Python library for UniFi APIs
- UniFi Network API support:
  - Hosts management
  - Sites management
  - Devices (list, get, update, restart)
  - Clients (list, get)
  - Networks (CRUD)
  - WiFi/WLAN (CRUD)
  - Firewall rules (CRUD)
- UniFi Protect API support:
  - Cameras (list, get, update, PTZ control)
  - Lights (list, get, update)
  - Sensors (list, get, update)
  - Chimes (list, get, update)
  - Liveviews (CRUD)
  - Events (list, get, download)
  - NVR (get, update)
- API Key authentication
- Pydantic v2 models for all API responses
- Full type annotations with strict mypy compliance
- Comprehensive test suite with 95%+ coverage
- Modern Python packaging with pyproject.toml
