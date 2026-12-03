"""Replaceable boundary around the current lightweight analysis engines."""
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy.orm import Session

from app.engines.alternatives.recommender import recommend_alternatives
from app.engines.health.cosmetic_score import compute_cosmetic_score
from app.engines.health.ingredient_matcher import match_hazard_ingredients
from app.engines.health.nutri_score import compute_nutri_score
from app.engines.legal_metrology.rules import check_legal_metrology
from app.engines.summary.rule_based_summary import build_summary
from app.models.hazard_ingredient import HazardIngredient
from app.models.product import Product
from app.schemas.analysis import (
    AlternativeProduct,
    ProductAnalysisResponse,
)


def extract_text_from_image(image_bytes: bytes) -> Optional[str]:
    # TODO(engine-hook): ocr
    try:
        from app.services.ocr_service import extract_text_from_image as extract

        return extract(image_bytes)
    except ImportError:
        return None


class EngineAdapter:
    def analyze_product(
        self,
        db: Session,
        product: Product,
        *,
        scan_id: str,
        ocr_text: Optional[str] = None,
        user_allergies: Optional[List[str]] = None,
        user_skin_type: Optional[str] = None,
    ) -> ProductAnalysisResponse:
        ingredients_text = ocr_text or product.ingredients_text or ""
        ingredient_list = [item.strip() for item in ingredients_text.split(",") if item.strip()]

        hazard_records = db.query(HazardIngredient).filter(
            HazardIngredient.category == product.category
        ).all()
        # TODO(engine-hook): ingredient_hazard_matching
        flagged = match_hazard_ingredients(ingredient_list, hazard_records)

        if product.category == "food":
            # TODO(engine-hook): food_health_scoring
            score, nutri_score = compute_nutri_score(product, flagged)
            safety_score = None
        else:
            # TODO(engine-hook): cosmetic_safety_scoring
            score, nutri_score = compute_cosmetic_score(product, flagged), None
            safety_score = score

        # TODO(engine-hook): legal_metrology
        legal_metrology = check_legal_metrology(ocr_text or "", product.category)
        # TODO(engine-hook): alternatives
        alternatives = recommend_alternatives(db, product, score)

        positive_points: List[str] = []
        negative_points: List[str] = []
        if score >= 75:
            positive_points.append("Overall health score is excellent.")
        if nutri_score in ("A", "B"):
            positive_points.append(f"Nutri-Score grade {nutri_score} — nutritionally strong.")
        if legal_metrology.compliant:
            positive_points.append("All mandatory label fields present (Legal Metrology compliant).")

        high_hazards = [item for item in flagged if item.hazard_level == "high"]
        if high_hazards:
            negative_points.append(
                f"{len(high_hazards)} high-hazard ingredient(s) found: "
                f"{', '.join(item.name for item in high_hazards[:3])}."
            )
        if legal_metrology.missing_fields:
            negative_points.append(
                f"Missing label fields: {', '.join(legal_metrology.missing_fields[:3])}."
            )
        if score < 25:
            negative_points.append("Very low health score — consider a healthier alternative.")

        # TODO(engine-hook): rule_based_summary
        summary = build_summary(product.name, score, flagged, legal_metrology)
        tier = _rating_tier(score)
        return ProductAnalysisResponse(
            scan_id=scan_id,
            id=str(product.id),
            barcode=product.barcode,
            name=product.name,
            brand=product.brand or "",
            category=product.category,
            score=round(score, 1),
            rating_tier=tier,
            rating_label=_rating_label(tier),
            nutri_score=nutri_score,
            safety_score=round(safety_score, 1) if safety_score is not None else None,
            summary=summary,
            image_url=product.image_url,
            ingredients_text=ingredients_text,
            ingredients_list=ingredient_list,
            flagged_ingredients=flagged,
            positive_points=positive_points,
            negative_points=negative_points,
            legal_metrology=legal_metrology,
            alternatives=alternatives,
            scanned_at=datetime.now(timezone.utc).isoformat(),
            pack_verified=legal_metrology.compliant,
        )


def _rating_tier(score: float) -> str:
    if score >= 75:
        return "excellent"
    if score >= 50:
        return "good"
    if score >= 25:
        return "mediocre"
    return "poor"


def _rating_label(tier: str) -> str:
    return {
        "excellent": "Excellent",
        "good": "Good",
        "mediocre": "Mediocre",
        "poor": "Poor / Risky",
    }.get(tier, "Unknown")


def get_alternatives(db: Session, product: Product) -> list[AlternativeProduct]:
    # TODO(engine-hook): alternatives
    rows = (
        db.query(Product)
        .filter(
            Product.category == product.category,
            Product.id != product.id,
        )
        .order_by(Product.health_score.desc())
        .limit(5)
        .all()
    )
    return [
        AlternativeProduct(
            id=str(candidate.id),
            name=candidate.name,
            brand=candidate.brand or "",
            category=candidate.category,
            score=round(candidate.health_score or 0, 1),
            rating_tier=_rating_tier(candidate.health_score or 0),
            highlight_reason=f"Score: {round(candidate.health_score or 0)}",
            image_url=candidate.image_url,
        )
        for candidate in rows
    ]
