"""Deterministic post-extraction validation and normalization for label fields."""

from collections.abc import Mapping
import re
from typing import Any, Literal, Optional

from safescan_engines.classifier import detect_product_type, to_internal_category
from safescan_engines.data_sources.normalizer import normalize_nutrition_units
from safescan_engines.health.ingredient_matcher import filter_ingredient_tokens
from safescan_engines.legal_metrology.parsers.expiry_date import _parse_date_token, parse_dates
from safescan_engines.legal_metrology.parsers.mrp import parse_mrp
from safescan_engines.legal_metrology.parsers.net_quantity import parse_net_quantity
from safescan_engines.schemas import (
    CertificationMark,
    ConfidenceLevel,
    ExtractedField,
    ProductExtractionResult,
)

_FSSAI_TRANSLATION = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1"})
_VALID_BARCODE_LENGTHS = {8, 12, 13, 14}


def _downgrade(confidence: Optional[ConfidenceLevel]) -> ConfidenceLevel:
    return "low"


def is_valid_gs1_checksum(digits: str) -> bool:
    """Validate EAN-8, UPC-A (12), EAN-13, or GTIN-14 Mod-10 check digit."""
    if not digits.isdigit() or len(digits) not in _VALID_BARCODE_LENGTHS:
        return False
    body = digits[:-1]
    check = int(digits[-1])
    total = 0
    for idx, ch in enumerate(reversed(body)):
        weight = 3 if idx % 2 == 0 else 1
        total += int(ch) * weight
    expected = (10 - (total % 10)) % 10
    return expected == check


def validate_barcode_query_format(raw_barcode: Optional[str]) -> tuple[Optional[str], bool, Optional[str]]:
    """Validate API query barcode format (digits only, length 8..14)."""
    if not raw_barcode:
        return None, False, "Barcode must not be empty"
    cleaned = re.sub(r"[\s\-]+", "", str(raw_barcode).strip())
    if not re.fullmatch(r"\d{8,14}", cleaned):
        return None, False, "Barcode must be 8 to 14 digits"
    return cleaned, True, None


def validate_extracted_barcode(field: ExtractedField[str]) -> ExtractedField[str]:
    """Validate OCR/vision barcode (digits only, length 8/12/13/14, GS1 checksum)."""
    if field.value is None:
        return field
    cleaned = re.sub(r"[\s\-]+", "", str(field.value).strip())
    if not cleaned.isdigit() or len(cleaned) not in _VALID_BARCODE_LENGTHS:
        return ExtractedField(
            value=None,
            confidence=None,
            source=field.source,
            image_index=field.image_index,
            region=field.region,
            validation_note="Rejected non-standard barcode length/characters",
        )
    if not is_valid_gs1_checksum(cleaned):
        return ExtractedField(
            value=None,
            confidence=None,
            source=field.source,
            image_index=field.image_index,
            region=field.region,
            validation_note="Rejected barcode failing GS1 Mod-10 checksum",
        )
    return field.model_copy(update={"value": cleaned})


def validate_net_quantity_field(field: ExtractedField[str]) -> ExtractedField[str]:
    """Normalize net quantity units (g/kg/ml/L/N) and downgrade/null invalid values."""
    if field.value is None:
        return field
    raw = str(field.value).strip()
    if not raw:
        return ExtractedField()
    parsed = parse_net_quantity(raw)
    if not parsed.found or parsed.value is None or parsed.value <= 0:
        return field.model_copy(
            update={
                "confidence": _downgrade(field.confidence),
                "validation_note": "Net quantity could not be parsed with a positive numeric unit",
            }
        )
    if not parsed.is_standard_si:
        return field.model_copy(
            update={
                "confidence": field.confidence or "medium",
                "validation_note": f"Non-SI unit '{parsed.unit}' detected",
            }
        )
    unit_display = "L" if parsed.unit == "l" else parsed.unit
    num_str = (
        str(int(parsed.value))
        if float(parsed.value).is_integer()
        else f"{parsed.value:g}"
    )
    normalized = f"{num_str} {unit_display}"
    return field.model_copy(update={"value": normalized})


def validate_date_field(
    field: ExtractedField[str],
    kind: Literal["mfg", "exp"],
) -> ExtractedField[str]:
    """Validate manufacture/packing or expiry/best-before date format."""
    if field.value is None:
        return field
    raw = str(field.value).strip()
    if not raw:
        return ExtractedField()

    # Reject literal label headers accidentally copied as values.
    if raw.casefold() in {"mfd", "mfg", "pkd", "exp", "expiry", "best before", "use by", "date"}:
        return ExtractedField(
            value=None,
            confidence=None,
            source=field.source,
            image_index=field.image_index,
            region=field.region,
            validation_note="Rejected bare date header token",
        )

    relative_ok = bool(
        kind == "exp"
        and re.search(r"\b\d{1,3}\s*(?:days?|months?|years?)\b", raw, re.I)
    )
    if relative_ok:
        return field.model_copy(update={"value": raw})

    ym = _parse_date_token(raw)
    if ym is None:
        parsed = parse_dates(f"{'MFD' if kind == 'mfg' else 'EXP'} {raw}")
        ym = parsed.mfg_year_month if kind == "mfg" else parsed.expiry_year_month

    if ym is None:
        return field.model_copy(
            update={
                "confidence": _downgrade(field.confidence),
                "validation_note": "Unrecognized date format",
            }
        )
    year, month = ym
    if not (1990 <= year <= 2045 and 1 <= month <= 12):
        return ExtractedField(
            value=None,
            confidence=None,
            source=field.source,
            image_index=field.image_index,
            region=field.region,
            validation_note=f"Implausible year/month ({year}-{month:02d})",
        )
    return field.model_copy(update={"value": raw})


def validate_mrp_fields(
    mrp_field: ExtractedField[str],
    mrp_val_field: ExtractedField[float],
) -> tuple[ExtractedField[str], ExtractedField[float]]:
    """Validate MRP plausibility and reject per-unit prices."""
    raw_mrp = str(mrp_field.value).strip() if mrp_field.value is not None else None
    val = mrp_val_field.value

    if raw_mrp and re.search(r"/\s*(?:g|gm|gms|kg|ml|l|ltr|pc|unit)\b", raw_mrp, re.I):
        return (
            ExtractedField(
                value=None,
                confidence=None,
                source=mrp_field.source,
                image_index=mrp_field.image_index,
                region=mrp_field.region,
                validation_note="Rejected unit price as MRP",
            ),
            ExtractedField(),
        )

    parsed_price: Optional[float] = None
    if raw_mrp:
        parsed = parse_mrp(raw_mrp)
        if parsed.found and parsed.primary_price is not None:
            parsed_price = parsed.primary_price
        else:
            num_match = re.search(r"(\d{1,6}(?:\.\d{1,2})?)", raw_mrp)
            if num_match:
                try:
                    parsed_price = float(num_match.group(1))
                except ValueError:
                    parsed_price = None

    effective_price = val if val is not None else parsed_price
    if effective_price is not None and (effective_price <= 0 or effective_price > 100000):
        return (
            ExtractedField(
                value=None,
                confidence=None,
                source=mrp_field.source,
                image_index=mrp_field.image_index,
                region=mrp_field.region,
                validation_note=f"Implausible MRP value ({effective_price})",
            ),
            ExtractedField(),
        )

    out_mrp = mrp_field
    out_val = mrp_val_field
    if raw_mrp and parsed_price is None and effective_price is None:
        out_mrp = mrp_field.model_copy(
            update={
                "confidence": _downgrade(mrp_field.confidence),
                "validation_note": "No numeric MRP amount found",
            }
        )
    if out_val.value is None and effective_price is not None:
        out_val = ExtractedField(
            value=round(float(effective_price), 2),
            confidence=out_mrp.confidence,
            source=out_mrp.source,
            image_index=out_mrp.image_index,
            region=out_mrp.region,
        )
    if out_mrp.value is None and out_val.value is not None:
        out_mrp = ExtractedField(
            value=f"₹{out_val.value:.2f}",
            confidence=out_val.confidence,
            source=out_val.source,
            image_index=out_val.image_index,
            region=out_val.region,
        )
    return out_mrp, out_val


def validate_fssai_field(field: ExtractedField[str]) -> ExtractedField[str]:
    """Validate 14-digit FSSAI license number starting with 1 or 2."""
    if field.value is None:
        return field
    raw = str(field.value).strip()
    if not raw:
        return ExtractedField()
    cleaned = re.sub(r"[\s\-]+", "", raw.translate(_FSSAI_TRANSLATION))
    match = re.search(r"[12]\d{13}", cleaned)
    if match and len(re.sub(r"\D", "", cleaned)) == 14:
        return field.model_copy(update={"value": match.group(0)})
    digits_only = re.sub(r"\D", "", cleaned)
    if not digits_only:
        return ExtractedField(
            value=None,
            confidence=None,
            source=field.source,
            image_index=field.image_index,
            region=field.region,
            validation_note="Rejected non-numeric FSSAI value",
        )
    return field.model_copy(
        update={
            "value": digits_only,
            "confidence": _downgrade(field.confidence),
            "validation_note": "FSSAI license must be 14 digits starting with 1 or 2",
        }
    )


def validate_certifications(marks: list[CertificationMark]) -> list[CertificationMark]:
    """Annotate certification marks with deterministic format validity."""
    validated: list[CertificationMark] = []
    for mark in marks:
        scheme = mark.scheme.strip().upper()
        if not scheme:
            continue
        num = mark.number.strip() if mark.number else None
        is_valid: Optional[bool] = mark.is_valid_format
        conf = mark.confidence
        if scheme == "FSSAI" and num:
            digits = re.sub(r"[\s\-]+", "", num.translate(_FSSAI_TRANSLATION))
            is_valid = bool(re.fullmatch(r"[12]\d{13}", digits))
            if not is_valid:
                conf = _downgrade(conf)
            else:
                num = digits
        elif scheme in {"ISI", "BIS"} and num:
            is_valid = bool(re.search(r"(?:CM/L[\-\s]*)?\d{6,10}|IS\s*\d{3,6}", num, re.I))
            if not is_valid:
                conf = _downgrade(conf)
        validated.append(
            mark.model_copy(
                update={
                    "scheme": scheme,
                    "number": num,
                    "is_valid_format": is_valid,
                    "confidence": conf,
                }
            )
        )
    return validated


def normalize_nutrition_dict(raw: Optional[Mapping[str, Any]]) -> dict[str, float]:
    """Normalize nutrition keys and units (e.g., sodium g->mg, salt->sodium_mg, kJ->kcal)."""
    if not isinstance(raw, Mapping) or not raw:
        return {}

    pre_normalized: dict[str, float] = {}
    for raw_key, raw_val in raw.items():
        if isinstance(raw_val, bool) or raw_val is None:
            continue
        key = str(raw_key).strip()
        low_key = key.casefold()
        unit = ""
        num: Optional[float] = None
        if isinstance(raw_val, str):
            text = raw_val.strip()
            m = re.search(r"(-?\d+(?:\.\d+)?)\s*([a-zA-Z]+)?", text)
            if not m:
                continue
            try:
                num = float(m.group(1))
            except ValueError:
                continue
            unit = (m.group(2) or "").strip().casefold()
        else:
            try:
                num = float(raw_val)
            except (TypeError, ValueError):
                continue

        if num is None or num < 0:
            continue

        # Convert explicit string units to canonical unit expected by normalize_nutrition_units.
        if "sodium" in low_key:
            if unit == "g" or ("_g" in low_key and unit != "mg"):
                pre_normalized["sodium_g"] = num
            elif unit == "mcg" or unit == "ug":
                pre_normalized["sodium_mg"] = round(num / 1000.0, 4)
            else:
                pre_normalized["sodium_mg"] = num
        elif "salt" in low_key:
            if unit == "mg":
                pre_normalized["salt_g"] = round(num / 1000.0, 4)
            else:
                pre_normalized["salt_g"] = num
        elif "energy" in low_key:
            if unit == "kj" or ("kj" in low_key and unit != "kcal"):
                pre_normalized["energy_kj"] = num
            else:
                pre_normalized["energy_kcal"] = num
        elif low_key in {"saturated_fat", "saturated-fat", "saturated_fat_g"}:
            pre_normalized["saturated_fat_g"] = round(num / 1000.0, 4) if unit == "mg" else num
        elif low_key in {"total_fat", "total_fat_g", "fat", "fat_g"}:
            pre_normalized["fat_g"] = round(num / 1000.0, 4) if unit == "mg" else num
        elif low_key in {"trans_fat", "trans_fat_g"}:
            pre_normalized["trans_fat_g"] = round(num / 1000.0, 4) if unit == "mg" else num
        elif low_key in {"carbohydrates", "carbohydrates_g", "carbohydrate", "carbohydrate_g", "carbs"}:
            pre_normalized["carbohydrates_g"] = round(num / 1000.0, 4) if unit == "mg" else num
        elif low_key in {"sugars", "sugars_g", "sugar", "sugar_g"}:
            pre_normalized["sugars_g"] = round(num / 1000.0, 4) if unit == "mg" else num
        elif low_key in {"added_sugars", "added_sugars_g"}:
            pre_normalized["added_sugars_g"] = round(num / 1000.0, 4) if unit == "mg" else num
        elif low_key in {"fiber", "fiber_g", "fibers", "dietary_fiber_g"}:
            pre_normalized["fiber_g"] = round(num / 1000.0, 4) if unit == "mg" else num
        elif low_key in {"protein", "protein_g", "proteins", "proteins_g"}:
            pre_normalized["protein_g"] = round(num / 1000.0, 4) if unit == "mg" else num
        else:
            pre_normalized[key] = num

    normalized = normalize_nutrition_units(pre_normalized)
    for extra_key in ("added_sugars_g", "trans_fat_g"):
        if extra_key in pre_normalized:
            normalized[extra_key] = pre_normalized[extra_key]
    return normalized


def validate_extraction(result: ProductExtractionResult) -> ProductExtractionResult:
    """Apply all deterministic validators and normalizers to a structured extraction."""
    updates: dict[str, object] = {}

    if result.ingredients.value is not None:
        cleaned_ing = filter_ingredient_tokens(result.ingredients.value)
        updates["ingredients"] = result.ingredients.model_copy(
            update={"value": cleaned_ing or None}
        )
        if not cleaned_ing:
            updates["ingredients"] = ExtractedField()

    updates["net_quantity"] = validate_net_quantity_field(result.net_quantity)
    updates["manufacture_date"] = validate_date_field(result.manufacture_date, "mfg")
    updates["expiry_date"] = validate_date_field(result.expiry_date, "exp")
    mrp_f, mrp_val_f = validate_mrp_fields(result.mrp, result.mrp_value)
    updates["mrp"] = mrp_f
    updates["mrp_value"] = mrp_val_f
    updates["fssai_license_number"] = validate_fssai_field(result.fssai_license_number)
    updates["barcode"] = validate_extracted_barcode(result.barcode)
    updates["other_certifications"] = validate_certifications(result.other_certifications)
    if result.nutrition_per_100g.value:
        norm_100 = normalize_nutrition_dict(result.nutrition_per_100g.value)
        updates["nutrition_per_100g"] = (
            result.nutrition_per_100g.model_copy(update={"value": norm_100})
            if norm_100
            else ExtractedField()
        )
    if result.nutrition_per_serving.value:
        norm_serv = normalize_nutrition_dict(result.nutrition_per_serving.value)
        updates["nutrition_per_serving"] = (
            result.nutrition_per_serving.model_copy(update={"value": norm_serv})
            if norm_serv
            else ExtractedField()
        )

    # Reject literal label words accidentally extracted as batch_number.
    if result.batch_number.value is not None:
        batch_val = result.batch_number.value.strip()
        if batch_val.casefold() in {"no", "no.", "number", "date", "lot", "batch", "n/a", "na"}:
            updates["batch_number"] = ExtractedField(
                value=None,
                confidence=None,
                source=result.batch_number.source,
                image_index=result.batch_number.image_index,
                region=result.batch_number.region,
                validation_note="Rejected placeholder batch token",
            )

    candidate = result.model_copy(update=updates)

    # Deterministically verify/refine food vs cosmetic classification when strong signals exist.
    detected = detect_product_type(
        {
            "product_name": candidate.product_name.value,
            "brand": candidate.brand.value,
            "ingredients": candidate.ingredients.value or [],
            "raw_ocr_text": candidate.raw_ocr_text,
            "cdsco_license_number": candidate.cdsco_license_number.value,
            "fssai_license_number": candidate.fssai_license_number.value,
            "nutrition_facts": candidate.nutrition_per_100g.value or {},
            "category": candidate.category.value,
        }
    )
    internal_cat = to_internal_category(detected)
    if internal_cat and candidate.category.value != internal_cat:
        cat_field = candidate.category.model_copy(
            update={
                "value": internal_cat,
                "confidence": candidate.category.confidence or "medium",
                "source": candidate.category.source or "deterministic_classifier",
            }
        )
        candidate = candidate.model_copy(update={"category": cat_field})
    if candidate.category.value == "cosmetic":
        candidate = candidate.model_copy(
            update={
                "nutrition_per_100g": ExtractedField(),
                "nutrition_per_serving": ExtractedField(),
            }
        )

    return candidate
