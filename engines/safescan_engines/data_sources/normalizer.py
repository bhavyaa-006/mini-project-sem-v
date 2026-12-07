from collections.abc import Mapping
import math
import re
from typing import Any, Literal, Sequence

from safescan_engines.classifier import (
    classify_product_type,
    detect_product_type,
    normalize_product_type,
)
from safescan_engines.health.ingredient_matcher import filter_ingredient_tokens, split_ingredients
from safescan_engines.schemas import NormalizedProduct, NutrientProfile, ProductDomain


FIELDS_TO_REQUEST = "code,product_name,brands,categories_tags,ingredients_text,nutriments"

COSMETIC_TAG_KEYWORDS = (
    "cosmetics",
    "cosmetic",
    "skin-care",
    "skincare",
    "hair-care",
    "haircare",
    "body-care",
    "body-wash",
    "personal-care",
    "shampoo",
    "conditioner",
    "soap",
    "lotion",
    "creams",
    "cream",
    "moisturizer",
    "moisturiser",
    "face-wash",
    "cleanser",
    "sunscreen",
    "serum",
    "deodorant",
    "makeup",
    "perfume",
    "toiletry",
    "toiletries",
    "hygiene",
    "beauty",
)

_INDIAN_BRAND_RE = re.compile(
    r"\b(?:"
    r"amul|britannia|parle|haldiram|dabur|patanjali|himalaya|"
    r"mamaearth|wow\s*skin|plum|biotique|lakme|minimalist|pilgrim|"
    r"forest\s*essentials|kama\s*ayurveda|lotus\s*herbals|"
    r"indulekha|kesh\s*king|sunfeast|aashirvaad|mtr|tata|"
    r"marico|parachute|godrej|emami|boroplus|nykaa|"
    r"sugar\s*cosmetics|paper\s*boat|epigamia|slurrp\s*farm|"
    r"yogabar|pintola|fortune|mother\s*dairy|nandini|balaji|bikano|"
    r"clinic\s*plus|dettol"
    r")\b",
    re.IGNORECASE,
)


def is_indian_market_product(
    *,
    barcode: object = None,
    brand: object = None,
    countries_tags: Sequence[object] = (),
    record: Mapping[str, object] | None = None,
) -> bool:
    """Detect whether a barcode, brand, or catalog record represents an Indian market product."""
    raw_code = str(
        barcode
        or (record.get("code") or record.get("barcode") if record else "")
        or ""
    ).strip()
    digits = re.sub(r"\D", "", raw_code)
    if digits.startswith("890") and len(digits) >= 8:
        return True

    tag_blobs: list[str] = [str(t).strip().casefold() for t in countries_tags if t]
    if record:
        for key in ("countries_tags", "countries_hierarchy", "origins_tags", "countries", "country_of_origin", "origins"):
            val = record.get(key)
            if isinstance(val, str) and val.strip():
                tag_blobs.append(val.strip().casefold())
            elif isinstance(val, (list, tuple, set)):
                tag_blobs.extend(str(item).strip().casefold() for item in val if item)
    joined_tags = " ".join(tag_blobs)
    if "en:india" in joined_tags or re.search(r"\bindia\b", joined_tags):
        return True

    brand_blob = " ".join(
        str(val).strip()
        for val in (
            brand,
            record.get("brands") if record else None,
            record.get("brand") if record else None,
            record.get("product_name") if record else None,
            record.get("name") if record else None,
        )
        if val
    )
    if brand_blob and _INDIAN_BRAND_RE.search(brand_blob):
        return True

    return False


def is_cosmetic_product(
    *,
    source: object = None,
    product_name: object = None,
    ingredients_text: object = None,
    ingredients: Sequence[str] = (),
    raw_text: object = None,
    cdsco_license: object = None,
    tags: object = None,
) -> bool:
    """Delegate cosmetic detection to the unified classifier."""
    return (
        detect_product_type(
            {
                "source": source,
                "product_name": product_name,
                "ingredients_text": ingredients_text,
                "ingredients": list(ingredients),
                "raw_ocr_text": raw_text,
                "cdsco_license_number": cdsco_license,
                "categories_tags": tags if isinstance(tags, (list, tuple, set)) else [tags] if tags else [],
            }
        )
        == "cosmetics"
    )


def _safe_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed) or parsed < 0:
        return None
    return parsed


def _first_number(data: Mapping[str, object], *keys: str) -> float | None:
    for key in keys:
        parsed = _safe_float(data.get(key))
        if parsed is not None:
            return parsed
    return None


def normalize_nutrition_units(nutriments: Mapping[str, object]) -> dict[str, float]:
    """Normalize per-100g OFF and web/Vision nutrients with consistent unit conversions."""
    if not isinstance(nutriments, Mapping):
        return {}

    normalized: dict[str, float] = {}
    energy_kcal = _first_number(
        nutriments, "energy-kcal_100g", "energy_kcal_100g", "energy-kcal", "energy_kcal"
    )
    energy_kj = _first_number(
        nutriments, "energy-kj_100g", "energy_kj_100g", "energy_100g", "energy-kj", "energy_kj"
    )
    if energy_kcal is None and energy_kj is not None:
        energy_kcal = round(energy_kj / 4.184, 3)
    elif energy_kj is None and energy_kcal is not None:
        energy_kj = round(energy_kcal * 4.184, 3)
    if energy_kcal is not None:
        normalized["energy_kcal"] = energy_kcal
    if energy_kj is not None:
        normalized["energy_kj"] = energy_kj

    sodium_mg = _first_number(
        nutriments, "sodium-mg_100g", "sodium_mg_100g", "sodium-mg", "sodium_mg"
    )
    if sodium_mg is None:
        sodium_g = _first_number(nutriments, "sodium_100g", "sodium_g", "sodium")
        if sodium_g is not None:
            sodium_mg = round(sodium_g * 1000.0, 3)
    salt_g = _first_number(nutriments, "salt_100g", "salt_g", "salt")
    if salt_g is None and sodium_mg is not None:
        salt_g = round((sodium_mg / 1000.0) * 2.5, 4)
    elif sodium_mg is None and salt_g is not None:
        sodium_mg = round((salt_g / 2.5) * 1000.0, 3)
    if sodium_mg is not None:
        normalized["sodium_mg"] = sodium_mg
    if salt_g is not None:
        normalized["salt_g"] = salt_g

    mappings = (
        ("fat_g", ("fat_100g", "total-fat_100g", "total_fat_g", "fat_g", "fat")),
        ("saturated_fat_g", ("saturated-fat_100g", "saturated_fat_100g", "saturated_fat_g", "saturated-fat")),
        ("trans_fat_g", ("trans-fat_100g", "trans_fat_100g", "trans_fat_g", "trans-fat")),
        ("carbohydrates_g", ("carbohydrates_100g", "carbohydrate_100g", "carbohydrates_g", "carbohydrates", "carbohydrate")),
        ("sugars_g", ("sugars_100g", "sugar_100g", "total-sugars_100g", "total_sugars_100g", "sugars_g", "total_sugars_g", "sugars", "sugar")),
        ("added_sugars_g", ("added-sugars_100g", "added_sugars_100g", "added_sugars_g", "added-sugars")),
        ("fiber_g", ("fiber_100g", "fibers_100g", "fiber_g", "fiber", "fibers")),
        ("protein_g", ("proteins_100g", "protein_100g", "proteins_g", "protein_g", "proteins", "protein")),
    )
    for target, keys in mappings:
        val = _first_number(nutriments, *keys)
        if val is not None:
            normalized[target] = val

    fvl = _first_number(
        nutriments,
        "fruits-vegetables-nuts-estimate-from-ingredients_100g",
        "fruits-vegetables-nuts_100g",
        "fruits_vegetables_nuts_100g",
        "fruits-vegetables-nuts-estimate_100g",
        "fvl_percent",
    )
    if fvl is not None:
        normalized["fvl_percent"] = min(100.0, max(0.0, fvl))

    return normalized


def _has_cosmetic_tags(product: Mapping[str, object]) -> bool:
    parts: list[str] = []
    for key in ("categories_tags", "categories_hierarchy", "categories"):
        raw = product.get(key)
        if isinstance(raw, str):
            parts.append(raw.casefold())
        elif isinstance(raw, (list, tuple, set)):
            parts.extend(str(item).casefold() for item in raw)
    joined = " ".join(parts)
    return any(keyword in joined for keyword in COSMETIC_TAG_KEYWORDS)


def _is_empty_value(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        stripped = value.strip()
        return not stripped or stripped.casefold() in {"unknown", "none", "null"}
    if isinstance(value, (list, tuple, set, dict, Mapping)):
        return len(value) == 0
    return False


def merge_product_records(
    existing: Mapping[str, object],
    incoming: Mapping[str, object],
    *,
    prefer_existing_scalars: bool = True,
) -> dict[str, Any]:
    """Bidirectionally coalesce non-destructive fields across Tier 1, Tier 2, and Tier 3."""
    merged: dict[str, Any] = dict(existing)

    # Combine ingredients text safely without duplicates or metrology metadata.
    existing_ing = str(
        existing.get("ingredients_text") or existing.get("ingredients_text_en") or ""
    )
    incoming_ing = str(
        incoming.get("ingredients_text") or incoming.get("ingredients_text_en") or ""
    )
    if existing_ing or incoming_ing:
        combined_tokens = filter_ingredient_tokens(
            [*split_ingredients(existing_ing), *split_ingredients(incoming_ing)]
        )
        if combined_tokens:
            merged["ingredients_text"] = ", ".join(combined_tokens)
            merged["ingredients_text_en"] = merged["ingredients_text"]

    # Coalesce nutriments dictionary non-destructively (keep existing non-null keys, fill gaps).
    existing_nutriments = (
        {
            k: v
            for k, v in existing["nutriments"].items()
            if v is not None and not isinstance(v, bool)
        }
        if isinstance(existing.get("nutriments"), Mapping)
        else {}
    )
    incoming_nutriments = (
        {
            k: v
            for k, v in incoming["nutriments"].items()
            if v is not None and not isinstance(v, bool)
        }
        if isinstance(incoming.get("nutriments"), Mapping)
        else {}
    )
    if existing_nutriments or incoming_nutriments:
        merged["nutriments"] = {**incoming_nutriments, **existing_nutriments}

    # Merge provenance URL & web-field lists cleanly.
    for list_key in ("_safescan_source_urls", "_safescan_web_fields"):
        existing_list = existing.get(list_key)
        incoming_list = incoming.get(list_key)
        if isinstance(existing_list, list) or isinstance(incoming_list, list):
            merged[list_key] = list(
                dict.fromkeys(
                    [
                        *(existing_list if isinstance(existing_list, list) else []),
                        *(incoming_list if isinstance(incoming_list, list) else []),
                    ]
                )
            )

    skip_keys = {
        "ingredients_text",
        "ingredients_text_en",
        "nutriments",
        "_safescan_source_urls",
        "_safescan_web_fields",
        "_safescan_source",
    }
    for key, value in incoming.items():
        if key in skip_keys:
            continue
        if isinstance(value, Mapping) and isinstance(merged.get(key), Mapping):
            sub_clean = {k: v for k, v in value.items() if not _is_empty_value(v)}
            merged[key] = (
                {**sub_clean, **merged[key]}
                if prefer_existing_scalars
                else {**merged[key], **sub_clean}
            )
        elif not _is_empty_value(value) and (
            not prefer_existing_scalars or _is_empty_value(merged.get(key))
        ):
            merged[key] = value

    # Preserve Tier 2 web provenance if web search enriched sparse Tier 1 data.
    existing_source = existing.get("_safescan_source")
    incoming_source = incoming.get("_safescan_source")
    if _is_empty_value(existing_source) and not _is_empty_value(incoming_source):
        merged["_safescan_source"] = incoming_source
    elif (
        incoming_source == "web_search"
        and _is_empty_value(existing_ing)
        and not existing_nutriments
        and (not _is_empty_value(incoming_ing) or bool(incoming_nutriments))
    ):
        merged["_safescan_source"] = "web_search"

    return merged


def _category(product: dict) -> str | None:
    tags = product.get("categories_tags")
    if isinstance(tags, list):
        for tag in reversed(tags):
            category = str(tag).removeprefix("en:").strip()
            if category:
                return category
    return None


def normalize_off_product(
    payload: dict,
    domain: ProductDomain = ProductDomain.FOOD,
    source: Literal["off", "obf", "opf", "web_search"] = "off",
) -> NormalizedProduct | None:
    status = payload.get("status")
    if status not in (1, "1") or "product" not in payload:
        return None
    product = payload.get("product")
    if not isinstance(product, dict):
        return None

    detected_type = classify_product_type({**product, "source": source, "requested_category": domain.value})
    inferred_domain = (
        ProductDomain.COSMETIC if detected_type == "cosmetics" else ProductDomain.FOOD
    )

    ingredients_raw = product.get("ingredients_text")
    if not isinstance(ingredients_raw, str) or not ingredients_raw.strip():
        ingredients_raw = None

    nutrients = None
    if inferred_domain == ProductDomain.FOOD:
        raw_nutriments = product.get("nutriments")
        nutriments = normalize_nutrition_units(
            raw_nutriments if isinstance(raw_nutriments, Mapping) else {}
        )
        nutrients = NutrientProfile(
            energy_kcal=nutriments.get("energy_kcal"),
            sugars_g=nutriments.get("sugars_g"),
            saturated_fat_g=nutriments.get("saturated_fat_g"),
            sodium_mg=nutriments.get("sodium_mg"),
            fiber_g=nutriments.get("fiber_g"),
            protein_g=nutriments.get("protein_g"),
            fvl_percent=nutriments.get("fvl_percent"),
        )

    barcode = product.get("code") or payload.get("code")
    return NormalizedProduct(
        barcode=str(barcode) if barcode is not None else None,
        name=str(product["product_name"]).strip() if isinstance(product.get("product_name"), str) and product["product_name"].strip() else None,
        brand=str(product["brands"]).strip() if isinstance(product.get("brands"), str) and product["brands"].strip() else None,
        domain=inferred_domain,
        category=_category(product),
        ingredients_raw=ingredients_raw,
        ingredients_list=split_ingredients(ingredients_raw) if ingredients_raw else [],
        nutrients=nutrients,
        source=source,
    )