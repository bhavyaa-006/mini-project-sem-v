import logging
import time
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from safescan_engines.legal_metrology.validators import validate_barcode_query_format
from app.api.deps import get_db
from app.schemas.product import ProductResponse, product_to_response
from app.services.product_service import get_or_fetch_product

router = APIRouter(prefix="/products", tags=["products"])
logger = logging.getLogger(__name__)


@router.get("/{barcode}", response_model=ProductResponse)
async def get_product(
    barcode: str,
    category: str = Query(default="auto", pattern="^(auto|food|cosmetic|cosmetics)$"),
    db: Session = Depends(get_db),
):
    """Fetch product by barcode (Hot TTL Cache -> Neon DB -> 2.5s OFF/OBF/OPF -> 7.5s Web Lookup)."""
    t0 = time.perf_counter()
    cleaned_barcode, ok, err = validate_barcode_query_format(barcode)
    if not ok or not cleaned_barcode:
        raise HTTPException(status_code=422, detail=err or "Invalid barcode format")
    product = await get_or_fetch_product(db, cleaned_barcode, category)
    if not product:
        raise HTTPException(status_code=404, detail=f"Product with barcode '{cleaned_barcode}' not found")
    stage = getattr(product, "_stage_timings", {}) or {}
    logger.info(
        "[TIMING] endpoint=GET /products/%s hot_cache=%s catalog_ms=%.1f web_search_ms=%.1f llm_ms=%.1f db_ms=%.1f total_ms=%.1f",
        cleaned_barcode,
        bool(stage.get("hot_cache", False)),
        float(stage.get("catalog_ms", 0.0)),
        float(stage.get("web_search_ms", 0.0)),
        float(stage.get("llm_ms", 0.0)),
        float(stage.get("db_ms", 0.0)),
        round((time.perf_counter() - t0) * 1000, 1),
    )
    resp = product_to_response(product)
    diag = getattr(product, "_ingredient_lookup_diag", None) or {}
    ing_count = len(resp.ingredients)
    logger.info(
        '[INGREDIENT_LOOKUP] source=%s query="%s" hits=%d ingredients_found=%d',
        (diag.get("source") or "catalog") if ing_count > 0 else "none",
        str(diag.get("query") or ""),
        int(diag.get("hits") or 0),
        ing_count,
    )
    return resp
