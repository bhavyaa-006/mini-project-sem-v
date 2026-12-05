"""
Open Food Facts (OFF) & Open Beauty Facts (OBF) API client.
Fetches product data by barcode and caches it in PostgreSQL.
"""
import json
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Optional
import httpx

from safescan_engines.data_sources.normalizer import (
    is_cosmetic_product,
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
    """Detect whether a barcode record belongs to cosmetics or food."""
    chunks: list[str] = []
    tags = raw.get("categories_tags")
    if isinstance(tags, (list, tuple)):
        chunks.extend(str(tag) for tag in tags)
    elif isinstance(tags, str):
        chunks.append(tags)
    for key in (
        "categories",
        "category",
        "product_category",
        "product_type",
        "_safescan_inferred_category",
    ):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            chunks.append(val)

    combined = " ".join(chunks).casefold()
    if is_cosmetic_product(
        source=source_db or raw.get(SOURCE_KEY),
        product_name=raw.get("product_name") or raw.get("product_name_en"),
        ingredients_text=raw.get("ingredients_text") or raw.get("ingredients_text_en"),
        tags=[*chunks, *(k for k in COSMETIC_TAG_KEYWORDS if k in combined)],
    ) or any(keyword in combined for keyword in COSMETIC_TAG_KEYWORDS):
        return "cosmetic"

    req_norm = normalize_category_value(requested_category)
    if req_norm == "cosmetic":
        return "cosmetic"
    return "food"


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
    """Query OFF -> OBF -> OPF waterfall for barcode metadata."""
    endpoints = (
        ("off", OFF_BASE),
        ("obf", OBF_BASE),
        ("opf", OPF_BASE),
    )
    async with httpx.AsyncClient(timeout=10.0, headers=HEADERS) as client:
        for source_db, base in endpoints:
            product = await _fetch_single_db(client, base, barcode)
            if product is not None:
                inferred = infer_product_category(
                    product,
                    source_db=source_db,
                    requested_category=category,
                )
                product.setdefault(SOURCE_KEY, source_db)
                product[INFERRED_CATEGORY_KEY] = inferred
                return product
    return None


def parse_product_fields(raw: dict, barcode: str, category: str) -> dict:
    """Extract & normalize essential fields from OFF/OBF/OPF/Web response."""
    source_db = str(raw.get(SOURCE_KEY) or "off")
    resolved_category = infer_product_category(
        raw,
        source_db=source_db,
        requested_category=category,
    )
    nutri_grade = (
        None
        if resolved_category == "cosmetic"
        else str(raw.get("nutriscore_grade") or "").strip().upper() or None
    )
    return {
        "barcode": barcode,
        "name": raw.get("product_name") or raw.get("product_name_en") or "Unknown",
        "brand": raw.get("brands", "") or raw.get("brand", ""),
        "category": resolved_category,
        "ingredients_text": raw.get("ingredients_text") or raw.get("ingredients_text_en", ""),
        "image_url": raw.get("image_url") or raw.get("image_front_url", ""),
        "nutri_score": nutri_grade,
        "off_data": json.dumps(raw),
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
