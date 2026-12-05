"""
Product service – fetch from DB cache or pull from Open Food Facts / OBF.
"""
import json
from datetime import datetime, timezone
from collections.abc import Mapping
from typing import Optional
from sqlalchemy.orm import Session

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


async def get_or_fetch_product(db: Session, barcode: str, category: str = "food") -> Optional[Product]:
    """Return cached product, enriching sparse OFF/OBF metadata when needed."""
    # 1. Try DB cache first
    product = db.query(Product).filter(Product.barcode == barcode).first()
    if product:
        cached_data = _read_off_data(product.off_data)
        if product_data_needs_refresh(cached_data, category=category):
            fetched = await fetch_product(barcode, category)
            checked_at = datetime.now(timezone.utc).isoformat()
            if fetched:
                merged = merge_product_data(cached_data, fetched)
                merged[OFF_CHECKED_AT] = checked_at
                fields = parse_product_fields(merged, barcode, category)
                product.name = (
                    fields["name"] if fields["name"] != "Unknown" else product.name
                )
                product.brand = fields["brand"] or product.brand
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

    # 2. Fetch from Open Food Facts / Open Beauty Facts
    raw = await fetch_product(barcode, category)
    if not raw:
        return None

    raw[OFF_CHECKED_AT] = datetime.now(timezone.utc).isoformat()
    fields = parse_product_fields(raw, barcode, category)
    product = Product(**fields)
    db.add(product)
    db.commit()
    db.refresh(product)
    return product
