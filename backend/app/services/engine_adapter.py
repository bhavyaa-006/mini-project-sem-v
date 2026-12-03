"""Replaceable boundary around the processing engines and Neon-backed catalog."""
import json
import math
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy.orm import Session

from safescan_engines.health.cosmetic_score import calculate_cosmetic_score
from safescan_engines.health.ingredient_matcher import (
    HazardEntry,
    match_ingredients,
    split_ingredients,
)
from safescan_engines.health.nutri_score import calculate_nutri_score
from safescan_engines.health.personal_flags import check_personal_flags
from safescan_engines.schemas import (
    DataStatus,
    IngredientHit,
    NutrientProfile,
    ProductDomain,
    SeverityTier,
)

from app.engines.alternatives.recommender import recommend_alternatives
from app.engines.legal_metrology.rules import check_legal_metrology
from app.engines.summary.rule_based_summary import build_summary
from app.models.hazard_ingredient import HazardIngredient
from app.models.product import Product
from app.schemas.analysis import (
    AlternativeProduct,
    FlaggedIngredient,
    ProductAnalysisResponse,
)

NUTRI_GRADE_SCORES = {"A": 90.0, "B": 75.0, "C": 55.0, "D": 35.0, "E": 15.0}
HAZARD_SCORE_DEDUCTIONS = {"high": 15.0, "moderate": 7.0, "low": 2.0}
UNAVAILABLE_SCORE = 50.0


def _read_off_data(raw: object) -> Mapping[str, object]:
    if isinstance(raw, Mapping):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, Mapping) else {}


def _number(data: Mapping[str, object], *keys: str) -> float | None:
    for key in keys:
        value = data.get(key)
        if isinstance(value, bool) or value is None:
            continue
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(parsed) and parsed >= 0:
            return parsed
    return None


def _nutrient_profile_from_off(raw_off_data: object) -> NutrientProfile | None:
    nutriments = _read_off_data(raw_off_data).get("nutriments")
    if not isinstance(nutriments, Mapping):
        return None

    energy_kcal = _number(
        nutriments,
        "energy-kcal_100g",
        "energy_kcal_100g",
        "energy-kcal",
        "energy_kcal",
    )
    if energy_kcal is None:
        energy_kj = _number(
            nutriments,
            "energy-kj_100g",
            "energy_kj_100g",
            "energy_100g",
            "energy-kj",
            "energy",
        )
        if energy_kj is not None:
            energy_kcal = energy_kj / 4.184

    sodium_mg = _number(nutriments, "sodium-mg_100g", "sodium_mg_100g")
    if sodium_mg is None:
        sodium_g = _number(nutriments, "sodium_100g", "sodium")
        if sodium_g is not None:
            sodium_mg = sodium_g * 1000
        else:
            salt_g = _number(nutriments, "salt_100g", "salt")
            if salt_g is not None:
                sodium_mg = salt_g * 1000 / 2.5

    fvl_percent = _number(
        nutriments,
        "fruits-vegetables-nuts_100g",
        "fruits_vegetables_nuts_100g",
        "fruits-vegetables-nuts-estimate_100g",
    )
    if fvl_percent is not None:
        fvl_percent = min(100.0, fvl_percent)

    return NutrientProfile(
        energy_kcal=energy_kcal,
        sugars_g=_number(nutriments, "sugars_100g", "sugar_100g", "sugars"),
        saturated_fat_g=_number(
            nutriments,
            "saturated-fat_100g",
            "saturated_fat_100g",
            "saturated-fat",
        ),
        sodium_mg=sodium_mg,
        fiber_g=_number(nutriments, "fiber_100g", "fiber"),
        protein_g=_number(
            nutriments,
            "proteins_100g",
            "protein_100g",
            "proteins",
            "protein",
        ),
        fvl_percent=fvl_percent,
    )


def _profile_terms(values: object) -> list[str]:
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, Sequence):
        return []
    return [
        value.strip()
        for value in values
        if isinstance(value, str) and value.strip()
    ]


def _hazard_match_strategy(record: HazardIngredient) -> str | None:
    source = record.regulatory_source
    details = record.scientific_details or ""
    name = record.name.casefold()
    if source == "FSSAI Extract":
        return "exact" if "FSSAI Regulation 3.3.1" in details else None
    if source == "CDSCO Extract":
        if "Hazard / Substance=" in details:
            return "exact" if not name.startswith((
                "bis is 4707",
                "unlisted dyes",
                "heavy metals",
            )) else None
        if "Trigger Ingredient / Condition=" in details:
            return "exact" if any(
                term in name
                for term in ("paraphenylenediamine", "ppd", "hexachlorophene", "fluoride")
            ) else None
        return None
    return "fuzzy"


def _hazard_catalog(
    records: Sequence[HazardIngredient],
    domain: ProductDomain,
) -> tuple[list[HazardEntry], list[HazardEntry], dict[str, HazardIngredient]]:
    fuzzy_entries: list[HazardEntry] = []
    exact_entries: list[HazardEntry] = []
    records_by_name: dict[str, HazardIngredient] = {}
    for record in records:
        strategy = _hazard_match_strategy(record)
        if record.category != domain.value or strategy is None:
            continue
        aliases = record.aliases if isinstance(record.aliases, list) else []
        aliases = [alias for alias in aliases if isinstance(alias, str) and alias.strip()]
        entry = HazardEntry(
            canonical_name=record.name,
            aliases=aliases,
            severity=SeverityTier(record.hazard_level),
            domain=ProductDomain(record.category),
            reason=record.reason,
        )
        (exact_entries if strategy == "exact" else fuzzy_entries).append(entry)
        records_by_name[entry.canonical_name] = record
    return fuzzy_entries, exact_entries, records_by_name


def _merge_hits(*groups: Sequence[IngredientHit]) -> list[IngredientHit]:
    deduplicated: dict[str, IngredientHit] = {}
    for hit in sorted(
        (hit for group in groups for hit in group),
        key=lambda item: (
            -item.match_score,
            item.match_type != "exact",
            item.position,
        ),
    ):
        deduplicated.setdefault(hit.matched_canonical.casefold(), hit)
    return sorted(deduplicated.values(), key=lambda item: item.position)


def _map_hazard_hits(hits, records_by_name) -> list[FlaggedIngredient]:
    flagged: list[FlaggedIngredient] = []
    for hit in hits:
        record = records_by_name.get(hit.matched_canonical)
        if record is None:
            raise RuntimeError(
                f"Engine hit {hit.matched_canonical!r} has no matching Neon hazard row"
            )
        flagged.append(
            FlaggedIngredient(
                name=record.name,
                hazard_level=hit.severity.value,
                reason=record.reason,
                category=record.category,
                scientific_details=record.scientific_details,
                regulatory_status=record.regulatory_source,
                e_number=record.e_number,
                data_source=record.regulatory_source,
                is_verified=True,
            )
        )
    return flagged


def _personal_alerts(
    ingredients: list[str],
    hits,
    catalog: Sequence[HazardEntry],
    allergies: object,
    preferences: object,
) -> list[str]:
    alerts: list[str] = []
    for terms, prefix in (
        (_profile_terms(allergies), "Allergy/Sensitivity Alert:"),
        (_profile_terms(preferences), "Ingredient Preference Alert:"),
    ):
        if not terms:
            continue
        for alert in check_personal_flags(ingredients, hits, terms, catalog):
            if prefix != "Allergy/Sensitivity Alert:":
                alert = alert.replace("Allergy/Sensitivity Alert:", prefix, 1)
            if alert not in alerts:
                alerts.append(alert)
    return alerts


def _nutri_score(
    product: Product,
    flagged: Sequence[FlaggedIngredient],
) -> tuple[float, Optional[str], bool]:
    result = calculate_nutri_score(_nutrient_profile_from_off(product.off_data))
    grade = result.nutri_grade.value if result.nutri_grade is not None else None
    if result.status != DataStatus.OK or grade not in NUTRI_GRADE_SCORES:
        return UNAVAILABLE_SCORE, None, False
    deductions = sum(
        HAZARD_SCORE_DEDUCTIONS.get(item.hazard_level, 0.0) for item in flagged
    )
    score = max(0.0, min(100.0, NUTRI_GRADE_SCORES[grade] - deductions))
    return score, grade, True


def _cosmetic_score(
    ingredients_text: str,
    ingredients: list[str],
    catalog: Sequence[HazardEntry],
    exact_only_catalog: Sequence[HazardEntry],
) -> tuple[float, Optional[float], bool]:
    result = calculate_cosmetic_score(
        ingredients_text,
        ingredients,
        catalog,
        exact_only_catalog=exact_only_catalog,
    )
    if result.status != DataStatus.OK or result.cosmetic_score is None:
        return UNAVAILABLE_SCORE, None, False
    score = float(result.cosmetic_score)
    return score, score, True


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
        user_ingredient_preferences: Optional[List[str]] = None,
        user_skin_type: Optional[str] = None,
    ) -> ProductAnalysisResponse:
        ingredients_text = ocr_text or product.ingredients_text or ""
        ingredient_list = split_ingredients(ingredients_text)
        domain = ProductDomain(product.category)

        hazard_records = (
            db.query(HazardIngredient)
            .filter(HazardIngredient.category == domain.value)
            .order_by(HazardIngredient.name)
            .all()
        )
        catalog, exact_only_catalog, records_by_name = _hazard_catalog(
            hazard_records,
            domain,
        )
        exact_only_hits = match_ingredients(
            ingredient_list,
            exact_only_catalog,
            domain=domain,
            allow_fuzzy=False,
        )
        hits = _merge_hits(
            match_ingredients(ingredient_list, catalog, domain=domain),
            exact_only_hits,
        )
        flagged = _map_hazard_hits(hits, records_by_name)
        personal_alerts = _personal_alerts(
            ingredient_list,
            hits,
            [*catalog, *exact_only_catalog],
            user_allergies,
            user_ingredient_preferences,
        )

        if domain == ProductDomain.FOOD:
            score, nutri_score, score_available = _nutri_score(product, flagged)
            safety_score = None
            unavailable_message = (
                "Nutri-Score unavailable because required nutrition values are missing."
            )
        else:
            score, safety_score, score_available = _cosmetic_score(
                ingredients_text,
                ingredient_list,
                catalog,
                exact_only_catalog,
            )
            nutri_score = None
            unavailable_message = (
                "Cosmetic safety score unavailable because ingredient data is missing."
            )

        # TODO(engine-hook): legal_metrology
        legal_metrology = check_legal_metrology(ocr_text or "", product.category)
        # TODO(engine-hook): alternatives
        alternatives = recommend_alternatives(db, product, score)

        positive_points: List[str] = []
        negative_points: List[str] = []
        if score_available and score >= 75:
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
        if not score_available:
            negative_points.append(unavailable_message)
        negative_points.extend(personal_alerts)
        if legal_metrology.missing_fields:
            negative_points.append(
                f"Missing label fields: {', '.join(legal_metrology.missing_fields[:3])}."
            )
        if score_available and score < 25:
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
