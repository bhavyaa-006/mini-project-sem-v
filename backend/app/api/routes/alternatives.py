import asyncio
from typing import Union
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.config import settings
from app.core.rate_limit import alternatives_user_limiter
from app.models.product import Product
from app.models.user import User
from app.schemas.alternatives import AlternativeProduct, AlternativesResponse
from app.services.engine_adapter import get_alternatives_with_status

router = APIRouter(prefix="/alternatives", tags=["alternatives"])


@router.get("/{product_id}", response_model=Union[list[AlternativeProduct], AlternativesResponse])
async def get_alternatives(
    product_id: str,
    detailed: bool = Query(default=False, description="Return status/reason envelope when true."),
    limit: int = Query(
        default=settings.ALTERNATIVES_MAX_RESULTS,
        ge=1,
        le=10,
        description="Maximum number of alternatives to return.",
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not alternatives_user_limiter.allow(
        str(current_user.id),
        limit=settings.ALTERNATIVES_USER_RATE_LIMIT_PER_MINUTE,
        window_seconds=60.0,
    ):
        return JSONResponse(
            status_code=429,
            content={
                "detail": "Alternatives lookup rate limit exceeded. Please wait before trying again.",
                "code": "rate_limit_exceeded",
            },
        )

    product = None
    try:
        prod_uuid = uuid.UUID(product_id) if isinstance(product_id, str) else product_id
        product = db.query(Product).filter(Product.id == prod_uuid).first()
    except (ValueError, TypeError):
        product = db.query(Product).filter(Product.barcode == product_id).first()

    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(
                get_alternatives_with_status,
                db,
                product,
                user=current_user,
                limit=limit,
            ),
            timeout=float(settings.ALTERNATIVES_REQUEST_TIMEOUT_SECONDS),
        )
    except asyncio.TimeoutError as exc:
        raise HTTPException(
            status_code=504,
            detail="Alternatives lookup timed out",
        ) from exc

    if detailed:
        return result
    return result.alternatives
