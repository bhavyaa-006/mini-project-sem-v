"""Persistence orchestration for product analysis and scan results."""
import json
from typing import Optional

from sqlalchemy.orm import Session

from app.models.product import Product
from app.models.result import Result
from app.models.scan import Scan
from app.models.user import User
from app.schemas.analysis import ProductAnalysisResponse
from app.services.engine_adapter import EngineAdapter


def get_latest_product_analysis(
    db: Session,
    user: User,
    product: Product,
) -> Optional[ProductAnalysisResponse]:
    scan = (
        db.query(Scan)
        .join(Result, Result.scan_id == Scan.id)
        .filter(
            Scan.user_id == user.id,
            Scan.product_id == product.id,
            Result.report_json.isnot(None),
        )
        .order_by(Scan.scanned_at.desc())
        .first()
    )
    if scan is None or scan.result is None or not scan.result.report_json:
        return None
    return ProductAnalysisResponse.model_validate_json(scan.result.report_json)


def persist_analysis(
    db: Session,
    user: User,
    product: Product,
    *,
    ocr_text: Optional[str] = None,
    image_path: Optional[str] = None,
) -> ProductAnalysisResponse:
    scan = Scan(
        user_id=user.id,
        product_id=product.id,
        barcode=product.barcode,
        image_path=image_path,
    )
    db.add(scan)
    try:
        db.flush()
        response = EngineAdapter().analyze_product(
            db,
            product,
            scan_id=str(scan.id),
            ocr_text=ocr_text,
            user_allergies=user.allergies,
            user_ingredient_preferences=user.ingredient_preferences,
            user_skin_type=user.skin_type,
        )
        product.health_score = response.score
        product.nutri_score = response.nutri_score
        product.safety_score = response.safety_score
        result = Result(
            scan_id=scan.id,
            health_score=response.score,
            rating_tier=response.rating_tier,
            nutri_score=response.nutri_score,
            safety_score=response.safety_score,
            is_compliant=response.legal_metrology.compliant,
            compliance_score=response.legal_metrology.compliance_score,
            missing_fields=json.dumps(response.legal_metrology.missing_fields),
            report_json=response.model_dump_json(),
        )
        db.add(result)
        db.commit()
        return response
    except Exception:
        db.rollback()
        raise


def persist_unidentified_analysis(
    db: Session,
    user: User,
    *,
    ocr_text: Optional[str] = None,
    image_path: Optional[str] = None,
) -> ProductAnalysisResponse:
    """Persist an OCR scan without inventing a linked product."""
    scan = Scan(
        user_id=user.id,
        product_id=None,
        barcode=None,
        image_path=image_path,
    )
    db.add(scan)
    try:
        db.flush()
        response = EngineAdapter().analyze_unidentified_label(
            scan_id=str(scan.id),
            ocr_text=ocr_text,
        )
        db.add(
            Result(
                scan_id=scan.id,
                health_score=None,
                rating_tier=None,
                nutri_score=None,
                safety_score=None,
                is_compliant=False,
                compliance_score=None,
                missing_fields=json.dumps(response.legal_metrology.missing_fields),
                report_json=response.model_dump_json(),
            )
        )
        db.commit()
        return response
    except Exception:
        db.rollback()
        raise


def get_persisted_analysis(
    db: Session,
    scan: Scan,
) -> Optional[ProductAnalysisResponse]:
    if scan.result is None or not scan.result.report_json:
        return None
    return ProductAnalysisResponse.model_validate_json(scan.result.report_json)
