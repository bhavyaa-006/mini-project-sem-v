"""
Scan history service – retrieve past scans for a user.
"""
import json
from typing import List
from uuid import UUID
from sqlalchemy.orm import Session

from app.models.scan import Scan
from app.schemas.history import ScanHistoryItem


def _rating_label(tier: str) -> str:
    return {"excellent": "Excellent", "good": "Good",
            "mediocre": "Mediocre", "poor": "Poor / Risky"}.get(tier or "", "Unknown")


def get_user_history(db: Session, user_id: UUID) -> List[ScanHistoryItem]:
    scans = (
        db.query(Scan)
        .filter(Scan.user_id == user_id)
        .order_by(Scan.scanned_at.desc())
        .limit(50)
        .all()
    )
    items = []
    for scan in scans:
        result = scan.result
        product = scan.product
        if not product or not result:
            continue
        items.append(
            ScanHistoryItem(
                id=str(scan.id),
                product_id=str(product.id),
                product_name=product.name,
                brand=product.brand or "",
                category=product.category,
                score=result.health_score or 0,
                rating_tier=result.rating_tier or "poor",
                rating_label=_rating_label(result.rating_tier),
                is_compliant=result.is_compliant,
                flagged_count=_flagged_count(result.report_json),
                timestamp=scan.scanned_at.isoformat(),
                thumbnail_url=product.image_url,
            )
        )
    return items


def _flagged_count(report_json: str | None) -> int:
    if not report_json:
        return 0
    try:
        return len(json.loads(report_json).get("flagged_ingredients", []))
    except (TypeError, ValueError):
        return 0
