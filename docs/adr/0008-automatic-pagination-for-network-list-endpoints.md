# Automatic pagination for Network list endpoints

**Status:** Accepted. The record date is 2026-12-27.

List endpoints in the Network Integration API default to `limit=25` (maximum
`200`, or `100` to `1000` for vouchers). Each endpoint returns a page envelope
with `offset`, `limit`, `count`, `totalCount`, and `data`. Every list method
(`get_all` and `list_*`) fetches all pages automatically with `page_size=100`
when the caller omits `offset` and `limit`. When the caller supplies `offset`
or `limit`, the method sends one manual request with only the supplied
parameters.

Typed page methods (`SwitchingEndpoint.get_lags`, `get_mc_lag_domains`, and
`get_switch_stacks`) return one `*Page` envelope by design. Callers that want
every item use the list methods on `LagsEndpoint` and `SwitchStacksEndpoint`.
`VouchersEndpoint` keeps its legacy `get_all` and `get_all_pages` split for
backward compatibility.

## Consequences

- All Network list methods share `_pagination.list_paginated`. The loop
  advances `offset` by the envelope `count`, not by the parsed item count.
- The loop stops when `totalCount` is absent, `count` is not a positive
  non-boolean integer, or `current_offset >= totalCount`.
- The loop does not stop when `count < page_size`. A smaller page cap from the
  console still returns every page.
- Validation rules from
  [ADR-0004](0004-operation-specific-response-validation.md) and endpoint
  transport flags (`expected_unsupported`, `log_body`, `limit` clamps, and
  bounds checks) apply on every page.
- Callers that need one page pass `offset` or `limit` to a list method, or
  call a typed page method.

## Evidence

- [Shared pagination helper](../../src/unifi_official_api/network/endpoints/_pagination.py).
- [Network pagination tests](../../tests/network/test_pagination.py).
- Issues [#146](https://github.com/tinkerologie/unifi-official-api/issues/146)
  and [#147](https://github.com/tinkerologie/unifi-official-api/issues/147).
