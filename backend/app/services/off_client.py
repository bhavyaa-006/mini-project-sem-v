"""
Open Food Facts (OFF) & Open Beauty Facts (OBF) API client.
Fetches product data by barcode and caches it in PostgreSQL.
"""
import asyncio
import json
import threading
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from typing import Optional
import httpx

from app.core.config import settings

from safescan_engines.classifier import (
    classify_product_type,
    detect_product_type,
    normalize_product_type,
    to_internal_category,
)
from safescan_engines.data_sources.normalizer import (
    is_indian_market_product,
    merge_product_records,
)
from safescan_engines.http_pool import borrow_async_client

OFF_BASE = "https://world.openfoodfacts.org/api/v2/product"
OBF_BASE = "https://world.openbeautyfacts.org/api/v2/product"
OPF_BASE = "https://world.openproductsfacts.org/api/v2/product"
OFF_SEARCH_URL = "https://world.openfoodfacts.org/api/v2/search"
OBF_SEARCH_URL = "https://world.openbeautyfacts.org/api/v2/search"
OPF_SEARCH_URL = "https://world.openproductsfacts.org/api/v2/search"
OFF_CHECKED_AT = "_safescan_last_live_check"
SOURCE_KEY = "_safescan_source"
SOURCE_URLS_KEY = "_safescan_source_urls"
MATCH_CONFIDENCE_KEY = "_safescan_match_confidence"
INFERRED_CATEGORY_KEY = "_safescan_inferred_category"

HEADERS = {"User-Agent": "SafeScan/1.0"}

COSMETIC_TAG_KEYWORDS = (
    "cosmetic",
    "cosmetics",
    "skin-care",
    "skincare",
    "hair-care",
    "haircare",
    "shampoo",
    "soap",
    "lotion",
    "personal-care",
    "personal care",
    "beauty",
    "body-wash",
    "face-wash",
    "sunscreen",
    "moisturizer",
    "cleanser",
    "conditioner",
    "serum",
    "deodorant",
    "toothpaste",
)


def normalize_category_value(category: Optional[str]) -> Optional[str]:
    if not isinstance(category, str) or not category.strip():
        return None
    low = category.strip().casefold()
    if low in {"cosmetic", "cosmetics"}:
        return "cosmetic"
    if low == "food":
        return "food"
    if low == "auto":
        return "auto"
    return None


def infer_product_category(
    raw: Mapping[str, object],
    *,
    source_db: str = "off",
    requested_category: Optional[str] = "auto",
) -> str:
    """Detect internal 'cosmetic' vs 'food' category via the single unified classifier."""
    enriched = dict(raw)
    if source_db and not enriched.get(SOURCE_KEY):
        enriched[SOURCE_KEY] = source_db
    if requested_category and requested_category != "auto":
        enriched["requested_category"] = requested_category
    return to_internal_category(classify_product_type(enriched)) or "food"


def _combine_waterfall_candidates(
    *,
    off_raw: Optional[dict],
    obf_raw: Optional[dict],
    opf_raw: Optional[dict],
    requested_category: str = "auto",
) -> Optional[dict]:
    """Coalesce OFF + OBF (+ OPF), preferring OBF whenever cosmetic signals exist."""
    candidates = [item for item in (obf_raw, off_raw, opf_raw) if item is not None]
    if not candidates:
        return None

    # Inspect combined evidence across all DBs so a stub OFF hit never hides cosmetic classification.
    probe: dict = {}
    for item in candidates:
        probe = merge_product_records(probe, item, prefer_existing_scalars=True)
    if requested_category != "auto":
        probe["requested_category"] = requested_category

    resolved_type = classify_product_type(probe)

    def _candidate_rank(item: dict) -> tuple[int, int, int]:
        is_indian = int(is_indian_market_product(record=item))
        src = str(item.get(SOURCE_KEY) or "")
        domain_match = int(
            (resolved_type == "cosmetics" and src == "obf")
            or (resolved_type == "food" and src == "off")
        )
        has_ings = int(bool(str(item.get("ingredients_text") or item.get("ingredients_text_en") or "").strip()))
        return (is_indian, domain_match, has_ings)

    if resolved_type == "cosmetics" and obf_raw is not None:
        ordered = sorted(candidates, key=lambda item: (int(item.get(SOURCE_KEY) == "obf"), *_candidate_rank(item)), reverse=True)
        primary_source = "obf"
    else:
        ordered = sorted(candidates, key=_candidate_rank, reverse=True)
        primary_source = str(ordered[0].get(SOURCE_KEY) or "off")

    merged = dict(ordered[0])
    for extra in ordered[1:]:
        merged = merge_product_records(merged, extra, prefer_existing_scalars=True)

    merged[SOURCE_KEY] = primary_source
    merged["product_type"] = resolved_type
    merged[INFERRED_CATEGORY_KEY] = to_internal_category(resolved_type) or "food"
    merged["_safescan_has_off_base"] = True
    if is_indian_market_product(barcode=merged.get("code"), record=merged):
        merged["_safescan_is_indian_product"] = True
    return merged


async def _fetch_single_db(
    client: httpx.AsyncClient,
    base: str,
    barcode: str,
) -> Optional[dict]:
    url = f"{base}/{barcode}.json"
    try:
        resp = await asyncio.wait_for(client.get(url), timeout=2.5)
        if resp.status_code != 200:
            return None
        data = resp.json()
        if data.get("status") != 1:
            return None
        product = data.get("product")
        return dict(product) if isinstance(product, dict) else None
    except (asyncio.TimeoutError, Exception):
        return None


async def fetch_product(barcode: str, category: str = "auto") -> Optional[dict]:
    """Query OFF, OBF, and OPF concurrently (capped at 2.5s) and coalesce all returned fields."""
    off_raw = obf_raw = opf_raw = None
    try:
        async with borrow_async_client(timeout=2.5, headers=HEADERS) as client:
            off_raw, obf_raw, opf_raw = await asyncio.wait_for(
                asyncio.gather(
                    _fetch_single_db(client, OFF_BASE, barcode),
                    _fetch_single_db(client, OBF_BASE, barcode),
                    _fetch_single_db(client, OPF_BASE, barcode),
                ),
                timeout=3.0,
            )
    except (asyncio.TimeoutError, Exception):
        return None
    if off_raw is not None:
        off_raw.setdefault(SOURCE_KEY, "off")
    if obf_raw is not None:
        obf_raw.setdefault(SOURCE_KEY, "obf")
    if opf_raw is not None:
        opf_raw.setdefault(SOURCE_KEY, "opf")

    return _combine_waterfall_candidates(
        off_raw=off_raw,
        obf_raw=obf_raw,
        opf_raw=opf_raw,
        requested_category=category,
    )


def parse_product_fields(raw: dict, barcode: str, category: str) -> dict:
    """Extract & normalize essential fields from OFF/OBF/OPF/Web response."""
    enriched = dict(raw)
    if category and category != "auto":
        enriched["requested_category"] = category
    resolved_type = classify_product_type(enriched)
    resolved_category = to_internal_category(resolved_type) or "food"
    enriched["product_type"] = resolved_type
    enriched[INFERRED_CATEGORY_KEY] = resolved_category
    raw_nutri = str(enriched.get("nutriscore_grade") or "").strip().upper()
    nutri_grade = (
        None
        if resolved_type == "cosmetics" or raw_nutri not in {"A", "B", "C", "D", "E"}
        else raw_nutri
    )
    resolved_name = None
    for name_key in (
        "product_name",
        "product_name_en",
        "name",
        "generic_name",
        "generic_name_en",
        "abbreviated_product_name",
    ):
        cand = str(enriched.get(name_key) or "").strip()
        if cand and cand.casefold() not in {"unknown", "unknown product", "unidentified", "null", "none"}:
            resolved_name = cand
            break
    return {
        "barcode": barcode,
        "name": resolved_name or "Unknown",
        "brand": enriched.get("brands", "") or enriched.get("brand", ""),
        "category": resolved_category,
        "ingredients_text": enriched.get("ingredients_text") or enriched.get("ingredients_text_en", ""),
        "image_url": enriched.get("image_url") or enriched.get("image_front_url", ""),
        "nutri_score": nutri_grade,
        "off_data": json.dumps(enriched),
    }


def product_data_needs_refresh(
    raw: Mapping[str, object],
    *,
    category: str = "food",
    now: Optional[datetime] = None,
) -> bool:
    """Refresh sparse cached records at most once per day."""
    resolved_category = infer_product_category(
        raw,
        source_db=str(raw.get(SOURCE_KEY) or "off"),
        requested_category=category,
    )
    cached_ptype = normalize_product_type(raw.get("product_type") or raw.get(INFERRED_CATEGORY_KEY))
    if cached_ptype and to_internal_category(cached_ptype) != resolved_category:
        return True
    if not str(raw.get("ingredients_text") or raw.get("ingredients_text_en") or "").strip():
        return True

    checked_at = raw.get(OFF_CHECKED_AT)
    if isinstance(checked_at, str):
        try:
            checked = datetime.fromisoformat(checked_at)
            if checked.tzinfo is None:
                checked = checked.replace(tzinfo=timezone.utc)
            current = now or datetime.now(timezone.utc)
            if current - checked < timedelta(days=1):
                return False
        except ValueError:
            pass

    fields = [
        raw.get("ingredients_text") or raw.get("ingredients_text_en"),
        raw.get("manufacturing_places"),
        raw.get("packaging_text"),
    ]
    if resolved_category != "cosmetic":
        nutriments = raw.get("nutriments")
        fields.append(nutriments if isinstance(nutriments, Mapping) else None)
    return any(not value for value in fields)


def merge_product_data(
    cached: Mapping[str, object],
    fetched: Mapping[str, object],
) -> dict[str, object]:
    """Bidirectionally coalesce cached and newly fetched product fields without destroying data."""
    prefer_existing = fetched.get(SOURCE_KEY) in {"web_search", "ocr"}
    return merge_product_records(
        cached,
        fetched,
        prefer_existing_scalars=prefer_existing,
    )


_SEARCH_FIELDS = (
    "code,product_name,brands,categories_tags,countries_tags,ingredients_text,nutriments,"
    "quantity,nutriscore_grade,image_url,image_front_url,labels_tags,"
    "allergens_tags,origins,manufacturing_places,packaging_text"
)

_SEARCH_CACHE_LOCK = threading.Lock()
_SEARCH_CACHE: dict[tuple[str, str], tuple[float, list[dict]]] = {}
_SEARCH_CACHE_MAX_ENTRIES = 128


def clear_search_cache() -> None:
    """Clear the in-process OFF/OBF/OPF search TTL cache (intended for test isolation)."""
    with _SEARCH_CACHE_LOCK:
        _SEARCH_CACHE.clear()


async def search_products_by_category(
    domain: str,
    *,
    sub_category: Optional[str] = None,
    category_tags: Sequence[str] = (),
    limit: int = 12,
    timeout_seconds: Optional[float] = None,
) -> list[dict]:
    """Search OFF (food) or OBF+OPF (cosmetic) with short TTL cache keyed by domain + sub-category."""
    capped_limit = max(1, min(int(limit), 24))
    query_terms: list[str] = []
    for tag in reversed(list(category_tags)):
        cleaned = str(tag).split(":", 1)[-1].replace("-", " ").strip()
        if cleaned and cleaned.lower() not in {"food", "foods", "snacks", "cosmetics", "personal care"}:
            query_terms.append(cleaned)
            break
    if sub_category:
        query_terms.append(sub_category.replace("_", " "))
    query = " ".join(dict.fromkeys(term for term in query_terms if term)).strip()
    if not query:
        return []

    sub_key = (sub_category or query).strip().lower()
    cache_key = (domain, sub_key)
    ttl_seconds = max(0, int(settings.ALTERNATIVES_SEARCH_CACHE_TTL_SECONDS))
    now = time.monotonic()
    if ttl_seconds > 0:
        with _SEARCH_CACHE_LOCK:
            cached = _SEARCH_CACHE.get(cache_key)
            if cached is not None and (now - cached[0]) < ttl_seconds:
                return [dict(item) for item in cached[1][:capped_limit]]

    targets = (
        [(OFF_SEARCH_URL, "off")]
        if domain == "food"
        else [(OBF_SEARCH_URL, "obf"), (OPF_SEARCH_URL, "opf")]
    )
    req_timeout = (
        float(timeout_seconds)
        if timeout_seconds is not None
        else float(settings.ALTERNATIVES_SEARCH_TIMEOUT_SECONDS)
    )
    results: list[dict] = []
    seen_codes: set[str] = set()
    try:
        async with borrow_async_client(timeout=req_timeout, headers=HEADERS) as client:
            for url, src in targets:
                try:
                    resp = await client.get(
                        url,
                        params={
                            "categories_tags_en": sub_category.replace("_", "-") if sub_category else query,
                            "search_terms": query,
                            "page_size": capped_limit,
                            "fields": _SEARCH_FIELDS,
                        },
                    )
                    if resp.status_code != 200:
                        continue
                    data = resp.json()
                    products = data.get("products") if isinstance(data, dict) else None
                    if not isinstance(products, list):
                        continue
                    for item in products:
                        if not isinstance(item, dict):
                            continue
                        code = str(item.get("code") or "").strip()
                        if code and code in seen_codes:
                            continue
                        if code:
                            seen_codes.add(code)
                        enriched = dict(item)
                        enriched.setdefault(SOURCE_KEY, src)
                        results.append(enriched)
                except Exception:
                    continue
    except Exception:
        return []

    capped = results[:capped_limit]
    if ttl_seconds > 0 and capped:
        with _SEARCH_CACHE_LOCK:
            if len(_SEARCH_CACHE) >= _SEARCH_CACHE_MAX_ENTRIES:
                oldest_key = min(_SEARCH_CACHE.items(), key=lambda entry: entry[1][0])[0]
                _SEARCH_CACHE.pop(oldest_key, None)
            _SEARCH_CACHE[cache_key] = (time.monotonic(), [dict(item) for item in capped])
    return capped


async def search_products_by_name(
    query: str,
    *,
    category: str = "auto",
    limit: int = 5,
    timeout_seconds: float = 2.5,
) -> list[dict]:
    """Query OFF (and/or OBF+OPF) /api/v2/search by product name with clean timeouts."""
    cleaned = str(query or "").strip()
    if not cleaned:
        return []
    capped_limit = max(1, min(int(limit), 12))
    norm_cat = normalize_category_value(category) or "auto"
    if norm_cat == "food":
        targets = [(OFF_SEARCH_URL, "off", "https://world.openfoodfacts.org/product")]
    elif norm_cat == "cosmetic":
        targets = [
            (OBF_SEARCH_URL, "obf", "https://world.openbeautyfacts.org/product"),
            (OPF_SEARCH_URL, "opf", "https://world.openproductsfacts.org/product"),
        ]
    else:
        targets = [
            (OFF_SEARCH_URL, "off", "https://world.openfoodfacts.org/product"),
            (OBF_SEARCH_URL, "obf", "https://world.openbeautyfacts.org/product"),
        ]

    results: list[dict] = []
    seen_codes: set[str] = set()

    async def _query_target(client: httpx.AsyncClient, url: str, src: str, prod_base: str) -> list[dict]:
        try:
            resp = await client.get(
                url,
                params={
                    "search_terms": cleaned,
                    "page_size": capped_limit,
                    "fields": _SEARCH_FIELDS,
                },
            )
            if resp.status_code != 200:
                return []
            data = resp.json()
            products = data.get("products") if isinstance(data, dict) else None
            if not isinstance(products, list):
                return []
            out: list[dict] = []
            for item in products:
                if not isinstance(item, dict):
                    continue
                enriched = dict(item)
                enriched.setdefault(SOURCE_KEY, src)
                code = str(enriched.get("code") or "").strip()
                if code and not enriched.get("url"):
                    enriched["url"] = f"{prod_base}/{code}"
                out.append(enriched)
            return out
        except Exception:
            return []

    try:
        async with borrow_async_client(timeout=timeout_seconds, headers=HEADERS) as client:
            batches = await asyncio.wait_for(
                asyncio.gather(
                    *(_query_target(client, url, src, prod_base) for url, src, prod_base in targets)
                ),
                timeout=timeout_seconds,
            )
        for batch in batches:
            for item in batch:
                code = str(item.get("code") or "").strip()
                if code and code in seen_codes:
                    continue
                if code:
                    seen_codes.add(code)
                results.append(item)
    except Exception:
        return []
    # Prefer Indian-market products (en:india / 890 / Indian brand) while preserving relevance order.
    results.sort(key=lambda item: int(is_indian_market_product(record=item)), reverse=True)
    return results[:capped_limit]
