"""
Product service – fetch from DB cache, Tier 1 (OFF/OBF/OPF), or Tier 2 Web Search.
"""
import json
from datetime import datetime, timezone
from collections.abc import Mapping
from typing import Any, Optional
from sqlalchemy.orm import Session

from safescan_engines.classifier import (
    classify_product_type,
    detect_product_type,
    to_internal_category,
)
from safescan_engines.web_lookup import (
    lookup_product_on_web_async,
    web_extraction_to_off_payload,
)
from app.core.config import settings
from app.models.product import Product
from app.services.off_client import (
    OFF_CHECKED_AT,
    fetch_product,
    merge_product_data,
    parse_product_fields,
    product_data_needs_refresh,
)


def _read_off_data(raw: object) -> dict[str, object]:
    if isinstance(raw, Mapping):
        return dict(raw)
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return dict(data) if isinstance(data, Mapping) else {}
    return {}


def _needs_web_enrichment(raw: Optional[Mapping[str, Any]]) -> bool:
    """Return True when ingredients are empty, product_name is missing, or product_type is ambiguous."""
    if not raw:
        return True
    has_ingredients = bool(
        str(raw.get("ingredients_text") or raw.get("ingredients_text_en") or "").strip()
    )
    product_name = str(raw.get("product_name") or raw.get("product_name_en") or "").strip()
    has_name = bool(product_name) and product_name.casefold() not in {
        "unknown",
        "unknown product",
        "none",
        "null",
    }
    has_clear_type = detect_product_type(raw) is not None
    return not has_ingredients or not has_name or not has_clear_type


async def _enrich_with_web_search(
    barcode: str,
    seed: Optional[Mapping[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    extraction = await lookup_product_on_web_async(
        barcode=barcode,
        brand=str(seed.get("brands") or "").strip() or None if seed else None,
        product_name=str(seed.get("product_name") or "").strip() or None if seed else None,
        tavily_api_key=settings.TAVILY_API_KEY,
        serper_api_key=settings.SERPER_API_KEY,
        openrouter_api_key=settings.OPENROUTER_API_KEY,
        openrouter_model=settings.OPENROUTER_MODEL,
        openrouter_base_url=settings.OPENROUTER_BASE_URL,
    )
    if extraction is None:
        return None
    return web_extraction_to_off_payload(extraction, barcode=barcode)


async def get_or_fetch_product(db: Session, barcode: str, category: str = "auto") -> Optional[Product]:
    """Return cached product, correcting stale classification and running full Tier 1+2 waterfall."""
    # 1. Try DB cache first — re-classify and enrich if stale, misclassified, or missing ingredients.
    product = db.query(Product).filter(Product.barcode == barcode).first()
    if product:
        cached_data = _read_off_data(product.off_data)
        cached_record = {
            **cached_data,
            "name": product.name,
            "brand": product.brand,
            "category": product.category,
            "ingredients_text": product.ingredients_text or cached_data.get("ingredients_text") or "",
        }
        reclassified_type = classify_product_type(cached_record)
        expected_category = to_internal_category(reclassified_type) or "food"
        category_drifted = expected_category != (product.category or "").strip().casefold()
        missing_ingredients = not bool((product.ingredients_text or "").strip())

        if category_drifted or missing_ingredients or product_data_needs_refresh(cached_data, category=category):
            fetched = await fetch_product(barcode, category)
            candidate = merge_product_data(cached_data, fetched) if fetched else dict(cached_data)
            candidate.setdefault("product_name", product.name if product.name != "Unknown" else "")
            candidate.setdefault("ingredients_text", product.ingredients_text or "")
            if _needs_web_enrichment(candidate):
                web_payload = await _enrich_with_web_search(barcode, candidate)
                if web_payload:
                    fetched = merge_product_data(fetched or {}, web_payload)
            checked_at = datetime.now(timezone.utc).isoformat()
            if fetched:
                merged = merge_product_data(cached_data, fetched)
                merged[OFF_CHECKED_AT] = checked_at
                fields = parse_product_fields(merged, barcode, category)
                product.name = (
                    fields["name"] if fields["name"] != "Unknown" else product.name
                )
                product.brand = fields["brand"] or product.brand
                product.category = fields["category"]
                product.ingredients_text = (
                    fields["ingredients_text"] or product.ingredients_text
                )
                product.image_url = fields["image_url"] or product.image_url
                product.nutri_score = (
                    None
                    if fields["category"] == "cosmetic"
                    else (fields["nutri_score"] or product.nutri_score)
                )
                product.off_data = json.dumps(merged)
                product._off_data_refreshed = True
            else:
                product.category = expected_category
                if expected_category == "cosmetic":
                    product.nutri_score = None
                cached_data["product_type"] = reclassified_type
                cached_data["_safescan_inferred_category"] = expected_category
                cached_data[OFF_CHECKED_AT] = checked_at
                product.off_data = json.dumps(cached_data)
                if category_drifted:
                    product._off_data_refreshed = True
            db.commit()
            db.refresh(product)
        return product

    # 2. Fetch parallel OFF + OBF (+ OPF when needed)
    raw = await fetch_product(barcode, category)
    # 3. Tier 2 Open-Web Product Search when missing, empty ingredients, missing name, or ambiguous type
    if _needs_web_enrichment(raw):
        web_payload = await _enrich_with_web_search(barcode, raw)
        if web_payload:
            raw = merge_product_data(raw, web_payload) if raw else web_payload

    if not raw:
        return None

    raw[OFF_CHECKED_AT] = datetime.now(timezone.utc).isoformat()
    fields = parse_product_fields(raw, barcode, category)
    product = Product(**fields)
    db.add(product)
    db.commit()
    db.refresh(product)
    return product
