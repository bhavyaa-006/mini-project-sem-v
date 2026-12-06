import asyncio
import logging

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
            db.add(product)
            db.flush()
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
        db.add(product)
        db.flush()
    else:
        raise HTTPException(status_code=422, detail="Provide barcode or product_name")

    timings: dict[str, float] = {"ai_ms": 0.0, "db_ms": 0.0}
    if not payload.ocr_text and not getattr(product, "_off_data_refreshed", False):
        existing = await asyncio.to_thread(get_latest_product_analysis, db, current_user, product)
        if existing is not None:
            return existing
    result = await asyncio.to_thread(
        persist_analysis,
        db,
        current_user,
        product,
        ocr_text=payload.ocr_text,
        timings=timings,
    )
    if payload.ocr_text:
        logger.info(
            "POST /analyze with ocr_text len=%d ai_ms=%.1f db_ms=%.1f",
            len(payload.ocr_text),
            timings["ai_ms"],
            timings["db_ms"],
        )
    return result
