import uuid
from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.models.product import Product
from app.services.engine_adapter import get_alternatives as fetch_alternatives

router = APIRouter(prefix="/alternatives", tags=["alternatives"])


@router.get("/{product_id}")
def get_alternatives(
    product_id: str,
    db: Session = Depends(get_db),
):
    product = None
    try:
        prod_uuid = uuid.UUID(product_id) if isinstance(product_id, str) else product_id
        product = db.query(Product).filter(Product.id == prod_uuid).first()
    except (ValueError, TypeError):
        product = db.query(Product).filter(Product.barcode == product_id).first()

    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    return fetch_alternatives(db, product)
