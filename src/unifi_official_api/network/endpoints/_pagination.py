"""Shared pagination helper for UniFi Network Integration API list endpoints."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final, TypeGuard

from pydantic import BaseModel

from ...validation import parse_records

if TYPE_CHECKING:
    from collections.abc import Callable

    from ..client import UniFiNetworkClient

DEFAULT_PAGE_SIZE: Final = 100


def is_strict_int(value: Any) -> TypeGuard[int]:
    """Return True when ``value`` is an ``int`` and not a ``bool``."""
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_page_items[ModelT: BaseModel](
    items: list[Any],
    model: type[ModelT],
    label: str,
    parse_page: Callable[[list[Any]], list[ModelT]] | None,
) -> list[ModelT]:
    """Parse one page of raw records using the endpoint's validation mode."""
    if parse_page is not None:
        return parse_page(items)
    return parse_records(model, items, label)


def _parse_response_items[ModelT: BaseModel](
    response: Any,
    model: type[ModelT],
    label: str,
    parse_page: Callable[[list[Any]], list[ModelT]] | None,
) -> list[ModelT]:
    """Extract and parse a wrapped or unwrapped list response."""
    if response is None:
        return []
    data = response.get("data", response) if isinstance(response, dict) else response
    if isinstance(data, list):
        return _parse_page_items(data, model, label, parse_page)
    return []


async def list_paginated[ModelT: BaseModel](
    client: UniFiNetworkClient,
    path: str,
    model: type[ModelT],
    *,
    offset: int | None = None,
    limit: int | None = None,
    filter_str: str | None = None,
    resource_name: str | None = None,
    parse_page: Callable[[list[Any]], list[ModelT]] | None = None,
    max_limit: int | None = None,
    expected_unsupported: bool = False,
    log_body: bool = True,
) -> list[ModelT]:
    """
    Fetch a paginated Network Integration API list resource.

    When ``offset`` or ``limit`` is provided, performs a single manual page
    request forwarding only the caller-supplied pagination parameter(s).
    Otherwise automatically fetches all pages using the ``count`` /
    ``totalCount`` envelope with ``DEFAULT_PAGE_SIZE`` items per request.

    Args:
        client: The UniFi Network client.
        path: Built API path (from ``client.build_api_path``).
        model: Pydantic model class for items.
        offset: Optional manual pagination offset.
        limit: Optional manual pagination limit.
        filter_str: Optional API filter expression forwarded on each request.
        resource_name: Resource label passed to ``parse_records`` on errors.
        parse_page: Optional custom per-page parser (for endpoints that skip
            invalid records with warnings instead of raising).
        max_limit: Optional upper clamp applied to explicit ``limit`` values.
        expected_unsupported: Forwarded to ``client._get`` when True.
        log_body: Forwarded to ``client._get`` when False.

    Returns:
        List of parsed model instances.

    """
    label = resource_name or model.__name__
    get_kwargs: dict[str, Any] = {}
    if expected_unsupported:
        get_kwargs["expected_unsupported"] = True
    if not log_body:
        get_kwargs["log_body"] = False

    if offset is not None or limit is not None:
        params: dict[str, Any] = {}
        if offset is not None:
            params["offset"] = offset
        if limit is not None:
            params["limit"] = min(limit, max_limit) if max_limit is not None else limit
        if filter_str:
            params["filter"] = filter_str
        response = await client._get(path, params=params or None, **get_kwargs)
        return _parse_response_items(response, model, label, parse_page)

    current_offset = 0
    results: list[ModelT] = []

    while True:
        params = {"offset": current_offset, "limit": DEFAULT_PAGE_SIZE}
        if filter_str:
            params["filter"] = filter_str

        response = await client._get(path, params=params, **get_kwargs)
        if response is None:
            break
        if isinstance(response, list):
            results.extend(_parse_page_items(response, model, label, parse_page))
            break
        if not isinstance(response, dict):
            break

        data = response.get("data")
        if isinstance(data, list):
            results.extend(_parse_page_items(data, model, label, parse_page))

        total_count = response.get("totalCount")
        count = response.get("count")
        if not is_strict_int(total_count) or not is_strict_int(count) or count <= 0:
            break

        current_offset += count
        if current_offset >= total_count:
            break

    return results
