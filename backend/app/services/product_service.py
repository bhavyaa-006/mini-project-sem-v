"""
Product service – fetch from DB cache, Tier 1 (OFF/OBF/OPF), or Tier 2 Web Search.
"""
import json
from datetime import datetime, timezone
from collections.abc import Mapping
from typing import Any, Optional
from sqlalchemy.orm import Session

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
    """Return True when Tier 1 missed or returned empty ingredients and empty nutriments."""
    if not raw:
        return True
    has_ingredients = bool(
        str(raw.get("ingredients_text") or raw.get("ingredients_text_en") or "").strip()
    )
    nutriments = raw.get("nutriments")
    has_nutriments = isinstance(nutriments, Mapping) and any(
        v is not None and not isinstance(v, bool) for v in nutriments.values()
    )
    return not has_ingredients and not has_nutriments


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
    """Return cached product, enriching sparse OFF/OBF/OPF or web-search metadata."""
    # 1. Try DB cache first
    product = db.query(Product).filter(Product.barcode == barcode).first()
    if product:
        cached_data = _read_off_data(product.off_data)
        if product_data_needs_refresh(cached_data, category=category):
            fetched = await fetch_product(barcode, category)
            if _needs_web_enrichment(fetched):
                web_payload = await _enrich_with_web_search(barcode, fetched or cached_data)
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
                if fields.get("category") and fields["category"] != product.category:
                    product.category = fields["category"]
                product.ingredients_text = (
                    fields["ingredients_text"] or product.ingredients_text
                )
                product.image_url = fields["image_url"] or product.image_url
                product.nutri_score = fields["nutri_score"] or product.nutri_score
                product.off_data = json.dumps(merged)
                product._off_data_refreshed = True
            else:
                cached_data[OFF_CHECKED_AT] = checked_at
                product.off_data = json.dumps(cached_data)
            db.commit()
            db.refresh(product)
        return product

    # 2. Fetch from Tier 1 (OFF / OBF / OPF)
    raw = await fetch_product(barcode, category)
    # 3. Tier 2 Open-Web Product Search when Tier 1 misses or lacks ingredients & nutriments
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
