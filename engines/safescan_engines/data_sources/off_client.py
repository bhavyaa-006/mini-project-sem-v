import asyncio
from typing import Any

import httpx

from safescan_engines.classifier import classify_product_type
from safescan_engines.config import settings
from safescan_engines.data_sources.normalizer import (
    FIELDS_TO_REQUEST,
    is_indian_market_product,
    merge_product_records,
    normalize_off_product,
)
from safescan_engines.http_pool import borrow_async_client
from safescan_engines.schemas import NormalizedProduct, ProductDomain


class DataSourceError(RuntimeError):
    pass


async def fetch_off_product(
    barcode: str,
    client: httpx.AsyncClient | None = None,
) -> NormalizedProduct | None:
    url = f"{settings.off_base_url.rstrip('/')}/product/{barcode}?fields={FIELDS_TO_REQUEST}"
    headers = {"User-Agent": settings.off_user_agent}

    async def request(active_client: httpx.AsyncClient) -> httpx.Response:
        try:
            return await active_client.get(
                url,
                headers=headers,
                timeout=settings.http_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise DataSourceError(f"Open Food Facts request timed out: {barcode}") from exc

    if client is not None:
        response = await request(client)
    else:
        async with borrow_async_client(timeout=min(2.5, float(settings.http_timeout_seconds))) as active_client:
            response = await request(active_client)

    if response.status_code == 404:
        return None
    if response.status_code >= 500:
        raise DataSourceError(
            f"Open Food Facts service error {response.status_code} for {barcode}"
        )
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise DataSourceError(
            f"Open Food Facts HTTP error {response.status_code} for {barcode}"
        ) from exc
    return normalize_off_product(response.json(), domain=ProductDomain.FOOD, source="off")


async def _fetch_raw_catalog(
    url: str,
    source: str,
    headers: dict[str, str],
    client: httpx.AsyncClient,
) -> dict[str, Any] | None:
    try:
        resp = await client.get(url, headers=headers, timeout=settings.http_timeout_seconds)
        if resp.status_code != 200:
            return None
        data = resp.json()
        if not isinstance(data, dict) or data.get("status") not in (1, "1"):
            return None
        prod = data.get("product")
        if not isinstance(prod, dict):
            return None
        out = dict(prod)
        out["_safescan_source"] = source
        return out
    except Exception:
        return None


async def fetch_catalog_concurrent(
    barcode: str,
    client: httpx.AsyncClient | None = None,
) -> NormalizedProduct | None:
    """Query OFF, OBF, and OPF concurrently, preferring Indian-market records and coalescing fields."""
    fields = f"{FIELDS_TO_REQUEST},countries_tags,quantity,brands_tags"
    headers = {"User-Agent": settings.off_user_agent}
    urls = (
        (f"{settings.off_base_url.rstrip('/')}/product/{barcode}?fields={fields}", "off"),
        (f"{settings.obf_base_url.rstrip('/')}/product/{barcode}?fields={fields}", "obf"),
        (f"https://world.openproductsfacts.org/api/v2/product/{barcode}?fields={fields}", "opf"),
    )

    async def _run(active_client: httpx.AsyncClient) -> list[dict[str, Any]]:
        rows = await asyncio.gather(
            *(_fetch_raw_catalog(url, src, headers, active_client) for url, src in urls)
        )
        return [row for row in rows if row is not None]

    if client is not None:
        raw_hits = await _run(client)
    else:
        async with borrow_async_client(timeout=2.5) as active_client:
            raw_hits = await asyncio.wait_for(_run(active_client), timeout=2.5)

    if not raw_hits:
        return None

    probe: dict[str, Any] = {}
    for hit in raw_hits:
        probe = merge_product_records(probe, hit, prefer_existing_scalars=True)
    resolved_type = classify_product_type(probe)

    def _priority(item: dict[str, Any]) -> tuple[int, int, int]:
        is_indian = int(is_indian_market_product(barcode=barcode, record=item))
        src = str(item.get("_safescan_source") or "")
        domain_match = int(
            (resolved_type == "cosmetics" and src == "obf")
            or (resolved_type == "food" and src == "off")
        )
        has_ings = int(bool(str(item.get("ingredients_text") or "").strip()))
        return (is_indian, domain_match, has_ings)

    ordered = sorted(raw_hits, key=_priority, reverse=True)
    merged = dict(ordered[0])
    for extra in ordered[1:]:
        merged = merge_product_records(merged, extra, prefer_existing_scalars=True)
    primary_source = str(ordered[0].get("_safescan_source") or "off")
    if primary_source not in {"off", "obf", "opf"}:
        primary_source = "off"
    domain = ProductDomain.COSMETIC if resolved_type == "cosmetics" else ProductDomain.FOOD
    return normalize_off_product({"status": 1, "code": barcode, "product": merged}, domain=domain, source=primary_source)  # type: ignore[arg-type]