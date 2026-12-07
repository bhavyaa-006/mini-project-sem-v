"""
Product service – fetch from DB cache, Tier 1 (OFF/OBF/OPF), or Tier 2 Web Search.
"""
import asyncio
from collections import OrderedDict
from collections.abc import Mapping
from datetime import datetime, timezone
import json
import logging
import threading
import time
from typing import Any, Optional
from sqlalchemy.orm import Session

from safescan_engines.classifier import (
    classify_product_type,
    normalize_product_type,
    to_internal_category,
)
from safescan_engines.data_sources.normalizer import normalize_nutrition_units
from safescan_engines.health.ingredient_matcher import split_ingredients
from safescan_engines.nutrition_defaults import apply_category_nutrition_defaults
from safescan_engines.web_lookup import (
    ingredients_need_discovery,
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

logger = logging.getLogger(__name__)

WEB_ENRICHED_KEY = "_safescan_web_enriched"
_CORE_FOOD_MACROS = (
    "energy_kcal",
    "protein_g",
    "carbohydrates_g",
    "fat_g",
    "sugars_g",
    "saturated_fat_g",
    "sodium_mg",
    "fiber_g",
)
_EMPTY_NAMES = {"", "unknown", "unknown product", "none", "null"}
_WEB_ENRICHMENT_BUDGET_SECONDS = 7.5
_HOT_CACHE_MAX_SIZE = 512
_HOT_CACHE_TTL_SECONDS = 3600.0
_HOT_CACHE_LOCK = threading.Lock()
_PRODUCT_HOT_CACHE: OrderedDict[tuple[str, str], tuple[float, dict[str, Any]]] = OrderedDict()


def clear_product_hot_cache() -> None:
    """Clear the in-process hot barcode TTL cache (intended for test isolation)."""
    with _HOT_CACHE_LOCK:
        _PRODUCT_HOT_CACHE.clear()


def _db_bind_key(db: Session) -> str:
    try:
        bind = db.get_bind()
        return str(getattr(bind, "url", "") or "")
    except Exception:
        return ""


def _read_hot_product(db: Session, barcode: str, category: str) -> Optional[Product]:
    db_key = _db_bind_key(db)
    cache_key = (db_key, barcode)
    now = time.monotonic()
    with _HOT_CACHE_LOCK:
        entry = _PRODUCT_HOT_CACHE.get(cache_key)
        if entry is None:
            return None
        expires_at, snap = entry
        if expires_at <= now:
            _PRODUCT_HOT_CACHE.pop(cache_key, None)
            return None
        _PRODUCT_HOT_CACHE.move_to_end(cache_key)
        snap_copy = dict(snap)

    # Respect requested category override if it conflicts with cached classification.
    if category in {"food", "cosmetic"} and snap_copy.get("category") != category:
        return None
    if not split_ingredients(snap_copy.get("ingredients_text")):
        return None
    cached_off = _read_off_data(snap_copy.get("off_data"))
    if product_data_needs_refresh(cached_off, category=category):
        return None
    prod = Product(
        id=snap_copy["id"],
        barcode=snap_copy["barcode"],
        name=snap_copy["name"],
        brand=snap_copy.get("brand"),
        category=snap_copy["category"],
        ingredients_text=snap_copy.get("ingredients_text"),
        image_url=snap_copy.get("image_url"),
        nutri_score=snap_copy.get("nutri_score"),
        off_data=snap_copy.get("off_data"),
    )
    return prod


def _write_hot_product(db: Session, product: Product) -> None:
    if product.id is None or not (product.barcode or "").strip():
        return
    if not split_ingredients(product.ingredients_text) and not bool(getattr(product, "ingredients", None)):
        return
    db_key = _db_bind_key(db)
    cache_key = (db_key, str(product.barcode))
    snap = {
        "id": product.id,
        "barcode": product.barcode,
        "name": product.name,
        "brand": product.brand,
        "category": product.category,
        "ingredients_text": product.ingredients_text,
        "image_url": product.image_url,
        "nutri_score": product.nutri_score,
        "off_data": product.off_data,
    }
    with _HOT_CACHE_LOCK:
        _PRODUCT_HOT_CACHE[cache_key] = (time.monotonic() + _HOT_CACHE_TTL_SECONDS, snap)
        _PRODUCT_HOT_CACHE.move_to_end(cache_key)
        while len(_PRODUCT_HOT_CACHE) > _HOT_CACHE_MAX_SIZE:
            _PRODUCT_HOT_CACHE.popitem(last=False)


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


def _has_populated_ingredients(
    product: Optional[Product],
    record: Optional[Mapping[str, Any]] = None,
) -> bool:
    if product is not None:
        if split_ingredients(product.ingredients_text):
            return True
        rel_ing = getattr(product, "ingredients", None)
        if isinstance(rel_ing, list) and len(rel_ing) > 0:
            return True
    if record:
        raw_list = record.get("ingredients")
        if isinstance(raw_list, list) and any(str(item).strip() for item in raw_list):
            return True
        if split_ingredients(_non_empty_text(record, "ingredients_text", "ingredients_text_en")):
            return True
    return False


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
    ing_tokens = (
        [str(item).strip() for item in raw_ing_list if str(item).strip()]
        if isinstance(raw_ing_list, list) and raw_ing_list
        else split_ingredients(ing_text)
    )
    resolved_type = normalize_product_type(product_type) or classify_product_type(record)
    if ingredients_need_discovery(ing_tokens, product_name=name, category=resolved_type):
        return True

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


def _compact_seed_catalog_context(seed: Optional[Mapping[str, Any]]) -> Optional[dict[str, Any]]:
    if not isinstance(seed, Mapping) or not seed:
        return None
    ctx = {
        k: seed.get(k)
        for k in (
            "code",
            "product_name",
            "brands",
            "category",
            "sub_category",
            "quantity",
            "ingredients_text",
            "nutriments",
            "allergens_tags",
            "labels_tags",
            "manufacturing_places",
            "packaging_text",
            "origins",
            "_safescan_source",
        )
        if seed.get(k) not in (None, "", [], {})
    }
    return ctx or None


def _apply_food_defaults_to_off_record(record: dict[str, Any], *, category_hint: str = "auto") -> dict[str, Any]:
    resolved_type = normalize_product_type(
        record.get("product_type")
        or (category_hint if category_hint != "auto" else None)
        or classify_product_type(record)
    )
    if resolved_type != "food":
        return record
    existing_nutr = record.get("nutriments")
    payload: dict[str, Any] = {
        "product_type": "food",
        "product_name": record.get("product_name") or record.get("product_name_en") or record.get("name"),
        "brand": record.get("brands") or record.get("brand"),
        "category": record.get("sub_category") or record.get("category"),
        "categories_tags": record.get("categories_tags") or [],
        "ingredients_text": record.get("ingredients_text") or record.get("ingredients_text_en"),
        "nutriments": dict(existing_nutr) if isinstance(existing_nutr, Mapping) else {},
        "score_assumptions": list(record.get("_safescan_score_assumptions") or []),
    }
    res = apply_category_nutrition_defaults(payload, nutrition_key="nutriments")
    if res.imputed_fields and isinstance(payload.get("nutriments"), Mapping):
        record["nutriments"] = dict(payload["nutriments"])
    if payload.get("score_assumptions"):
        record["_safescan_score_assumptions"] = list(payload["score_assumptions"])
    return record


async def _enrich_with_web_search(
    barcode: str,
    seed: Optional[Mapping[str, Any]] = None,
    *,
    category_hint: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    try:
        extraction = await asyncio.wait_for(
            lookup_product_on_web_async(
                barcode=barcode,
                brand=str(seed.get("brands") or seed.get("brand") or "").strip() or None if seed else None,
                product_name=(
                    str(seed.get("product_name") or seed.get("product_name_en") or seed.get("name") or "").strip() or None
                    if seed
                    else None
                ),
                category_hint=category_hint,
                catalog_context=_compact_seed_catalog_context(seed),
                tavily_api_key=settings.TAVILY_API_KEY,
                serper_api_key=settings.SERPER_API_KEY,
                groq_api_key=settings.GROQ_API_KEY,
                groq_model=settings.GROQ_MODEL,
                groq_base_url=settings.GROQ_BASE_URL,
                cloudflare_account_id=settings.CLOUDFLARE_ACCOUNT_ID,
                cloudflare_api_token=settings.CLOUDFLARE_API_TOKEN,
                cloudflare_model=settings.CLOUDFLARE_MODEL,
                cloudflare_base_url=settings.CLOUDFLARE_AI_BASE_URL,
                use_cache=True,
            ),
            timeout=_WEB_ENRICHMENT_BUDGET_SECONDS,
        )
    except asyncio.TimeoutError:
        logger.warning(
            "[TIMING] web_enrichment timed out after %.1fs barcode=%s",
            _WEB_ENRICHMENT_BUDGET_SECONDS,
            barcode,
        )
        return None
    if extraction is None:
        return None
    payload = web_extraction_to_off_payload(extraction, barcode=barcode)
    diag = getattr(extraction, "_diag", None)
    if isinstance(diag, Mapping):
        payload["_safescan_web_diag"] = dict(diag)
    if payload.get("ingredients_text"):
        seed_ing_text = _non_empty_text(seed, "ingredients_text", "ingredients_text_en") if seed else ""
        seed_tokens = split_ingredients(seed_ing_text) if seed_ing_text else []
        seed_name = _non_empty_text(seed, "product_name", "product_name_en", "name") if seed else ""
        if ingredients_need_discovery(seed_tokens, product_name=seed_name, category=category_hint):
            notes = list(payload.get("_safescan_extraction_notes") or [])
            if "Ingredients enriched via Indian product lookup" not in notes:
                notes.append("Ingredients enriched via Indian product lookup")
            payload["_safescan_extraction_notes"] = notes
    return payload


async def get_or_fetch_product(
    db: Session,
    barcode: str,
    category: str = "auto",
    *,
    enable_web_lookup: bool = True,
) -> Optional[Product]:
    """Return cached product, correcting stale classification and running Tier 1 (+ optional Tier 2) waterfall."""
    t_total = time.perf_counter()
    catalog_ms = 0.0
    web_search_ms = 0.0
    llm_ms = 0.0

    # 0. In-memory hot TTL cache hit avoids Neon PostgreSQL round-trips cleanly.
    hot_product = _read_hot_product(db, barcode, category)
    if hot_product is not None:
        total_ms = round((time.perf_counter() - t_total) * 1000, 1)
        timings = {
            "catalog_ms": 0.0,
            "web_search_ms": 0.0,
            "llm_ms": 0.0,
            "db_ms": 0.0,
            "total_ms": total_ms,
            "hot_cache": True,
        }
        hot_product._stage_timings = timings
        logger.info(
            "[TIMING] pipeline=product_lookup barcode=%s hot_cache=True catalog_ms=0.0 web_search_ms=0.0 llm_ms=0.0 db_ms=0.0 total_ms=%.1f",
            barcode,
            total_ms,
        )
        return hot_product

    # 1. Try DB cache first — re-classify and enrich if stale, misclassified, or missing ingredients/fields.
    t_db = time.perf_counter()
    product = db.query(Product).filter(Product.barcode == barcode).first()
    db_ms = (time.perf_counter() - t_db) * 1000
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
        has_cached_ingredients = _has_populated_ingredients(product, cached_record)
        missing_ingredients = not has_cached_ingredients
        ing_tokens = split_ingredients(cached_record.get("ingredients_text"))
        truncated_ingredients = ingredients_need_discovery(
            ing_tokens,
            product_name=cached_record.get("name"),
            category=reclassified_type,
        )
        cache_needs_refresh = product_data_needs_refresh(cached_data, category=category)
        needs_web_cache_bypass = (
            enable_web_lookup
            and settings.has_llm_configured
            and (
                missing_ingredients
                or truncated_ingredients
                or (
                    not cached_data.get(WEB_ENRICHED_KEY)
                    and needs_web_enrichment(cached_record, reclassified_type)
                )
            )
        )

        ing_source = "catalog" if has_cached_ingredients else "none"
        ing_query = ""
        ing_hits = 0
        if category_drifted or missing_ingredients or truncated_ingredients or cache_needs_refresh or needs_web_cache_bypass:
            fetched = None
            if category_drifted or missing_ingredients or cache_needs_refresh:
                t_cat = time.perf_counter()
                fetched = await fetch_product(barcode, category)
                catalog_ms += (time.perf_counter() - t_cat) * 1000
                if fetched and split_ingredients(str(fetched.get("ingredients_text") or "")):
                    ing_source = "catalog"
            candidate = merge_product_data(cached_record, fetched) if fetched else dict(cached_record)
            candidate_type = classify_product_type(candidate)
            web_ran = False
            if enable_web_lookup and (missing_ingredients or truncated_ingredients or needs_web_enrichment(candidate, candidate_type)):
                web_ran = settings.has_llm_configured
                t_web = time.perf_counter()
                web_payload = await _enrich_with_web_search(
                    barcode,
                    candidate,
                    category_hint=(category if category != "auto" else candidate_type),
                )
                elapsed_web = (time.perf_counter() - t_web) * 1000
                if web_payload:
                    sub_t = web_payload.pop("_safescan_web_timings", None)
                    if isinstance(sub_t, Mapping):
                        web_search_ms += float(sub_t.get("web_search_ms") or 0.0)
                        llm_ms += float(sub_t.get("llm_ms") or 0.0)
                    else:
                        web_search_ms += elapsed_web
                    web_diag = web_payload.pop("_safescan_web_diag", None)
                    if isinstance(web_diag, Mapping):
                        ing_query = str(web_diag.get("query") or "")
                        ing_hits = int(web_diag.get("hits") or 0)
                    if web_payload.get("ingredients_text"):
                        ing_source = "web_llm"
                    fetched = merge_product_data(fetched or {}, web_payload)
                elif web_ran:
                    web_search_ms += elapsed_web
            checked_at = datetime.now(timezone.utc).isoformat()
            t_db_write = time.perf_counter()
            if fetched:
                merged = merge_product_data(cached_data, fetched)
                merged[OFF_CHECKED_AT] = checked_at
                if web_ran:
                    merged[WEB_ENRICHED_KEY] = True
                merged = _apply_food_defaults_to_off_record(merged, category_hint=category)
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
            db_ms += (time.perf_counter() - t_db_write) * 1000

        if not (category_drifted and not (product.ingredients_text or "").strip()):
            _write_hot_product(db, product)
        final_ing_count = len(split_ingredients(product.ingredients_text))
        product._ingredient_lookup_diag = {
            "source": "none" if final_ing_count == 0 else ing_source,
            "query": ing_query,
            "hits": ing_hits,
            "ingredients_found": final_ing_count,
        }
        total_ms = round((time.perf_counter() - t_total) * 1000, 1)
        timings = {
            "catalog_ms": round(catalog_ms, 1),
            "web_search_ms": round(web_search_ms, 1),
            "llm_ms": round(llm_ms, 1),
            "db_ms": round(db_ms, 1),
            "total_ms": total_ms,
            "hot_cache": False,
        }
        product._stage_timings = timings
        logger.info(
            "[TIMING] pipeline=product_lookup barcode=%s hot_cache=False catalog_ms=%.1f web_search_ms=%.1f llm_ms=%.1f db_ms=%.1f total_ms=%.1f",
            barcode,
            timings["catalog_ms"],
            timings["web_search_ms"],
            timings["llm_ms"],
            timings["db_ms"],
            total_ms,
        )
        return product

    # 2. Fetch parallel OFF + OBF + OPF concurrently (capped at 2.5s)
    t_cat = time.perf_counter()
    raw = await fetch_product(barcode, category)
    catalog_ms = (time.perf_counter() - t_cat) * 1000
    # 3. Tier 2 Open-Web Product Search whenever DB result is missing or incomplete
    probed_type = classify_product_type(raw) if raw else None
    cold_ing_source = (
        "catalog" if (raw and split_ingredients(str(raw.get("ingredients_text") or ""))) else "none"
    )
    cold_ing_query = ""
    cold_ing_hits = 0
    web_ran = False
    if enable_web_lookup and needs_web_enrichment(raw, probed_type):
        web_ran = settings.has_llm_configured
        t_web = time.perf_counter()
        web_payload = await _enrich_with_web_search(
            barcode,
            raw,
            category_hint=(category if category != "auto" else probed_type),
        )
        elapsed_web = (time.perf_counter() - t_web) * 1000
        if web_payload:
            sub_t = web_payload.pop("_safescan_web_timings", None)
            if isinstance(sub_t, Mapping):
                web_search_ms += float(sub_t.get("web_search_ms") or 0.0)
                llm_ms += float(sub_t.get("llm_ms") or 0.0)
            else:
                web_search_ms += elapsed_web
            web_diag = web_payload.pop("_safescan_web_diag", None)
            if isinstance(web_diag, Mapping):
                cold_ing_query = str(web_diag.get("query") or "")
                cold_ing_hits = int(web_diag.get("hits") or 0)
            if web_payload.get("ingredients_text"):
                cold_ing_source = "web_llm"
            raw = merge_product_data(raw, web_payload) if raw else web_payload
        elif web_ran:
            web_search_ms += elapsed_web

    if not raw:
        total_ms = round((time.perf_counter() - t_total) * 1000, 1)
        logger.info(
            "[TIMING] pipeline=product_lookup barcode=%s outcome=not_found catalog_ms=%.1f web_search_ms=%.1f llm_ms=%.1f db_ms=%.1f total_ms=%.1f",
            barcode,
            round(catalog_ms, 1),
            round(web_search_ms, 1),
            round(llm_ms, 1),
            round(db_ms, 1),
            total_ms,
        )
        return None

    t_db_write = time.perf_counter()
    raw[OFF_CHECKED_AT] = datetime.now(timezone.utc).isoformat()
    if web_ran:
        raw[WEB_ENRICHED_KEY] = True
    raw = _apply_food_defaults_to_off_record(raw, category_hint=category)
    fields = parse_product_fields(raw, barcode, category)
    product = Product(**fields)
    db.add(product)
    db.commit()
    db.refresh(product)
    db_ms += (time.perf_counter() - t_db_write) * 1000
    _write_hot_product(db, product)
    cold_ing_count = len(split_ingredients(product.ingredients_text))
    product._ingredient_lookup_diag = {
        "source": "none" if cold_ing_count == 0 else cold_ing_source,
        "query": cold_ing_query,
        "hits": cold_ing_hits,
        "ingredients_found": cold_ing_count,
    }

    total_ms = round((time.perf_counter() - t_total) * 1000, 1)
    timings = {
        "catalog_ms": round(catalog_ms, 1),
        "web_search_ms": round(web_search_ms, 1),
        "llm_ms": round(llm_ms, 1),
        "db_ms": round(db_ms, 1),
        "total_ms": total_ms,
        "hot_cache": False,
    }
    product._stage_timings = timings
    logger.info(
        "[TIMING] pipeline=product_lookup barcode=%s hot_cache=False catalog_ms=%.1f web_search_ms=%.1f llm_ms=%.1f db_ms=%.1f total_ms=%.1f",
        barcode,
        timings["catalog_ms"],
        timings["web_search_ms"],
        timings["llm_ms"],
        timings["db_ms"],
        total_ms,
    )
    return product
