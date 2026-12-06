"""Single source of truth for deterministic food vs. cosmetics classification."""

from collections.abc import Mapping, Sequence
import re
from typing import Any, Literal, Optional


_COSMETIC_TITLE_AND_TAG_RE = re.compile(
    r"\b(?:"
    r"shampoo|conditioner|hair[\s\-]*oil|hair[\s\-]*mask|serum|"
    r"face[\s\-]*wash|cleanser|moisturi[sz]er|lotion|"
    r"sunscreen|spf\s*\d*|soap|body[\s\-]*wash|shower[\s\-]*gel|"
    r"deodorant|perfume|lip[\s\-]*balm|lipstick|kajal|mascara|"
    r"toner|scrub|cosmetic|cosmetics|skin[\s\-]*care|skincare|"
    r"hair[\s\-]*care|haircare|personal[\s\-]*care|body[\s\-]*care|"
    r"toiletry|toiletries|hygiene|beauty|toothpaste"
    r")\b",
    re.IGNORECASE,
)

# Standalone 'cream' must ignore culinary food creams (ice cream, sour cream, whipped cream, etc.).
_COSMETIC_CREAM_RE = re.compile(
    r"(?<!\bice\s)(?<!\bsour\s)(?<!\bwhipped\s)(?<!\bheavy\s)(?<!\bfresh\s)(?<!\bdouble\s)\bcreams?\b"
    r"(?!\s+(?:biscuit|biscuits|cracker|crackers|cheese|soup|soda|wafer|wafers))",
    re.IGNORECASE,
)

_INCI_CORE_RE = re.compile(
    r"\b(?:"
    r"aqua|sodium\s+laureth\s+sulfate|sodium\s+lauryl\s+sulfate|"
    r"cocamidopropyl\s+betaine|dimethicone|cetyl\s+alcohol|stearyl\s+alcohol|"
    r"cetearyl\s+alcohol|phenoxyethanol|methylparaben|propylparaben|"
    r"[a-z]*parabens?|niacinamide|salicylic\s+acid|hyaluronic\s+acid|"
    r"parfum|ci\s*77891|cdsco"
    r")\b",
    re.IGNORECASE,
)

_FOOD_STRONG_TERMS_RE = re.compile(
    r"\b(?:"
    r"sugar|wheat\s+flour|milk\s+solids|edible\s+vegetable\s+oil|"
    r"spices|cocoa|peanuts|peanut\s+butter|biscuit|biscuits|"
    r"snack|snacks|beverage|beverages|chocolate|rolled\s+oats|oats|"
    r"muesli|noodles|masala|cereal|cereals|chips|juice|yogurt"
    r")\b",
    re.IGNORECASE,
)

_FOOD_SALT_RE = re.compile(r"\b(?:edible\s+)?(?:common\s+)?salt\b", re.IGNORECASE)
_FSSAI_TEXT_RE = re.compile(r"\bfssai\b", re.IGNORECASE)
_NUTRITION_KEYS = (
    "energy_kcal",
    "energy-kcal_100g",
    "energy_kcal_100g",
    "energy-kj_100g",
    "energy_kj",
    "protein_g",
    "proteins_100g",
    "carbohydrates_g",
    "carbohydrates_100g",
)


def normalize_product_type(value: object) -> Optional[Literal["food", "cosmetics"]]:
    """Normalize internal or external category strings to 'food' or 'cosmetics'."""
    if not isinstance(value, str):
        return None
    low = value.strip().casefold()
    if low in {
        "cosmetic",
        "cosmetics",
        "personal care",
        "personal-care",
        "skincare",
        "skin-care",
        "haircare",
        "hair-care",
    }:
        return "cosmetics"
    if low in {"food", "foods", "beverage", "beverages", "snack", "snacks"}:
        return "food"
    return None


def to_internal_category(product_type: Optional[str]) -> Optional[Literal["food", "cosmetic"]]:
    """Map canonical product_type ('food' / 'cosmetics') to legacy DB category ('food' / 'cosmetic')."""
    normalized = normalize_product_type(product_type)
    if normalized == "cosmetics":
        return "cosmetic"
    if normalized == "food":
        return "food"
    return None


def _as_text_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        stripped = value.strip()
        return [stripped] if stripped else []
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _has_food_nutriments(record: Mapping[str, Any]) -> bool:
    for field in ("nutriments", "nutrition_facts", "nutrition_per_100g"):
        data = record.get(field)
        if not isinstance(data, Mapping):
            continue
        for key in _NUTRITION_KEYS:
            val = data.get(key)
            if val is not None and not isinstance(val, bool):
                try:
                    if float(val) > 0:
                        return True
                except (TypeError, ValueError):
                    continue
    return False


def detect_product_type(record: Mapping[str, Any]) -> Optional[Literal["food", "cosmetics"]]:
    """Return 'cosmetics' or 'food' when clear signals exist, or None when genuinely ambiguous."""
    if not isinstance(record, Mapping):
        return None

    source = str(
        record.get("source")
        or record.get("_safescan_source")
        or ""
    ).strip().casefold()

    title_and_tags = " ".join(
        [
            *_as_text_list(record.get("product_name")),
            *_as_text_list(record.get("product_name_en")),
            *_as_text_list(record.get("name")),
            *_as_text_list(record.get("generic_name")),
            *_as_text_list(record.get("brands")),
            *_as_text_list(record.get("brand")),
            *_as_text_list(record.get("categories")),
            *_as_text_list(record.get("categories_tags")),
            *_as_text_list(record.get("categories_hierarchy")),
            *_as_text_list(record.get("_safescan_inferred_category")),
        ]
    )

    ingredients_parts = [
        *_as_text_list(record.get("ingredients_text")),
        *_as_text_list(record.get("ingredients_text_en")),
        *_as_text_list(record.get("ingredients")),
    ]
    ingredients_blob = " ".join(ingredients_parts)
    ocr_blob = " ".join(
        [
            *_as_text_list(record.get("raw_ocr_text")),
            *_as_text_list(record.get("ocr_text")),
            *_as_text_list(record.get("packaging_text")),
        ]
    )
    full_blob = " ".join(part for part in (title_and_tags, ingredients_blob, ocr_blob) if part)

    has_cdsco = bool(
        str(record.get("cdsco_license_number") or record.get("cdsco_license") or "").strip()
    )
    has_cosmetic_terms = bool(
        _COSMETIC_TITLE_AND_TAG_RE.search(full_blob)
        or _COSMETIC_CREAM_RE.search(title_and_tags)
    )
    has_inci = bool(_INCI_CORE_RE.search(full_blob))
    cosmetic_signal = has_cdsco or has_cosmetic_terms or has_inci

    has_fssai = bool(
        str(record.get("fssai_license_number") or record.get("fssai") or "").strip()
        or _FSSAI_TEXT_RE.search(full_blob)
    )
    has_nutrients = _has_food_nutriments(record)
    has_food_terms = bool(
        _FOOD_STRONG_TERMS_RE.search(full_blob)
        or (not cosmetic_signal and _FOOD_SALT_RE.search(ingredients_blob))
    )
    food_signal = has_fssai or (has_food_terms and not cosmetic_signal) or (
        has_nutrients and not has_inci and not has_cosmetic_terms and not has_cdsco
    )

    # Strong cosmetic signals override OFF source defaults unconditionally.
    if cosmetic_signal:
        # Only override strong cosmetic tag/INCI if unequivocal food proof (FSSAI + food terms without INCI) wins.
        if has_fssai and has_nutrients and has_food_terms and not has_inci and not has_cdsco:
            return "food"
        return "cosmetics"

    # Source is Open Beauty Facts unless proven misfiled by strong food indicators.
    if source in {"obf", "openbeautyfacts"}:
        if has_fssai or (has_nutrients and has_food_terms):
            return "food"
        return "cosmetics"

    if food_signal:
        return "food"

    # Respect explicit cosmetic hints if supplied cleanly without conflicting food proof.
    for key in ("product_type", "category", "product_category", "requested_category"):
        explicit = normalize_product_type(record.get(key))
        if explicit == "cosmetics":
            return "cosmetics"
        if explicit == "food" and (source not in {"off", "openfoodfacts"} or ingredients_blob or has_nutrients):
            # Do not trust a bare OFF stub default of category='food' when neither food terms nor nutrients exist.
            return "food"

    return None


def classify_product_type(record: Mapping[str, Any]) -> Literal["food", "cosmetics"]:
    """Single deterministic product_type classifier returning 'food' or 'cosmetics'."""
    detected = detect_product_type(record)
    if detected is not None:
        return detected
    explicit = normalize_product_type(
        record.get("product_type")
        or record.get("category")
        or record.get("requested_category")
    )
    return explicit or "food"


_SUB_CATEGORY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("potato_chips", re.compile(r"\b(?:potato[\s\-_]*chips|crisps|chips|namkeen)\b", re.I)),
    ("noodles", re.compile(r"\b(?:instant[\s\-_]*noodles|noodles|ramen|vermicelli|pasta)\b", re.I)),
    ("cereals_oats", re.compile(r"\b(?:breakfast[\s\-_]*cereals?|oatmeal|rolled[\s\-_]*oats|oats|muesli|granola|cereals?)\b", re.I)),
    ("biscuits_cookies", re.compile(r"\b(?:biscuits?|cookies?|crackers?|wafers?)\b", re.I)),
    ("nut_butter", re.compile(r"\b(?:peanut[\s\-_]*butter|almond[\s\-_]*butter|nut[\s\-_]*butter|spread)\b", re.I)),
    ("chocolate", re.compile(r"\b(?:dark[\s\-_]*chocolate|milk[\s\-_]*chocolate|chocolate[\s\-_]*bars?|chocolate)\b", re.I)),
    ("beverage_juice", re.compile(r"\b(?:fruit[\s\-_]*juice|juice|nectar)\b", re.I)),
    ("beverage_soda", re.compile(r"\b(?:soda|soft[\s\-_]*drinks?|cola|carbonated[\s\-_]*drinks?|energy[\s\-_]*drinks?)\b", re.I)),
    ("dairy_yogurt", re.compile(r"\b(?:yogurt|yoghurt|curd|dahi)\b", re.I)),
    ("shampoo", re.compile(r"\b(?:shampoos?)\b", re.I)),
    ("conditioner", re.compile(r"\b(?:hair[\s\-_]*conditioners?|conditioners?)\b", re.I)),
    ("face_wash_cleanser", re.compile(r"\b(?:face[\s\-_]*wash(?:es)?|facial[\s\-_]*cleansers?|cleansers?)\b", re.I)),
    ("serum", re.compile(r"\b(?:face[\s\-_]*serums?|serums?)\b", re.I)),
    ("sunscreen", re.compile(r"\b(?:sunscreens?|sunblocks?|spf[\s\-_]*creams?)\b", re.I)),
    ("moisturizer_cream", re.compile(r"\b(?:moisturi[sz]ers?|lotions?|face[\s\-_]*creams?|barrier[\s\-_]*creams?|day[\s\-_]*creams?|night[\s\-_]*creams?|skin[\s\-_]*creams?|creams?)\b", re.I)),
    ("body_wash_soap", re.compile(r"\b(?:body[\s\-_]*wash(?:es)?|shower[\s\-_]*gels?|soaps?|hand[\s\-_]*wash(?:es)?)\b", re.I)),
    ("toothpaste", re.compile(r"\b(?:toothpastes?|dental[\s\-_]*gels?)\b", re.I)),
    ("deodorant", re.compile(r"\b(?:deodorants?|antiperspirants?)\b", re.I)),
)

_GENERIC_CATEGORIES = {
    "",
    "food",
    "foods",
    "cosmetic",
    "cosmetics",
    "snack",
    "snacks",
    "groceries",
    "plant-based-foods",
    "plant-based-foods-and-beverages",
    "personal-care",
    "personal care",
    "skincare",
    "skin-care",
    "haircare",
    "hair-care",
    "beauty",
    "beverages",
    "unknown",
    "other",
}


def infer_sub_category(
    *,
    sub_category: Optional[str] = None,
    categories_tags: Sequence[str] = (),
    product_name: Optional[str] = None,
    category: Optional[str] = None,
) -> Optional[str]:
    """Deterministically normalize or infer a canonical product sub_category."""
    if sub_category and sub_category.strip():
        cleaned = re.sub(r"[\s\-]+", "_", sub_category.strip().lower()).strip("_")
        for canonical, pattern in _SUB_CATEGORY_PATTERNS:
            if pattern.search(sub_category):
                return canonical
        if cleaned and cleaned not in _GENERIC_CATEGORIES:
            return cleaned

    tags = [
        str(tag).split(":", 1)[-1].replace("-", " ").strip()
        for tag in categories_tags
        if tag
    ]
    for candidate_text in [*reversed(tags), product_name or "", category or ""]:
        if not candidate_text or candidate_text.strip().lower() in _GENERIC_CATEGORIES:
            continue
        for canonical, pattern in _SUB_CATEGORY_PATTERNS:
            if pattern.search(candidate_text):
                return canonical

    for tag in reversed(tags):
        norm = re.sub(r"[\s\-]+", "_", tag.lower()).strip("_")
        if norm and norm not in _GENERIC_CATEGORIES:
            return norm

    return None
