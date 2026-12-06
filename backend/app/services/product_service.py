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
    normalize_product_type,
    to_internal_category,
)
from safescan_engines.data_sources.normalizer import normalize_nutrition_units
from safescan_engines.health.ingredient_matcher import split_ingredients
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

WEB_ENRICHED_KEY = "_safescan_web_enriched"
_CORE_FOOD_MACROS = ("energy_kcal", "protein_g", "carbohydrates_g", "fat_g")
_EMPTY_NAMES = {"", "unknown", "unknown product", "none", "null"}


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


def _non_empty_text(record: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        val = record.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def needs_web_enrichment(
    record: Optional[Mapping[str, Any]],
    product_type: Optional[str] = None,
) -> bool:
    """Return True whenever any critical identity, ingredients, nutrition, or metrology field is missing."""
    if not record:
        return True

    name = _non_empty_text(record, "product_name", "product_name_en", "name")
    brand = _non_empty_text(record, "brands", "brand")
    if name.casefold() in _EMPTY_NAMES or not brand:
        return True

    raw_ing_list = record.get("ingredients")
    ing_text = _non_empty_text(record, "ingredients_text", "ingredients_text_en")
    has_ingredients = (
        isinstance(raw_ing_list, list) and len(raw_ing_list) > 0
    ) or len(split_ingredients(ing_text)) > 0
    if not has_ingredients:
        return True

    resolved_type = normalize_product_type(product_type) or classify_product_type(record)
    if resolved_type == "food":
        nutriments = record.get("nutriments") or record.get("nutrition_per_100g") or {}
        normalized_macros = (
            normalize_nutrition_units(nutriments)
            if isinstance(nutriments, Mapping)
            else {}
        )
        if not normalized_macros or any(macro not in normalized_macros for macro in _CORE_FOOD_MACROS):
            return True

    has_net_qty = bool(_non_empty_text(record, "quantity", "product_quantity", "net_quantity"))
    has_mrp = bool(_non_empty_text(record, "mrp", "mrp_display", "max_retail_price"))
    has_manufacturer = bool(
        _non_empty_text(
            record,
            "manufacturer",
            "manufacturer_name",
            "manufactured_by",
            "manufacturing_company",
            "brand_owner",
            "manufacturing_places",
        )
    )
    if not (has_net_qty and has_mrp and has_manufacturer):
        return True

    return False


# Preserve internal alias if referenced elsewhere.
_needs_web_enrichment = needs_web_enrichment


async def _enrich_with_web_search(
    barcode: str,
    seed: Optional[Mapping[str, Any]] = None,
    *,
    category_hint: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    extraction = await lookup_product_on_web_async(
        barcode=barcode,
        brand=str(seed.get("brands") or seed.get("brand") or "").strip() or None if seed else None,
        product_name=(
            str(seed.get("product_name") or seed.get("product_name_en") or seed.get("name") or "").strip() or None
            if seed
            else None
        ),
        category_hint=category_hint,
        tavily_api_key=settings.TAVILY_API_KEY,
        serper_api_key=settings.SERPER_API_KEY,
        groq_api_key=settings.GROQ_API_KEY,
        groq_model=settings.GROQ_MODEL,
        groq_base_url=settings.GROQ_BASE_URL,
        cloudflare_account_id=settings.CLOUDFLARE_ACCOUNT_ID,
        cloudflare_api_token=settings.CLOUDFLARE_API_TOKEN,
        cloudflare_model=settings.CLOUDFLARE_MODEL,
        cloudflare_base_url=settings.CLOUDFLARE_AI_BASE_URL,
    )
    if extraction is None:
        return None
    return web_extraction_to_off_payload(extraction, barcode=barcode)


async def get_or_fetch_product(
    db: Session,
    barcode: str,
    category: str = "auto",
    *,
    enable_web_lookup: bool = True,
) -> Optional[Product]:
    """Return cached product, correcting stale classification and running Tier 1 (+ optional Tier 2) waterfall."""
    # 1. Try DB cache first — re-classify and enrich if stale, misclassified, or missing fields.
    product = db.query(Product).filter(Product.barcode == barcode).first()
    if product:
        cached_data = _read_off_data(product.off_data)
        cached_record = {
            **cached_data,
            "name": product.name,
            "brand": product.brand,
            "brands": cached_data.get("brands") or product.brand or "",
            "category": product.category,
            "ingredients_text": product.ingredients_text or cached_data.get("ingredients_text") or "",
        }
        reclassified_type = classify_product_type(cached_record)
        expected_category = to_internal_category(reclassified_type) or "food"
        category_drifted = expected_category != (product.category or "").strip().casefold()
        missing_ingredients = not bool((product.ingredients_text or "").strip())
        cache_needs_refresh = product_data_needs_refresh(cached_data, category=category)
        needs_web_cache_bypass = (
            enable_web_lookup
            and not cached_data.get(WEB_ENRICHED_KEY)
            and settings.has_llm_configured
            and needs_web_enrichment(cached_record, reclassified_type)
        )

        if category_drifted or missing_ingredients or cache_needs_refresh or needs_web_cache_bypass:
            fetched = (
                await fetch_product(barcode, category)
                if (category_drifted or missing_ingredients or cache_needs_refresh)
                else None
            )
            candidate = merge_product_data(cached_record, fetched) if fetched else dict(cached_record)
            candidate_type = classify_product_type(candidate)
            web_ran = False
            if enable_web_lookup and needs_web_enrichment(candidate, candidate_type):
                web_ran = settings.has_llm_configured
                web_payload = await _enrich_with_web_search(
                    barcode,
                    candidate,
                    category_hint=(category if category != "auto" else candidate_type),
                )
                if web_payload:
                    fetched = merge_product_data(fetched or {}, web_payload)
            checked_at = datetime.now(timezone.utc).isoformat()
            if fetched:
                merged = merge_product_data(cached_data, fetched)
                merged[OFF_CHECKED_AT] = checked_at
                if web_ran:
                    merged[WEB_ENRICHED_KEY] = True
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
                if web_ran:
                    cached_data[WEB_ENRICHED_KEY] = True
                product.off_data = json.dumps(cached_data)
                if category_drifted:
                    product._off_data_refreshed = True
            db.commit()
            db.refresh(product)
        return product

    # 2. Fetch parallel OFF + OBF + OPF concurrently
    raw = await fetch_product(barcode, category)
    # 3. Tier 2 Open-Web Product Search whenever DB result is missing or incomplete
    probed_type = classify_product_type(raw) if raw else None
    web_ran = False
    if enable_web_lookup and needs_web_enrichment(raw, probed_type):
        web_ran = settings.has_llm_configured
        web_payload = await _enrich_with_web_search(
            barcode,
            raw,
            category_hint=(category if category != "auto" else probed_type),
        )
        if web_payload:
            raw = merge_product_data(raw, web_payload) if raw else web_payload

    if not raw:
        return None

    raw[OFF_CHECKED_AT] = datetime.now(timezone.utc).isoformat()
    if web_ran:
        raw[WEB_ENRICHED_KEY] = True
    fields = parse_product_fields(raw, barcode, category)
    product = Product(**fields)
    db.add(product)
    db.commit()
    db.refresh(product)
    return product
