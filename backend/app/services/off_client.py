"""
Open Food Facts (OFF) & Open Beauty Facts (OBF) API client.
Fetches product data by barcode and caches it in PostgreSQL.
"""
import asyncio
import json
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Optional
import httpx

from safescan_engines.classifier import (
    classify_product_type,
    detect_product_type,
    normalize_product_type,
    to_internal_category,
)
from safescan_engines.data_sources.normalizer import (
    merge_product_records,
)

OFF_BASE = "https://world.openfoodfacts.org/api/v2/product"
OBF_BASE = "https://world.openbeautyfacts.org/api/v2/product"
OPF_BASE = "https://world.openproductsfacts.org/api/v2/product"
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
    if resolved_type == "cosmetics" and obf_raw is not None:
        ordered = [item for item in (obf_raw, off_raw, opf_raw) if item is not None]
        primary_source = "obf"
    else:
        ordered = [item for item in (off_raw, obf_raw, opf_raw) if item is not None]
        primary_source = str(ordered[0].get(SOURCE_KEY) or "off")

    merged = dict(ordered[0])
    for extra in ordered[1:]:
        merged = merge_product_records(merged, extra, prefer_existing_scalars=True)

    merged[SOURCE_KEY] = primary_source
    merged["product_type"] = resolved_type
    merged[INFERRED_CATEGORY_KEY] = to_internal_category(resolved_type) or "food"
    return merged


async def _fetch_single_db(
    client: httpx.AsyncClient,
    base: str,
    barcode: str,
) -> Optional[dict]:
    url = f"{base}/{barcode}.json"
    try:
        resp = await client.get(url)
        if resp.status_code != 200:
            return None
        data = resp.json()
        if data.get("status") != 1:
            return None
        product = data.get("product")
        return dict(product) if isinstance(product, dict) else None
    except Exception:
        return None


async def fetch_product(barcode: str, category: str = "auto") -> Optional[dict]:
    """Query OFF and OBF in parallel (plus OPF on miss/stub) and coalesce non-destructively."""
    async with httpx.AsyncClient(timeout=6.0, headers=HEADERS) as client:
        off_raw, obf_raw = await asyncio.gather(
            _fetch_single_db(client, OFF_BASE, barcode),
            _fetch_single_db(client, OBF_BASE, barcode),
        )
        if off_raw is not None:
            off_raw.setdefault(SOURCE_KEY, "off")
        if obf_raw is not None:
            obf_raw.setdefault(SOURCE_KEY, "obf")

        combined_primary = _combine_waterfall_candidates(
            off_raw=off_raw,
            obf_raw=obf_raw,
            opf_raw=None,
            requested_category=category,
        )
        needs_opf = (
            combined_primary is None
            or not str(
                combined_primary.get("ingredients_text")
                or combined_primary.get("ingredients_text_en")
                or ""
            ).strip()
            or detect_product_type(combined_primary) is None
        )
        opf_raw = await _fetch_single_db(client, OPF_BASE, barcode) if needs_opf else None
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
    nutri_grade = (
        None
        if resolved_type == "cosmetics"
        else str(enriched.get("nutriscore_grade") or "").strip().upper() or None
    )
    return {
        "barcode": barcode,
        "name": enriched.get("product_name") or enriched.get("product_name_en") or "Unknown",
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
