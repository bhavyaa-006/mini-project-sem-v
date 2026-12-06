"""Replaceable boundary around the processing engines and Neon-backed catalog."""
import json
import logging
import math
import re
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any, List, Literal, Optional

from sqlalchemy.orm import Session

from safescan_engines.alternatives.recommender import (
    AlternativeRecommendation,
    rank_and_explain_alternatives,
)
from safescan_engines.classifier import (
    detect_product_type,
    normalize_product_type,
    to_internal_category,
)
from safescan_engines.health.cosmetic_score import calculate_cosmetic_score
from safescan_engines.health.ingredient_matcher import (
    HazardEntry,
    filter_ingredient_tokens,
    match_ingredients,
    split_ingredients,
)
from safescan_engines.health.nutri_score import (
    calculate_nutri_score,
    score_fvl_percent,
    score_strictly_above,
)
from safescan_engines.health.weights import (
    COSMETIC_BASE_SCORE,
    ENERGY_KCAL_THRESHOLDS,
    FIBER_G_THRESHOLDS,
    HIGH_SEVERITY_SCORE_CAP,
    NUTRI_SCORE_FVL_EXEMPTION_POINTS,
    NUTRI_SCORE_PROTEIN_CAP_N,
    PROTEIN_G_THRESHOLDS,
    SATURATED_FAT_G_THRESHOLDS,
    SODIUM_MG_THRESHOLDS,
    SUGARS_G_THRESHOLDS,
)
from safescan_engines.health.personal_flags import check_personal_flags
from safescan_engines.legal_metrology.ai_parser import (
    ParsedLegalMetrologyFields,
    VisionLabelExtraction,
    build_vision_ocr_text,
    extract_label_with_openrouter_vision_async,
    merge_product_extractions,
    merge_vision_extractions,
    parse_ocr_text_with_openrouter,
    parse_ocr_text_with_openrouter_async,
    product_extraction_to_vision_extraction,
)
from safescan_engines.legal_metrology.compliance import (
    evaluate_legal_metrology,
    parse_batch_number as _batch_number,
    parse_fssai_license as _fssai_license,
)
from safescan_engines.legal_metrology.parsers.expiry_date import parse_dates
from safescan_engines.legal_metrology.parsers.manufacturer_address import (
    parse_manufacturer_and_contact,
)
from safescan_engines.legal_metrology.parsers.mrp import parse_mrp
from safescan_engines.legal_metrology.parsers.net_quantity import parse_net_quantity
from safescan_engines.ocr.field_extractor import extract_label_fields
from safescan_engines.schemas import (
    ClauseCheck,
    ComplianceResult,
    ComplianceStatus,
    ConfidenceLevel,
    CosmeticBand,
    DataStatus,
    HealthResult,
    IngredientHit,
    LegalMetrologyOverallStatus,
    NormalizedProduct,
    NutriGrade,
    NutrientProfile,
    ProductDomain,
    ProductExtractionResult,
    ScoreFactor,
    ScoreStatus,
    SeverityTier,
    TriStateCheckStatus,
)
from safescan_engines.summary.rule_based_summary import generate_rule_based_highlights
from app.core.config import settings
from app.models.hazard_ingredient import HazardIngredient
from app.models.product import Product
from app.schemas.analysis import (
    AlternativeProduct,
    FlaggedIngredient,
    LegalMetrology,
    LegalMetrologyCheck,
    ProductAnalysisResponse,
)

logger = logging.getLogger(__name__)

NUTRI_GRADE_SCORES = {"A": 90.0, "B": 75.0, "C": 55.0, "D": 35.0, "E": 15.0}
HAZARD_SCORE_DEDUCTIONS = {"high": 15.0, "moderate": 7.0, "low": 2.0}
REQUIRED_FOOD_NUTRIENTS = (
    "energy_kcal",
    "sugars_g",
    "saturated_fat_g",
    "sodium_mg",
    "fiber_g",
    "protein_g",
    "fvl_percent",
)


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


def _off_text(raw_off_data: object, *keys: str) -> str | None:
    data = _read_off_data(raw_off_data)
    for key in keys:
        value = data.get(key)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            text = str(value).strip()
            if text:
                return text
    return None


def _off_list(raw_off_data: object, key: str) -> list[str]:
    value = _read_off_data(raw_off_data).get(key)
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return [
            item.strip()
            for item in value
            if isinstance(item, str) and item.strip()
        ]
    return []


def _off_int(raw_off_data: object, key: str) -> int | None:
    value = _read_off_data(raw_off_data).get(key)
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _product_name(product: Product) -> str | None:
    if isinstance(product.name, str) and product.name.strip().casefold() not in {
        "",
        "unknown",
        "unknown product",
    }:
        return product.name.strip()
    return _off_text(product.off_data, "product_name", "product_name_en")


def _product_brand(product: Product) -> str | None:
    return (
        product.brand.strip()
        if isinstance(product.brand, str) and product.brand.strip()
        else _off_text(product.off_data, "brands", "brand")
    )


def resolve_product_classification(
    product: Optional[Product] = None,
    *,
    vision: Optional[VisionLabelExtraction] = None,
    ocr_text: Optional[str] = None,
    ingredients_text: Optional[str] = None,
    ingredients_list: Sequence[str] = (),
    category_hint: Optional[str] = None,
    allow_unknown: bool = False,
) -> Optional[str]:
    """Unified classification boundary calling engines/safescan_engines/classifier.py."""
    data = dict(_read_off_data(product.off_data)) if product is not None else {}
    record: dict[str, Any] = dict(data)
    if product is not None:
        if _product_name(product):
            record["name"] = _product_name(product)
        if _product_brand(product):
            record["brand"] = _product_brand(product)
        if product.ingredients_text and not record.get("ingredients_text"):
            record["ingredients_text"] = product.ingredients_text
        if product.category and not record.get("category"):
            record["category"] = product.category
    if ingredients_text:
        record["ingredients_text"] = ingredients_text
    if ingredients_list:
        record["ingredients"] = list(ingredients_list)
    if ocr_text:
        record["ocr_text"] = ocr_text
    if vision is not None:
        if vision.product_name:
            record["product_name"] = vision.product_name
        if vision.brand:
            record["brand"] = vision.brand
        if vision.ingredients:
            record["ingredients"] = list(vision.ingredients)
        if vision.raw_ocr_text:
            record["raw_ocr_text"] = vision.raw_ocr_text
        if vision.cdsco_license_number:
            record["cdsco_license_number"] = vision.cdsco_license_number
        if vision.fssai_license_number:
            record["fssai_license_number"] = vision.fssai_license_number
        if vision.nutrition_facts:
            record["nutrition_facts"] = vision.nutrition_facts
        if vision.product_type or vision.category:
            record["requested_category"] = vision.product_type or vision.category
    if category_hint and category_hint != "auto":
        record["requested_category"] = category_hint

    detected = detect_product_type(record)
    if allow_unknown:
        if detected == "cosmetics":
            return "cosmetic"
        if vision is not None and vision.category in {"food", "cosmetic"}:
            return vision.category
        if category_hint and category_hint != "auto":
            return to_internal_category(category_hint)
        return None
    if detected is not None:
        return to_internal_category(detected)
    for fallback in (
        category_hint if category_hint != "auto" else None,
        product.category if product is not None else None,
        data.get("product_type"),
        data.get("category"),
        data.get("product_category"),
        data.get("categories") if isinstance(data.get("categories"), str) else None,
    ):
        normalized = normalize_product_type(fallback)
        if normalized is not None:
            return to_internal_category(normalized)
    return None


def _product_category(product: Product) -> str | None:
    return resolve_product_classification(product)


def _product_domain(product: Product) -> ProductDomain | None:
    category = _product_category(product)
    return ProductDomain(category) if category else None


def _product_image_url(product: Product) -> str | None:
    return (
        product.image_url.strip()
        if isinstance(product.image_url, str) and product.image_url.strip()
        else _off_text(
            product.off_data,
            "image_url",
            "image_front_url",
            "image_front_small_url",
        )
    )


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

    facts = _nutrition_facts(nutriments)
    fvl_percent = _number(
        nutriments,
        "fruits-vegetables-nuts_100g",
        "fruits_vegetables_nuts_100g",
        "fruits-vegetables-nuts-estimate_100g",
        "fruits-vegetables-legumes_100g",
        "fvl_percent",
    )
    if fvl_percent is not None:
        fvl_percent = min(100.0, fvl_percent)

    return NutrientProfile(
        energy_kcal=facts.get("energy_kcal"),
        sugars_g=facts.get("sugars_g"),
        saturated_fat_g=facts.get("saturated_fat_g"),
        sodium_mg=facts.get("sodium_mg"),
        fiber_g=facts.get("fiber_g"),
        protein_g=facts.get("protein_g"),
        fvl_percent=fvl_percent,
    )


def _nutrition_facts(nutriments: Mapping[str, object]) -> dict[str, float]:
    """Return recognized OFF nutrients per 100 g in consistent units."""
    facts: dict[str, float] = {}

    def add(name: str, *keys: str, factor: float = 1.0) -> float | None:
        value = _number(nutriments, *keys)
        if value is not None:
            facts[name] = value * factor
        return facts.get(name)

    energy_kcal = add(
        "energy_kcal",
        "energy-kcal_100g",
        "energy_kcal_100g",
        "energy-kcal",
        "energy_kcal",
    )
    energy_kj = add(
        "energy_kj",
        "energy-kj_100g",
        "energy_kj_100g",
        "energy_100g",
        "energy-kj",
        "energy_kj",
        "energy",
    )
    if energy_kcal is None and energy_kj is not None:
        energy_kcal = round(energy_kj / 4.184, 3)
        facts["energy_kcal"] = energy_kcal
    elif energy_kj is None and energy_kcal is not None:
        energy_kj = round(energy_kcal * 4.184, 3)
        facts["energy_kj"] = energy_kj

    add("fat_g", "fat_100g", "total-fat_100g", "total_fat_g", "fat_g", "fat")
    add(
        "saturated_fat_g",
        "saturated-fat_100g",
        "saturated_fat_100g",
        "saturated_fat_g",
        "saturated-fat",
    )
    add("trans_fat_g", "trans-fat_100g", "trans_fat_100g", "trans_fat_g", "trans-fat")
    add(
        "carbohydrates_g",
        "carbohydrates_100g",
        "carbohydrate_100g",
        "carbohydrates_g",
        "carbohydrates",
        "carbohydrate",
    )
    add("sugars_g", "sugars_100g", "sugar_100g", "sugars_g", "sugars", "sugar")
    add(
        "added_sugars_g",
        "added-sugars_100g",
        "added_sugars_100g",
        "added_sugars_g",
        "added-sugars",
    )
    add("fiber_g", "fiber_100g", "fibers_100g", "fiber_g", "fiber", "fibers")
    add(
        "protein_g",
        "proteins_100g",
        "protein_100g",
        "proteins_g",
        "protein_g",
        "proteins",
        "protein",
    )

    sodium_mg = add(
        "sodium_mg",
        "sodium-mg_100g",
        "sodium_mg_100g",
        "sodium-mg",
        "sodium_mg",
    )
    if sodium_mg is None:
        sodium_mg = add("sodium_mg", "sodium_100g", "sodium_g", "sodium", factor=1000.0)
    salt_g = add("salt_g", "salt_100g", "salt")
    if salt_g is None and sodium_mg is not None:
        salt_g = sodium_mg * 2.5 / 1000
        facts["salt_g"] = salt_g
    if sodium_mg is None and salt_g is not None:
        sodium_mg = salt_g * 1000 / 2.5
        facts["sodium_mg"] = sodium_mg

    for nutrient, keys in {
        "cholesterol_mg": ("cholesterol-mg_100g", "cholesterol_mg_100g"),
        "potassium_mg": ("potassium-mg_100g", "potassium_mg_100g"),
        "calcium_mg": ("calcium-mg_100g", "calcium_mg_100g"),
        "iron_mg": ("iron-mg_100g", "iron_mg_100g"),
        "vitamin_c_mg": ("vitamin-c-mg_100g", "vitamin_c_mg_100g"),
    }.items():
        add(nutrient, *keys)
    fvl_percent = _number(
        nutriments,
        "fruits-vegetables-nuts_100g",
        "fruits_vegetables_nuts_100g",
        "fruits-vegetables-nuts-estimate_100g",
        "fruits-vegetables-legumes_100g",
        "fvl_percent",
    )
    if fvl_percent is not None:
        facts["fvl_percent"] = min(100.0, fvl_percent)

    return facts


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


def _normalized_product(
    product: Product,
    ingredients_text: str | None = None,
) -> NormalizedProduct:
    domain = _product_domain(product)
    if domain is None:
        raise ValueError("Cannot normalize a product without a known category")
    ingredients_text = (
        ingredients_text
        if ingredients_text is not None
        else product.ingredients_text or ""
    )
    return NormalizedProduct(
        barcode=product.barcode,
        name=_product_name(product),
        brand=_product_brand(product),
        domain=domain,
        category=_product_category(product),
        ingredients_raw=ingredients_text,
        ingredients_list=split_ingredients(ingredients_text),
        nutrients=_nutrient_profile_from_off(product.off_data),
        source="obf" if domain == ProductDomain.COSMETIC else "off",
    )


def _ingredients_for_analysis(
    product: Product,
    ocr_text: str | None,
) -> str:
    if ocr_text and ocr_text.strip():
        extracted = extract_label_fields(ocr_text).ingredients_text
        if extracted:
            return extracted
    return (
        product.ingredients_text
        or _off_text(product.off_data, "ingredients_text", "ingredients_text_en")
        or ""
    )


def _health_result(
    product: NormalizedProduct,
    catalog: Sequence[HazardEntry],
    exact_only_catalog: Sequence[HazardEntry],
    personal_alerts: Sequence[str] = (),
) -> HealthResult:
    if product.domain == ProductDomain.FOOD:
        result = calculate_nutri_score(product.nutrients)
    else:
        result = calculate_cosmetic_score(
            product.ingredients_raw,
            product.ingredients_list,
            catalog,
            exact_only_catalog=exact_only_catalog,
        )
    return result.model_copy(update={"personal_alerts": list(personal_alerts)})


def _api_score(
    health: HealthResult,
    domain: ProductDomain,
    hazard_levels: Sequence[str],
) -> tuple[Optional[float], Optional[str], Optional[float], bool]:
    if domain == ProductDomain.FOOD:
        grade = health.nutri_grade.value if health.nutri_grade is not None else None
        if health.status != DataStatus.OK or grade not in NUTRI_GRADE_SCORES:
            return None, None, None, False
        deductions = sum(
            HAZARD_SCORE_DEDUCTIONS.get(level, 0.0) for level in hazard_levels
        )
        score = max(0.0, min(100.0, NUTRI_GRADE_SCORES[grade] - deductions))
        return score, grade, None, True

    if health.status != DataStatus.OK or health.cosmetic_score is None:
        return None, None, None, False
    score = float(health.cosmetic_score)
    return score, None, score, True


def _missing_food_score_fields(
    nutrients: Optional[NutrientProfile],
    facts: Mapping[str, float] | None = None,
) -> list[str]:
    missing: list[str] = []
    fact_map = facts or {}
    for field in REQUIRED_FOOD_NUTRIENTS:
        val = getattr(nutrients, field, None) if nutrients is not None else None
        if val is None:
            val = fact_map.get(field)
        if val is None:
            missing.append(field)
    return missing


def _nutrient_profile_from_facts(facts: Mapping[str, float]) -> NutrientProfile:
    return NutrientProfile(
        energy_kcal=facts.get("energy_kcal"),
        sugars_g=facts.get("sugars_g"),
        saturated_fat_g=facts.get("saturated_fat_g"),
        sodium_mg=facts.get("sodium_mg"),
        fiber_g=facts.get("fiber_g"),
        protein_g=facts.get("protein_g"),
        fvl_percent=facts.get("fvl_percent"),
    )


def _build_food_score_factors(
    profile: Optional[NutrientProfile],
    health: HealthResult,
    flagged: Sequence[FlaggedIngredient],
    *,
    source: str = "nutri_score",
) -> list[ScoreFactor]:
    factors: list[ScoreFactor] = []
    if health.status != DataStatus.OK or health.nutri_grade is None:
        return factors
    grade = health.nutri_grade.value
    base_pts = NUTRI_GRADE_SCORES[grade]
    factors.append(
        ScoreFactor(
            factor="nutri_score_grade",
            impact="positive" if grade in {"A", "B"} else "neutral" if grade == "C" else "negative",
            detail=f"Nutri-Score grade {grade} (raw score {health.nutri_raw_score}) baseline {base_pts:.0f}/100.",
            points=base_pts,
            source=source,
        )
    )
    if profile is not None:
        n_specs = (
            ("energy_kcal", "Energy", profile.energy_kcal, ENERGY_KCAL_THRESHOLDS, "kcal/100g"),
            ("sugars_g", "Sugars", profile.sugars_g, SUGARS_G_THRESHOLDS, "g/100g"),
            ("saturated_fat_g", "Saturated fat", profile.saturated_fat_g, SATURATED_FAT_G_THRESHOLDS, "g/100g"),
            ("sodium_mg", "Sodium", profile.sodium_mg, SODIUM_MG_THRESHOLDS, "mg/100g"),
        )
        n_total = 0
        for key, label, val, thresholds, unit in n_specs:
            if val is None:
                continue
            pts = score_strictly_above(val, thresholds)
            n_total += pts
            if pts > 0:
                factors.append(
                    ScoreFactor(
                        factor=key,
                        impact="negative",
                        detail=f"{label} ({val:g} {unit}) added +{pts} Nutri-Score negative point(s).",
                        points=float(-pts),
                        source=source,
                    )
                )
        if profile.fiber_g is not None:
            f_pts = score_strictly_above(profile.fiber_g, FIBER_G_THRESHOLDS)
            if f_pts > 0:
                factors.append(
                    ScoreFactor(
                        factor="fiber_g",
                        impact="positive",
                        detail=f"Fiber ({profile.fiber_g:g} g/100g) earned +{f_pts} Nutri-Score positive point(s).",
                        points=float(f_pts),
                        source=source,
                    )
                )
        fvl_pts = score_fvl_percent(profile.fvl_percent) if profile.fvl_percent is not None else 0
        if fvl_pts > 0:
            factors.append(
                ScoreFactor(
                    factor="fvl_percent",
                    impact="positive",
                    detail=f"Fruits/vegetables/nuts ({profile.fvl_percent:g}%) earned +{fvl_pts} Nutri-Score positive point(s).",
                    points=float(fvl_pts),
                    source=source,
                )
            )
        if profile.protein_g is not None:
            p_pts = score_strictly_above(profile.protein_g, PROTEIN_G_THRESHOLDS)
            protein_counted = not (
                n_total >= NUTRI_SCORE_PROTEIN_CAP_N
                and fvl_pts < NUTRI_SCORE_FVL_EXEMPTION_POINTS
            )
            if p_pts > 0 and protein_counted:
                factors.append(
                    ScoreFactor(
                        factor="protein_g",
                        impact="positive",
                        detail=f"Protein ({profile.protein_g:g} g/100g) earned +{p_pts} Nutri-Score positive point(s).",
                        points=float(p_pts),
                        source=source,
                    )
                )
            elif p_pts > 0 and not protein_counted:
                factors.append(
                    ScoreFactor(
                        factor="protein_g",
                        impact="cap",
                        detail=f"Protein ({profile.protein_g:g} g/100g) excluded because N-points ({n_total}) >= 11 and FVL% points < 5.",
                        points=0.0,
                        source=source,
                    )
                )
    for item in flagged:
        deduction = HAZARD_SCORE_DEDUCTIONS.get(item.hazard_level, 0.0)
        if deduction > 0:
            factors.append(
                ScoreFactor(
                    factor=f"hazard:{item.name}",
                    impact="negative",
                    detail=f"Flagged {item.hazard_level}-hazard ingredient '{item.name}' deducted {deduction:.0f} pts.",
                    points=-deduction,
                    source=item.data_source or "hazard_db",
                )
            )
    return factors


def _build_cosmetic_score_factors(health: HealthResult) -> list[ScoreFactor]:
    factors: list[ScoreFactor] = []
    if health.status != DataStatus.OK or health.cosmetic_score is None:
        return factors
    factors.append(
        ScoreFactor(
            factor="base_cosmetic_score",
            impact="neutral",
            detail=f"Starting cosmetic safety baseline {COSMETIC_BASE_SCORE}/100.",
            points=float(COSMETIC_BASE_SCORE),
            source="cosmetic_scorer",
        )
    )
    for hit in health.deductions:
        factors.append(
            ScoreFactor(
                factor=f"hazard:{hit.matched_canonical}",
                impact="negative",
                detail=(
                    f"{hit.matched_canonical} ({hit.severity.value} severity at pos {hit.position}, "
                    f"x{hit.position_factor:g}) deducted {hit.points_deducted:.1f} pts."
                ),
                points=-hit.points_deducted,
                source=hit.source_url or "hazard_db",
            )
        )
    if health.capped_by_high_severity:
        factors.append(
            ScoreFactor(
                factor="high_severity_cap",
                impact="cap",
                detail=f"Score capped at {HIGH_SEVERITY_SCORE_CAP}/100 due to high-severity hazard ingredient.",
                points=float(health.cosmetic_score),
                source="cosmetic_scorer",
            )
        )
    return factors


def _compute_score_confidence(
    *,
    domain: ProductDomain,
    score_available: bool,
    ingredients_list: Sequence[str],
    hits: Sequence[IngredientHit],
    structured_extraction: Optional[ProductExtractionResult] = None,
    data_source: Optional[str] = None,
    has_vision: bool = False,
) -> Optional[ConfidenceLevel]:
    """Deterministically compute score confidence from contributing field confidences and hazard-DB coverage.

    Rules:
    1. Unavailable scores (score_available=False) always return None.
    2. Take the lowest confidence among fields consumed by the scorer:
       - Food uses `nutrition_per_100g` plus `ingredients` (when ingredients exist).
       - Cosmetic uses `ingredients`.
       - Without Vision field-level confidences, structured catalog sources (`off`/`obf`)
         start at 'high'; `web_search` or plain OCR/unannotated extractions start at 'medium'.
    3. Coverage downgrades (never above 'medium' when tripped):
       - Food without an ingredients list (hazard check skipped).
       - Any hazard match matched only via fuzzy similarity rather than exact DB lookup.
       - Cosmetics with fewer than 2 parsed ingredients, or < 3 ingredients with zero
         exact hazard-DB matches.
    """
    if not score_available:
        return None

    rank: dict[ConfidenceLevel, int] = {"low": 0, "medium": 1, "high": 2}
    contributing: list[ConfidenceLevel] = []

    if structured_extraction is not None:
        if domain == ProductDomain.FOOD:
            nutr_conf = structured_extraction.nutrition_per_100g.confidence
            if nutr_conf is not None:
                contributing.append(nutr_conf)
            elif data_source in {"off", "obf", "open_food_facts", "open_beauty_facts"}:
                contributing.append("high")
            elif structured_extraction.nutrition_per_100g.value:
                contributing.append("medium")
            if ingredients_list:
                ing_conf = structured_extraction.ingredients.confidence
                if ing_conf is not None:
                    contributing.append(ing_conf)
                elif data_source in {"off", "obf", "open_food_facts", "open_beauty_facts"}:
                    contributing.append("high")
        else:
            ing_conf = structured_extraction.ingredients.confidence
            if ing_conf is not None:
                contributing.append(ing_conf)
            elif data_source in {"off", "obf", "open_beauty_facts"}:
                contributing.append("high")
            else:
                contributing.append("medium")
    elif has_vision:
        contributing.append("medium")
    elif data_source == "web_search":
        contributing.append("medium")
    elif data_source in {"off", "obf", "open_food_facts", "open_beauty_facts", None}:
        contributing.append("high")
    else:
        contributing.append("medium")

    if not contributing:
        base: ConfidenceLevel = "medium"
    else:
        base = min(contributing, key=lambda c: rank[c])

    # Apply deterministic DB/ingredient coverage caps (only downgrades from 'high' -> 'medium').
    if domain == ProductDomain.FOOD and not ingredients_list:
        if rank[base] > rank["medium"]:
            base = "medium"
    if any(hit.match_type == "fuzzy" for hit in hits):
        if rank[base] > rank["medium"]:
            base = "medium"
    if domain == ProductDomain.COSMETIC:
        exact_matches = sum(1 for hit in hits if hit.match_type == "exact")
        if len(ingredients_list) < 2 or (len(ingredients_list) < 3 and exact_matches == 0):
            if rank[base] > rank["medium"]:
                base = "medium"

    return base


def _check_by_clause(
    result: ComplianceResult,
    clause_id: str,
):
    return next(
        (check for check in result.checks if check.clause_id == clause_id),
        None,
    )


def _manufacturer_fields(raw_text: str) -> tuple[str | None, str | None]:
    parsed = parse_manufacturer_and_contact(raw_text)
    return parsed.manufacturer_name, parsed.manufacturer_address


def _prefer_more_complete(
    ocr_value: str | None,
    catalog_value: str | None,
) -> str | None:
    if not ocr_value:
        return catalog_value
    if not catalog_value:
        return ocr_value
    ocr_value = ocr_value.strip()
    catalog_value = catalog_value.strip()
    ocr_has_pin = bool(re.search(r"\b\d{6}\b", ocr_value))
    catalog_has_pin = bool(re.search(r"\b\d{6}\b", catalog_value))
    if ocr_has_pin and not catalog_has_pin:
        return ocr_value
    return ocr_value if len(ocr_value) > len(catalog_value) else catalog_value


def _off_metadata_value(raw_off_data: object, *keys: str) -> str | None:
    data = _read_off_data(raw_off_data)
    for key in keys:
        value = data.get(key)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            text = str(value).strip()
            if text:
                return text
        if isinstance(value, (list, tuple)):
            parts = [
                str(item).strip()
                for item in value
                if isinstance(item, (str, int, float)) and not isinstance(item, bool)
            ]
            text = ", ".join(part for part in parts if part)
            if text:
                return text
    return None


def _append_unique_declaration(text: str, label: str, value: str | None) -> str:
    if not value:
        return text
    normalized_text = re.sub(r"\s+", " ", text).casefold()
    normalized_value = re.sub(r"\s+", " ", value).strip().casefold()
    if normalized_value and normalized_value in normalized_text:
        return text
    addition = f"{label}: {value}"
    return f"{text.rstrip()}\n{addition}" if text.strip() else addition


def _legal_evidence_text(raw_text: str, product: Product) -> str:
    raw_mrp = parse_mrp(raw_text)
    raw_quantity = parse_net_quantity(raw_text)
    raw_dates = parse_dates(raw_text)
    raw_manufacturer = parse_manufacturer_and_contact(raw_text)
    raw_batch = _batch_number(raw_text)
    raw_license = _fssai_license(raw_text)

    text = raw_text
    extracted = extract_label_fields(raw_text)
    for label, value in (
        ("Ingredients", extracted.ingredients_text),
        ("MRP", extracted.mrp_text if not raw_mrp.found else None),
        ("Net quantity", extracted.net_quantity_text if not raw_quantity.found else None),
        (
            "Dates",
            extracted.dates_text
            if not (raw_dates.mfg_date_raw or raw_dates.expiry_raw)
            else None,
        ),
        (
            "Manufacturer/contact",
            extracted.manufacturer_text
            if not raw_manufacturer.has_entity_declaration
            else None,
        ),
        (
            "Manufacturing places",
            _off_metadata_value(
                product.off_data,
                "manufacturing_places",
                "brand_owner",
            ),
        ),
        (
            "Product labels",
            _off_metadata_value(
                product.off_data, "labels", "labels_tags", "countries"
            ),
        ),
        ("Origins", _off_metadata_value(product.off_data, "origins")),
        ("Packaging details", _off_metadata_value(product.off_data, "packaging_text")),
        (
            "OFF ingredients",
            _off_metadata_value(
                product.off_data, "ingredients_text", "ingredients_text_en"
            ),
        ),
    ):
        text = _append_unique_declaration(text, label, value)
    off_declaration_text = " ".join(
        value
        for key in (
            "packaging_text",
            "ingredients_text",
            "ingredients_text_en",
            "labels",
            "labels_tags",
            "emb_codes",
            "generic_name",
            "manufacturing_places",
        )
        if (value := _off_metadata_value(product.off_data, key))
    )
    off_license = _fssai_license(off_declaration_text)
    off_consumer = re.search(
        r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b|"
        r"\b(?:1800|1860)\s*[- ]?\s*\d{3}\s*[- ]?\s*\d{4}\b|"
        r"\b\d{10}\b",
        off_declaration_text,
        re.IGNORECASE,
    )
    metadata_manufacturer = _off_metadata_value(
        product.off_data,
        "manufacturer",
        "manufacturer_name",
        "manufactured_by",
        "manufacturing_company",
        "brand_owner",
    )
    metadata_manufacturer_fallback = _off_metadata_value(
        product.off_data,
        "manufacturing_places",
        "brands",
        "brands_tags",
    )
    manufacturer_address = _off_metadata_value(
        product.off_data, "manufacturer_address"
    )
    manufacturer_declaration = None
    if not raw_manufacturer.has_entity_declaration:
        manufacturer_declaration = ", ".join(
            value
            for value in (metadata_manufacturer, manufacturer_address)
            if value
        ) or None
    metadata = (
        (
            "Net quantity",
            _off_metadata_value(product.off_data, "quantity", "product_quantity")
            if not raw_quantity.found and not extracted.net_quantity_text
            else None,
        ),
        (
            "MRP",
            _off_metadata_value(
                product.off_data, "mrp", "mrp_display", "max_retail_price"
            )
            if not raw_mrp.found
            else None,
        ),
        ("Manufactured by", manufacturer_declaration),
        (
            "Consumer care",
            _off_metadata_value(product.off_data, "consumer_care", "consumer_care_details")
            or (off_consumer.group(0) if off_consumer else None)
            if not (
                raw_manufacturer.consumer_care_phone
                or raw_manufacturer.consumer_care_email
            )
            else None,
        ),
        (
            "Country of origin",
            _off_metadata_value(
                product.off_data, "country_of_origin", "origins"
            )
            if not raw_manufacturer.country_of_origin
            else None,
        ),
        (
            "MFD",
            _off_metadata_value(
                product.off_data, "manufacturing_date", "manufacture_date"
            )
            if not raw_dates.mfg_date_raw
            else None,
        ),
        (
            "EXP",
            _off_metadata_value(product.off_data, "expiration_date", "expiry_date")
            if not raw_dates.expiry_raw
            else None,
        ),
        (
            "Batch No",
            _off_metadata_value(product.off_data, "batch_number", "lot_number")
            if not raw_batch
            else None,
        ),
        (
            "FSSAI License No",
            _off_metadata_value(product.off_data, "fssai_license_number")
            or off_license
            if not raw_license
            else None,
        ),
    )
    for label, value in metadata:
        text = _append_unique_declaration(text, label, value)
    return text


def _should_upgrade_with_ai(
    field: str,
    current_value: str | None,
    ai_value: str | None,
    off_verified_fields: Mapping[str, str],
) -> bool:
    if not ai_value or not ai_value.strip():
        return False
    if not current_value or not current_value.strip():
        return True
    if field == "mrp" and parse_mrp(ai_value).found:
        if "tax" in ai_value.casefold() and "tax" not in current_value.casefold():
            return True
    if field == "manufacturer_address":
        current_has_pin = bool(re.search(r"\b\d{6}\b", current_value))
        ai_has_pin = bool(re.search(r"\b\d{6}\b", ai_value))
        if ai_has_pin and not current_has_pin:
            return True
        if field not in off_verified_fields and len(ai_value.strip()) > len(current_value.strip()):
            return True
    if field == "fssai_license_number":
        current_valid = bool(re.fullmatch(r"[12]\d{13}", current_value.strip()))
        ai_valid = bool(re.fullmatch(r"[12]\d{13}", ai_value.strip()))
        if ai_valid and not current_valid:
            return True
    if field == "consumer_care_details" and field not in off_verified_fields:
        if ("@" in ai_value and "@" not in current_value) or (
            len(ai_value.strip()) > len(current_value.strip()) + 4
        ):
            return True
    if field == "manufacturer_name" and field not in off_verified_fields:
        if len(ai_value.strip()) > len(current_value.strip()) + 3:
            return True
    return False


def _vision_nutrition_and_score(
    vision: Optional[VisionLabelExtraction],
) -> tuple[dict[str, float], Optional[str], Optional[float]]:
    if vision is None or not vision.nutrition_facts:
        return {}, None, None
    facts = _nutrition_facts(vision.nutrition_facts)
    domain_is_food = vision.category == "food" or (
        vision.category is None and len(facts) >= 3
    )
    if domain_is_food and all(key in facts for key in REQUIRED_FOOD_NUTRIENTS):
        profile = _nutrient_profile_from_facts(facts)
        health = calculate_nutri_score(profile)
        grade = health.nutri_grade.value if health.nutri_grade is not None else None
        if health.status == DataStatus.OK and grade in NUTRI_GRADE_SCORES:
            return facts, grade, NUTRI_GRADE_SCORES[grade]
    return facts, None, None


_UNIVERSAL_MANDATORY_CLAUSE_IDS = {
    "6(1)(a)",
    "6(1)(b)",
    "6(1)(c)",
    "6(1)(d)",
    "6(1)(da)",
    "6(1)(e)",
    "6(2)",
    "6(3)",
}

_LM_EXT_CONFIDENCE_FIELDS = (
    "product_name",
    "mrp",
    "net_quantity",
    "manufacture_date",
    "expiry_date",
    "batch_number",
    "manufacturer_name",
    "manufacturer_address",
    "consumer_care_details",
    "country_of_origin",
    "fssai_license_number",
    "isi_bis_number",
    "cdsco_license_number",
    "veg_non_veg_mark",
)


def _to_tri_state(status: ComplianceStatus | str | None) -> TriStateCheckStatus:
    if isinstance(status, ComplianceStatus):
        if status == ComplianceStatus.PASS:
            return "pass"
        if status == ComplianceStatus.FAIL:
            return "fail"
        return "insufficient_data"
    norm = (status or "").casefold()
    if norm in {"pass", "compliant", "verified"}:
        return "pass"
    if norm in {"fail", "non_compliant", "noncompliant"}:
        return "fail"
    return "insufficient_data"


def _structured_confidences_and_sources(
    structured: Optional[ProductExtractionResult],
) -> tuple[dict[str, ConfidenceLevel], dict[str, str]]:
    confidences: dict[str, ConfidenceLevel] = {}
    sources: dict[str, str] = {}
    if structured is None:
        return confidences, sources
    for field_name, src in structured.field_sources.items():
        if src:
            sources[field_name] = src
    for field_name in _LM_EXT_CONFIDENCE_FIELDS:
        field_obj = getattr(structured, field_name, None)
        if field_obj is None:
            continue
        if field_obj.confidence is not None:
            confidences[field_name] = field_obj.confidence
        if field_obj.source and field_name not in sources:
            sources[field_name] = field_obj.source
    return confidences, sources


def _summarize_legal_checks(
    checks: Sequence[LegalMetrologyCheck],
    *,
    mandatory_clause_ids: set[str] | None = None,
) -> tuple[LegalMetrologyOverallStatus, list[str], list[str], list[str], float | None]:
    mandatory_ids = mandatory_clause_ids or _UNIVERSAL_MANDATORY_CLAUSE_IDS
    mandatory_checks = [c for c in checks if c.clause_id in mandatory_ids]
    failed_fields = list(
        dict.fromkeys(
            c.field
            for c in checks
            if c.field and _to_tri_state(c.check_status or c.status) == "fail"
        )
    )
    missing_required_fields = list(
        dict.fromkeys(
            c.field
            for c in mandatory_checks
            if c.field and _to_tri_state(c.check_status or c.status) == "insufficient_data"
        )
    )
    non_pass_fields = list(
        dict.fromkeys(
            c.field
            for c in checks
            if c.field and _to_tri_state(c.check_status or c.status) != "pass"
        )
    )
    has_failure = any(_to_tri_state(c.check_status or c.status) == "fail" for c in checks)
    all_mandatory_pass = bool(mandatory_checks) and all(
        _to_tri_state(c.check_status or c.status) == "pass" for c in mandatory_checks
    )
    if has_failure:
        overall_status: LegalMetrologyOverallStatus = "non_compliant"
    elif all_mandatory_pass:
        overall_status = "compliant"
    else:
        overall_status = "insufficient_data"

    compliance_score = (
        round(
            sum(
                _to_tri_state(c.check_status or c.status) == "pass"
                for c in mandatory_checks
            )
            / len(mandatory_checks)
            * 100,
            1,
        )
        if mandatory_checks
        else None
    )
    return overall_status, failed_fields, missing_required_fields, non_pass_fields, compliance_score


def sync_explanation_with_legal_metrology(
    legal: LegalMetrology,
    *,
    positive_points: Sequence[str],
    negative_points: Sequence[str],
    ingredients_count: int = 0,
) -> tuple[list[str], list[str]]:
    """Keep Verified/Uncertain explanation bullets aligned with merged Legal Metrology."""
    pos = [
        item
        for item in positive_points
        if not item.startswith("Verified label declarations:")
        and not item.startswith("All mandatory label fields present")
        and not item.startswith("Extracted ")
    ]
    neg = [
        item
        for item in negative_points
        if not item.startswith("Missing label fields:")
    ]

    verified_labels = list(
        dict.fromkeys(
            [
                *legal.verified_fields,
                *(
                    label
                    for label, status in legal.field_statuses.items()
                    if status.casefold().replace("_", "") in {"compliant", "verified", "pass"}
                ),
            ]
        )
    )
    if legal.compliant:
        pos.append("All mandatory label fields present (Legal Metrology compliant).")
    elif verified_labels:
        pos.append(f"Verified label declarations: {', '.join(verified_labels)}.")

    if ingredients_count > 0 and not pos:
        pos.append(f"Extracted {ingredients_count} declared ingredient(s) from label.")

    if legal.missing_fields:
        neg.append(f"Missing label fields: {', '.join(legal.missing_fields[:3])}.")

    return list(dict.fromkeys(pos)), list(dict.fromkeys(neg))


def build_effective_compliance(legal: LegalMetrology) -> ComplianceResult:
    """Build a ComplianceResult reflecting the merged/AI-enriched LegalMetrology state."""
    mapped_checks: list[ClauseCheck] = []
    for check in legal.checks or legal.clause_checks:
        norm = check.status.casefold()
        if norm in {"pass", "compliant", "verified"}:
            status = ComplianceStatus.PASS
        elif norm in {"fail", "non_compliant", "noncompliant"}:
            status = ComplianceStatus.FAIL
        else:
            status = ComplianceStatus.UNKNOWN
        mapped_checks.append(
            ClauseCheck(
                clause_id=check.clause_id,
                title=check.title,
                status=status,
                field=check.field,
                extracted_value=check.extracted_value,
                note=check.note or "",
            )
        )
    if legal.overall_status == "compliant" or legal.compliant:
        overall = ComplianceStatus.PASS
    elif any(c.status == ComplianceStatus.FAIL for c in mapped_checks):
        overall = ComplianceStatus.FAIL
    else:
        overall = ComplianceStatus.UNKNOWN
    return ComplianceResult(
        overall_status=overall,
        checks=mapped_checks,
        dual_mrp_detected=any(
            c.clause_id == "6(3)" and c.status == ComplianceStatus.FAIL
            for c in mapped_checks
        ),
    )


def rebuild_summary_after_merge(
    *,
    summary: str,
    legal: LegalMetrology,
    category: Optional[str],
    nutri_score: Optional[str],
    safety_score: Optional[float],
    nutrition_facts: Mapping[str, float],
    alternatives_note: Optional[str] = None,
) -> str:
    """Refresh Overall safety summary bullets after merging OCR and OFF payloads."""
    cleaned = summary.strip()
    has_merged_health = (
        (category == "food" and bool(nutri_score) and bool(nutrition_facts))
        or (category == "cosmetic" and safety_score is not None)
    )
    stale_health = "Insufficient nutrition/ingredient data to compute full health score."
    if category == "cosmetic" and stale_health in cleaned and safety_score is None:
        cleaned = cleaned.replace(
            stale_health,
            "Insufficient INCI ingredient data to compute cosmetic safety score.",
        )
    if has_merged_health:
        if stale_health in cleaned:
            if category == "food" and nutri_score:
                grade = nutri_score.upper()
                balanced = (
                    "balanced nutritional profile."
                    if grade in ("A", "B")
                    else "nutritional profile needs improvement."
                )
                cleaned = cleaned.replace(
                    stale_health,
                    f"Nutri-Score {grade} — {balanced}",
                )
            elif category == "cosmetic" and safety_score is not None:
                band = (
                    CosmeticBand.LOW.value
                    if safety_score >= 75
                    else CosmeticBand.MODERATE.value
                    if safety_score >= 50
                    else CosmeticBand.HIGH.value
                )
                cleaned = cleaned.replace(
                    stale_health,
                    f"Cosmetic Safety Score: {round(safety_score)}/100 ({band}).",
                )

    stale_legal = "Legal Metrology: Partial label read — some declarations could not be verified."
    if legal.compliant and stale_legal in cleaned:
        cleaned = cleaned.replace(
            stale_legal,
            "Legal Metrology: Compliant across all verified mandatory declarations.",
        )
    elif not legal.compliant and "Legal Metrology: Compliant across all verified mandatory declarations." in cleaned:
        cleaned = cleaned.replace(
            "Legal Metrology: Compliant across all verified mandatory declarations.",
            stale_legal,
        )

    if alternatives_note and alternatives_note not in cleaned:
        cleaned = f"{cleaned} {alternatives_note}".strip()
    return cleaned


AI_UNSET = object()
_DEFAULT_SYNC_PARSER = parse_ocr_text_with_openrouter


def _apply_openrouter_enrichment(
    raw_text: str,
    *,
    legal_values: dict[str, str | None],
    checks: list[LegalMetrologyCheck],
    field_statuses: dict[str, str],
    verified_fields: list[str],
    missing_fields: list[str],
    display_fields: Mapping[str, str],
    off_verified_fields: Mapping[str, str],
    unidentified: bool = False,
    timings: Optional[dict[str, float]] = None,
    precomputed_ai_fields: Any = AI_UNSET,
) -> tuple[bool, list[str]]:
    if precomputed_ai_fields is not AI_UNSET:
        parsed = precomputed_ai_fields
    else:
        api_key = settings.OPENROUTER_API_KEY
        if not raw_text.strip() or not api_key or not api_key.strip():
            logger.info(
                "OpenRouter enrichment skipped (has_ocr_text=%s, has_api_key=%s)",
                bool(raw_text.strip()),
                bool(api_key and api_key.strip()),
            )
            return False, missing_fields

        logger.info(
            "Calling parse_ocr_text_with_openrouter model=%s ocr_len=%d",
            settings.OPENROUTER_MODEL,
            len(raw_text),
        )
        ai_start = time.perf_counter()
        parsed = parse_ocr_text_with_openrouter(
            raw_text,
            existing_fields=legal_values,
            api_key=api_key,
            model=settings.OPENROUTER_MODEL,
            base_url=settings.OPENROUTER_BASE_URL,
        )
        if timings is not None:
            timings["ai_ms"] = round(
                timings.get("ai_ms", 0.0) + (time.perf_counter() - ai_start) * 1000, 1
            )
    if parsed is None:
        logger.warning("OpenRouter returned None; using Stage 2 regex output")
        return False, missing_fields

    legal_payload = {
        field: getattr(parsed, field)
        for field in ParsedLegalMetrologyFields.model_fields
    }
    returned_non_null = {
        key: value
        for key, value in legal_payload.items()
        if value is not None
    }
    logger.info("OpenRouter structured legal fields=%s", returned_non_null)

    changed = False
    resolved_fields: set[str] = set()
    for field, ai_value in legal_payload.items():
        if not _should_upgrade_with_ai(
            field, legal_values.get(field), ai_value, off_verified_fields
        ):
            continue
        changed = True
        legal_values[field] = ai_value
        label = display_fields[field]
        target_status = "compliant"
        target_check_status: TriStateCheckStatus = "pass"

        matching_indices = [
            index
            for index, check in enumerate(checks)
            if check.field == field
            and not (
                check.clause_id == "6(3)"
                and _to_tri_state(check.check_status or check.status) == "fail"
            )
        ]
        valid_ai_mrp = field == "mrp" and parse_mrp(ai_value).found
        if valid_ai_mrp:
            target_status = "compliant"
            target_check_status = "pass"
        if valid_ai_mrp or field_statuses.get(label) != "non_compliant":
            field_statuses[label] = "compliant"
            verified_fields.append(label)
            resolved_fields.add(field)

        if matching_indices:
            for index in matching_indices:
                check = checks[index]
                if (
                    valid_ai_mrp
                    or _to_tri_state(check.check_status or check.status) != "fail"
                ):
                    checks[index] = check.model_copy(
                        update={
                            "status": target_check_status,
                            "check_status": target_check_status,
                            "extracted_value": ai_value,
                            "source": "ocr_ai",
                            "reason": check.reason or check.note or "Extracted from label text.",
                        }
                    )
        else:
            checks.append(
                LegalMetrologyCheck(
                    clause_id=f"field.{field}",
                    title=label,
                    status=target_check_status,
                    check_status=target_check_status,
                    field=field,
                    extracted_value=ai_value,
                    source="ocr_ai",
                    reason="Extracted from label text.",
                )
            )

        # Adding a 6-digit PIN in manufacturer_address satisfies clause 6(1)(a).
        if (
            field == "manufacturer_address"
            and ai_value
            and re.search(r"\b[1-9]\d{5}\b", ai_value)
        ):
            for index, check in enumerate(checks):
                if check.clause_id == "6(1)(a)":
                    checks[index] = check.model_copy(
                        update={
                            "status": "pass",
                            "check_status": "pass",
                            "extracted_value": check.extracted_value
                            or legal_values.get("manufacturer_name"),
                            "note": "Valid 6-digit Indian PIN code found.",
                            "reason": "Valid 6-digit Indian PIN code found.",
                            "source": "ocr_ai",
                        }
                    )
                    field_statuses[display_fields["manufacturer_name"]] = "compliant"
                    verified_fields.append(display_fields["manufacturer_name"])
                    resolved_fields.add("manufacturer_name")

    updated_missing = [
        item for item in missing_fields if item not in resolved_fields
    ]
    return changed, updated_missing


def _build_product_legal_context(
    raw_text: str,
    product: Product,
    domain: ProductDomain | None,
    *,
    structured_extraction: Optional[ProductExtractionResult] = None,
) -> dict[str, Any]:
    evidence_text = _legal_evidence_text(raw_text, product)
    result = evaluate_legal_metrology(
        evidence_text,
        domain=domain,
        product_name=_product_name(product),
        extraction=structured_extraction,
    )
    manufacturer_name, manufacturer_address = _manufacturer_fields(evidence_text)
    manufacturer = parse_manufacturer_and_contact(evidence_text)
    metadata_manufacturer = _off_metadata_value(
        product.off_data,
        "manufacturer",
        "manufacturer_name",
        "manufactured_by",
        "manufacturing_company",
        "brand_owner",
    )
    metadata_manufacturer_fallback = _off_metadata_value(
        product.off_data, "manufacturing_places", "brands", "brands_tags"
    )
    mrp = parse_mrp(evidence_text)
    labelled_mrp_matches = [
        value
        for value in mrp.raw_matches
        if re.search(r"M\s*\.?\s*R\s*\.?\s*P|MAX\s*\.?\s*RETAIL", value, re.I)
    ]
    checks_by_clause = {
        "6(1)(a)": "manufacturer_name",
        "6(1)(aa)": "country_of_origin",
        "6(1)(b)": "product_name",
        "6(1)(c)": "net_quantity",
        "6(1)(d)": "manufacture_date",
        "6(1)(da)": "expiry_date",
        "6(1)(e)": "mrp",
        "6(2)": "consumer_care_details",
        "6(3)": "mrp",
        "6(8)": "veg_mark",
    }
    missing_fields = list(dict.fromkeys(
        checks_by_clause[check.clause_id]
        for check in result.checks
        if check.clause_id in checks_by_clause
        and check.status != ComplianceStatus.PASS
    ))

    failed = [
        check for check in result.checks
        if check.status == ComplianceStatus.FAIL
    ]
    unknown = [
        check for check in result.checks
        if check.status == ComplianceStatus.UNKNOWN
    ]
    notes: list[str] = []
    if failed:
        notes.append(
            "Failed clauses: "
            + "; ".join(
                f"{check.clause_id} {check.title}"
                + (f" — {check.note}" if check.note else " requires review.")
                for check in failed
            )
        )
    if unknown:
        notes.append(
            "Unverified/unknown fields due to partial or missing label text: "
            + "; ".join(f"{check.clause_id} {check.title}" for check in unknown)
            + "."
        )
    if result.dual_mrp_detected:
        notes.append(
            "Dual-MRP flag: multiple MRP values were detected; verify the package declaration."
        )
    if not notes:
        notes.append("All evaluated mandatory declarations passed.")

    display_fields = {
        "manufacturer_name": "Manufacturer",
        "manufacturer_address": "Manufacturer address",
        "country_of_origin": "Country of origin",
        "product_name": "Product name",
        "net_quantity": "Net quantity",
        "manufacture_date": "Manufacture date",
        "expiry_date": "Expiry date",
        "batch_number": "Batch number",
        "mrp": "MRP",
        "consumer_care_details": "Consumer care",
        "fssai_license_number": "FSSAI license",
        "veg_mark": "Vegetarian mark",
    }
    clause_fields = {
        "6(1)(a)": "manufacturer_name",
        "6(1)(aa)": "country_of_origin",
        "6(1)(b)": "product_name",
        "6(1)(c)": "net_quantity",
        "6(1)(d)": "manufacture_date",
        "6(1)(da)": "expiry_date",
        "6(1)(e)": "mrp",
        "6(2)": "consumer_care_details",
        "6(3)": "mrp",
        "6(8)": "veg_mark",
    }
    field_statuses: dict[str, str] = {}
    checks: list[LegalMetrologyCheck] = []
    verified_fields: list[str] = []
    ocr_mrp = parse_mrp(raw_text)
    ocr_quantity = parse_net_quantity(raw_text)
    ocr_dates = parse_dates(raw_text)
    ocr_manufacturer = parse_manufacturer_and_contact(raw_text)
    ocr_batch = _batch_number(raw_text)
    ocr_license = _fssai_license(raw_text)
    ocr_clause_present = {
        "6(1)(a)": ocr_manufacturer.has_entity_declaration,
        "6(1)(aa)": bool(ocr_manufacturer.country_of_origin),
        "6(1)(b)": bool(
            product.name and product.name.casefold() in raw_text.casefold()
        ),
        "6(1)(c)": ocr_quantity.found,
        "6(1)(d)": bool(ocr_dates.mfg_date_raw),
        "6(1)(da)": bool(ocr_dates.expiry_raw),
        "6(1)(e)": ocr_mrp.found,
        "6(2)": bool(
            ocr_manufacturer.consumer_care_phone
            or ocr_manufacturer.consumer_care_email
        ),
        "6(3)": ocr_mrp.found,
        "6(8)": bool(
            re.search(
                r"100%\s*vegetarian|(?:^|\W)veg(?:\W|$)|green\s*(?:dot|circle)",
                raw_text,
                re.I,
            )
        ),
    }
    for check in result.checks:
        field = check.field or clause_fields.get(check.clause_id)
        label = display_fields.get(field or "")
        tri_status = _to_tri_state(check.status)
        status = {
            "pass": "compliant",
            "fail": "non_compliant",
            "insufficient_data": "missing",
        }[tri_status]
        if label and not (
            check.status == ComplianceStatus.PASS and not check.extracted_value
        ):
            previous = field_statuses.get(label)
            if previous != "non_compliant":
                field_statuses[label] = status
            if check.status == ComplianceStatus.PASS and check.extracted_value:
                verified_fields.append(label)
        source = check.source
        if not source:
            if ocr_clause_present.get(check.clause_id):
                source = "ocr"
            elif check.extracted_value or (
                check.clause_id == "6(1)(b)" and product.name
            ):
                source = "product_metadata"
        checks.append(
            LegalMetrologyCheck(
                clause_id=check.clause_id,
                title=check.title,
                status=tri_status,
                check_status=tri_status,
                field=field,
                extracted_value=check.extracted_value,
                note=check.note or None,
                reason=check.note or None,
                source=source,
                confidence=check.confidence,
            )
        )

    mandatory_clause_ids = {
        "6(1)(a)", "6(1)(b)", "6(1)(c)", "6(1)(d)",
        "6(1)(da)", "6(1)(e)", "6(2)", "6(3)",
    }
    mandatory_checks = [
        check for check in result.checks
        if check.clause_id in mandatory_clause_ids
    ]
    country_check = _check_by_clause(result, "6(1)(aa)")
    compliance_score = (
        round(
            sum(check.status == ComplianceStatus.PASS for check in mandatory_checks)
            / len(mandatory_checks)
            * 100,
            1,
        )
        if mandatory_checks
        else None
    )
    batch_value = (
        result.declarations.get("batch_number") or _batch_number(evidence_text)
    )
    off_manufacturer_address = _off_metadata_value(
        product.off_data,
        "manufacturer_address",
        "manufacturing_places",
        "emb_codes",
    )
    off_consumer_care = _off_metadata_value(
        product.off_data, "consumer_care", "consumer_care_details"
    )
    off_country = _off_metadata_value(
        product.off_data, "country_of_origin", "origins", "countries"
    )
    off_declaration_text = " ".join(
        value
        for key in (
            "packaging_text",
            "ingredients_text",
            "ingredients_text_en",
            "labels",
            "labels_tags",
            "emb_codes",
            "generic_name",
            "manufacturing_places",
        )
        if (value := _off_metadata_value(product.off_data, key))
    )
    off_packaging_text = _off_metadata_value(product.off_data, "packaging_text") or ""
    off_consumer_match = re.search(
        r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b|"
        r"\b(?:1800|1860)\s*[- ]?\s*\d{3}\s*[- ]?\s*\d{4}\b|"
        r"\b\d{10}\b",
        off_packaging_text,
        re.IGNORECASE,
    )
    off_license_value = _fssai_license(off_declaration_text)
    license_value = (
        _fssai_license(evidence_text)
        or _off_metadata_value(product.off_data, "fssai_license_number")
        or off_license_value
    )
    off_quantity = _off_metadata_value(
        product.off_data, "quantity", "product_quantity"
    )
    off_manufacturer_name = (
        metadata_manufacturer
        or metadata_manufacturer_fallback
        or product.brand
    )
    legal_values = {
        "mrp": (
            ", ".join(dict.fromkeys(labelled_mrp_matches or mrp.raw_matches))
            or result.declarations.get("mrp")
            or _off_metadata_value(
                product.off_data, "mrp", "mrp_display", "max_retail_price"
            )
        ),
        "net_quantity": ocr_quantity.raw_match
        or result.declarations.get("net_quantity")
        or (
            _check_by_clause(result, "6(1)(c)").extracted_value
            if _check_by_clause(result, "6(1)(c)")
            else None
        )
        or off_quantity,
        "manufacture_date": result.declarations.get("manufacture_date")
        or (
            _check_by_clause(result, "6(1)(d)").extracted_value
            if _check_by_clause(result, "6(1)(d)")
            else None
        )
        or _off_metadata_value(
            product.off_data, "manufacturing_date", "manufacture_date"
        ),
        "expiry_date": result.declarations.get("expiry_date")
        or (
            _check_by_clause(result, "6(1)(da)").extracted_value
            if _check_by_clause(result, "6(1)(da)")
            else None
        )
        or _off_metadata_value(product.off_data, "expiration_date", "expiry_date"),
        "batch_number": batch_value
        or _off_metadata_value(product.off_data, "batch_number", "lot_number"),
        "manufacturer_name": _prefer_more_complete(
            ocr_manufacturer.manufacturer_name,
            off_manufacturer_name,
        )
        or manufacturer_name
        or result.declarations.get("manufacturer_name"),
        "manufacturer_address": _prefer_more_complete(
            ocr_manufacturer.manufacturer_address,
            off_manufacturer_address,
        )
        or manufacturer_address
        or result.declarations.get("manufacturer_address"),
        "consumer_care_details": result.declarations.get(
            "consumer_care_details"
        )
        or " / ".join(
            value
            for value in (
                manufacturer.consumer_care_phone,
                manufacturer.consumer_care_email,
            )
            if value
        )
        or off_consumer_care
        or None,
        "country_of_origin": _prefer_more_complete(
            ocr_manufacturer.country_of_origin,
            off_country,
        )
        or manufacturer.country_of_origin
        or result.declarations.get("country_of_origin")
        or off_country,
        "fssai_license_number": result.declarations.get(
            "fssai_license_number"
        )
        or license_value,
        "isi_bis_number": result.declarations.get("isi_bis_number"),
        "cdsco_license_number": result.declarations.get("cdsco_license_number"),
        "veg_non_veg_mark": result.declarations.get("veg_non_veg_mark"),
    }
    ext_field_present: dict[str, bool] = {}
    if structured_extraction is not None:
        for f_name in (
            "mrp",
            "net_quantity",
            "manufacture_date",
            "expiry_date",
            "batch_number",
            "manufacturer_name",
            "manufacturer_address",
            "country_of_origin",
            "consumer_care_details",
            "fssai_license_number",
        ):
            ef = getattr(structured_extraction, f_name, None)
            ext_field_present[f_name] = bool(ef is not None and ef.value is not None)
    off_candidates = {
        "mrp": _off_metadata_value(
            product.off_data, "mrp", "mrp_display", "max_retail_price"
        ),
        "net_quantity": _off_metadata_value(
            product.off_data, "quantity", "product_quantity"
        ),
        "manufacture_date": _off_metadata_value(
            product.off_data, "manufacturing_date", "manufacture_date"
        ),
        "expiry_date": _off_metadata_value(
            product.off_data, "expiration_date", "expiry_date"
        ),
        "batch_number": _off_metadata_value(
            product.off_data, "batch_number", "lot_number"
        ),
        "manufacturer_name": _off_metadata_value(
            product.off_data,
            "manufacturer",
            "manufactured_by",
            "manufacturing_company",
            "brand_owner",
            "manufacturing_places",
            "brands",
            "brands_tags",
        )
        or product.brand,
        "manufacturer_address": off_manufacturer_address,
        "country_of_origin": off_country,
        "consumer_care_details": off_consumer_care
        or (off_consumer_match.group(0) if off_consumer_match else None),
        "fssai_license_number": _off_metadata_value(
            product.off_data, "fssai_license_number"
        )
        or off_license_value,
    }
    ocr_field_present = {
        "mrp": ocr_mrp.found or ext_field_present.get("mrp", False),
        "net_quantity": ocr_quantity.found or ext_field_present.get("net_quantity", False),
        "manufacture_date": bool(ocr_dates.mfg_date_raw) or ext_field_present.get("manufacture_date", False),
        "expiry_date": bool(ocr_dates.expiry_raw) or ext_field_present.get("expiry_date", False),
        "batch_number": bool(ocr_batch) or ext_field_present.get("batch_number", False),
        "manufacturer_name": bool(ocr_manufacturer.manufacturer_name) or ext_field_present.get("manufacturer_name", False),
        "manufacturer_address": bool(ocr_manufacturer.manufacturer_address) or ext_field_present.get("manufacturer_address", False),
        "country_of_origin": bool(ocr_manufacturer.country_of_origin) or ext_field_present.get("country_of_origin", False),
        "consumer_care_details": bool(
            ocr_manufacturer.consumer_care_phone
            or ocr_manufacturer.consumer_care_email
        ) or ext_field_present.get("consumer_care_details", False),
        "fssai_license_number": bool(ocr_license) or ext_field_present.get("fssai_license_number", False),
    }
    off_verified_fields = {
        field: value
        for field, value in off_candidates.items()
        if value and not ocr_field_present[field]
    }
    for field, value in off_verified_fields.items():
        label = display_fields[field]
        field_statuses[label] = "compliant"
        verified_fields.append(label)
        for index, check in enumerate(checks):
            if check.field == field:
                checks[index] = check.model_copy(
                    update={
                        "status": "pass",
                        "check_status": "pass",
                        "extracted_value": check.extracted_value or value,
                        "source": "open_food_facts",
                        "reason": check.reason or check.note or "Verified from product database.",
                    }
                )

    for field, value in legal_values.items():
        if not value or field not in display_fields:
            continue
        label = display_fields[field]
        associated_checks = [check for check in checks if check.field == field]
        if associated_checks:
            status = (
                "non_compliant"
                if any(
                    _to_tri_state(check.check_status or check.status) == "fail"
                    for check in associated_checks
                )
                else "compliant"
                if any(
                    _to_tri_state(check.check_status or check.status) == "pass"
                    for check in associated_checks
                )
                else "compliant"
                if field in off_verified_fields
                else "missing"
            )
            for index, check in enumerate(checks):
                if check.field == field:
                    checks[index] = check.model_copy(
                        update={
                            "extracted_value": check.extracted_value or value,
                            "source": (
                                check.source
                                or (
                                    "ocr"
                                    if ocr_field_present.get(field)
                                    else "open_food_facts"
                                    if field in off_verified_fields
                                    else "engine"
                                )
                            ),
                        }
                    )
        else:
            is_verified = bool(
                ocr_field_present.get(field) or field in off_verified_fields
            )
            status = "compliant" if is_verified else "missing"
            tri_fallback: TriStateCheckStatus = "pass" if is_verified else "insufficient_data"
            checks.append(
                LegalMetrologyCheck(
                    clause_id=f"field.{field}",
                    title=label,
                    status=tri_fallback,
                    check_status=tri_fallback,
                    field=field,
                    extracted_value=value,
                    reason=(
                        "Declaration present on label or product record."
                        if is_verified
                        else "Partial declaration present; verification incomplete."
                    ),
                    source=(
                        "ocr"
                        if ocr_field_present.get(field)
                        else "open_food_facts"
                        if field in off_verified_fields
                        else "engine"
                    ),
                )
            )
        field_statuses[label] = status
        if status == "compliant":
            verified_fields.append(label)

    verified_fields = list(
        dict.fromkeys(
            field
            for field in verified_fields
            if field_statuses.get(field) == "compliant"
        )
    )
    filtered_missing = [
        field
        for field in missing_fields
        if field not in off_verified_fields
    ]
    field_confidences, field_sources = _structured_confidences_and_sources(structured_extraction)
    return {
        "result": result,
        "legal_values": legal_values,
        "checks": checks,
        "field_statuses": field_statuses,
        "field_confidences": field_confidences,
        "field_sources": field_sources,
        "verified_fields": verified_fields,
        "filtered_missing": filtered_missing,
        "display_fields": display_fields,
        "off_verified_fields": off_verified_fields,
        "mandatory_clause_ids": mandatory_clause_ids,
        "compliance_score": compliance_score,
        "country_check": country_check,
        "notes": notes,
    }


def _legal_metrology(
    raw_text: str,
    product: Product,
    domain: ProductDomain | None,
    *,
    timings: Optional[dict[str, float]] = None,
    precomputed_ai_fields: Any = AI_UNSET,
    structured_extraction: Optional[ProductExtractionResult] = None,
) -> tuple[LegalMetrology, ComplianceResult]:
    ctx = _build_product_legal_context(
        raw_text,
        product,
        domain,
        structured_extraction=structured_extraction,
    )
    result = ctx["result"]
    legal_values = ctx["legal_values"]
    checks = ctx["checks"]
    field_statuses = ctx["field_statuses"]
    field_confidences = ctx["field_confidences"]
    field_sources = ctx["field_sources"]
    verified_fields = ctx["verified_fields"]
    filtered_missing = ctx["filtered_missing"]
    display_fields = ctx["display_fields"]
    off_verified_fields = ctx["off_verified_fields"]
    mandatory_clause_ids = ctx["mandatory_clause_ids"]
    compliance_score = ctx["compliance_score"]
    country_check = ctx["country_check"]
    notes = ctx["notes"]

    ai_updated, filtered_missing = _apply_openrouter_enrichment(
        raw_text,
        legal_values=legal_values,
        checks=checks,
        field_statuses=field_statuses,
        verified_fields=verified_fields,
        missing_fields=filtered_missing,
        display_fields=display_fields,
        off_verified_fields=off_verified_fields,
        unidentified=False,
        timings=timings,
        precomputed_ai_fields=precomputed_ai_fields,
    )
    if ai_updated:
        verified_fields = list(
            dict.fromkeys(
                field
                for field in verified_fields
                if field_statuses.get(field) == "compliant"
            )
        )
    (
        overall_status,
        failed_fields,
        missing_required_fields,
        non_pass_fields,
        summary_score,
    ) = _summarize_legal_checks(checks, mandatory_clause_ids=mandatory_clause_ids)
    compliance_score = summary_score if summary_score is not None else compliance_score
    final_missing = list(
        dict.fromkeys([*(filtered_missing or []), *missing_required_fields, *failed_fields])
    )
    if non_pass_fields:
        final_missing = [
            f
            for f in final_missing
            if f in set(non_pass_fields) or f in set(filtered_missing)
        ]
    if overall_status == "compliant":
        final_missing = []
        notes = ["All evaluated mandatory declarations passed."]

    legal = LegalMetrology(
        overall_status=overall_status,
        mrp=legal_values["mrp"],
        net_quantity=legal_values["net_quantity"],
        expiry_date=legal_values["expiry_date"],
        manufacture_date=legal_values["manufacture_date"],
        batch_number=legal_values["batch_number"],
        manufacturer_name=legal_values["manufacturer_name"],
        manufacturer_address=legal_values["manufacturer_address"],
        consumer_care_details=legal_values["consumer_care_details"],
        country_of_origin=legal_values["country_of_origin"],
        fssai_license_number=legal_values["fssai_license_number"],
        isi_bis_number=legal_values.get("isi_bis_number"),
        cdsco_license_number=legal_values.get("cdsco_license_number"),
        veg_non_veg_mark=legal_values.get("veg_non_veg_mark"),
        product_expired=result.product_expired,
        expiry_warning=result.expiry_warning,
        missing_fields=final_missing,
        missing_required_fields=missing_required_fields,
        failed_fields=failed_fields,
        compliance_score=compliance_score,
        notes=" ".join(
            notes
            + (
                [
                    "Barcode lookup — scan back-of-pack label photo to verify printed MRP, batch, and expiry date"
                ]
                if not raw_text.strip() and structured_extraction is None
                else []
            )
        ),
        mandatory_declarations=[
            display_fields[field]
            for field in (
                "mrp",
                "net_quantity",
                "manufacturer_name",
                "manufacture_date",
                "expiry_date",
                "consumer_care_details",
                "product_name",
            )
        ]
        + (
            ["Country of origin"]
            if country_check is not None
            and country_check.status == ComplianceStatus.UNKNOWN
            else []
        )
        + (["Vegetarian mark"] if domain == ProductDomain.COSMETIC else []),
        verified_fields=list(dict.fromkeys(verified_fields)),
        field_statuses=field_statuses,
        field_confidences=field_confidences,
        field_sources=field_sources,
        checks=checks,
        clause_checks=checks,
        verified_declarations=list(dict.fromkeys(verified_fields)),
        raw_ocr_text=raw_text or None,
    )
    return legal, result


def _ingredient_hits(
    ingredients: list[str],
    catalog: Sequence[HazardEntry],
    exact_only_catalog: Sequence[HazardEntry],
    domain: ProductDomain,
) -> list[IngredientHit]:
    return _merge_hits(
        match_ingredients(ingredients, catalog, domain=domain),
        match_ingredients(
            ingredients,
            exact_only_catalog,
            domain=domain,
            allow_fuzzy=False,
        ),
    )


def _off_label_value(raw_off_data: object, *keys: str) -> str | None:
    return _off_text(raw_off_data, *keys)


def _stored_nutri_grade(product: Product) -> str | None:
    grade = (product.nutri_score or "").strip().upper()
    if grade not in NUTRI_GRADE_SCORES:
        grade = (
            _off_label_value(product.off_data, "nutriscore_grade") or ""
        ).strip().upper()
    return grade if grade in NUTRI_GRADE_SCORES else None


def _normalized_signature(product: NormalizedProduct) -> tuple[object, ...]:
    return (
        product.barcode,
        product.name,
        product.brand,
        product.domain,
    )


def _rank_and_map_alternatives(
    db: Session,
    product: Product,
    target: NormalizedProduct,
    target_health: HealthResult,
    target_score: Optional[float],
    catalog: Sequence[HazardEntry],
    exact_only_catalog: Sequence[HazardEntry],
) -> tuple[
    list[AlternativeRecommendation],
    list[AlternativeProduct],
    Literal["ok", "insufficient_data", "none_found"],
    Optional[str],
]:
    if target_score is None or target_health.status != DataStatus.OK:
        return (
            [],
            [],
            "insufficient_data",
            "Cannot suggest better alternatives because the target product's safety/health score could not be computed.",
        )

    rows = (
        db.query(Product)
        .filter(
            Product.category == _product_category(product),
            Product.id != product.id,
        )
        .all()
    )
    candidates = [_normalized_product(row) for row in rows]
    recommendations = rank_and_explain_alternatives(
        target,
        target_health,
        candidates,
        catalog=catalog,
        limit=max(3, len(candidates)),
        exact_only_catalog=exact_only_catalog,
    )
    rows_by_signature: dict[tuple[object, ...], list[Product]] = {}
    for row, candidate in zip(rows, candidates):
        rows_by_signature.setdefault(_normalized_signature(candidate), []).append(row)

    alternatives: list[AlternativeProduct] = []
    selected_recommendations: list[AlternativeRecommendation] = []
    for recommendation in recommendations:
        signature = _normalized_signature(recommendation.product)
        matching_rows = rows_by_signature.get(signature, [])
        if not matching_rows:
            continue
        candidate_row = matching_rows.pop(0)
        candidate_hits = _ingredient_hits(
            recommendation.product.ingredients_list,
            catalog,
            exact_only_catalog,
            recommendation.product.domain,
        )
        candidate_score, _, _, score_available = _api_score(
            recommendation.health,
            recommendation.product.domain,
            [hit.severity.value for hit in candidate_hits],
        )
        if not score_available or candidate_score is None or candidate_score <= target_score:
            continue
        alternatives.append(
            AlternativeProduct(
                id=str(candidate_row.id),
                name=_product_name(candidate_row) or "",
                brand=_product_brand(candidate_row) or "",
                category=_product_category(candidate_row) or "",
                score=round(candidate_score, 1),
                rating_tier=_rating_tier(candidate_score),
                highlight_reason="; ".join(recommendation.why_reasons)
                or "Higher health score",
                mrp=_off_label_value(
                    candidate_row.off_data,
                    "mrp",
                    "mrp_display",
                    "max_retail_price",
                    "price",
                ),
                net_quantity=_off_label_value(
                    candidate_row.off_data,
                    "quantity",
                    "product_quantity",
                ),
                image_url=_product_image_url(candidate_row),
            )
        )
        selected_recommendations.append(recommendation)
        if len(alternatives) == 3:
            break
    if not alternatives:
        return (
            [],
            [],
            "none_found",
            "No higher-scoring alternatives were found in the catalog.",
        )
    return selected_recommendations, alternatives, "ok", None


def extract_text_from_image(image_bytes: bytes) -> Optional[str]:
    try:
        import pytesseract

        from safescan_engines.ocr.field_extractor import extract_label_fields
        from safescan_engines.ocr.tesseract_ocr import run_tesseract_ensemble
    except ImportError:
        return None

    if not image_bytes:
        return None
    try:
        document = run_tesseract_ensemble(image_bytes)
    except (
        pytesseract.TesseractNotFoundError,
        pytesseract.TesseractError,
        RuntimeError,
        OSError,
        ValueError,
    ) as exc:
        logger.warning("Tesseract OCR extraction failed: %s", exc)
        return None

    text = "\n".join(
        line.strip()
        for line in document.full_text.splitlines()
        if line.strip()
    )
    if not text:
        return None

    fields = extract_label_fields(document)
    normalized_text = re.sub(r"\s+", " ", text).casefold()
    structured_fields = (
        ("Ingredients", fields.ingredients_text),
        ("MRP", fields.mrp_text),
        ("Net quantity", fields.net_quantity_text),
        ("Dates", fields.dates_text),
        ("Manufacturer/contact", fields.manufacturer_text),
    )
    enrichments = []
    for label, value in structured_fields:
        if not value:
            continue
        for component in value.split(" | "):
            normalized_component = re.sub(r"\s+", " ", component).casefold()
            if normalized_component and normalized_component not in normalized_text:
                enrichments.append(f"{label}: {component}")
    return "\n".join([text, *enrichments]) if enrichments else text


def _extract_unidentified_legal_values(
    evidence_text: str,
) -> tuple[dict[str, Optional[str]], Optional[str]]:
    fields = extract_label_fields(evidence_text)
    manufacturer = parse_manufacturer_and_contact(evidence_text)
    manufacturer_name, manufacturer_address = _manufacturer_fields(evidence_text)
    dates = parse_dates(evidence_text)
    mrp = parse_mrp(evidence_text)
    quantity = parse_net_quantity(evidence_text)
    license_number = _fssai_license(evidence_text)
    legal_values: dict[str, Optional[str]] = {
        "mrp": ", ".join(mrp.raw_matches) or fields.mrp_text,
        "net_quantity": quantity.raw_match or fields.net_quantity_text,
        "manufacture_date": dates.mfg_date_raw,
        "expiry_date": dates.expiry_raw,
        "batch_number": _batch_number(evidence_text),
        "manufacturer_name": manufacturer_name,
        "manufacturer_address": manufacturer_address,
        "consumer_care_details": " / ".join(
            value
            for value in (
                manufacturer.consumer_care_phone,
                manufacturer.consumer_care_email,
            )
            if value
        )
        or None,
        "country_of_origin": manufacturer.country_of_origin,
        "fssai_license_number": license_number,
    }
    return legal_values, fields.ingredients_text


def extract_existing_legal_fields(
    ocr_text: str,
    product: Optional[Product] = None,
) -> dict[str, Optional[str]]:
    """Compute Stage 1 (OFF) + Stage 2 (regex) legal fields before calling async AI."""
    if product is not None:
        domain = _product_domain(product)
        if domain is not None:
            return _build_product_legal_context(ocr_text, product, domain)["legal_values"]
    evidence_text = _legal_evidence_text(ocr_text, product) if product else ocr_text
    legal_values, _ = _extract_unidentified_legal_values(evidence_text)
    return legal_values


def _apply_structured_extraction_fields(
    response: ProductAnalysisResponse,
    structured: Optional[ProductExtractionResult],
    product: Optional[Product] = None,
) -> ProductAnalysisResponse:
    """Attach structured Vision extraction, conflicts, and per-field provenance to response."""
    if structured is None:
        return response

    field_sources = dict(structured.field_sources)
    if product is not None:
        off_source = _off_text(product.off_data, "_safescan_source") or (
            "open_beauty_facts" if response.category == "cosmetic" else "open_food_facts"
        )
        if not field_sources.get("product_name") and response.name:
            field_sources["product_name"] = off_source
        if not field_sources.get("brand") and response.brand:
            field_sources["brand"] = off_source
        if not field_sources.get("ingredients") and response.ingredients_list:
            field_sources["ingredients"] = off_source
        if not field_sources.get("nutrition_per_100g") and response.nutrition_facts:
            field_sources["nutrition_per_100g"] = off_source
        for check in response.legal_metrology.checks:
            if check.field and check.extracted_value and check.field not in field_sources:
                if check.source:
                    field_sources[check.field] = check.source

    return response.model_copy(
        update={
            "barcode": response.barcode or structured.barcode.value,
            "sub_category": structured.sub_category.value,
            "variant": structured.variant.value,
            "allergens": list(structured.allergens.value or []),
            "claims": list(structured.claims.value or []),
            "warnings": list(
                dict.fromkeys(
                    [*(response.warnings or []), *(structured.warnings.value or [])]
                )
            ),
            "nutrition_per_serving": dict(structured.nutrition_per_serving.value or {}),
            "serving_size": structured.serving_size.value,
            "veg_non_veg_mark": structured.veg_non_veg_mark.value,
            "extraction": structured,
            "extraction_conflicts": list(structured.conflicts),
            "field_sources": field_sources,
        }
    )


class EngineAdapter:
    def analyze_unidentified_label(
        self,
        *,
        scan_id: str,
        ocr_text: Optional[str] = None,
        product: Optional[Product] = None,
        timings: Optional[dict[str, float]] = None,
        precomputed_ai_fields: Any = AI_UNSET,
        structured_extraction: Optional[ProductExtractionResult] = None,
        db: Optional[Session] = None,
        category_hint: Optional[str] = None,
    ) -> ProductAnalysisResponse:
        text = ocr_text or ""
        evidence_text = _legal_evidence_text(text, product) if product else text
        legal_values, extracted_ingredients = _extract_unidentified_legal_values(
            evidence_text
        )
        vision = (
            precomputed_ai_fields
            if isinstance(precomputed_ai_fields, VisionLabelExtraction)
            else (
                product_extraction_to_vision_extraction(structured_extraction)
                if structured_extraction is not None
                else None
            )
        )
        vision_ingredients = (
            ", ".join(vision.ingredients)
            if vision is not None and vision.ingredients
            else None
        )
        if product is not None:
            ingredients_text = _ingredients_for_analysis(product, ocr_text) or vision_ingredients
        elif vision_ingredients and (
            not extracted_ingredients or len(vision.ingredients) >= len(split_ingredients(extracted_ingredients))
        ):
            ingredients_text = vision_ingredients
        else:
            ingredients_text = extracted_ingredients or vision_ingredients
        ingredients_list = split_ingredients(ingredients_text) or (
            list(vision.ingredients) if vision is not None else []
        )
        if not ingredients_text and ingredients_list:
            ingredients_text = ", ".join(ingredients_list)
        effective_category: Optional[str] = resolve_product_classification(
            product=product,
            vision=vision,
            ocr_text=text,
            ingredients_text=ingredients_text,
            ingredients_list=ingredients_list,
            category_hint=category_hint,
            allow_unknown=True,
        )
        eval_domain = (
            ProductDomain(effective_category)
            if effective_category in {"food", "cosmetic"}
            else None
        )
        result = evaluate_legal_metrology(
            evidence_text,
            domain=eval_domain,
            product_name=(
                (structured_extraction.product_name.value if structured_extraction else None)
                or (vision.product_name if vision else None)
                or (product.name if product else None)
            ),
            extraction=structured_extraction,
        )
        labels = {
            "mrp": "MRP",
            "net_quantity": "Net quantity",
            "manufacture_date": "Manufacture date",
            "expiry_date": "Expiry date",
            "batch_number": "Batch number",
            "manufacturer_name": "Manufacturer",
            "manufacturer_address": "Manufacturer address",
            "consumer_care_details": "Consumer care",
            "country_of_origin": "Country of origin",
            "fssai_license_number": "FSSAI license",
            "product_name": "Product name",
            "veg_mark": "Vegetarian mark",
        }
        for key in (
            "mrp",
            "net_quantity",
            "manufacture_date",
            "expiry_date",
            "batch_number",
            "manufacturer_name",
            "manufacturer_address",
            "consumer_care_details",
            "country_of_origin",
            "fssai_license_number",
            "isi_bis_number",
            "cdsco_license_number",
            "veg_non_veg_mark",
        ):
            if result.declarations.get(key) and not legal_values.get(key):
                legal_values[key] = result.declarations[key]

        checks: list[LegalMetrologyCheck] = []
        field_statuses: dict[str, str] = {}
        verified_fields: list[str] = []
        for c in result.checks:
            tri = _to_tri_state(c.status)
            field_key = c.field
            label = labels.get(field_key or "")
            if label and not (tri == "pass" and not c.extracted_value):
                prev = field_statuses.get(label)
                mapped_field_status = {
                    "pass": "compliant",
                    "fail": "non_compliant",
                    "insufficient_data": "missing",
                }[tri]
                if prev != "non_compliant":
                    field_statuses[label] = mapped_field_status
                if tri == "pass" and c.extracted_value:
                    verified_fields.append(label)
            checks.append(
                LegalMetrologyCheck(
                    clause_id=c.clause_id,
                    title=c.title,
                    status=tri,
                    check_status=tri,
                    field=field_key,
                    extracted_value=c.extracted_value,
                    note=c.note or None,
                    reason=c.note or None,
                    source=c.source or "ocr",
                    confidence=c.confidence,
                )
            )
        _apply_openrouter_enrichment(
            text,
            legal_values=legal_values,
            checks=checks,
            field_statuses=field_statuses,
            verified_fields=verified_fields,
            missing_fields=[],
            display_fields=labels,
            off_verified_fields={},
            unidentified=False,
            timings=timings,
            precomputed_ai_fields=precomputed_ai_fields,
        )
        (
            overall_status,
            failed_fields,
            missing_required_fields,
            non_pass_fields,
            compliance_score,
        ) = _summarize_legal_checks(checks)
        verified_fields = list(
            dict.fromkeys(
                [
                    *(f for f in verified_fields if field_statuses.get(f) == "compliant"),
                    *(
                        labels[field]
                        for field, value in legal_values.items()
                        if value and field in labels and field_statuses.get(labels[field]) == "compliant"
                    ),
                ]
            )
        )
        field_confidences, field_sources = _structured_confidences_and_sources(
            structured_extraction
        )
        note_parts: list[str] = []
        if failed_fields:
            failed_titles = "; ".join(
                f"{c.clause_id} {c.title}"
                + (f" — {c.reason or c.note}" if (c.reason or c.note) else "")
                for c in checks
                if _to_tri_state(c.check_status or c.status) == "fail"
            )
            note_parts.append(f"Failed clauses: {failed_titles}")
        if missing_required_fields:
            unknown_titles = "; ".join(
                f"{c.clause_id} {c.title}"
                for c in checks
                if _to_tri_state(c.check_status or c.status) == "insufficient_data"
                and c.clause_id in _UNIVERSAL_MANDATORY_CLAUSE_IDS
            )
            if unknown_titles:
                note_parts.append(
                    f"Unverified/unknown fields due to partial or missing label text: {unknown_titles}."
                )
        if eval_domain is None:
            note_parts.append(
                "Product category could not be identified; universal Legal Metrology clauses were evaluated."
            )
        elif overall_status == "compliant" and not note_parts:
            note_parts.append("All evaluated mandatory declarations passed.")

        legal = LegalMetrology(
            overall_status=overall_status,
            mrp=legal_values.get("mrp"),
            net_quantity=legal_values.get("net_quantity"),
            expiry_date=legal_values.get("expiry_date"),
            manufacture_date=legal_values.get("manufacture_date"),
            batch_number=legal_values.get("batch_number"),
            manufacturer_name=legal_values.get("manufacturer_name"),
            manufacturer_address=legal_values.get("manufacturer_address"),
            consumer_care_details=legal_values.get("consumer_care_details"),
            country_of_origin=legal_values.get("country_of_origin"),
            fssai_license_number=legal_values.get("fssai_license_number"),
            isi_bis_number=legal_values.get("isi_bis_number"),
            cdsco_license_number=legal_values.get("cdsco_license_number"),
            veg_non_veg_mark=legal_values.get("veg_non_veg_mark"),
            product_expired=result.product_expired,
            expiry_warning=result.expiry_warning,
            missing_fields=non_pass_fields if overall_status != "compliant" else [],
            missing_required_fields=missing_required_fields,
            failed_fields=failed_fields,
            compliance_score=compliance_score,
            notes=" ".join(note_parts) or None,
            verified_fields=verified_fields,
            verified_declarations=verified_fields,
            field_statuses=field_statuses,
            field_confidences=field_confidences,
            field_sources=field_sources,
            checks=checks,
            clause_checks=checks,
            raw_ocr_text=text or None,
        )
        flagged: list[FlaggedIngredient] = []
        hits: list[IngredientHit] = []
        cosmetic_health: Optional[HealthResult] = None
        cosmetic_safety_score: Optional[float] = None
        low_conf_cosmetic_ingredients = bool(
            effective_category == "cosmetic"
            and structured_extraction is not None
            and structured_extraction.ingredients.confidence == "low"
        )
        if db is not None and effective_category in {"food", "cosmetic"}:
            target_domain = ProductDomain(effective_category)
            hazard_records = (
                db.query(HazardIngredient)
                .filter(HazardIngredient.category == target_domain.value)
                .order_by(HazardIngredient.name)
                .all()
            )
            catalog, exact_only_catalog, records_by_name = _hazard_catalog(
                hazard_records,
                target_domain,
            )
            if ingredients_list:
                hits = _ingredient_hits(
                    ingredients_list,
                    catalog,
                    exact_only_catalog,
                    target_domain,
                )
                flagged = _map_hazard_hits(hits, records_by_name)
                if (
                    target_domain == ProductDomain.COSMETIC
                    and not low_conf_cosmetic_ingredients
                ):
                    cosmetic_health = calculate_cosmetic_score(
                        ingredients_text or "",
                        ingredients_list,
                        catalog,
                        exact_only_catalog=exact_only_catalog,
                    )
                    if cosmetic_health.status == DataStatus.OK:
                        cosmetic_safety_score = cosmetic_health.cosmetic_score

        score_factors: list[ScoreFactor] = []
        missing_score_fields: list[str] = []
        score_reason: Optional[str] = None
        score_confidence: Optional[ConfidenceLevel] = None
        food_health: Optional[HealthResult] = None
        food_profile: Optional[NutrientProfile] = None

        if effective_category == "cosmetic":
            vision_nutrition, vision_nutri_grade, vision_score = {}, None, None
            merged_nutrition = {}
            if cosmetic_safety_score is not None and cosmetic_health is not None:
                score_factors = _build_cosmetic_score_factors(cosmetic_health)
            elif low_conf_cosmetic_ingredients:
                missing_score_fields = ["ingredients"]
                score_reason = (
                    "Cosmetic safety score unavailable because extracted INCI ingredients have low confidence."
                )
            else:
                missing_score_fields = ["ingredients"]
                score_reason = (
                    "Cosmetic safety score unavailable because ingredient data is missing."
                )
        else:
            vision_nutrition, _, _ = _vision_nutrition_and_score(vision)
            off_nutrition = (
                _nutrition_facts(_read_off_data(product.off_data).get("nutriments"))
                if product
                and isinstance(
                    _read_off_data(product.off_data).get("nutriments"), Mapping
                )
                else {}
            )
            merged_nutrition = {**vision_nutrition, **off_nutrition}
            vision_nutri_grade = None
            vision_score = None
            if effective_category == "food":
                food_profile = _nutrient_profile_from_facts(merged_nutrition)
                missing_score_fields = _missing_food_score_fields(
                    food_profile, merged_nutrition
                )
                if not missing_score_fields:
                    food_health = calculate_nutri_score(food_profile)
                    vision_score, vision_nutri_grade, _, ok = _api_score(
                        food_health,
                        ProductDomain.FOOD,
                        [item.hazard_level for item in flagged],
                    )
                    if ok:
                        score_factors = _build_food_score_factors(
                            food_profile,
                            food_health,
                            flagged,
                            source=(
                                "openrouter_vision"
                                if vision_nutrition
                                else "open_food_facts"
                            ),
                        )
                if vision_score is None:
                    score_reason = (
                        "Nutri-Score unavailable: missing required nutrients ("
                        + ", ".join(missing_score_fields)
                        + ")."
                        if missing_score_fields
                        else "Nutri-Score unavailable because required nutrition values are missing."
                    )
            else:
                score_reason = "Product category could not be identified; safety scoring skipped."

        effective_score = vision_score if vision_score is not None else cosmetic_safety_score
        score_status: ScoreStatus = "ok" if effective_score is not None else "insufficient_data"
        if effective_score is not None and effective_category in {"food", "cosmetic"}:
            score_confidence = _compute_score_confidence(
                domain=ProductDomain(effective_category),
                score_available=True,
                ingredients_list=ingredients_list,
                hits=hits,
                structured_extraction=structured_extraction,
                has_vision=vision is not None,
            )

        negative_points: list[str] = []
        if vision is None or not (vision.product_name or vision.category):
            if effective_category is None:
                negative_points.append(
                    "Product name and category are unavailable; safety scoring was skipped."
                )
        high_hazards = [item for item in flagged if item.hazard_level == "high"]
        if high_hazards:
            negative_points.append(
                f"{len(high_hazards)} high-hazard ingredient(s) found: "
                f"{', '.join(item.name for item in high_hazards[:3])}."
            )
        if vision is not None and vision.allergens:
            negative_points.append(
                f"Allergens declared: {', '.join(vision.allergens)}."
            )
        if not ingredients_list:
            negative_points.append("No ingredients declaration was extracted from OCR.")
        if effective_score is None and score_reason and effective_category in {"food", "cosmetic"}:
            negative_points.append(score_reason)
        if legal.product_expired and legal.expiry_warning:
            negative_points.append(legal.expiry_warning)

        positive_points: list[str] = []
        if effective_score is not None and effective_score >= 75:
            positive_points.append("Overall health score is excellent.")
        if vision_nutri_grade in ("A", "B"):
            positive_points.append(
                f"Nutri-Score grade {vision_nutri_grade} — nutritionally strong."
            )
        positive_points, negative_points = sync_explanation_with_legal_metrology(
            legal,
            positive_points=positive_points,
            negative_points=negative_points,
            ingredients_count=len(ingredients_list),
        )
        tier = _rating_tier(effective_score)
        resp_warnings = (
            [legal.expiry_warning] if legal.product_expired and legal.expiry_warning else []
        )
        alt_reason = (
            "Cannot suggest better alternatives because the target product's safety/health score could not be computed."
            if effective_score is None
            else "No higher-scoring alternatives were found for this label scan."
        )
        alt_status: Literal["ok", "insufficient_data", "none_found"] = (
            "insufficient_data" if effective_score is None else "none_found"
        )
        resp = ProductAnalysisResponse(
            scan_id=scan_id,
            id=None,
            barcode=structured_extraction.barcode.value if structured_extraction else None,
            name=vision.product_name if vision is not None else None,
            brand=vision.brand if vision is not None else None,
            category=effective_category,
            product_type=normalize_product_type(effective_category),
            score=round(effective_score, 1) if effective_score is not None else None,
            rating_tier=tier,
            rating_label=_rating_label(tier),
            nutri_score=None if effective_category == "cosmetic" else vision_nutri_grade,
            safety_score=round(cosmetic_safety_score, 1)
            if cosmetic_safety_score is not None
            else None,
            score_status=score_status,
            score_confidence=score_confidence,
            score_reason=score_reason,
            missing_score_fields=missing_score_fields,
            score_factors=score_factors,
            warnings=resp_warnings,
            product_expired=legal.product_expired,
            expiry_warning=legal.expiry_warning,
            summary=(
                "Cosmetic formulation and INCI safety declarations extracted directly from the label."
                if effective_category == "cosmetic"
                else "Extracted product declarations, nutrition table, and ingredients directly from the label image."
                if (vision is not None and (vision.product_name or effective_category or merged_nutrition))
                or effective_category is not None
                else "Product identity and category could not be verified from the "
                "available label text. Extracted declarations are shown without "
                "category-dependent scoring."
            ),
            image_url=None,
            ingredients_text=ingredients_text,
            ingredients_list=ingredients_list,
            flagged_ingredients=flagged,
            positive_points=positive_points,
            negative_points=negative_points,
            legal_metrology=legal,
            alternatives=[],
            alternatives_status=alt_status,
            alternatives_reason=alt_reason,
            scanned_at=datetime.now(timezone.utc).isoformat(),
            pack_verified=legal.compliant,
            nutrition_facts=merged_nutrition,
        )
        return _apply_structured_extraction_fields(resp, structured_extraction, product)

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
        timings: Optional[dict[str, float]] = None,
        precomputed_ai_fields: Any = AI_UNSET,
        structured_extraction: Optional[ProductExtractionResult] = None,
    ) -> ProductAnalysisResponse:
        ingredients_text = _ingredients_for_analysis(product, ocr_text)
        ingredient_list = split_ingredients(ingredients_text)
        domain = _product_domain(product)
        if domain is None:
            return self.analyze_unidentified_label(
                scan_id=scan_id,
                ocr_text=ocr_text,
                product=product,
                timings=timings,
                precomputed_ai_fields=precomputed_ai_fields,
                structured_extraction=structured_extraction,
            ).model_copy(update={
                "id": str(product.id),
                "name": _product_name(product),
                "brand": _product_brand(product),
                "category": _product_category(product),
                "product_type": normalize_product_type(_product_category(product)),
                "image_url": _product_image_url(product),
                "quantity": _off_text(
                    product.off_data, "quantity", "product_quantity"
                ),
                "categories_tags": _off_list(product.off_data, "categories_tags"),
                "labels_tags": _off_list(product.off_data, "labels_tags"),
                "nova_group": _off_int(product.off_data, "nova_group"),
                "source": _off_text(product.off_data, "_safescan_source"),
                "source_urls": _off_list(product.off_data, "_safescan_source_urls"),
            })
        if domain == ProductDomain.COSMETIC:
            nutrition_facts = {}
        else:
            nutriments = _read_off_data(product.off_data).get("nutriments")
            off_nutrition_facts = (
                _nutrition_facts(nutriments)
                if isinstance(nutriments, Mapping)
                else {}
            )
            vision_input = (
                precomputed_ai_fields
                if isinstance(precomputed_ai_fields, VisionLabelExtraction)
                else (
                    product_extraction_to_vision_extraction(structured_extraction)
                    if structured_extraction is not None
                    else None
                )
            )
            vision_nutrition_facts, vision_nutri_grade, vision_score = (
                _vision_nutrition_and_score(vision_input)
            )
            # Preserve existing OFF nutrition keys; fill missing ones from Vision label table.
            nutrition_facts = {**vision_nutrition_facts, **off_nutrition_facts}
        vision_input = (
            precomputed_ai_fields
            if isinstance(precomputed_ai_fields, VisionLabelExtraction)
            else (
                product_extraction_to_vision_extraction(structured_extraction)
                if structured_extraction is not None
                else None
            )
        )
        if domain == ProductDomain.COSMETIC:
            vision_nutri_grade, vision_score = None, None

        # Combine OCR/Vision/OFF ingredients cleanly and deduplicate overlapping variants.
        if vision_input is not None and vision_input.ingredients:
            off_ing = _off_text(product.off_data, "ingredients_text", "ingredients_text_en")
            extra_source = off_ing or product.ingredients_text or ""
            combined_tokens = [
                *ingredient_list,
                *vision_input.ingredients,
                *split_ingredients(extra_source),
            ]
            ingredient_list = filter_ingredient_tokens(combined_tokens)
            ingredients_text = ", ".join(ingredient_list)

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
        hits = _ingredient_hits(
            ingredient_list,
            catalog,
            exact_only_catalog,
            domain,
        )
        flagged = _map_hazard_hits(hits, records_by_name)
        personal_alerts = _personal_alerts(
            ingredient_list,
            hits,
            [*catalog, *exact_only_catalog],
            user_allergies,
            user_ingredient_preferences,
        )
        normalized_product = _normalized_product(product, ingredients_text)
        normalized_product = _normalized_product(product, ingredients_text)
        if domain == ProductDomain.FOOD and nutrition_facts:
            existing_nutrients = normalized_product.nutrients
            merged_facts = {
                **nutrition_facts,
                **(
                    {
                        k: getattr(existing_nutrients, k)
                        for k in REQUIRED_FOOD_NUTRIENTS
                        if existing_nutrients is not None
                        and getattr(existing_nutrients, k, None) is not None
                    }
                ),
            }
            normalized_product = normalized_product.model_copy(
                update={"nutrients": _nutrient_profile_from_facts(merged_facts)}
            )
        health = _health_result(
            normalized_product,
            catalog,
            exact_only_catalog,
            personal_alerts,
        )
        low_conf_cosmetic = bool(
            domain == ProductDomain.COSMETIC
            and structured_extraction is not None
            and structured_extraction.ingredients.confidence == "low"
        )
        if low_conf_cosmetic:
            score, nutri_score, safety_score, score_available = None, None, None, False
            health = HealthResult(
                status=DataStatus.INSUFFICIENT_DATA,
                domain=ProductDomain.COSMETIC,
                personal_alerts=list(personal_alerts),
            )
        else:
            score, nutri_score, safety_score, score_available = _api_score(
                health,
                domain,
                [item.hazard_level for item in flagged],
            )
        missing_score_fields: list[str] = []
        if domain == ProductDomain.FOOD and not score_available:
            missing_score_fields = _missing_food_score_fields(
                normalized_product.nutrients, nutrition_facts
            )
            unavailable_message = (
                "Nutri-Score unavailable: missing required nutrients ("
                + ", ".join(missing_score_fields)
                + ")."
                if missing_score_fields
                else "Nutri-Score unavailable because required nutrition values are missing."
            )
        elif domain == ProductDomain.COSMETIC and not score_available:
            missing_score_fields = ["ingredients"]
            unavailable_message = (
                "Cosmetic safety score unavailable because extracted INCI ingredients have low confidence."
                if low_conf_cosmetic
                else "Cosmetic safety score unavailable because ingredient data is missing."
            )
        else:
            unavailable_message = ""

        legal_metrology, _ = _legal_metrology(
            ocr_text or "",
            product,
            domain,
            timings=timings,
            precomputed_ai_fields=precomputed_ai_fields,
            structured_extraction=structured_extraction,
        )
        effective_compliance = build_effective_compliance(legal_metrology)
        ranked_alternatives, alternatives, alternatives_status, alternatives_reason = _rank_and_map_alternatives(
            db,
            product,
            normalized_product,
            health,
            score,
            catalog,
            exact_only_catalog,
        )

        positive_points: List[str] = []
        negative_points: List[str] = []
        effective_nutri_score = (
            nutri_score or _stored_nutri_grade(product)
            if domain == ProductDomain.FOOD
            else None
        )
        effective_score = score
        score_status: ScoreStatus = "ok" if score_available and effective_score is not None else "insufficient_data"
        score_reason = unavailable_message if score_status == "insufficient_data" else None
        score_factors: list[ScoreFactor] = []
        if score_status == "ok":
            if domain == ProductDomain.FOOD:
                score_factors = _build_food_score_factors(
                    normalized_product.nutrients,
                    health,
                    flagged,
                    source=_off_text(product.off_data, "_safescan_source") or "nutri_score",
                )
            else:
                score_factors = _build_cosmetic_score_factors(health)

        score_confidence = _compute_score_confidence(
            domain=domain,
            score_available=(score_status == "ok"),
            ingredients_list=ingredient_list,
            hits=hits,
            structured_extraction=structured_extraction,
            data_source=_off_text(product.off_data, "_safescan_source"),
            has_vision=vision_input is not None,
        )

        effective_health = health
        if score_available and effective_score is not None and effective_score >= 75:
            positive_points.append("Overall health score is excellent.")
        if effective_nutri_score in ("A", "B"):
            positive_points.append(
                f"Nutri-Score grade {effective_nutri_score} — nutritionally strong."
            )

        high_hazards = [item for item in flagged if item.hazard_level == "high"]
        if high_hazards:
            negative_points.append(
                f"{len(high_hazards)} high-hazard ingredient(s) found: "
                f"{', '.join(item.name for item in high_hazards[:3])}."
            )
        if not score_available and unavailable_message:
            negative_points.append(unavailable_message)
        if legal_metrology.product_expired and legal_metrology.expiry_warning:
            negative_points.append(legal_metrology.expiry_warning)
        negative_points.extend(personal_alerts)
        if score_available and effective_score is not None and effective_score < 25:
            negative_points.append("Very low health score — consider a healthier alternative.")

        positive_points, negative_points = sync_explanation_with_legal_metrology(
            legal_metrology,
            positive_points=positive_points,
            negative_points=negative_points,
            ingredients_count=len(ingredient_list),
        )

        summary = " ".join(
            generate_rule_based_highlights(
                normalized_product,
                effective_health,
                effective_compliance,
                ranked_alternatives,
            )
        )
        if domain == ProductDomain.COSMETIC:
            summary = summary.replace(
                "Insufficient nutrition/ingredient data to compute full health score.",
                "Insufficient INCI ingredient data to compute cosmetic safety score.",
            )
        tier = _rating_tier(effective_score)
        resolved_category = _product_category(product)
        resp_warnings = (
            [legal_metrology.expiry_warning]
            if legal_metrology.product_expired and legal_metrology.expiry_warning
            else []
        )
        resp = ProductAnalysisResponse(
            scan_id=scan_id,
            id=str(product.id),
            barcode=product.barcode,
            name=_product_name(product),
            brand=_product_brand(product),
            category=resolved_category,
            product_type=normalize_product_type(resolved_category),
            score=round(effective_score, 1) if effective_score is not None else None,
            rating_tier=tier,
            rating_label=_rating_label(tier),
            nutri_score=effective_nutri_score,
            safety_score=round(safety_score, 1) if safety_score is not None else None,
            score_status=score_status,
            score_confidence=score_confidence,
            score_reason=score_reason,
            missing_score_fields=missing_score_fields,
            score_factors=score_factors,
            warnings=resp_warnings,
            product_expired=legal_metrology.product_expired,
            expiry_warning=legal_metrology.expiry_warning,
            summary=summary,
            image_url=_product_image_url(product),
            ingredients_text=ingredients_text,
            ingredients_list=ingredient_list,
            flagged_ingredients=flagged,
            positive_points=positive_points,
            negative_points=negative_points,
            legal_metrology=legal_metrology,
            alternatives=alternatives,
            alternatives_status=alternatives_status,
            alternatives_reason=alternatives_reason,
            scanned_at=datetime.now(timezone.utc).isoformat(),
            pack_verified=legal_metrology.compliant,
            nutrition_facts=nutrition_facts,
            quantity=_off_text(product.off_data, "quantity", "product_quantity"),
            categories_tags=_off_list(product.off_data, "categories_tags"),
            labels_tags=_off_list(product.off_data, "labels_tags"),
            nova_group=_off_int(product.off_data, "nova_group"),
            source=_off_text(product.off_data, "_safescan_source"),
            source_urls=_off_list(product.off_data, "_safescan_source_urls"),
        )
        return _apply_structured_extraction_fields(resp, structured_extraction, product)


def _rating_tier(score: Optional[float]) -> Optional[str]:
    if score is None:
        return None
    if score >= 75:
        return "excellent"
    if score >= 50:
        return "good"
    if score >= 25:
        return "mediocre"
    return "poor"


def _rating_label(tier: Optional[str]) -> Optional[str]:
    if tier is None:
        return None
    return {
        "excellent": "Excellent",
        "good": "Good",
        "mediocre": "Mediocre",
        "poor": "Poor / Risky",
    }.get(tier, "Unknown")


def get_alternatives(db: Session, product: Product) -> list[AlternativeProduct]:
    domain = _product_domain(product)
    if domain is None:
        return []
    hazard_records = (
        db.query(HazardIngredient)
        .filter(HazardIngredient.category == domain.value)
        .order_by(HazardIngredient.name)
        .all()
    )
    catalog, exact_only_catalog, _ = _hazard_catalog(hazard_records, domain)
    normalized_product = _normalized_product(product)
    hits = _ingredient_hits(
        normalized_product.ingredients_list,
        catalog,
        exact_only_catalog,
        domain,
    )
    health = _health_result(
        normalized_product,
        catalog,
        exact_only_catalog,
    )
    score, _, _, _ = _api_score(
        health,
        domain,
        [hit.severity.value for hit in hits],
    )
    _, alternatives, _, _ = _rank_and_map_alternatives(
        db,
        product,
        normalized_product,
        health,
        score,
        catalog,
        exact_only_catalog,
    )
    return alternatives
