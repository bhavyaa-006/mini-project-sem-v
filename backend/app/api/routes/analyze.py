import asyncio
import logging
import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from safescan_engines.classifier import classify_product_type, to_internal_category
from safescan_engines.legal_metrology.validators import validate_barcode_query_format
from app.api.deps import get_db, get_current_user
from app.core.config import settings
from app.core.rate_limit import name_search_user_limiter
from app.schemas.analysis import ProductAnalysisResponse
from app.schemas.scan import AnalyzeRequest
from app.services.name_search_service import resolve_and_analyze_by_name
from app.services.off_client import normalize_category_value
from app.services.product_service import get_or_fetch_product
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

    timings: dict[str, float] = {"ai_ms": 0.0, "db_ms": 0.0}
    if not payload.ocr_text and not getattr(product, "_off_data_refreshed", False):
        existing = await asyncio.to_thread(get_latest_product_analysis, db, current_user, product)
        if existing is not None:
            stage = getattr(product, "_stage_timings", {}) or {}
            logger.info(
                "[TIMING] endpoint=POST /analyze/ cached_analysis=True catalog_ms=%.1f web_search_ms=%.1f llm_ms=%.1f db_ms=%.1f total_ms=%.1f",
                float(stage.get("catalog_ms", 0.0)),
                float(stage.get("web_search_ms", 0.0)),
                float(stage.get("llm_ms", 0.0)),
                float(stage.get("db_ms", 0.0)),
                round((time.perf_counter() - t_total) * 1000, 1),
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
    stage = getattr(product, "_stage_timings", {}) or {}
    logger.info(
        "[TIMING] endpoint=POST /analyze/ catalog_ms=%.1f web_search_ms=%.1f llm_ms=%.1f db_ms=%.1f total_ms=%.1f",
        float(stage.get("catalog_ms", 0.0)),
        float(stage.get("web_search_ms", 0.0)),
        round(float(stage.get("llm_ms", 0.0)) + timings["ai_ms"], 1),
        round(float(stage.get("db_ms", 0.0)) + timings["db_ms"], 1),
        round((time.perf_counter() - t_total) * 1000, 1),
    )
    return result
