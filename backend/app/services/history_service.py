"""
Scan history service – retrieve snapshot-backed past scans for a user.
"""
import json
from typing import Any, List, Optional
from uuid import UUID
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.models.scan import Scan
from app.schemas.history import ScanHistoryItem


def _rating_label(tier: Optional[str]) -> Optional[str]:
    if not tier:
        return None
    return {
        "excellent": "Excellent",
        "good": "Good",
        "mediocre": "Mediocre",
        "poor": "Poor / Risky",
    }.get(tier or "", "Unknown")


def _json_dict(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def build_history_item_for_scan(scan: Scan) -> ScanHistoryItem:
    """Build a ScanHistoryItem from immutable scan/result snapshots first, falling back to Product."""
    result = scan.result
    product = scan.product
    snap = _json_dict(getattr(scan, "product_snapshot_json", None))
    report = _json_dict(result.report_json if result is not None else None)

    product_id = snap.get("product_id") or (str(product.id) if product is not None else None)
    raw_name = (
        report.get("product_name")
        or report.get("name")
        or snap.get("product_name")
        or snap.get("name")
        or (product.name if product is not None else None)
    )
    product_name = (
        raw_name.strip()
        if isinstance(raw_name, str)
        and raw_name.strip().casefold() not in {"", "unknown", "unknown product", "unidentified", "null"}
        else None
    )
    brand = report.get("brand") or snap.get("brand") or (product.brand if product is not None else None)
    category = (
        report.get("category")
        or snap.get("category")
        or (product.category if product is not None else None)
    )
    sub_category = report.get("sub_category") or snap.get("sub_category")
    variant = report.get("variant") or snap.get("variant")
    barcode = scan.barcode or report.get("barcode") or snap.get("barcode") or (product.barcode if product is not None else None)
    image_url = report.get("image_url") or snap.get("image_url") or (product.image_url if product is not None else None)
    source = report.get("source") or snap.get("source")
    timestamp = scan.scanned_at.isoformat() if scan.scanned_at is not None else ""

    if result is None:
        return ScanHistoryItem(
            id=str(scan.id),
            product_id=product_id,
            product_name=product_name,
            brand=brand,
            category=category,
            sub_category=sub_category,
            variant=variant,
            barcode=barcode,
            score=None,
            safety_score=None,
            score_status="insufficient_data",
            score_confidence=None,
            nutri_score=None,
            rating_tier=None,
            rating_label=None,
            is_compliant=False,
            compliance_status="insufficient_data",
            compliance_score=None,
            flagged_count=0,
            alternatives_count=0,
            timestamp=timestamp,
            thumbnail_url=image_url,
            source=source,
        )

    legal_payload = report.get("legal_metrology") if isinstance(report.get("legal_metrology"), dict) else {}
    compliance_status = (
        getattr(result, "overall_status", None)
        or legal_payload.get("overall_status")
        or ("compliant" if result.is_compliant else "insufficient_data")
    )
    if compliance_status not in {"compliant", "non_compliant", "insufficient_data"}:
        compliance_status = "insufficient_data"

    effective_score = result.health_score if result.health_score is not None else result.safety_score
    score_status = (
        getattr(result, "score_status", None)
        or report.get("score_status")
        or ("ok" if effective_score is not None else "insufficient_data")
    )
    if score_status not in {"ok", "insufficient_data"}:
        score_status = "ok" if effective_score is not None else "insufficient_data"

    score_confidence = getattr(result, "score_confidence", None) or report.get("score_confidence")
    if score_confidence not in {"high", "medium", "low"}:
        score_confidence = None

    alternatives_count = (
        result.alternatives_count
        if getattr(result, "alternatives_count", None) is not None
        else len(report.get("alternatives") or [])
    )

    return ScanHistoryItem(
        id=str(scan.id),
        product_id=product_id,
        product_name=product_name,
        brand=brand,
        category=category,
        sub_category=sub_category,
        variant=variant,
        barcode=barcode,
        score=result.health_score,
        safety_score=result.safety_score,
        score_status=score_status,
        score_confidence=score_confidence,
        nutri_score=result.nutri_score,
        rating_tier=result.rating_tier,
        rating_label=_rating_label(result.rating_tier),
        is_compliant=(compliance_status == "compliant"),
        compliance_status=compliance_status,
        compliance_score=result.compliance_score,
        flagged_count=_flagged_count(result.report_json),
        alternatives_count=alternatives_count,
        timestamp=timestamp,
        thumbnail_url=image_url,
        source=source,
    )


def get_user_history_page(
    db: Session,
    user_id: UUID,
    *,
    page: int = 1,
    limit: int = settings.HISTORY_DEFAULT_LIMIT,
) -> tuple[List[ScanHistoryItem], int]:
    """Return (paginated_items_newest_first, total_scans_for_user)."""
    safe_page = max(1, int(page))
    safe_limit = max(1, min(int(limit), settings.HISTORY_MAX_LIMIT))
    base_query = db.query(Scan).filter(Scan.user_id == user_id)
    total = base_query.count()
    scans = (
        base_query.options(joinedload(Scan.result), joinedload(Scan.product))
        .order_by(Scan.scanned_at.desc(), Scan.id.desc())
        .offset((safe_page - 1) * safe_limit)
        .limit(safe_limit)
        .all()
    )
    items = [build_history_item_for_scan(scan) for scan in scans]
    return items, total


def get_user_history(db: Session, user_id: UUID) -> List[ScanHistoryItem]:
    items, _ = get_user_history_page(db, user_id, page=1, limit=50)
    return items


def _report_payload(report_json: str | None) -> dict:
    return _json_dict(report_json)


def _flagged_count(report_json: str | None) -> int:
    return len(_report_payload(report_json).get("flagged_ingredients", []))
