import asyncio
import json
import logging
import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from safescan_engines.classifier import classify_product_type, to_internal_category
from safescan_engines.health.ingredient_matcher import split_ingredients
from safescan_engines.legal_metrology.validators import validate_barcode_query_format
from safescan_engines.web_lookup import (
    discover_missing_ingredients_async,
    ingredients_need_discovery,
    web_extraction_to_off_payload,
)
from app.api.deps import get_db, get_current_user
from app.core.config import settings
from app.core.rate_limit import name_search_user_limiter
from app.schemas.analysis import ProductAnalysisResponse
from app.schemas.scan import AnalyzeRequest
from app.services.name_search_service import resolve_and_analyze_by_name
from app.services.off_client import merge_product_data, normalize_category_value
from app.services.product_service import _apply_food_defaults_to_off_record, get_or_fetch_product
from app.services.analysis_service import (
    get_latest_product_analysis,
    persist_analysis,
)
from app.models.product import Product
from app.models.user import User

router = APIRouter(prefix="/analyze", tags=["analyze"])
logger = logging.getLogger(__name__)


@router.post("/", response_model=ProductAnalysisResponse)
async def analyze(
    payload: AnalyzeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Full product analysis: barcode waterfall, LLM-grounded name search, or inline OCR."""
    t_total = time.perf_counter()
    requested_category = normalize_category_value(payload.category) or "auto"
    if payload.barcode:
        cleaned_barcode, ok, err = validate_barcode_query_format(payload.barcode)
        if not ok or not cleaned_barcode:
            raise HTTPException(status_code=422, detail=err or "Invalid barcode format")
        product = await get_or_fetch_product(db, cleaned_barcode, requested_category)
        if not product:
            fallback_cat = to_internal_category(
                classify_product_type(
                    {
                        "product_name": payload.product_name,
                        "ocr_text": payload.ocr_text,
                        "requested_category": requested_category,
                    }
                )
            ) or "food"
            product = Product(
                barcode=cleaned_barcode,
                name=payload.product_name or "Unknown Product",
                category=fallback_cat,
                ingredients_text=payload.ocr_text,
            )

            def _flush_fallback_barcode() -> None:
                db.add(product)
                db.flush()

            await asyncio.to_thread(_flush_fallback_barcode)
    elif payload.product_name and payload.product_name.strip():
        has_inline_ocr = bool(payload.ocr_text and payload.ocr_text.strip())
        if payload.candidate is not None or not has_inline_ocr:
            if not name_search_user_limiter.allow(
                str(current_user.id),
                limit=settings.NAME_SEARCH_USER_RATE_LIMIT_PER_MINUTE,
                window_seconds=60.0,
            ):
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": "Product search rate limit exceeded. Please wait before trying again.",
                        "code": "rate_limit_exceeded",
                    },
                )
            return await resolve_and_analyze_by_name(
                db,
                current_user,
                product_name=payload.product_name.strip(),
                category=requested_category,
                ocr_text=payload.ocr_text,
                candidate=payload.candidate,
            )

        inline_cat = to_internal_category(
            classify_product_type(
                {
                    "product_name": payload.product_name,
                    "ocr_text": payload.ocr_text,
                    "requested_category": requested_category,
                }
            )
        ) or "food"
        product = Product(
            name=payload.product_name,
            category=inline_cat,
            ingredients_text=payload.ocr_text,
        )

        def _flush_inline_product() -> None:
            db.add(product)
            db.flush()

        await asyncio.to_thread(_flush_inline_product)
    else:
        raise HTTPException(status_code=422, detail="Provide barcode or product_name")

    ing_diag = dict(getattr(product, "_ingredient_lookup_diag", None) or {})
    if not ing_diag:
        ing_diag = {
            "source": (
                "ocr"
                if (payload.ocr_text and split_ingredients(payload.ocr_text))
                else ("catalog" if split_ingredients(product.ingredients_text) else "none")
            ),
            "query": "",
            "hits": 0,
        }

    initial_ing_tokens = (
        list(getattr(product, "ingredients", None) or [])
        if getattr(product, "ingredients", None)
        else split_ingredients(product.ingredients_text)
    )
    llm_discovery_failed = False
    if (
        ingredients_need_discovery(
            [str(x) for x in initial_ing_tokens],
            product_name=product.name,
            category=product.category,
        )
        and ((product.name and product.name != "Unknown Product") or product.barcode)
        and settings.has_llm_configured
    ):
        try:
            discovered_web = await asyncio.wait_for(
                discover_missing_ingredients_async(
                    barcode=product.barcode,
                    brand=product.brand,
                    product_name=None if product.name == "Unknown Product" else product.name,
                    category_hint=requested_category if requested_category != "auto" else product.category,
                    ocr_text=payload.ocr_text,
                    tavily_api_key=settings.TAVILY_API_KEY,
                    serper_api_key=settings.SERPER_API_KEY,
                    gemini_api_key=settings.GEMINI_API_KEY,
<<<<<<< HEAD
                ),
                timeout=settings.LLM_ENRICHMENT_TIMEOUT_SECONDS,
=======
                    gemini_base_url=settings.GEMINI_BASE_URL,
                    gemini_primary_model=settings.GEMINI_PRIMARY_MODEL,
                    gemini_fallback_model=settings.GEMINI_FALLBACK_MODEL,
                ),
                timeout=16.0,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
            )
        except asyncio.TimeoutError:
            discovered_web = None
            llm_discovery_failed = True
        except Exception:
            discovered_web = None
            llm_discovery_failed = True
        if discovered_web is not None:
            disc_diag = getattr(discovered_web, "_diag", None) or {}
            if disc_diag:
                ing_diag["query"] = str(disc_diag.get("query") or "")
                ing_diag["hits"] = int(disc_diag.get("hits") or 0)
            existing_off: dict = {}
            if product.off_data:
                try:
                    loaded = json.loads(product.off_data)
                    if isinstance(loaded, dict):
                        existing_off = loaded
                except (TypeError, ValueError):
                    existing_off = {}
            seed_off = {
                **existing_off,
                **({"product_name": product.name} if product.name and product.name != "Unknown Product" else {}),
                **({"brands": product.brand} if product.brand else {}),
                **({"category": product.category} if product.category else {}),
                **({"ingredients_text": product.ingredients_text} if product.ingredients_text else {}),
            }
            disc_payload = web_extraction_to_off_payload(discovered_web, barcode=product.barcode)
            notes = list(disc_payload.get("_safescan_extraction_notes") or [])
            if disc_payload.get("ingredients_text") and "Ingredients enriched via Indian product lookup" not in notes:
                notes.append("Ingredients enriched via Indian product lookup")
            if notes:
                disc_payload["_safescan_extraction_notes"] = notes
            merged_off = merge_product_data(seed_off, disc_payload)
            merged_off = _apply_food_defaults_to_off_record(
                merged_off,
                category_hint=requested_category,
            )
            if merged_off.get("ingredients_text"):
                ing_diag["source"] = "web_llm"

            def _save_enriched_product() -> None:
                if merged_off.get("ingredients_text") and not (product.ingredients_text and len(split_ingredients(product.ingredients_text)) > 1):
                    product.ingredients_text = str(merged_off["ingredients_text"])
                if not product.brand and merged_off.get("brands"):
                    product.brand = str(merged_off["brands"])
                if (not product.name or product.name == "Unknown Product") and merged_off.get("product_name"):
                    product.name = str(merged_off["product_name"])
                product.off_data = json.dumps(merged_off)
                product._off_data_refreshed = True
                db.add(product)
                db.commit()

            await asyncio.to_thread(_save_enriched_product)

    timings: dict[str, float] = {"ai_ms": 0.0, "db_ms": 0.0}
    has_product_ingredients = bool(
        split_ingredients(product.ingredients_text) or getattr(product, "ingredients", None)
    )
    if (
        not payload.ocr_text
        and not getattr(product, "_off_data_refreshed", False)
        and has_product_ingredients
    ):
        existing = await asyncio.to_thread(get_latest_product_analysis, db, current_user, product)
        if existing is not None and bool(existing.ingredients):
            stage = getattr(product, "_stage_timings", {}) or {}
            logger.info(
                "[TIMING] endpoint=POST /analyze/ cached_analysis=True catalog_ms=%.1f web_search_ms=%.1f llm_ms=%.1f db_ms=%.1f total_ms=%.1f",
                float(stage.get("catalog_ms", 0.0)),
                float(stage.get("web_search_ms", 0.0)),
                float(stage.get("llm_ms", 0.0)),
                float(stage.get("db_ms", 0.0)),
                round((time.perf_counter() - t_total) * 1000, 1),
            )
            logger.info(
                '[INGREDIENT_LOOKUP] source=%s query="%s" hits=%d ingredients_found=%d',
                ing_diag.get("source") or "catalog",
                str(ing_diag.get("query") or ""),
                int(ing_diag.get("hits") or 0),
                len(existing.ingredients),
            )
            return existing
    result = await asyncio.to_thread(
        persist_analysis,
        db,
        current_user,
        product,
        ocr_text=payload.ocr_text,
        timings=timings,
    )
    if llm_discovery_failed or (
        not result.ingredients
        and (product.name == "Unknown Product" or not settings.has_llm_configured)
    ):
        result = result.model_copy(
            update={"partial_extraction": True, "offline_extraction": True}
        )
    stage = getattr(product, "_stage_timings", {}) or {}
    logger.info(
        "[TIMING] endpoint=POST /analyze/ catalog_ms=%.1f web_search_ms=%.1f llm_ms=%.1f db_ms=%.1f total_ms=%.1f",
        float(stage.get("catalog_ms", 0.0)),
        float(stage.get("web_search_ms", 0.0)),
        round(float(stage.get("llm_ms", 0.0)) + timings["ai_ms"], 1),
        round(float(stage.get("db_ms", 0.0)) + timings["db_ms"], 1),
        round((time.perf_counter() - t_total) * 1000, 1),
    )
    final_count = len(result.ingredients)
    logger.info(
        '[INGREDIENT_LOOKUP] source=%s query="%s" hits=%d ingredients_found=%d',
        (ing_diag.get("source") or "catalog") if final_count > 0 else "none",
        str(ing_diag.get("query") or ""),
        int(ing_diag.get("hits") or 0),
        final_count,
    )
    return result
