"""Replaceable boundary around the processing engines and Neon-backed catalog."""
import asyncio
import concurrent.futures
import json
import logging
import math
import re
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any, List, Literal, Optional

from sqlalchemy.orm import Session

from safescan_engines.alternatives.reasoning import (
    build_alternative_reasoning,
    candidate_conflicts_with_user,
    compliance_rank,
    hazard_summary_tuple,
    parse_price_and_unit_price,
)
from safescan_engines.alternatives.recommender import (
    AlternativeRecommendation,
    rank_and_explain_alternatives,
)
from safescan_engines.classifier import (
    detect_product_type,
    infer_sub_category,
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
from safescan_engines.llm_client import GEMINI_PRIMARY_MODEL
from safescan_engines.health.fvl import FvlResolution, resolve_fvl_percent
from safescan_engines.health.nutri_score import (
    calculate_nutri_score,
    score_fvl_percent,
    score_strictly_above,
)
from safescan_engines.nutrition_defaults import apply_category_nutrition_defaults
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
    extract_label_with_vision_async,
    extract_panels_with_vision_async,
    merge_product_extractions,
    merge_vision_extractions,
    parse_ocr_text_with_llm,
    parse_ocr_text_with_llm_async,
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
from app.schemas.alternatives import AlternativesResponse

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
        "unidentified",
        "unidentified label",
        "not identified",
        "null",
    }:
        return product.name.strip()
    return _off_text(
        product.off_data,
        "product_name",
        "product_name_en",
        "name",
        "generic_name",
        "generic_name_en",
    )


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
    add("sugars_g", "sugars_100g", "sugar_100g", "total-sugars_100g", "total_sugars_100g", "sugars_g", "total_sugars_g", "sugars", "sugar")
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
    sugars = facts.get("sugars_g") if facts.get("sugars_g") is not None else facts.get("total_sugars_g")
    fvl = facts.get("fvl_percent") if facts.get("fvl_percent") is not None else facts.get("fruit_veg_legume_percent")
    return NutrientProfile(
        energy_kcal=facts.get("energy_kcal"),
        sugars_g=sugars,
        saturated_fat_g=facts.get("saturated_fat_g"),
        sodium_mg=facts.get("sodium_mg"),
        fiber_g=facts.get("fiber_g"),
        protein_g=facts.get("protein_g"),
        fvl_percent=fvl,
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


def _resolve_food_ingredients_confidence(
    *,
    structured_extraction: Optional[ProductExtractionResult],
    vision: Optional[VisionLabelExtraction],
    ingredients_list: Sequence[str],
    data_source: Optional[str] = None,
) -> tuple[bool, Optional[ConfidenceLevel]]:
    if not ingredients_list:
        return False, None
    if structured_extraction is not None and structured_extraction.ingredients.value:
        return True, (structured_extraction.ingredients.confidence or "medium")
    if vision is not None and vision.ingredients:
        return True, "medium"
    if data_source == "web_search":
        return True, "medium"
    return True, "high"


def _compute_score_confidence(
    *,
    domain: ProductDomain,
    score_available: bool,
    ingredients_list: Sequence[str],
    hits: Sequence[IngredientHit],
    structured_extraction: Optional[ProductExtractionResult] = None,
    data_source: Optional[str] = None,
    has_vision: bool = False,
    fvl_resolution: Optional[FvlResolution] = None,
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
    if fvl_resolution is not None and fvl_resolution.cap_confidence_medium:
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


def _product_legal_web_guard(product: Product) -> tuple[bool, bool, set[str]]:
    """Return (is_name_search, is_pure_web, web_fields) to keep web data out of legal metrology."""
    off_data = _read_off_data(product.off_data)
    is_name_search = bool(off_data.get("_safescan_name_search"))
    web_fields = {str(x) for x in _off_list(product.off_data, "_safescan_web_fields")}
    src = _off_text(product.off_data, "_safescan_source")
    is_pure_web = bool(off_data.get("_safescan_unverified_web")) or (
        src == "web_search" and not off_data.get("_safescan_has_off_base")
    )
    return is_name_search, is_pure_web, web_fields


def _off_verified_metadata_value(product: Product, web_fields: set[str], *keys: str) -> Optional[str]:
    filtered_keys = tuple(k for k in keys if k not in web_fields)
    if not filtered_keys:
        return None
    return _off_metadata_value(product.off_data, *filtered_keys)


def _legal_evidence_text(raw_text: str, product: Product) -> str:
    is_name_search, is_pure_web, web_fields = _product_legal_web_guard(product)
    if (is_name_search or is_pure_web) and not (raw_text or "").strip():
        return ""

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
    metadata_manufacturer = _off_verified_metadata_value(
        product,
        web_fields,
        "manufacturer",
        "manufacturer_name",
        "manufactured_by",
        "manufacturing_company",
        "brand_owner",
    )
    metadata_manufacturer_fallback = _off_verified_metadata_value(
        product,
        web_fields,
        "manufacturing_places",
        "brands",
        "brands_tags",
    )
    manufacturer_address = _off_verified_metadata_value(
        product, web_fields, "manufacturer_address"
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
            _off_verified_metadata_value(product, web_fields, "quantity", "product_quantity")
            if not raw_quantity.found and not extracted.net_quantity_text
            else None,
        ),
        (
            "MRP",
            _off_verified_metadata_value(
                product, web_fields, "mrp", "mrp_display", "max_retail_price"
            )
            if not raw_mrp.found
            else None,
        ),
        ("Manufactured by", manufacturer_declaration),
        (
            "Consumer care",
            _off_verified_metadata_value(product, web_fields, "consumer_care", "consumer_care_details")
            or (off_consumer.group(0) if off_consumer else None)
            if not (
                raw_manufacturer.consumer_care_phone
                or raw_manufacturer.consumer_care_email
            )
            else None,
        ),
        (
            "Country of origin",
            _off_verified_metadata_value(
                product, web_fields, "country_of_origin", "origins"
            )
            if not raw_manufacturer.country_of_origin
            else None,
        ),
        (
            "MFD",
            _off_verified_metadata_value(
                product, web_fields, "manufacturing_date", "manufacture_date"
            )
            if not raw_dates.mfg_date_raw
            else None,
        ),
        (
            "EXP",
            _off_verified_metadata_value(product, web_fields, "expiration_date", "expiry_date")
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
_DEFAULT_SYNC_LLM_PARSER = parse_ocr_text_with_llm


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
    category_hint: Optional[str] = None,
    timings: Optional[dict[str, float]] = None,
    precomputed_ai_fields: Any = AI_UNSET,
    metadata_text: Optional[str] = None,
) -> tuple[bool, list[str]]:
    if precomputed_ai_fields is not AI_UNSET:
        parsed = precomputed_ai_fields
    else:
        effective_text = raw_text.strip() or (metadata_text or "").strip()
        if not effective_text or not settings.has_llm_configured:
            return False, missing_fields

<<<<<<< HEAD
        active_model = GEMINI_PRIMARY_MODEL if settings.has_gemini_configured else "local fallback"
=======
        active_model = settings.GEMINI_PRIMARY_MODEL
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
        logger.info(
            "Calling OCR structuring LLM model=%s text_len=%d",
            active_model,
            len(effective_text),
        )
        ai_start = time.perf_counter()
        if parse_ocr_text_with_openrouter is not _DEFAULT_SYNC_PARSER:
            parsed = parse_ocr_text_with_openrouter(
                effective_text,
                existing_fields=legal_values,
<<<<<<< HEAD
                gemini_api_key=settings.GEMINI_API_KEY,
=======
                api_key=settings.GEMINI_API_KEY,
                model=settings.GEMINI_PRIMARY_MODEL,
                base_url=settings.GEMINI_BASE_URL,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
            )
        else:
            parsed = parse_ocr_text_with_llm(
                effective_text,
                existing_fields=legal_values,
                category_hint=category_hint,
                gemini_api_key=settings.GEMINI_API_KEY,
<<<<<<< HEAD
=======
                gemini_base_url=settings.GEMINI_BASE_URL,
                gemini_primary_model=settings.GEMINI_PRIMARY_MODEL,
                gemini_fallback_model=settings.GEMINI_FALLBACK_MODEL,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
                primary_timeout=settings.LLM_PRIMARY_TIMEOUT_SECONDS,
                fallback_timeout=settings.LLM_FALLBACK_TIMEOUT_SECONDS,
                max_retries=settings.LLM_MAX_RETRIES,
                backoff_base_seconds=settings.LLM_BACKOFF_BASE_SECONDS,
            )
        if timings is not None:
            timings["ai_ms"] = round(
                timings.get("ai_ms", 0.0) + (time.perf_counter() - ai_start) * 1000, 1
            )
    if parsed is None:
        logger.warning("LLM OCR structuring returned None; using Stage 2 regex output")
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
    logger.info("Gemini structured legal fields=%s", returned_non_null)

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
    is_name_search, is_pure_web, web_fields = _product_legal_web_guard(product)
    evidence_text = _legal_evidence_text(raw_text, product)
    result = evaluate_legal_metrology(
        evidence_text,
        domain=domain,
        product_name=None if (is_name_search and not (raw_text or "").strip()) else _product_name(product),
        extraction=structured_extraction,
    )
    manufacturer_name, manufacturer_address = _manufacturer_fields(evidence_text)
    manufacturer = parse_manufacturer_and_contact(evidence_text)
    metadata_manufacturer = _off_verified_metadata_value(
        product,
        web_fields,
        "manufacturer",
        "manufacturer_name",
        "manufactured_by",
        "manufacturing_company",
        "brand_owner",
    )
    metadata_manufacturer_fallback = _off_verified_metadata_value(
        product,
        web_fields,
        "manufacturing_places",
        "brands",
        "brands_tags",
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
        or (product.brand if not is_pure_web and not is_name_search and "brands" not in web_fields else None)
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
    if (is_name_search or is_pure_web) and not (raw_text or "").strip():
        off_candidates = {}
    else:
        off_candidates = {
            "mrp": _off_verified_metadata_value(
                product, web_fields, "mrp", "mrp_display", "max_retail_price"
            ),
            "net_quantity": _off_verified_metadata_value(
                product, web_fields, "quantity", "product_quantity"
            ),
            "manufacture_date": _off_verified_metadata_value(
                product, web_fields, "manufacturing_date", "manufacture_date"
            ),
            "expiry_date": _off_verified_metadata_value(
                product, web_fields, "expiration_date", "expiry_date"
            ),
            "batch_number": _off_verified_metadata_value(
                product, web_fields, "batch_number", "lot_number"
            ),
            "manufacturer_name": _off_verified_metadata_value(
                product,
                web_fields,
                "manufacturer",
                "manufactured_by",
                "manufacturing_company",
                "brand_owner",
                "manufacturing_places",
                "brands",
                "brands_tags",
            )
            or (None if "brands" in web_fields else product.brand),
            "manufacturer_address": None if "manufacturer_address" in web_fields else off_manufacturer_address,
            "country_of_origin": None if ("country_of_origin" in web_fields or "origins" in web_fields) else off_country,
            "consumer_care_details": (
                None
                if ("consumer_care" in web_fields or "consumer_care_details" in web_fields)
                else (off_consumer_care or (off_consumer_match.group(0) if off_consumer_match else None))
            ),
            "fssai_license_number": _off_verified_metadata_value(
                product, web_fields, "fssai_license_number"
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
    if (is_name_search or is_pure_web) and not (raw_text or "").strip():
        legal_values = {k: None for k in legal_values}
        verified_fields = []
        off_verified_fields = {}
        for k in list(display_fields.keys()):
            label = display_fields[k]
            field_statuses[label] = "missing"
        for idx, chk in enumerate(checks):
            checks[idx] = chk.model_copy(
                update={
                    "status": "insufficient_data",
                    "check_status": "insufficient_data",
                    "extracted_value": None,
                    "source": "web_search" if is_pure_web else None,
                    "reason": "Label declarations (MRP, dates, batch number, manufacturer details) are only verifiable from a photo of the pack.",
                }
            )
        filtered_missing = list(display_fields.keys())
        notes = [
            "Label declarations (MRP, dates, batch number, manufacturer details) are only verifiable from a photo of the pack."
        ]
    elif is_pure_web or web_fields:
        for wf in web_fields:
            if wf in legal_values and wf in ("mrp", "manufacturer_name", "manufacturer_address", "manufacture_date", "expiry_date", "batch_number", "country_of_origin", "consumer_care_details", "fssai_license_number"):
                legal_values[wf] = None
        if "listed_price" in web_fields or is_pure_web:
            legal_values["mrp"] = legal_values["mrp"] if (raw_text or "").strip() and parse_mrp(raw_text).found else None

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
        "is_name_search": is_name_search,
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
    is_name_search = ctx["is_name_search"]

    metadata_text = None
    if not raw_text.strip() and not is_name_search and filtered_missing:
        fallback_raw = (
            (structured_extraction.raw_ocr_text if structured_extraction else None)
            or _off_text(product.off_data, "_safescan_raw_text")
        )
        if fallback_raw and fallback_raw.strip():
            metadata_text = fallback_raw.strip()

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
        category_hint=domain.value,
        timings=timings,
        precomputed_ai_fields=precomputed_ai_fields,
        metadata_text=metadata_text,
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
                if not raw_text.strip()
                and structured_extraction is None
                and not ctx.get("is_name_search")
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


def _run_coro_sync(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result(timeout=5.0)


def _evaluate_candidate_compliance_status(
    raw_off_data: object,
    domain: ProductDomain,
    product_name: Optional[str],
) -> LegalMetrologyOverallStatus:
    data = _read_off_data(raw_off_data)
    text_parts = [
        str(data.get(k)).strip()
        for k in (
            "raw_ocr_text",
            "packaging_text",
            "mrp",
            "quantity",
            "product_quantity",
            "manufacturer",
            "manufacturer_address",
            "consumer_care",
            "consumer_care_details",
            "origins",
        )
        if isinstance(data.get(k), str) and str(data.get(k)).strip()
    ]
    if not text_parts:
        return "insufficient_data"
    eval_res = evaluate_legal_metrology(
        "\n".join(text_parts),
        domain=domain,
        product_name=product_name,
    )
    if eval_res.overall_status == ComplianceStatus.PASS:
        return "compliant"
    if eval_res.overall_status == ComplianceStatus.FAIL:
        return "non_compliant"
    return "insufficient_data"


def _candidate_from_search_dict(raw: Mapping[str, object], domain: ProductDomain) -> Product:
    code = str(raw.get("code") or "").strip() or None
    name = str(raw.get("product_name") or raw.get("product_name_en") or "").strip() or "Unknown Product"
    brand = str(raw.get("brands") or raw.get("brand") or "").strip() or None
    ing = str(raw.get("ingredients_text") or raw.get("ingredients_text_en") or "").strip() or None
    img = str(raw.get("image_url") or raw.get("image_front_url") or "").strip() or None
    nutri = str(raw.get("nutriscore_grade") or "").strip().upper() or None
    return Product(
        id=None,
        barcode=code,
        name=name,
        brand=brand,
        category=domain.value,
        ingredients_text=ing,
        image_url=img,
        nutri_score=nutri if domain == ProductDomain.FOOD else None,
        off_data=json.dumps(dict(raw)),
    )


def _source_label(raw_off_data: object, *, is_local: bool) -> str:
    src = _off_text(raw_off_data, "_safescan_source")
    if src == "off":
        return "open_food_facts"
    if src == "obf":
        return "open_beauty_facts"
    if src == "opf":
        return "open_products_facts"
    if src:
        return src
    return "local_db" if is_local else "open_food_facts"


def _rank_and_map_alternatives(
    db: Optional[Session],
    product: Optional[Product],
    target: NormalizedProduct,
    target_health: HealthResult,
    target_score: Optional[float],
    catalog: Sequence[HazardEntry],
    exact_only_catalog: Sequence[HazardEntry],
    *,
    target_sub_category: Optional[str] = None,
    target_compliance_status: Optional[LegalMetrologyOverallStatus] = None,
    target_hits: Sequence[IngredientHit] = (),
    target_mrp: Optional[str] = None,
    target_quantity: Optional[str] = None,
    target_category_tags: Sequence[str] = (),
    user_allergies: Sequence[str] = (),
    user_dietary_preferences: Sequence[str] = (),
    user_ingredient_preferences: Sequence[str] = (),
    max_results: int = 3,
    allow_live_off_search: bool = True,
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
            "The scanned product has no safety/health score; cannot rank better alternatives.",
        )

    effective_sub = target_sub_category or infer_sub_category(
        categories_tags=target_category_tags,
        product_name=target.name,
        category=target.category,
    )
    if not effective_sub:
        return (
            [],
            [],
            "insufficient_data",
            "Product sub-category is unknown; cannot match same-category alternatives.",
        )

    if db is None:
        return (
            [],
            [],
            "insufficient_data",
            "Catalog database unavailable for alternatives lookup.",
        )

    target_domain = target.domain
    query = db.query(Product).filter(Product.category == target_domain.value)
    if product is not None and product.id is not None:
        query = query.filter(Product.id != product.id)
    local_rows = query.all()

    local_entries: list[tuple[Product, bool]] = [(row, True) for row in local_rows]

    # Collect target attributes for comparison
    target_hazard_weight, target_high, _, _ = hazard_summary_tuple(target_hits)
    _, target_price_per_unit, target_price_unit = parse_price_and_unit_price(
        target_mrp, target_quantity
    )
    target_nutri_grade = (
        target_health.nutri_grade.value if target_health.nutri_grade is not None else None
    )
    min_margin = float(settings.ALTERNATIVES_MIN_SCORE_MARGIN)

    seen_barcodes: set[str] = set()
    if target.barcode:
        seen_barcodes.add(target.barcode)

    scored_subcat_candidates = 0
    excluded_margin = 0
    excluded_other = 0
    evaluated: list[tuple[tuple, AlternativeRecommendation, AlternativeProduct]] = []

    def _evaluate_pool(pool: list[tuple[Product, bool]]) -> None:
        nonlocal scored_subcat_candidates, excluded_margin, excluded_other
        for row, is_local in pool:
            if row.barcode and row.barcode in seen_barcodes:
                continue
            cand_tags = _off_list(row.off_data, "categories_tags")
            cand_name = _product_name(row)
            cand_brand = _product_brand(row)
            if (
                cand_name
                and target.name
                and cand_name.strip().casefold() == target.name.strip().casefold()
                and (cand_brand or "").strip().casefold() == (target.brand or "").strip().casefold()
            ):
                continue

            cand_sub = infer_sub_category(
                sub_category=_off_text(row.off_data, "sub_category"),
                categories_tags=cand_tags,
                product_name=cand_name,
                category=_product_category(row),
            )
            if cand_sub != effective_sub:
                continue

            if row.barcode:
                seen_barcodes.add(row.barcode)

            cand_norm = _normalized_product(row)
            cand_ing_raw = row.ingredients_text or _off_text(
                row.off_data, "ingredients_text", "ingredients_text_en"
            ) or ""
            cand_ing_list = cand_norm.ingredients_list or split_ingredients(cand_ing_raw)
            cand_labels_tags = _off_list(row.off_data, "labels_tags")
            cand_allergens_tags = _off_list(row.off_data, "allergens_tags")
            cand_src = _off_text(row.off_data, "_safescan_source")
            cand_ing_conf = (
                _off_text(row.off_data, "ingredients_confidence", "_safescan_ingredients_confidence")
                or ("medium" if cand_src == "web_search" else ("high" if cand_ing_list else "low"))
            )

            # Profile conflict exclusions (allergies, dietary, ingredient_preferences)
            profile_conflicts = candidate_conflicts_with_user(
                candidate_name=cand_name,
                ingredients_list=cand_ing_list,
                ingredients_raw=cand_ing_raw,
                labels_tags=cand_labels_tags,
                allergens_tags=cand_allergens_tags,
                ingredients_confidence=cand_ing_conf,
                veg_non_veg_mark=_off_text(row.off_data, "veg_non_veg_mark"),
                nutrients=cand_norm.nutrients,
                allergies=user_allergies,
                dietary_preferences=user_dietary_preferences,
                ingredient_preferences=user_ingredient_preferences,
            )
            if profile_conflicts:
                excluded_other += 1
                continue

            cand_hits = _ingredient_hits(
                cand_ing_list,
                catalog,
                exact_only_catalog,
                target_domain,
            )

            # Resolve FVL deterministically on candidate foods too
            cand_fvl_derived = False
            if target_domain == ProductDomain.FOOD:
                printed_cand_fvl = (
                    cand_norm.nutrients.fvl_percent
                    if cand_norm.nutrients is not None
                    else None
                )
                cand_fvl_res = resolve_fvl_percent(
                    printed_cand_fvl,
                    ingredients_list=cand_ing_list,
                    ingredients_raw=cand_ing_raw,
                    ingredients_confidence=cand_ing_conf,
                    ingredients_read=bool(cand_ing_list),
                )
                if cand_fvl_res.fvl_percent is not None and cand_norm.nutrients is not None:
                    cand_norm = cand_norm.model_copy(
                        update={
                            "nutrients": cand_norm.nutrients.model_copy(
                                update={"fvl_percent": cand_fvl_res.fvl_percent}
                            )
                        }
                    )
                    cand_fvl_derived = cand_fvl_res.mode != "printed"

            cand_health = _health_result(cand_norm, catalog, exact_only_catalog)
            cand_score, cand_grade, _, cand_ok = _api_score(
                cand_health,
                target_domain,
                [h.severity.value for h in cand_hits],
            )
            if not cand_ok or cand_score is None:
                continue

            scored_subcat_candidates += 1
            if cand_score < target_score + min_margin:
                excluded_margin += 1
                continue

            # Hazard check: never worse in high count or weighted hazard severity
            cand_hazard_weight, cand_high, _, _ = hazard_summary_tuple(cand_hits)
            if cand_high > target_high or cand_hazard_weight > target_hazard_weight:
                excluded_other += 1
                continue

            # Compliance check: never non_compliant when target is not non_compliant
            cand_comp = _evaluate_candidate_compliance_status(
                row.off_data, target_domain, cand_name
            )
            if compliance_rank(cand_comp) == 0 and compliance_rank(target_compliance_status) > 0:
                excluded_other += 1
                continue

            cand_mrp = _off_label_value(
                row.off_data,
                "mrp",
                "mrp_display",
                "max_retail_price",
                "price",
            )
            cand_qty = _off_label_value(
                row.off_data,
                "quantity",
                "product_quantity",
            )
            _, cand_price_per_unit, cand_price_unit = parse_price_and_unit_price(
                cand_mrp, cand_qty
            )
            cand_flagged = _map_hazard_hits(cand_hits, {}) if False else None
            _ = cand_flagged
            highlight, why_better, trade_offs, unverified = build_alternative_reasoning(
                domain=target_domain,
                target_score=target_score,
                candidate_score=cand_score,
                target_nutri_grade=target_nutri_grade,
                candidate_nutri_grade=cand_grade,
                target_nutrients=target.nutrients,
                candidate_nutrients=cand_norm.nutrients,
                target_hits=target_hits,
                candidate_hits=cand_hits,
                target_compliance_status=target_compliance_status,
                candidate_compliance_status=cand_comp,
                target_mrp=target_mrp,
                target_quantity=target_quantity,
                candidate_mrp=cand_mrp,
                candidate_quantity=cand_qty,
                candidate_price_per_unit=cand_price_per_unit,
                candidate_price_unit=cand_price_unit,
                target_price_per_unit=target_price_per_unit,
                target_price_unit=target_price_unit,
                candidate_has_ingredients=bool(cand_ing_list),
                candidate_fvl_derived=cand_fvl_derived,
            )

            alt_id = str(row.id) if row.id is not None else (row.barcode or cand_name or "alt")
            alt_obj = AlternativeProduct(
                id=alt_id,
                name=cand_name or "",
                brand=cand_brand or "",
                category=_product_category(row) or target_domain.value,
                sub_category=cand_sub,
                score=round(cand_score, 1),
                safety_score=round(cand_score, 1) if target_domain == ProductDomain.COSMETIC else None,
                rating_tier=_rating_tier(cand_score),
                compliance_status=cand_comp,
                highlight_reason=highlight,
                why_better=why_better,
                trade_offs=trade_offs,
                unverified_fields=unverified,
                mrp=cand_mrp,
                net_quantity=cand_qty,
                price_per_unit=cand_price_per_unit,
                price_unit=cand_price_unit,
                image_url=_product_image_url(row),
                data_source=_source_label(row.off_data, is_local=is_local),
            )
            rec = AlternativeRecommendation(
                product=cand_norm,
                health=cand_health,
                why_reasons=why_better,
            )
            raw_tie = (
                cand_health.nutri_raw_score
                if target_domain == ProductDomain.FOOD and cand_health.nutri_raw_score is not None
                else 0
            )
            rank_key = (
                -compliance_rank(cand_comp),
                cand_hazard_weight,
                -round(cand_score, 2),
                raw_tie,
                cand_price_per_unit if cand_price_per_unit is not None else 1e9,
                cand_name or "",
            )
            evaluated.append((rank_key, rec, alt_obj))

    _evaluate_pool(local_entries)

    result_cap = max(1, min(int(max_results), 10))
    # Tier 1 search fallback via existing OFF/OBF/OPF client when local DB gave fewer than needed
    # (skipped for name_search / web_search analyze flows to avoid redundant slow live catalog scans).
    if allow_live_off_search and len(evaluated) < result_cap:
        from app.services.off_client import search_products_by_category

        try:
            live_dicts = _run_coro_sync(
                search_products_by_category(
                    target_domain.value,
                    sub_category=effective_sub,
                    category_tags=target_category_tags,
                    limit=settings.ALTERNATIVES_OFF_SEARCH_LIMIT,
                )
            )
        except Exception:
            live_dicts = []
        if live_dicts:
            live_pool = [
                (_candidate_from_search_dict(raw_item, target_domain), False)
                for raw_item in live_dicts
            ]
            _evaluate_pool(live_pool)

    evaluated.sort(key=lambda item: item[0])
    top = evaluated[:result_cap]
    selected_recommendations = [item[1] for item in top]
    alternatives = [item[2] for item in top]

    if not alternatives:
        if scored_subcat_candidates == 0:
            reason = f"No scored products found in sub-category '{effective_sub}'."
        elif excluded_other > 0 and excluded_margin == 0:
            reason = (
                f"All scored candidates in sub-category '{effective_sub}' conflicted with "
                "your profile preferences or hazard/compliance requirements."
            )
        else:
            reason = (
                f"No eligible alternatives in sub-category '{effective_sub}' scored at least "
                f"{min_margin:g} points higher than this product."
            )
        return [], [], "none_found", reason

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


def _as_str_list(val: Any) -> list[str]:
    if not isinstance(val, (list, tuple)):
        return []
    return [str(x).strip() for x in val if x is not None and str(x).strip()]


def _apply_structured_extraction_fields(
    response: ProductAnalysisResponse,
    structured: Optional[ProductExtractionResult],
    product: Optional[Product] = None,
    precomputed_ai_fields: Any = None,
) -> ProductAnalysisResponse:
    """Attach domain-isolated Food/Cosmetics schema fields, conflicts, and provenance to response."""
    effective_structured = structured or getattr(precomputed_ai_fields, "_structured_extraction", None)
    off_data: dict[str, Any] = _read_off_data(product.off_data) if product is not None else {}

    is_cosmetic = (
        response.category == "cosmetic"
        or response.product_type == "cosmetics"
        or (effective_structured is not None and effective_structured.category.value == "cosmetic")
    )

    field_sources = dict(response.field_sources or {})
    if effective_structured is not None:
        field_sources = {**effective_structured.field_sources, **field_sources}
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
        if not is_cosmetic and not field_sources.get("nutrition_per_100g") and response.nutrition_facts:
            field_sources["nutrition_per_100g"] = off_source
        for check in response.legal_metrology.checks:
            if check.field and check.extracted_value and check.field not in field_sources:
                if check.source:
                    field_sources[check.field] = check.source

    field_confidences: dict[str, ConfidenceLevel] = dict(response.field_confidences or {})
    if effective_structured is not None:
        for attr_name in (
            "product_name",
            "brand",
            "category",
            "sub_category",
            "variant",
            "ingredients",
            "nutrition_per_100g",
            "nutrition_per_serving",
            "serving_size",
            "allergens",
            "net_quantity",
            "barcode",
            "veg_non_veg_mark",
            "active_ingredients",
            "fragrance_and_allergens",
            "skin_or_hair_type",
            "spf_or_pa_rating",
            "pao_months",
            "directions_for_use",
        ):
            ef = getattr(effective_structured, attr_name, None)
            if ef is not None and ef.value is not None and ef.confidence in {"high", "medium", "low"}:
                field_confidences.setdefault(attr_name, ef.confidence)

    notes_list = _as_str_list(
        effective_structured.extraction_notes
        if effective_structured is not None
        else off_data.get("_safescan_extraction_notes")
    )
    merged_assumptions = (
        []
        if is_cosmetic
        else list(
            dict.fromkeys(
                [
                    *(response.score_assumptions or []),
                    *(
                        _as_str_list(effective_structured.score_assumptions)
                        if effective_structured is not None
                        else []
                    ),
                    *_as_str_list(off_data.get("_safescan_score_assumptions")),
                ]
            )
        )
    )
    legal = response.legal_metrology
    legal_updates: dict[str, Any] = {}
    shelf_life_val = (
        effective_structured.shelf_life.value
        if effective_structured is not None and effective_structured.shelf_life.value
        else legal.shelf_life
    )
    unit_sale_val = (
        effective_structured.unit_sale_price.value
        if effective_structured is not None and effective_structured.unit_sale_price.value
        else legal.unit_sale_price
    )
    if shelf_life_val:
        legal_updates["shelf_life"] = shelf_life_val
    if unit_sale_val:
        legal_updates["unit_sale_price"] = unit_sale_val

    resolved_top_name = (
        response.name
        or response.product_name
        or (effective_structured.product_name.value if effective_structured else None)
        or _off_text(product.off_data if product is not None else None, "product_name", "product_name_en", "name")
    )
    resolved_top_brand = (
        response.brand
        or (effective_structured.brand.value if effective_structured else None)
        or _off_text(product.off_data if product is not None else None, "brands", "brand")
    )
    resolved_top_category = response.category or (
        to_internal_category(effective_structured.category.value)
        if effective_structured is not None and effective_structured.category.value
        else None
    )
    resolved_top_type = response.product_type or normalize_product_type(
        resolved_top_category
        or (effective_structured.category.value if effective_structured is not None else None)
    )
    resolved_ings = list(response.ingredients_list or response.ingredients or [])
    if not resolved_ings and effective_structured is not None and effective_structured.ingredients.value:
        resolved_ings = [str(item).strip() for item in effective_structured.ingredients.value if str(item).strip()]
    if not resolved_ings and response.ingredients_text:
        resolved_ings = split_ingredients(response.ingredients_text)
    resolved_ingredients_raw = (
        (effective_structured.ingredients_raw if effective_structured is not None else None)
        or _off_text(product.off_data if product is not None else None, "_safescan_ingredients_raw")
        or response.ingredients_raw
        or response.ingredients_text
        or (", ".join(resolved_ings) if resolved_ings else None)
    )

    base_updates: dict[str, Any] = {
        "name": resolved_top_name,
        "product_name": resolved_top_name,
        "brand": resolved_top_brand,
        "category": resolved_top_category,
        "product_type": resolved_top_type,
        "ingredients_list": resolved_ings,
        "ingredients": resolved_ings,
        "ingredients_raw": resolved_ingredients_raw,
        "ingredients_text": response.ingredients_text or (", ".join(resolved_ings) if resolved_ings else None),
        "barcode": response.barcode or (effective_structured.barcode.value if effective_structured else None),
        "sub_category": (
            (effective_structured.sub_category.value if effective_structured else None)
            or response.sub_category
        ),
        "variant": effective_structured.variant.value if effective_structured else response.variant,
        "claims": list(effective_structured.claims.value or []) if effective_structured else response.claims,
        "warnings": list(
            dict.fromkeys(
                [
                    *(response.warnings or []),
                    *(effective_structured.warnings.value or [] if effective_structured else []),
                ]
            )
        ),
        "extraction": effective_structured or response.extraction,
        "extraction_conflicts": (
            list(effective_structured.conflicts)
            if effective_structured is not None
            else response.extraction_conflicts
        ),
        "extraction_notes": notes_list,
        "score_assumptions": merged_assumptions,
        "field_sources": field_sources,
        "field_confidences": field_confidences,
    }

    if is_cosmetic:
        cosm_comp = (
            dict(effective_structured.cosmetic_compliance)
            if effective_structured is not None and isinstance(effective_structured.cosmetic_compliance, Mapping)
            else (
                dict(off_data["_safescan_cosmetic_compliance"])
                if isinstance(off_data.get("_safescan_cosmetic_compliance"), Mapping)
                else None
            )
        )
        cdsco_lic = (
            (effective_structured.cdsco_license_number.value if effective_structured else None)
            or (cosm_comp or {}).get("cdsco_license")
            or legal.cdsco_license_number
            or off_data.get("_safescan_cdsco_license")
        )
        pao_val = (
            (effective_structured.pao_months.value if effective_structured else None)
            or (cosm_comp or {}).get("pao_months")
            or legal.pao_months
            or off_data.get("_safescan_pao_months")
        )
        directions_val = (
            (effective_structured.directions_for_use.value if effective_structured else None)
            or (cosm_comp or {}).get("directions_for_use")
            or legal.directions_for_use
            or off_data.get("_safescan_directions_for_use")
        )
        importer_val = (
            (effective_structured.importer_name.value if effective_structured else None)
            or (cosm_comp or {}).get("importer_name")
            or legal.importer_name
        )
        active_ings = _as_str_list(
            effective_structured.active_ingredients.value
            if effective_structured is not None and effective_structured.active_ingredients.value
            else off_data.get("_safescan_active_ingredients")
        )
        frag_allergens = _as_str_list(
            effective_structured.fragrance_and_allergens.value
            if effective_structured is not None and effective_structured.fragrance_and_allergens.value
            else off_data.get("_safescan_fragrance_and_allergens")
        )
        skin_hair = (
            (effective_structured.skin_or_hair_type.value if effective_structured else None)
            or off_data.get("_safescan_skin_or_hair_type")
        )
        spf_pa = (
            (effective_structured.spf_or_pa_rating.value if effective_structured else None)
            or off_data.get("_safescan_spf_or_pa_rating")
        )
        cosm_warnings = list(
            dict.fromkeys(
                [
                    *_as_str_list((cosm_comp or {}).get("warnings_and_precautions")),
                    *_as_str_list(off_data.get("_safescan_warnings_and_precautions")),
                    *(
                        _as_str_list(effective_structured.warnings.value)
                        if effective_structured is not None
                        else []
                    ),
                ]
            )
        )
        legal_updates.update(
            {
                "fssai_license_number": None,
                "veg_non_veg_mark": None,
                "storage_instructions": None,
                **({"cdsco_license_number": cdsco_lic} if cdsco_lic else {}),
                **({"pao_months": pao_val} if pao_val else {}),
                **({"directions_for_use": directions_val} if directions_val else {}),
                **({"importer_name": importer_val} if importer_val else {}),
            }
        )
        base_updates.update(
            {
                "nutrition_facts": {},
                "nutrition_per_100g": None,
                "nutri_score": None,
                "nutrition_per_serving": {},
                "serving_size": None,
                "fssai_license": None,
                "veg_non_veg_mark": None,
                "allergens": [],
                "food_compliance": None,
                "cdsco_license": cdsco_lic,
                "active_ingredients": active_ings,
                "fragrance_and_allergens": frag_allergens,
                "skin_or_hair_type": skin_hair,
                "spf_or_pa_rating": spf_pa,
                "pao_months": pao_val,
                "directions_for_use": directions_val,
                "warnings_and_precautions": cosm_warnings,
                "cosmetic_compliance": cosm_comp,
            }
        )
    else:
        food_comp = (
            dict(effective_structured.food_compliance)
            if effective_structured is not None and isinstance(effective_structured.food_compliance, Mapping)
            else (
                dict(off_data["_safescan_food_compliance"])
                if isinstance(off_data.get("_safescan_food_compliance"), Mapping)
                else None
            )
        )
        fssai_val = (
            (effective_structured.fssai_license_number.value if effective_structured else None)
            or (food_comp or {}).get("fssai_license")
            or legal.fssai_license_number
            or off_data.get("_safescan_fssai_license")
        )
        veg_val = (
            (effective_structured.veg_non_veg_mark.value if effective_structured else None)
            or (food_comp or {}).get("veg_non_veg_mark")
            or legal.veg_non_veg_mark
            or off_data.get("veg_non_veg_mark")
        )
        storage_val = (
            (effective_structured.storage_instructions.value if effective_structured else None)
            or (food_comp or {}).get("storage_instructions")
            or legal.storage_instructions
        )
        allergens_val = list(
            dict.fromkeys(
                [
                    *_as_str_list(
                        effective_structured.allergens.value if effective_structured else []
                    ),
                    *_as_str_list(off_data.get("_safescan_allergens")),
                    *[
                        str(tag).split(":", 1)[-1].replace("-", " ").strip()
                        for tag in _as_str_list(off_data.get("allergens_tags"))
                    ],
                ]
            )
        )
        nutr_per_100g = dict(response.nutrition_facts) if response.nutrition_facts else (
            dict(effective_structured.nutrition_per_100g.value)
            if effective_structured is not None and effective_structured.nutrition_per_100g.value
            else None
        )
        if storage_val:
            legal_updates["storage_instructions"] = storage_val
        if fssai_val and not legal.fssai_license_number:
            legal_updates["fssai_license_number"] = fssai_val
        if veg_val and not legal.veg_non_veg_mark:
            legal_updates["veg_non_veg_mark"] = veg_val

        base_updates.update(
            {
                "allergens": allergens_val,
                "nutrition_per_100g": nutr_per_100g,
                "nutrition_per_serving": (
                    dict(effective_structured.nutrition_per_serving.value or {})
                    if effective_structured is not None
                    else response.nutrition_per_serving
                ),
                "serving_size": (
                    effective_structured.serving_size.value
                    if effective_structured is not None
                    else response.serving_size
                ),
                "veg_non_veg_mark": veg_val,
                "fssai_license": fssai_val,
                "food_compliance": food_comp,
                "cdsco_license": None,
                "active_ingredients": [],
                "fragrance_and_allergens": [],
                "skin_or_hair_type": None,
                "spf_or_pa_rating": None,
                "pao_months": None,
                "directions_for_use": None,
                "warnings_and_precautions": [],
                "cosmetic_compliance": None,
            }
        )

    if legal_updates:
        base_updates["legal_metrology"] = legal.model_copy(update=legal_updates)

    return response.model_copy(update=base_updates)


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
        user_allergies: Optional[List[str]] = None,
        user_dietary_preferences: Optional[List[str]] = None,
        user_ingredient_preferences: Optional[List[str]] = None,
    ) -> ProductAnalysisResponse:
        if structured_extraction is None and precomputed_ai_fields is not AI_UNSET:
            structured_extraction = getattr(
                precomputed_ai_fields, "_structured_extraction", None
            )
        text = ocr_text or ""
        evidence_text = _legal_evidence_text(text, product) if product else text
        legal_values, extracted_ingredients = _extract_unidentified_legal_values(
            evidence_text
        )
        vision = (
            product_extraction_to_vision_extraction(structured_extraction)
            if structured_extraction is not None
            else (
                precomputed_ai_fields
                if isinstance(precomputed_ai_fields, VisionLabelExtraction)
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
            category_hint=(category_hint or effective_category),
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
        catalog: Sequence[HazardEntry] = ()
        exact_only_catalog: Sequence[HazardEntry] = ()
        cosmetic_health: Optional[HealthResult] = None
        cosmetic_safety_score: Optional[float] = None
        low_conf_cosmetic_ingredients = bool(
            effective_category == "cosmetic"
            and structured_extraction is not None
            and structured_extraction.ingredients.confidence == "low"
        )
        personal_alerts: list[str] = []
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
                personal_alerts = _personal_alerts(
                    ingredients_list,
                    hits,
                    [*catalog, *exact_only_catalog],
                    user_allergies,
                    user_ingredient_preferences,
                )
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
        score_assumptions: list[str] = []
        missing_score_fields: list[str] = []
        score_reason: Optional[str] = None
        score_confidence: Optional[ConfidenceLevel] = None
        food_health: Optional[HealthResult] = None
        food_profile: Optional[NutrientProfile] = None
        fvl_resolution: Optional[FvlResolution] = None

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
                printed_fvl_u = merged_nutrition.get("fvl_percent")
                is_web_sourced_u = bool(
                    (product is not None and _off_text(product.off_data, "_safescan_source") in {"web_search", "web_llm"})
                    or (product is not None and bool(_read_off_data(product.off_data).get("_safescan_web_enriched")))
                    or (
                        structured_extraction is not None
                        and (
                            structured_extraction.nutrition_per_100g.source == "web_search"
                            or structured_extraction.ingredients.source == "web_search"
                            or any("indian product lookup" in note.casefold() for note in structured_extraction.extraction_notes)
                        )
                    )
                )
                defaults_payload_u: dict[str, Any] = {
                    "product_type": "food",
                    "product_name": (
                        (structured_extraction.product_name.value if structured_extraction else None)
                        or (vision.product_name if vision else None)
                        or (_product_name(product) if product else None)
                    ),
                    "brand": (
                        (structured_extraction.brand.value if structured_extraction else None)
                        or (vision.brand if vision else None)
                        or (_product_brand(product) if product else None)
                    ),
                    "category": (
                        (structured_extraction.sub_category.value if structured_extraction else None)
                        or (_off_text(product.off_data, "sub_category") if product is not None else None)
                        or effective_category
                    ),
                    "categories_tags": (_off_list(product.off_data, "categories_tags") if product is not None else []),
                    "ingredients": ingredients_list,
                    "ingredients_raw": ingredients_text,
                    "nutrition_per_100g": dict(merged_nutrition),
                    "score_assumptions": list(
                        dict.fromkeys(
                            [
                                *(structured_extraction.score_assumptions if structured_extraction else []),
                                *(_off_list(product.off_data, "_safescan_score_assumptions") if product is not None else []),
                            ]
                        )
                    ),
                }
                defaults_res_u = apply_category_nutrition_defaults(
                    defaults_payload_u,
                    is_web_sourced=is_web_sourced_u,
                )
                if isinstance(defaults_payload_u.get("nutrition_per_100g"), Mapping):
                    merged_nutrition = dict(defaults_payload_u["nutrition_per_100g"])
                for assumption_note in defaults_payload_u.get("score_assumptions") or []:
                    if assumption_note not in score_assumptions:
                        score_assumptions.append(assumption_note)

                ing_read, ing_conf = _resolve_food_ingredients_confidence(
                    structured_extraction=structured_extraction,
                    vision=vision,
                    ingredients_list=ingredients_list,
                    data_source=(
                        _off_text(product.off_data, "_safescan_source")
                        if product is not None
                        else None
                    ),
                )
                fvl_resolution = resolve_fvl_percent(
                    printed_fvl_u,
                    ingredients_list=ingredients_list,
                    ingredients_raw=ingredients_text,
                    ingredients_confidence=ing_conf,
                    ingredients_read=ing_read,
                )
                profile_facts = dict(merged_nutrition)
                if fvl_resolution.fvl_percent is not None:
                    profile_facts["fvl_percent"] = fvl_resolution.fvl_percent
                elif fvl_resolution.mode == "unavailable" and (
                    defaults_res_u.non_fvl_plain_category or is_web_sourced_u
                ):
                    profile_facts["fvl_percent"] = 0.0
                    fvl_plain_note = "Assumed fruit/veg/legume = 0% (not declared)"
                    if fvl_plain_note not in score_assumptions:
                        score_assumptions.append(fvl_plain_note)
                if fvl_resolution.mode != "printed":
                    merged_nutrition.pop("fvl_percent", None)
                food_profile = _nutrient_profile_from_facts(profile_facts)
                missing_score_fields = _missing_food_score_fields(
                    food_profile, profile_facts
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
                                "vision"
                                if vision_nutrition
                                else "open_food_facts"
                            ),
                        )
                        if fvl_resolution.factor is not None:
                            score_factors.append(fvl_resolution.factor)
                        if fvl_resolution.assumption:
                            score_assumptions.append(fvl_resolution.assumption)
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
                fvl_resolution=fvl_resolution,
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
        negative_points.extend(personal_alerts)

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
        target_name = (
            (structured_extraction.product_name.value if structured_extraction else None)
            or (vision.product_name if vision is not None else None)
            or (product.name if product is not None else None)
        )
        target_sub = infer_sub_category(
            sub_category=(structured_extraction.sub_category.value if structured_extraction else None),
            categories_tags=(_off_list(product.off_data, "categories_tags") if product is not None else []),
            product_name=target_name,
            category=effective_category,
        )
        alternatives: list[AlternativeProduct] = []
        if effective_category in {"food", "cosmetic"}:
            target_domain_for_alt = ProductDomain(effective_category)
            target_health_for_alt = (
                cosmetic_health
                if effective_category == "cosmetic" and cosmetic_health is not None
                else food_health
                if effective_category == "food" and food_health is not None
                else HealthResult(status=DataStatus.INSUFFICIENT_DATA, domain=target_domain_for_alt)
            )
            target_norm_for_alt = NormalizedProduct(
                barcode=(structured_extraction.barcode.value if structured_extraction else None)
                or (product.barcode if product is not None else None),
                name=target_name,
                brand=vision.brand if vision is not None else None,
                domain=target_domain_for_alt,
                category=target_sub or effective_category,
                ingredients_raw=ingredients_text,
                ingredients_list=ingredients_list,
                nutrients=food_profile,
                source="ocr",
            )
            _, alternatives, alt_status, alt_reason = _rank_and_map_alternatives(
                db,
                product,
                target_norm_for_alt,
                target_health_for_alt,
                round(effective_score, 1) if effective_score is not None else None,
                catalog,
                exact_only_catalog,
                target_sub_category=target_sub,
                target_compliance_status=legal.overall_status,
                target_hits=hits,
                target_mrp=legal.mrp,
                target_quantity=legal.net_quantity,
                target_category_tags=(
                    _off_list(product.off_data, "categories_tags") if product is not None else ()
                ),
                user_allergies=user_allergies or (),
                user_dietary_preferences=user_dietary_preferences or (),
                user_ingredient_preferences=user_ingredient_preferences or (),
            )
        else:
            alt_status = "insufficient_data"
            alt_reason = (
                "Product category could not be identified; cannot suggest category alternatives."
            )

        resolved_unidentified_name = (
            (vision.product_name if vision is not None else None)
            or (structured_extraction.product_name.value if structured_extraction is not None else None)
            or (_product_name(product) if product is not None else None)
        )
        resolved_unidentified_brand = (
            (vision.brand if vision is not None else None)
            or (structured_extraction.brand.value if structured_extraction is not None else None)
            or (_product_brand(product) if product is not None else None)
        )
        resp = ProductAnalysisResponse(
            scan_id=scan_id,
            extraction_path="label_ocr",
            id=None,
            barcode=(
                (structured_extraction.barcode.value if structured_extraction else None)
                or (product.barcode if product is not None else None)
            ),
            name=resolved_unidentified_name,
            product_name=resolved_unidentified_name,
            brand=resolved_unidentified_brand,
            category=effective_category,
            sub_category=target_sub,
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
            score_assumptions=score_assumptions,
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
            alternatives=alternatives,
            alternatives_status=alt_status,
            alternatives_reason=alt_reason,
            scanned_at=datetime.now(timezone.utc).isoformat(),
            pack_verified=legal.compliant,
            nutrition_facts=merged_nutrition,
        )
        return _apply_structured_extraction_fields(
            resp,
            structured_extraction,
            product,
            precomputed_ai_fields=precomputed_ai_fields,
        )

    def analyze_product(
        self,
        db: Session,
        product: Product,
        *,
        scan_id: str,
        ocr_text: Optional[str] = None,
        user_allergies: Optional[List[str]] = None,
        user_dietary_preferences: Optional[List[str]] = None,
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
            unidentified_resp = self.analyze_unidentified_label(
                scan_id=scan_id,
                ocr_text=ocr_text,
                product=product,
                timings=timings,
                precomputed_ai_fields=precomputed_ai_fields,
                structured_extraction=structured_extraction,
                user_allergies=user_allergies,
                user_dietary_preferences=user_dietary_preferences,
                user_ingredient_preferences=user_ingredient_preferences,
            )
            merged_name = _product_name(product) or unidentified_resp.name
            merged_brand = _product_brand(product) or unidentified_resp.brand
            merged_cat = _product_category(product) or unidentified_resp.category
            return unidentified_resp.model_copy(update={
                "id": str(product.id),
                "name": merged_name,
                "product_name": merged_name,
                "brand": merged_brand,
                "category": merged_cat,
                "product_type": normalize_product_type(merged_cat) or unidentified_resp.product_type,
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
        fvl_resolution: Optional[FvlResolution] = None
        category_assumptions: list[str] = []
        if domain == ProductDomain.FOOD:
            off_payload_p = _read_off_data(product.off_data)
            printed_fvl_p = (
                normalized_product.nutrients.fvl_percent
                if normalized_product.nutrients is not None and normalized_product.nutrients.fvl_percent is not None
                else nutrition_facts.get("fvl_percent")
            )
            is_web_sourced_p = bool(
                off_payload_p.get("_safescan_name_search")
                or off_payload_p.get("_safescan_web_enriched")
                or str(off_payload_p.get("_safescan_source") or "").casefold() in {"web_search", "web_llm"}
                or (
                    structured_extraction is not None
                    and (
                        structured_extraction.nutrition_per_100g.source == "web_search"
                        or structured_extraction.ingredients.source == "web_search"
                        or any("indian product lookup" in note.casefold() for note in structured_extraction.extraction_notes)
                    )
                )
            )
            defaults_payload_p: dict[str, Any] = {
                "product_type": "food",
                "product_name": _product_name(product)
                or (structured_extraction.product_name.value if structured_extraction else None),
                "brand": _product_brand(product)
                or (structured_extraction.brand.value if structured_extraction else None),
                "category": (
                    (structured_extraction.sub_category.value if structured_extraction else None)
                    or _off_text(product.off_data, "sub_category")
                    or product.category
                ),
                "categories_tags": _off_list(product.off_data, "categories_tags"),
                "ingredients": ingredient_list,
                "ingredients_raw": ingredients_text,
                "nutrition_per_100g": dict(nutrition_facts),
                "score_assumptions": list(
                    dict.fromkeys(
                        [
                            *_off_list(product.off_data, "_safescan_score_assumptions"),
                            *(structured_extraction.score_assumptions if structured_extraction else []),
                        ]
                    )
                ),
            }
            defaults_res_p = apply_category_nutrition_defaults(
                defaults_payload_p,
                is_web_sourced=is_web_sourced_p,
            )
            if isinstance(defaults_payload_p.get("nutrition_per_100g"), Mapping):
                nutrition_facts = dict(defaults_payload_p["nutrition_per_100g"])
            category_assumptions = list(defaults_payload_p.get("score_assumptions") or [])

            existing_nutrients = normalized_product.nutrients
            merged_facts = {
                **(
                    {
                        k: getattr(existing_nutrients, k)
                        for k in REQUIRED_FOOD_NUTRIENTS
                        if existing_nutrients is not None
                        and getattr(existing_nutrients, k, None) is not None
                    }
                ),
                **nutrition_facts,
            }
            ing_read, ing_conf = _resolve_food_ingredients_confidence(
                structured_extraction=structured_extraction,
                vision=vision_input,
                ingredients_list=ingredient_list,
                data_source=_off_text(product.off_data, "_safescan_source"),
            )
            fvl_resolution = resolve_fvl_percent(
                printed_fvl_p,
                ingredients_list=ingredient_list,
                ingredients_raw=ingredients_text,
                ingredients_confidence=ing_conf,
                ingredients_read=ing_read,
            )
            if fvl_resolution.fvl_percent is not None:
                merged_facts["fvl_percent"] = fvl_resolution.fvl_percent
            elif fvl_resolution.mode == "unavailable" and (
                defaults_res_p.non_fvl_plain_category or is_web_sourced_p
            ):
                merged_facts["fvl_percent"] = 0.0
                fvl_plain_note = "Assumed fruit/veg/legume = 0% (not declared)"
                if fvl_plain_note not in category_assumptions:
                    category_assumptions.append(fvl_plain_note)
            normalized_product = normalized_product.model_copy(
                update={"nutrients": _nutrient_profile_from_facts(merged_facts)}
            )
            # Never expose derived/assumed fvl_percent in printed nutrition_facts.
            if fvl_resolution.mode != "printed":
                nutrition_facts.pop("fvl_percent", None)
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
        target_sub = infer_sub_category(
            sub_category=(
                (structured_extraction.sub_category.value if structured_extraction else None)
                or _off_text(product.off_data, "sub_category")
            ),
            categories_tags=_off_list(product.off_data, "categories_tags"),
            product_name=_product_name(product),
            category=_product_category(product),
        )
        off_payload = _read_off_data(product.off_data)
        is_web_or_name_search = bool(
            off_payload.get("_safescan_name_search")
            or str(off_payload.get("_safescan_source") or "").casefold() == "web_search"
        )
        ranked_alternatives, alternatives, alternatives_status, alternatives_reason = _rank_and_map_alternatives(
            db,
            product,
            normalized_product,
            health,
            score,
            catalog,
            exact_only_catalog,
            target_sub_category=target_sub,
            target_compliance_status=legal_metrology.overall_status,
            target_hits=hits,
            target_mrp=legal_metrology.mrp,
            target_quantity=legal_metrology.net_quantity
            or _off_text(product.off_data, "quantity", "product_quantity"),
            target_category_tags=_off_list(product.off_data, "categories_tags"),
            user_allergies=user_allergies or (),
            user_dietary_preferences=user_dietary_preferences or (),
            user_ingredient_preferences=user_ingredient_preferences or (),
            allow_live_off_search=not is_web_or_name_search,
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
        score_assumptions: list[str] = list(category_assumptions) if domain == ProductDomain.FOOD else []
        if score_status == "ok":
            if domain == ProductDomain.FOOD:
                score_factors = _build_food_score_factors(
                    normalized_product.nutrients,
                    health,
                    flagged,
                    source=_off_text(product.off_data, "_safescan_source") or "nutri_score",
                )
                if fvl_resolution is not None:
                    if fvl_resolution.factor is not None:
                        score_factors.append(fvl_resolution.factor)
                    if fvl_resolution.assumption and fvl_resolution.assumption not in score_assumptions:
                        score_assumptions.append(fvl_resolution.assumption)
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
            fvl_resolution=fvl_resolution,
        )
        web_score_fields = {
            str(value)
            for value in _off_list(product.off_data, "_safescan_web_fields")
        }
        web_score_inputs = bool(
            (ingredient_list and web_score_fields.intersection({"ingredients", "ingredients_text"}))
            or (nutrition_facts and web_score_fields.intersection({"nutriments", "nutrition_per_100g"}))
        )
        score_source = "web_enriched" if web_score_inputs else None
        if web_score_inputs:
            assumption = "Required nutrition or ingredients include unverified web data."
            if assumption not in score_assumptions:
                score_assumptions.append(assumption)
            if score_confidence == "high":
                score_confidence = "medium"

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
        off_data_map = _read_off_data(product.off_data)
        off_sources_map = off_data_map.get("_safescan_field_sources")
        off_conf_map = off_data_map.get("_safescan_field_confidences")
        merged_field_sources = {
            **(off_sources_map if isinstance(off_sources_map, Mapping) else {}),
            **(legal_metrology.field_sources or {}),
        }
        merged_field_confidences = {
            **{
                k: v
                for k, v in (off_conf_map.items() if isinstance(off_conf_map, Mapping) else ())
                if v in {"high", "medium", "low"}
            },
            **(legal_metrology.field_confidences or {}),
        }
        listed_price_val = _off_text(product.off_data, "listed_price", "_safescan_listed_price")
        is_unverified_web = bool(
            off_data_map.get("_safescan_unverified_web")
            or off_data_map.get("_safescan_name_search")
            or _off_text(product.off_data, "_safescan_source") == "web_search"
        )
        source_val = _off_text(product.off_data, "_safescan_source")
        source_urls_val = _off_list(product.off_data, "_safescan_source_urls")
        catalog_src_label = {
            "off": "openfoodfacts",
            "obf": "openbeautyfacts",
            "opf": "openproductsfacts",
        }.get(source_val or "")
        if not catalog_src_label and off_data_map.get("_safescan_has_off_base"):
            catalog_src_label = "openbeautyfacts" if resolved_category == "cosmetic" else "openfoodfacts"
        combined_sources = list(
            dict.fromkeys(
                s
                for s in [catalog_src_label, *_off_list(product.off_data, "sources"), *source_urls_val]
                if s
            )
        )
        resp = ProductAnalysisResponse(
            scan_id=scan_id,
            extraction_path="barcode_analysis",
            id=str(product.id),
            barcode=product.barcode,
            name=_product_name(product),
            brand=_product_brand(product),
            category=resolved_category,
            sub_category=target_sub,
            product_type=normalize_product_type(resolved_category),
            score=round(effective_score, 1) if effective_score is not None else None,
            rating_tier=tier,
            rating_label=_rating_label(tier),
            nutri_score=effective_nutri_score,
            safety_score=round(safety_score, 1) if safety_score is not None else None,
            score_status=score_status,
            score_source=score_source,
            score_confidence=score_confidence,
            score_reason=score_reason,
            missing_score_fields=missing_score_fields,
            score_factors=score_factors,
            score_assumptions=score_assumptions,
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
            source=source_val,
            data_source=source_val,
            source_urls=source_urls_val,
            sources=combined_sources,
            field_sources=merged_field_sources,
            field_confidences=merged_field_confidences,
            listed_price=listed_price_val,
            listed_price_label="listed price (unverified)" if listed_price_val else None,
            is_unverified_web_result=is_unverified_web,
            unverified_banner="unverified, from web sources" if is_unverified_web else None,
        )
        return _apply_structured_extraction_fields(
            resp,
            structured_extraction,
            product,
            precomputed_ai_fields=precomputed_ai_fields,
        )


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


def get_alternatives_with_status(
    db: Session,
    product: Product,
    *,
    user: Optional[Any] = None,
    limit: int = 3,
) -> AlternativesResponse:
    domain = _product_domain(product)
    if domain is None:
        return AlternativesResponse(
            alternatives=[],
            total=0,
            status="insufficient_data",
            reason="Product category could not be identified; cannot match alternatives.",
        )
    hazard_records = (
        db.query(HazardIngredient)
        .filter(HazardIngredient.category == domain.value)
        .order_by(HazardIngredient.name)
        .all()
    )
    catalog, exact_only_catalog, _ = _hazard_catalog(hazard_records, domain)
    normalized_product = _normalized_product(product)
    ing_list = normalized_product.ingredients_list
    if domain == ProductDomain.FOOD and normalized_product.nutrients is not None:
        printed_fvl = normalized_product.nutrients.fvl_percent
        fvl_res = resolve_fvl_percent(
            printed_fvl,
            ingredients_list=ing_list,
            ingredients_raw=normalized_product.ingredients_raw,
            ingredients_confidence="medium" if _off_text(product.off_data, "_safescan_source") == "web_search" else "high",
            ingredients_read=bool(ing_list),
        )
        if fvl_res.fvl_percent is not None:
            normalized_product = normalized_product.model_copy(
                update={
                    "nutrients": normalized_product.nutrients.model_copy(
                        update={"fvl_percent": fvl_res.fvl_percent}
                    )
                }
            )
    hits = _ingredient_hits(
        ing_list,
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
    target_sub = infer_sub_category(
        sub_category=_off_text(product.off_data, "sub_category"),
        categories_tags=_off_list(product.off_data, "categories_tags"),
        product_name=_product_name(product),
        category=_product_category(product),
    )
    target_comp = _evaluate_candidate_compliance_status(
        product.off_data, domain, _product_name(product)
    )
    target_mrp = _off_label_value(
        product.off_data, "mrp", "mrp_display", "max_retail_price", "price"
    )
    target_qty = _off_label_value(product.off_data, "quantity", "product_quantity")
    _, alternatives, status_val, reason_val = _rank_and_map_alternatives(
        db,
        product,
        normalized_product,
        health,
        score,
        catalog,
        exact_only_catalog,
        target_sub_category=target_sub,
        target_compliance_status=target_comp,
        target_hits=hits,
        target_mrp=target_mrp,
        target_quantity=target_qty,
        target_category_tags=_off_list(product.off_data, "categories_tags"),
        user_allergies=getattr(user, "allergies", None) or (),
        user_dietary_preferences=getattr(user, "dietary_preferences", None) or (),
        user_ingredient_preferences=getattr(user, "ingredient_preferences", None) or (),
        max_results=limit,
    )
    return AlternativesResponse(
        alternatives=alternatives,
        total=len(alternatives),
        status=status_val,
        reason=reason_val,
    )


def get_alternatives(db: Session, product: Product) -> list[AlternativeProduct]:
    return get_alternatives_with_status(db, product).alternatives
