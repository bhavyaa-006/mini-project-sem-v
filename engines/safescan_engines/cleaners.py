"""Deterministic output post-processor for product lookup & extraction records."""

from collections.abc import Mapping, Sequence
import re
from typing import Any, Optional

from safescan_engines.health.ingredient_matcher import (
    is_non_ingredient_metadata,
    split_ingredients,
)

_NULL_LIKE_VALUES = {
    "",
    "n/a",
    "na",
    "n.a.",
    "not available",
    "not applicable",
    "not stated",
    "not specified",
    "not mentioned",
    "none",
    "null",
    "nil",
    "unknown",
    "see pack",
    "see package",
    "see bottle",
    "see label",
    "refer pack",
    "refer to pack",
    "refer label",
    "-",
    "--",
    "---",
}

_TITLE_PREFIX_RE = re.compile(r"^\s*buy\s+", re.IGNORECASE)
_TITLE_SEO_SUFFIX_RE = re.compile(
    r"(?:"
    r"\s+online\s+(?:at\s+best\s+price\s+)?(?:in\s+india\s*)?(?:\||-|–|:).*$"
    r"|\s+at\s+best\s+price(?:\s+in\s+india)?(?:\s*[\|\-–:].*)?$"
    r"|\s+online(?:\s+in\s+india)?(?:\s*[\|\-–].*)?$"
    r"|\s*[\|\-–]\s*(?:nykaa|purplle|tira(?:\s*beauty)?|bigbasket|blinkit|zepto|jiomart|amazon(?:\.in)?|1mg|flipkart|myntra).*$"
    r"|\s*(?:\(\s*(?:pack|set|combo)\s+of\s+\d+\s*\)|[\-–]\s*pack\s+of\s+\d+)\s*$"
    r")",
    re.IGNORECASE,
)

_ING_HEADER_RE = re.compile(
    r"^\s*(?:key\s+ingredients?|active\s+ingredients?|ingredients?|composition|inci|contains)\s*[:\-]\s*",
    re.IGNORECASE,
)
_STRAY_URL_RE = re.compile(r"(?:https?://|www\.)", re.IGNORECASE)

_CANONICAL_UNIT_MAP = {
    "g": "g",
    "gm": "g",
    "gms": "g",
    "gram": "g",
    "grams": "g",
    "kg": "kg",
    "kgs": "kg",
    "kilogram": "kg",
    "kilograms": "kg",
    "ml": "ml",
    "mls": "ml",
    "l": "L",
    "ltr": "L",
    "ltrs": "L",
    "litre": "L",
    "litres": "L",
    "liter": "L",
    "liters": "L",
}
_NET_QTY_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(g|gms?|grams?|kg|kgs?|kilograms?|ml|mls?|ltrs?|litres?|liters?|l)\b",
    re.IGNORECASE,
)
_RUPEE_RE = re.compile(r"(?:₹|rs\.?|inr)?\s*(\d[\d,]*(?:\.\d{1,2})?)", re.IGNORECASE)


def clean_nullable_scalar(value: Any) -> Optional[str]:
    """Normalize empty/placeholder strings like 'N/A', 'Not Available', 'See pack' to None."""
    if value is None or isinstance(value, bool):
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    if text.casefold() in _NULL_LIKE_VALUES:
        return None
    return text or None


def clean_product_title_and_brand(
    title: Optional[str],
    brand: Optional[str] = None,
) -> tuple[Optional[str], Optional[str]]:
    """Strip e-commerce SEO suffixes ('Buy ... Online | Nykaa', '- Pack of 1', etc.)."""
    cleaned_brand = clean_nullable_scalar(brand)
    if cleaned_brand:
        cleaned_brand = _TITLE_SEO_SUFFIX_RE.sub("", cleaned_brand).strip(" |-–:,.")
        cleaned_brand = clean_nullable_scalar(cleaned_brand)

    cleaned_title = clean_nullable_scalar(title)
    if cleaned_title:
        # Iteratively strip multi-part SEO tails like "Buy X Online at Best Price | Nykaa"
        prev = None
        while prev != cleaned_title:
            prev = cleaned_title
            if _TITLE_PREFIX_RE.match(cleaned_title) and (
                "online" in cleaned_title.casefold()
                or "nykaa" in cleaned_title.casefold()
                or "bigbasket" in cleaned_title.casefold()
                or "amazon" in cleaned_title.casefold()
                or "best price" in cleaned_title.casefold()
            ):
                cleaned_title = _TITLE_PREFIX_RE.sub("", cleaned_title).strip()
            cleaned_title = _TITLE_SEO_SUFFIX_RE.sub("", cleaned_title).strip(" |-–:,")
        cleaned_title = clean_nullable_scalar(cleaned_title)

    return cleaned_title, cleaned_brand


def sanitize_ingredients_list(tokens: Sequence[str] | str | None) -> list[str]:
    """Trim whitespace/periods, remove headers & stray non-ingredients, and dedupe preserving order."""
    if tokens is None:
        return []
    if isinstance(tokens, str):
        raw_items = split_ingredients(tokens)
    else:
        raw_items = [str(item) for item in tokens]

    seen_lower: set[str] = set()
    cleaned_out: list[str] = []
    for raw in raw_items:
        item = re.sub(r"\s+", " ", str(raw)).strip()
        item = _ING_HEADER_RE.sub("", item).strip()
        item = item.strip(" \t\r\n.;,")
        if not item:
            continue
        if item.casefold() in _NULL_LIKE_VALUES:
            continue
        if _STRAY_URL_RE.search(item) or is_non_ingredient_metadata(item):
            continue
        key = item.casefold()
        if key in seen_lower:
            continue
        seen_lower.add(key)
        cleaned_out.append(item)
    return cleaned_out


def format_mrp_rupees(value: Any) -> Optional[str]:
    """Normalize Indian MRP strings to '₹<amount>' (e.g., 'Rs. 349.00' -> '₹349')."""
    text = clean_nullable_scalar(value)
    if not text:
        return None
    # Preserve clean already-canonical strings such as '₹499.00' or '₹349'
    if re.fullmatch(r"₹\d+(?:\.\d{1,2})?", text):
        return text
    match = _RUPEE_RE.search(text)
    if not match:
        return text
    num_str = match.group(1).replace(",", "")
    if num_str.endswith(".00"):
        num_str = num_str[:-3]
    return f"₹{num_str}"


def format_net_quantity(value: Any) -> Optional[str]:
    """Normalize net weight/volume to canonical '<num> <unit>' (e.g., '180ml' -> '180 ml')."""
    text = clean_nullable_scalar(value)
    if not text:
        return None
    match = _NET_QTY_RE.search(text)
    if not match:
        return text
    num = match.group(1)
    unit = _CANONICAL_UNIT_MAP.get(match.group(2).casefold(), match.group(2).lower())
    return f"{num} {unit}"


def build_clean_sources(
    *source_groups: Sequence[str] | str | None,
) -> list[str]:
    """Deduplicate catalog names and HTTP URLs into a clean provenance list."""
    seen: set[str] = set()
    sources: list[str] = []
    for group in source_groups:
        if group is None:
            continue
        items = [group] if isinstance(group, str) else list(group)
        for item in items:
            cleaned = clean_nullable_scalar(item)
            if not cleaned or cleaned in seen:
                continue
            seen.add(cleaned)
            sources.append(cleaned)
    return sources


def clean_lookup_record(
    record: Mapping[str, Any],
    *,
    sources: Sequence[str] = (),
) -> dict[str, Any]:
    """Apply full deterministic post-processing cleanup to an extracted lookup dictionary."""
    out = dict(record)
    cleaned_name, cleaned_brand = clean_product_title_and_brand(
        out.get("product_name"), out.get("brand")
    )
    out["product_name"] = cleaned_name
    out["brand"] = cleaned_brand

    if "ingredients" in out:
        out["ingredients"] = sanitize_ingredients_list(out.get("ingredients"))
    if "ingredients_raw" in out:
        out["ingredients_raw"] = clean_nullable_scalar(out.get("ingredients_raw"))
    if "mrp" in out:
        out["mrp"] = format_mrp_rupees(out.get("mrp"))
    if "net_quantity" in out:
        out["net_quantity"] = format_net_quantity(out.get("net_quantity"))

    for key in (
        "category",
        "sub_category",
        "barcode",
        "manufacturer_name",
        "importer_name",
        "manufacturer_address",
        "consumer_care",
        "country_of_origin",
        "manufacture_date",
        "expiry_date",
        "shelf_life",
        "batch_number",
        "pao_months",
        "directions_for_use",
        "fssai_license",
        "cdsco_license",
        "skin_or_hair_type",
        "spf_or_pa_rating",
    ):
        if key in out:
            out[key] = clean_nullable_scalar(out.get(key))

    for nested_key in ("food_compliance", "cosmetic_compliance"):
        nested = out.get(nested_key)
        if isinstance(nested, Mapping):
            comp = dict(nested)
            if "mrp" in comp:
                comp["mrp"] = format_mrp_rupees(comp.get("mrp"))
            if "net_quantity" in comp:
                comp["net_quantity"] = format_net_quantity(comp.get("net_quantity"))
            for sub_k, sub_v in list(comp.items()):
                if sub_k not in {"mrp", "net_quantity"} and not isinstance(sub_v, (list, dict)):
                    comp[sub_k] = clean_nullable_scalar(sub_v)
            out[nested_key] = comp

    out["sources"] = build_clean_sources(sources, out.get("sources"), out.get("source_urls"))
    return out
