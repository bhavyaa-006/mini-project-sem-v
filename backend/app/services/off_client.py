"""
Open Food Facts (OFF) & Open Beauty Facts (OBF) API client.
Fetches product data by barcode and caches it in PostgreSQL.
"""
import json
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Optional
import httpx

OFF_BASE = "https://world.openfoodfacts.org/api/v2/product"
OBF_BASE = "https://world.openbeautyfacts.org/api/v2/product"
OFF_CHECKED_AT = "_safescan_last_live_check"

HEADERS = {"User-Agent": "SafeScan-PackCheck/1.0 (github.com/bhavyaa-006/mini-project-sem-v)"}


async def fetch_product(barcode: str, category: str = "food") -> Optional[dict]:
    """Return raw product dict from OFF/OBF or None if not found."""
    base = OBF_BASE if category == "cosmetic" else OFF_BASE
    url = f"{base}/{barcode}.json"
    try:
        async with httpx.AsyncClient(timeout=10.0, headers=HEADERS) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                return None
            data = resp.json()
            if data.get("status") != 1:
                return None
            return data.get("product", {})
    except Exception:
        return None


def parse_product_fields(raw: dict, barcode: str, category: str) -> dict:
    """Extract & normalize essential fields from OFF/OBF response."""
    return {
        "barcode": barcode,
        "name": raw.get("product_name") or raw.get("product_name_en") or "Unknown",
        "brand": raw.get("brands", ""),
        "category": category,
        "ingredients_text": raw.get("ingredients_text") or raw.get("ingredients_text_en", ""),
        "image_url": raw.get("image_url") or raw.get("image_front_url", ""),
        "nutri_score": raw.get("nutriscore_grade", "").upper() or None,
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

    fields = [
        raw.get("ingredients_text") or raw.get("ingredients_text_en"),
        raw.get("manufacturing_places"),
        raw.get("packaging_text"),
    ]
    if category != "cosmetic":
        nutriments = raw.get("nutriments")
        fields.append(nutriments if isinstance(nutriments, Mapping) else None)
    return any(not value for value in fields)


def merge_product_data(
    cached: Mapping[str, object],
    fetched: Mapping[str, object],
) -> dict[str, object]:
    """Keep useful cached fields while preferring non-empty live values."""
    merged = dict(cached)
    for key, value in fetched.items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), Mapping):
            merged[key] = {**merged[key], **value}
        elif value not in (None, "", [], {}):
            merged[key] = value
    return merged
