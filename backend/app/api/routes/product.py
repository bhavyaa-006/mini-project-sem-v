from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from safescan_engines.legal_metrology.validators import validate_barcode_query_format
from app.api.deps import get_db
from app.schemas.product import ProductResponse
from app.services.product_service import get_or_fetch_product

router = APIRouter(prefix="/products", tags=["products"])


@router.get("/{barcode}", response_model=ProductResponse)
async def get_product(
    barcode: str,
    category: str = Query(default="auto", pattern="^(auto|food|cosmetic|cosmetics)$"),
    db: Session = Depends(get_db),
):
    """Fetch product by barcode (from cache or OFF -> OBF -> OPF -> Web Search)."""
    cleaned_barcode, ok, err = validate_barcode_query_format(barcode)
    if not ok or not cleaned_barcode:
        raise HTTPException(status_code=422, detail=err or "Invalid barcode format")
    product = await get_or_fetch_product(db, cleaned_barcode, category)
    if not product:
        raise HTTPException(status_code=404, detail=f"Product with barcode '{cleaned_barcode}' not found")
    return product
