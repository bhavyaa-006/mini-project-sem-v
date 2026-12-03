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
from safescan_engines.legal_metrology.parsers.expiry_date import parse_dates
from safescan_engines.legal_metrology.parsers.manufacturer_address import (
    parse_manufacturer_and_contact,
)
from safescan_engines.legal_metrology.parsers.mrp import parse_mrp
from safescan_engines.legal_metrology.parsers.net_quantity import parse_net_quantity
from safescan_engines.ocr.field_extractor import extract_label_fields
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
    LegalMetrologyCheck,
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


def _off_text(raw_off_data: object, *keys: str) -> str | None:
    data = _read_off_data(raw_off_data)
    for key in keys:
        value = data.get(key)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            text = str(value).strip()
            if text:
                return text
    return None


def _product_name(product: Product) -> str | None:
    return (
        product.name.strip()
        if isinstance(product.name, str) and product.name.strip()
        else _off_text(product.off_data, "product_name", "product_name_en")
    )


def _product_brand(product: Product) -> str | None:
    return (
        product.brand.strip()
        if isinstance(product.brand, str) and product.brand.strip()
        else _off_text(product.off_data, "brands", "brand")
    )


def _product_category(product: Product) -> str | None:
    data = _read_off_data(product.off_data)
    values = (product.category, data.get("category"), data.get("product_category"))
    for value in values:
        if isinstance(value, str):
            normalized = value.strip().casefold()
            if normalized in {"food", "cosmetic", "cosmetics"}:
                return "cosmetic" if normalized == "cosmetics" else normalized
    categories = data.get("categories")
    if isinstance(categories, str) and categories.strip().casefold() in {
        "food",
        "cosmetic",
        "cosmetics",
    }:
        return "cosmetic" if categories.strip().casefold() == "cosmetics" else "food"
    return None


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
        "energy",
    )
    if energy_kcal is None and energy_kj is not None:
        energy_kcal = round(energy_kj / 4.184, 3)
        facts["energy_kcal"] = energy_kcal
    elif energy_kj is None and energy_kcal is not None:
        energy_kj = round(energy_kcal * 4.184, 3)
        facts["energy_kj"] = energy_kj

    add("fat_g", "fat_100g", "total-fat_100g", "fat")
    add(
        "saturated_fat_g",
        "saturated-fat_100g",
        "saturated_fat_100g",
        "saturated-fat",
    )
    add("trans_fat_g", "trans-fat_100g", "trans_fat_100g", "trans-fat")
    add(
        "carbohydrates_g",
        "carbohydrates_100g",
        "carbohydrate_100g",
        "carbohydrates",
        "carbohydrate",
    )
    add("sugars_g", "sugars_100g", "sugar_100g", "sugars", "sugar")
    add(
        "added_sugars_g",
        "added-sugars_100g",
        "added_sugars_100g",
        "added-sugars",
    )
    add("fiber_g", "fiber_100g", "fibers_100g", "fiber", "fibers")
    add("protein_g", "proteins_100g", "protein_100g", "proteins", "protein")

    sodium_mg = add(
        "sodium_mg",
        "sodium-mg_100g",
        "sodium_mg_100g",
        "sodium-mg",
        "sodium_mg",
    )
    if sodium_mg is None:
        sodium_mg = add("sodium_mg", "sodium_100g", "sodium", factor=1000.0)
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
        or (ocr_text or "")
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
    text = raw_text
    extracted = extract_label_fields(raw_text)
    for label, value in (
        ("Ingredients", extracted.ingredients_text),
        ("MRP", extracted.mrp_text),
        ("Net quantity", extracted.net_quantity_text),
        ("Dates", extracted.dates_text),
        ("Manufacturer/contact", extracted.manufacturer_text),
        (
            "Manufacturing places",
            _off_metadata_value(product.off_data, "manufacturing_places"),
        ),
        ("Product labels", _off_metadata_value(product.off_data, "labels")),
        ("Origins", _off_metadata_value(product.off_data, "origins")),
    ):
        text = _append_unique_declaration(text, label, value)

    raw_mrp = parse_mrp(raw_text)
    raw_quantity = parse_net_quantity(raw_text)
    raw_dates = parse_dates(raw_text)
    raw_manufacturer = parse_manufacturer_and_contact(raw_text)
    raw_batch = re.search(
        r"\b(?:Batch|Lot)(?:\s*(?:No\.?|Number))?\s*[:#\-]?\s*"
        r"([A-Z0-9][A-Z0-9/\-]*)",
        raw_text,
        re.IGNORECASE,
    )
    raw_license = re.search(
        r"(?:FSSAI|Food\s+Safety\s+License|License\s*(?:No\.?|Number))"
        r"[^\d\n]{0,40}(\d{14})\b",
        raw_text,
        re.IGNORECASE,
    )
    metadata_manufacturer = _off_metadata_value(
        product.off_data,
        "manufacturer",
        "manufactured_by",
        "manufacturing_company",
    )
    metadata_manufacturer_fallback = _off_metadata_value(
        product.off_data, "manufacturing_places", "brands_tags"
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
            _off_metadata_value(
                product.off_data, "consumer_care", "consumer_care_details"
            )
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
            if not raw_license
            else None,
        ),
    )
    for label, value in metadata:
        text = _append_unique_declaration(text, label, value)
    return text


def _legal_metrology(
    raw_text: str,
    product: Product,
    domain: ProductDomain,
) -> tuple[LegalMetrology, ComplianceResult]:
    evidence_text = _legal_evidence_text(raw_text, product)
    result = evaluate_legal_metrology(
        evidence_text,
        domain=domain,
        product_name=_product_name(product),
    )
    manufacturer_name, manufacturer_address = _manufacturer_fields(evidence_text)
    manufacturer = parse_manufacturer_and_contact(evidence_text)
    metadata_manufacturer = _off_metadata_value(
        product.off_data,
        "manufacturer",
        "manufactured_by",
        "manufacturing_company",
    )
    metadata_manufacturer_fallback = _off_metadata_value(
        product.off_data, "manufacturing_places", "brands_tags"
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
        "country_of_origin": "Country of origin",
        "product_name": "Product name",
        "net_quantity": "Net quantity",
        "manufacture_date": "Manufacture date",
        "expiry_date": "Expiry date",
        "mrp": "MRP",
        "consumer_care_details": "Consumer care details",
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
    ocr_manufacturer = parse_manufacturer_and_contact(raw_text)
    ocr_mrp = parse_mrp(raw_text)
    ocr_quantity = parse_net_quantity(raw_text)
    ocr_dates = parse_dates(raw_text)
    ocr_field_present = {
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
        field = clause_fields.get(check.clause_id)
        label = display_fields.get(field or "")
        status = {
            ComplianceStatus.PASS: "compliant",
            ComplianceStatus.FAIL: "non_compliant",
            ComplianceStatus.UNKNOWN: "missing",
        }[check.status]
        if label and not (
            check.status == ComplianceStatus.PASS and not check.extracted_value
        ):
            previous = field_statuses.get(label)
            if previous != "non_compliant":
                field_statuses[label] = status
            if check.status == ComplianceStatus.PASS and check.extracted_value:
                verified_fields.append(label)
        source = None
        if ocr_field_present.get(check.clause_id):
            source = "ocr"
        elif check.extracted_value or (
            check.clause_id == "6(1)(b)" and product.name
        ):
            source = "product_metadata"
        checks.append(
            LegalMetrologyCheck(
                clause_id=check.clause_id,
                title=check.title,
                status=check.status.value,
                field=field,
                extracted_value=check.extracted_value,
                note=check.note or None,
                source=source,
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
    license_match = re.search(
        r"(?:FSSAI|Food\s+Safety\s+License|License\s*(?:No\.?|Number))"
        r"[^\d\n]{0,40}(\d{14})\b",
        evidence_text,
        re.IGNORECASE,
    )
    batch_match = re.search(
        r"\b(?:Batch|Lot)(?:\s*(?:No\.?|Number))?\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/\-]*)",
        evidence_text,
        re.IGNORECASE,
    )
    legal = LegalMetrology(
        compliant=result.overall_status == ComplianceStatus.PASS,
        mrp=(
            ", ".join(dict.fromkeys(labelled_mrp_matches or mrp.raw_matches))
            or _off_metadata_value(
                product.off_data, "mrp", "mrp_display", "max_retail_price"
            )
        ),
        net_quantity=(
            (
                _check_by_clause(result, "6(1)(c)").extracted_value
                if _check_by_clause(result, "6(1)(c)")
                else None
            )
            or _off_metadata_value(
                product.off_data, "quantity", "product_quantity"
            )
        ),
        expiry_date=(
            (
                _check_by_clause(result, "6(1)(da)").extracted_value
                if _check_by_clause(result, "6(1)(da)")
                else None
            )
            or _off_metadata_value(
                product.off_data, "expiration_date", "expiry_date"
            )
        ),
        manufacture_date=(
            (
                _check_by_clause(result, "6(1)(d)").extracted_value
                if _check_by_clause(result, "6(1)(d)")
                else None
            )
            or _off_metadata_value(
                product.off_data, "manufacturing_date", "manufacture_date"
            )
        ),
        batch_number=batch_match.group(1) if batch_match else None,
        manufacturer_name=(
            manufacturer_name
            or metadata_manufacturer
            or metadata_manufacturer_fallback
            or product.brand
        ),
        manufacturer_address=manufacturer_address,
        consumer_care_details=" / ".join(
            value for value in (
                manufacturer.consumer_care_phone,
                manufacturer.consumer_care_email,
            )
            if value
        ) or None,
        country_of_origin=(
            manufacturer.country_of_origin
            or _off_metadata_value(
                product.off_data, "country_of_origin", "origins"
            )
        ),
        fssai_license_number=license_match.group(1) if license_match else None,
        missing_fields=missing_fields,
        compliance_score=compliance_score,
        notes=" ".join(
            notes
            + (
                [
                    "Barcode lookup — scan back-of-pack label photo to verify printed MRP, batch, and expiry date"
                ]
                if not raw_text.strip()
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
        checks=checks,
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
    target_score: float,
    catalog: Sequence[HazardEntry],
    exact_only_catalog: Sequence[HazardEntry],
) -> tuple[list[AlternativeRecommendation], list[AlternativeProduct]]:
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
        if not score_available or candidate_score <= target_score:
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
    def analyze_unidentified_label(
        self,
        *,
        scan_id: str,
        ocr_text: Optional[str] = None,
        product: Optional[Product] = None,
    ) -> ProductAnalysisResponse:
        text = ocr_text or ""
        evidence_text = _legal_evidence_text(text, product) if product else text
        fields = extract_label_fields(evidence_text)
        ingredients_text = (
            _ingredients_for_analysis(product, ocr_text)
            if product
            else fields.ingredients_text
        )
        ingredients_list = split_ingredients(ingredients_text)
        manufacturer = parse_manufacturer_and_contact(evidence_text)
        manufacturer_name, manufacturer_address = _manufacturer_fields(evidence_text)
        dates = parse_dates(evidence_text)
        mrp = parse_mrp(evidence_text)
        quantity = parse_net_quantity(evidence_text)
        batch_match = re.search(
            r"\b(?:Batch|Lot)(?:\s*(?:No\.?|Number))?\s*[:#\-]?\s*"
            r"([A-Z0-9][A-Z0-9/\-]*)",
            evidence_text,
            re.IGNORECASE,
        )
        license_match = re.search(
            r"(?:FSSAI|Food\s+Safety\s+License|License\s*(?:No\.?|Number))"
            r"[^\d\n]{0,40}(\d{14})\b",
            evidence_text,
            re.IGNORECASE,
        )
        extracted_legal_values = {
            "MRP": bool(fields.mrp_text),
            "Net quantity": bool(fields.net_quantity_text),
            "Manufacturer": bool(manufacturer_name),
            "Manufacture date": bool(dates.mfg_date_raw),
            "Expiry date": bool(dates.expiry_raw),
            "Consumer care details": bool(
                manufacturer.consumer_care_phone or manufacturer.consumer_care_email
            ),
        }
        legal = LegalMetrology(
            compliant=False,
            mrp=", ".join(mrp.raw_matches) or fields.mrp_text,
            net_quantity=quantity.raw_match or fields.net_quantity_text,
            expiry_date=dates.expiry_raw,
            manufacture_date=dates.mfg_date_raw,
            batch_number=batch_match.group(1) if batch_match else None,
            manufacturer_name=manufacturer_name,
            manufacturer_address=manufacturer_address,
            consumer_care_details=" / ".join(
                value
                for value in (
                    manufacturer.consumer_care_phone,
                    manufacturer.consumer_care_email,
                )
                if value
            ) or None,
            country_of_origin=manufacturer.country_of_origin,
            fssai_license_number=(
                license_match.group(1) if license_match else None
            ),
            notes=(
                "Product category could not be identified. Legal-metrology "
                "compliance checks were not run."
            ),
            field_statuses={
                field: "unable_to_verify"
                for field, present in extracted_legal_values.items()
                if present
            },
        )
        negative_points = [
            "Product name and category are unavailable; scoring and compliance "
            "evaluation were not run."
        ]
        if not ingredients_list:
            negative_points.append("No ingredients declaration was extracted from OCR.")
        return ProductAnalysisResponse(
            scan_id=scan_id,
            id=None,
            barcode=None,
            name=None,
            brand=None,
            category=None,
            score=None,
            rating_tier=None,
            rating_label=None,
            summary=(
                "Product identity and category could not be verified from the "
                "available label text. Extracted declarations are shown without "
                "category-dependent scoring."
            ),
            image_url=None,
            ingredients_text=ingredients_text,
            ingredients_list=ingredients_list,
            flagged_ingredients=[],
            negative_points=negative_points,
            legal_metrology=legal,
            alternatives=[],
            scanned_at=datetime.now(timezone.utc).isoformat(),
            pack_verified=False,
            nutrition_facts=(
                _nutrition_facts(_read_off_data(product.off_data).get("nutriments"))
                if product
                and isinstance(
                    _read_off_data(product.off_data).get("nutriments"), Mapping
                )
                else {}
            ),
        )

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
        ingredients_text = _ingredients_for_analysis(product, ocr_text)
        ingredient_list = split_ingredients(ingredients_text)
        domain = _product_domain(product)
        if domain is None:
            return self.analyze_unidentified_label(
                scan_id=scan_id,
                ocr_text=ocr_text,
                product=product,
            ).model_copy(update={
                "id": str(product.id),
                "name": _product_name(product),
                "brand": _product_brand(product),
                "category": _product_category(product),
                "image_url": _product_image_url(product),
            })
        nutriments = _read_off_data(product.off_data).get("nutriments")
        nutrition_facts = (
            _nutrition_facts(nutriments)
            if isinstance(nutriments, Mapping)
            else {}
        )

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
            product,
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
            name=_product_name(product),
            brand=_product_brand(product),
            category=_product_category(product),
            score=round(score, 1),
            rating_tier=tier,
            rating_label=_rating_label(tier),
            nutri_score=nutri_score or _stored_nutri_grade(product),
            safety_score=round(safety_score, 1) if safety_score is not None else None,
            summary=summary,
            image_url=_product_image_url(product),
            ingredients_text=ingredients_text,
            ingredients_list=ingredient_list,
            flagged_ingredients=flagged,
            positive_points=positive_points,
            negative_points=negative_points,
            legal_metrology=legal_metrology,
            alternatives=alternatives,
            scanned_at=datetime.now(timezone.utc).isoformat(),
            pack_verified=legal_metrology.compliant,
            nutrition_facts=nutrition_facts,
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
