"""Replaceable boundary around the processing engines and Neon-backed catalog."""
import json
import math
import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy.orm import Session

from safescan_engines.alternatives.recommender import (
    AlternativeRecommendation,
    rank_and_explain_alternatives,
)
from safescan_engines.health.cosmetic_score import calculate_cosmetic_score
from safescan_engines.health.ingredient_matcher import (
    HazardEntry,
    match_ingredients,
    split_ingredients,
)
from safescan_engines.health.nutri_score import calculate_nutri_score
from safescan_engines.health.personal_flags import check_personal_flags
from safescan_engines.legal_metrology.compliance import evaluate_legal_metrology
from safescan_engines.legal_metrology.parsers.manufacturer_address import (
    parse_manufacturer_and_contact,
)
from safescan_engines.legal_metrology.parsers.mrp import parse_mrp
from safescan_engines.schemas import (
    ComplianceResult,
    ComplianceStatus,
    DataStatus,
    HealthResult,
    IngredientHit,
    NormalizedProduct,
    NutrientProfile,
    ProductDomain,
    SeverityTier,
)
from safescan_engines.summary.rule_based_summary import generate_rule_based_highlights
from app.models.hazard_ingredient import HazardIngredient
from app.models.product import Product
from app.schemas.analysis import (
    AlternativeProduct,
    FlaggedIngredient,
    LegalMetrology,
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


def _normalized_product(
    product: Product,
    ingredients_text: str | None = None,
) -> NormalizedProduct:
    domain = ProductDomain(product.category)
    ingredients_text = (
        ingredients_text
        if ingredients_text is not None
        else product.ingredients_text or ""
    )
    return NormalizedProduct(
        barcode=product.barcode,
        name=product.name,
        brand=product.brand,
        domain=domain,
        category=product.category,
        ingredients_raw=ingredients_text,
        ingredients_list=split_ingredients(ingredients_text),
        nutrients=_nutrient_profile_from_off(product.off_data),
        source="obf" if domain == ProductDomain.COSMETIC else "off",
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
) -> tuple[float, Optional[str], Optional[float], bool]:
    if domain == ProductDomain.FOOD:
        grade = health.nutri_grade.value if health.nutri_grade is not None else None
        if health.status != DataStatus.OK or grade not in NUTRI_GRADE_SCORES:
            return UNAVAILABLE_SCORE, None, None, False
        deductions = sum(
            HAZARD_SCORE_DEDUCTIONS.get(level, 0.0) for level in hazard_levels
        )
        score = max(0.0, min(100.0, NUTRI_GRADE_SCORES[grade] - deductions))
        return score, grade, None, True

    if health.status != DataStatus.OK or health.cosmetic_score is None:
        return UNAVAILABLE_SCORE, None, None, False
    score = float(health.cosmetic_score)
    return score, None, score, True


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
    if not parsed.entity_snippet:
        return None, None
    declaration = re.sub(
        r"^(?:Mfd\.?\s*by|Manufactured\s+by|Marketed\s+by|Packed\s+by|Imported\s+by)"
        r"\s*[:\-]?\s*",
        "",
        parsed.entity_snippet,
        flags=re.IGNORECASE,
    ).strip(" ,:-")
    if parsed.pin_code and parsed.pin_code in declaration:
        pin_index = declaration.find(parsed.pin_code)
        before_pin = declaration[:pin_index].rstrip(" ,")
        name, separator, address_prefix = before_pin.partition(",")
        address_prefix = address_prefix.strip(" ,")
        if address_prefix:
            separator = " " if address_prefix.endswith("-") else ", "
            address = f"{address_prefix}{separator}{parsed.pin_code}"
        else:
            address = parsed.pin_code
        return name.strip(" ,:-") or None, address.strip(" ,") or None
    name, separator, address = declaration.partition(",")
    return (
        name.strip(" ,:-") or None,
        address.strip(" ,:-") or None if separator else None,
    )


def _legal_metrology(
    raw_text: str,
    product_name: str,
    domain: ProductDomain,
) -> tuple[LegalMetrology, ComplianceResult]:
    result = evaluate_legal_metrology(
        raw_text,
        domain=domain,
        product_name=product_name,
    )
    manufacturer_name, manufacturer_address = _manufacturer_fields(raw_text)
    manufacturer = parse_manufacturer_and_contact(raw_text)
    mrp = parse_mrp(raw_text)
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

    mandatory_clause_ids = {
        "6(1)(a)", "6(1)(b)", "6(1)(c)", "6(1)(d)",
        "6(1)(da)", "6(1)(e)", "6(2)", "6(3)",
    }
    mandatory_checks = [
        check for check in result.checks
        if check.clause_id in mandatory_clause_ids
    ]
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
    license_match = re.search(
        r"(?:FSSAI|Food\s+Safety\s+License|License\s*(?:No\.?|Number))"
        r"[^\d\n]{0,40}(\d{14})\b",
        raw_text,
        re.IGNORECASE,
    )
    batch_match = re.search(
        r"\b(?:Batch|Lot)(?:\s*(?:No\.?|Number))?\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/\-]*)",
        raw_text,
        re.IGNORECASE,
    )
    legal = LegalMetrology(
        compliant=result.overall_status == ComplianceStatus.PASS,
        mrp=", ".join(dict.fromkeys(labelled_mrp_matches or mrp.raw_matches)) or None,
        net_quantity=(
            _check_by_clause(result, "6(1)(c)").extracted_value
            if _check_by_clause(result, "6(1)(c)")
            else None
        ),
        expiry_date=(
            _check_by_clause(result, "6(1)(da)").extracted_value
            if _check_by_clause(result, "6(1)(da)")
            else None
        ),
        manufacture_date=(
            _check_by_clause(result, "6(1)(d)").extracted_value
            if _check_by_clause(result, "6(1)(d)")
            else None
        ),
        batch_number=batch_match.group(1) if batch_match else None,
        manufacturer_name=manufacturer_name,
        manufacturer_address=manufacturer_address,
        consumer_care_details=" / ".join(
            value for value in (
                manufacturer.consumer_care_phone,
                manufacturer.consumer_care_email,
            )
            if value
        ) or None,
        country_of_origin=manufacturer.country_of_origin,
        fssai_license_number=license_match.group(1) if license_match else None,
        missing_fields=missing_fields,
        compliance_score=compliance_score,
        notes=" ".join(notes),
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
    data = _read_off_data(raw_off_data)
    for key in keys:
        value = data.get(key)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            text = str(value).strip()
            if text:
                return text
    return None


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
    target_score: float,
    catalog: Sequence[HazardEntry],
    exact_only_catalog: Sequence[HazardEntry],
) -> tuple[list[AlternativeRecommendation], list[AlternativeProduct]]:
    rows = (
        db.query(Product)
        .filter(
            Product.category == product.category,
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
        if not score_available or candidate_score <= target_score:
            continue
        alternatives.append(
            AlternativeProduct(
                id=str(candidate_row.id),
                name=candidate_row.name,
                brand=candidate_row.brand or "",
                category=candidate_row.category,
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
                image_url=candidate_row.image_url,
            )
        )
        selected_recommendations.append(recommendation)
        if len(alternatives) == 3:
            break
    return selected_recommendations, alternatives


def extract_text_from_image(image_bytes: bytes) -> Optional[str]:
    try:
        import cv2
        import numpy as np
        import pytesseract

        from safescan_engines.ocr.field_extractor import extract_label_fields
        from safescan_engines.ocr.preprocess import preprocess_label_image
        from safescan_engines.ocr.tesseract_ocr import run_tesseract_ocr
    except ImportError:
        return None

    if not image_bytes:
        return None
    encoded = np.frombuffer(image_bytes, dtype=np.uint8)
    if encoded.size == 0:
        return None
    try:
        decoded = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
        if decoded is None or decoded.size == 0:
            return None
        preprocessed = preprocess_label_image(decoded)
    except cv2.error:
        return None

    try:
        document = run_tesseract_ocr(preprocessed, preprocessed=True)
    except (
        pytesseract.TesseractNotFoundError,
        pytesseract.TesseractError,
        OSError,
    ):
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
        health = _health_result(
            normalized_product,
            catalog,
            exact_only_catalog,
            personal_alerts,
        )
        score, nutri_score, safety_score, score_available = _api_score(
            health,
            domain,
            [item.hazard_level for item in flagged],
        )
        unavailable_message = (
            "Nutri-Score unavailable because required nutrition values are missing."
            if domain == ProductDomain.FOOD
            else "Cosmetic safety score unavailable because ingredient data is missing."
        )

        legal_metrology, compliance = _legal_metrology(
            ocr_text or "",
            product.name,
            domain,
        )
        ranked_alternatives, alternatives = _rank_and_map_alternatives(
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

        summary = " ".join(
            generate_rule_based_highlights(
                normalized_product,
                health,
                compliance,
                ranked_alternatives,
            )
        )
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
    domain = ProductDomain(product.category)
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
    _, alternatives = _rank_and_map_alternatives(
        db,
        product,
        normalized_product,
        health,
        score,
        catalog,
        exact_only_catalog,
    )
    return alternatives
