"""
Scan history service – retrieve past scans for a user.
"""
import json
from typing import List, Optional
from uuid import UUID
from sqlalchemy.orm import Session

from app.models.scan import Scan
from app.schemas.history import ScanHistoryItem


def _rating_label(tier: Optional[str]) -> Optional[str]:
    if not tier:
        return None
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
        if not result:
            continue
        report = _report_payload(result.report_json)
        if product:
            product_id = str(product.id)
            product_name = product.name
            brand = product.brand
            category = product.category
            image_url = product.image_url
        else:
            product_id = None
            product_name = report.get("name")
            brand = report.get("brand")
            category = report.get("category")
            image_url = report.get("image_url")
        items.append(
            ScanHistoryItem(
                id=str(scan.id),
                product_id=product_id,
                product_name=product_name,
                brand=brand,
                category=category,
                score=result.health_score,
                rating_tier=result.rating_tier,
                rating_label=_rating_label(result.rating_tier),
                is_compliant=result.is_compliant,
                flagged_count=_flagged_count(result.report_json),
                timestamp=scan.scanned_at.isoformat(),
                thumbnail_url=image_url,
            )
        )
    return items


def _report_payload(report_json: str | None) -> dict:
    if not report_json:
        return {}
    try:
        report = json.loads(report_json)
    except (TypeError, ValueError):
        return {}
    return report if isinstance(report, dict) else {}


def _flagged_count(report_json: str | None) -> int:
    return len(_report_payload(report_json).get("flagged_ingredients", []))
