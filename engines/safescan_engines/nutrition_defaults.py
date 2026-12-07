"""Deterministic category-based food nutrition default imputation and sodium/salt sync."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import math
import re
from typing import Any, Optional

from safescan_engines.classifier import detect_product_type, normalize_product_type

# Keywords indicating product likely contains dietary fiber or added ingredients that negate plain defaults.
_FIBER_SOURCE_RE = re.compile(
    r"\b(?:"
    r"oats?|wheat|atta|maida|flour|bran|barley|millet|ragi|jowar|bajra|quinoa|rice|corn|maize|"
    r"almond|badam|cashew|kaju|pistachio|pista|walnut|peanut|groundnut|hazelnut|pecan|"
    r"chia|flax|sabja|basil\s+seed|sunflower\s+seed|pumpkin\s+seed|sesame|"
    r"cocoa|chocolate|choco|cacao|"
    r"apple|mango|strawberry|banana|berry|blueberry|raspberry|orange|pineapple|papaya|"
    r"guava|pomegranate|lychee|kiwi|peach|pear|grape|date|dates|fig|raisin|coconut\s+meat|"
    r"vegetable|spinach|tomato|carrot|beet|peas|lentil|dal|chickpea|besan|soy|soya|"
    r"inulin|chicory|psyllium|isabgol|cellulose|pectin|guar\s+gum|xanthan|gum\s+arabic|"
    r"pulp|pulpy|with\s+pulp|fruit\s+pieces|muesli|granola|cereal"
    r")\b",
    re.IGNORECASE,
)

# Keywords indicating added salt, spices, or savory flavoring (do NOT zero salt/sodium).
_SALT_OR_SPICE_RE = re.compile(
    r"\b(?:"
    r"salt|salted|iodised\s+salt|iodized\s+salt|rock\s+salt|black\s+salt|kala\s+namak|"
    r"sendha\s+namak|sea\s+salt|sodium\s+chloride|nacl|brine|"
    r"masala|spiced|spicy|jeera|cumin|mint|pudina|ginger|garlic|chilli|chili|pepper|"
    r"herbs|oregano|coriander|tadk[ae]|chaat|peri\s*peri|cheese|cheddar|mozzarella|"
    r"parmesan|feta|paneer\s+tikka|marinated|seasoned|pickled|cured|smoked"
    r")\b",
    re.IGNORECASE,
)

# Keywords indicating added sweeteners.
_ADDED_SWEETENER_RE = re.compile(
    r"\b(?:"
    r"sugar|sucrose|jaggery|gud|gur|honey|glucose|dextrose|fructose|corn\s+syrup|"
    r"invert\s+syrup|liquid\s+glucose|maltodextrin|caramel|sweetened|flavoured|flavored|"
    r"chocolate|strawberry|mango|rose|kesar|badam|elaichi|cardamom|vanilla|butterscotch"
    r")\b",
    re.IGNORECASE,
)

# Keywords indicating hydrogenated / trans fat sources.
_HYDROGENATED_FAT_RE = re.compile(
    r"\b(?:hydrogenated|partially\s+hydrogenated|vanaspati|margarine|shortening)\b",
    re.IGNORECASE,
)

# Non-dairy / compound-food exclusions so plain-category rules never fire on biscuits, plant milks, nut butters, etc.
_COMPOUND_OR_PLANT_EXCLUSION_RE = re.compile(
    r"\b(?:"
    r"biscuit|biscuits|cookie|cookies|wafer|wafers|cake|cakes|pastry|pastries|"
    r"bread|rusk|bun|muffin|donut|doughnut|croissant|"
    r"noodles?|pasta|macaroni|vermicelli|chips|crisps|namkeen|bhujia|sev|mixture|chikki|"
    r"chocolate|milk\s+chocolate|white\s+chocolate|dark\s+chocolate|bar|bars|candy|toffee|"
    r"ice\s*cream|kulfi|gelato|sorbet|milkshake|shake|smoothie|custard|pudding|kheer|"
    r"gulab\s+jamun|rasgulla|rasmalai|barfi|burfi|pedha|peda|laddu|ladoo|halwa|mithai|"
    r"oat\s+milk|almond\s+milk|soy\s+milk|soya\s+milk|coconut\s+milk|cashew\s+milk|rice\s+milk|"
    r"peanut\s+butter|almond\s+butter|cashew\s+butter|cocoa\s+butter|shea\s+butter|nut\s+butter|"
    r"nuggets?|burger|patty|patties|sausage|salami|breaded|crumbed|battered|"
    r"mayonnaise|mayo|soup|omelette\s+mix|premix|3\s*in\s*1|latte|cappuccino|whitener|creamer"
    r")\b",
    re.IGNORECASE,
)

# Category matchers (ordered from most specific to general).
_WATER_RE = re.compile(
    r"\b(?:"
    r"packaged\s+drinking\s+water|mineral\s+water|natural\s+mineral\s+water|"
    r"spring\s+water|drinking\s+water|bottled\s+water|alkaline\s+water|"
    r"soda\s+water|club\s+soda|sparkling\s+water|carbonated\s+water|plain\s+soda"
    r")\b",
    re.IGNORECASE,
)
_WATER_EXCLUSION_RE = re.compile(
    r"\b(?:coconut\s+water|rose\s+water|micellar\s+water|tonic\s+water|vitamin\s+water|glucose\s+water)\b",
    re.IGNORECASE,
)

_OIL_OR_GHEE_RE = re.compile(
    r"\b(?:"
    r"ghee|desi\s+ghee|cow\s+ghee|buffalo\s+ghee|a2\s+ghee|clarified\s+butter|"
    r"cooking\s+oil|edible\s+(?:vegetable\s+)?oil|vegetable\s+oil|"
    r"mustard\s+oil|sarson\s+oil|sunflower\s+oil|groundnut\s+oil|peanut\s+oil|"
    r"coconut\s+oil|olive\s+oil|extra\s+virgin\s+olive\s+oil|rice\s+bran\s+oil|"
    r"sesame\s+oil|til\s+oil|gingelly\s+oil|soybean\s+oil|soya\s+oil|soyabean\s+oil|"
    r"canola\s+oil|corn\s+oil|palm\s+oil|palmolein|safflower\s+oil|flaxseed\s+oil|avocado\s+oil"
    r")\b",
    re.IGNORECASE,
)

_BUTTER_RE = re.compile(r"\b(?:unsalted\s+butter|salted\s+butter|table\s+butter|white\s+butter|makkhan|butter)\b", re.IGNORECASE)
_CHEESE_RE = re.compile(r"\b(?:cheese|cheddar|mozzarella|parmesan|gouda|feta|ricotta|mascarpone)\b", re.IGNORECASE)

_DAIRY_PLAIN_RE = re.compile(
    r"\b(?:"
    r"toned\s+milk|double\s+toned\s+milk|full\s+cream\s+milk|standardised\s+milk|standardized\s+milk|"
    r"skimmed\s+milk|skim\s+milk|cow\s+milk|buffalo\s+milk|a2\s+milk|uht\s+milk|pasteurized\s+(?:toned\s+)?milk|"
    r"pasteurised\s+(?:toned\s+)?milk|fresh\s+milk|dairy\s+milk|whole\s+milk|milk|"
    r"curd|dahi|set\s+curd|plain\s+curd|greek\s+yogurt|plain\s+yogurt|yogurt|yoghurt|"
    r"buttermilk|chaas|chhaas|chach|lassi|paneer|malai\s+paneer|cottage\s+cheese|"
    r"khoya|khoa|mawa|fresh\s+cream|dairy\s+cream|malai|whipping\s+cream"
    r")\b",
    re.IGNORECASE,
)

_SWEETENER_PLAIN_RE = re.compile(
    r"\b(?:"
    r"white\s+sugar|brown\s+sugar|cane\s+sugar|raw\s+sugar|refined\s+sugar|castor\s+sugar|"
    r"icing\s+sugar|powdered\s+sugar|crystal\s+sugar|sugar|jaggery|gud|gur|palm\s+jaggery|"
    r"coconut\s+sugar|raw\s+honey|wild\s+honey|forest\s+honey|pure\s+honey|honey|mishri|rock\s+candy"
    r")\b",
    re.IGNORECASE,
)

_TEA_COFFEE_PLAIN_RE = re.compile(
    r"\b(?:"
    r"tea\s+leaves|black\s+tea|green\s+tea|oolong\s+tea|white\s+tea|assam\s+tea|"
    r"darjeeling\s+tea|ctc\s+tea|leaf\s+tea|tea\s+bags?|tea|"
    r"coffee\s+powder|instant\s+coffee|filter\s+coffee|roasted\s+coffee|ground\s+coffee|"
    r"arabica\s+coffee|robusta\s+coffee|coffee\s+beans?|coffee"
    r")\b",
    re.IGNORECASE,
)

_JUICE_OR_SOFT_DRINK_RE = re.compile(
    r"\b(?:"
    r"fruit\s+juice|apple\s+juice|orange\s+juice|grape\s+juice|pineapple\s+juice|"
    r"cranberry\s+juice|pomegranate\s+juice|litchi\s+juice|guava\s+juice|mixed\s+fruit\s+juice|"
    r"mango\s+drink|fruit\s+nectar|nectar|juice|"
    r"soft\s+drink|carbonated\s+(?:beverage|drink|water)|aerated\s+drink|cola|lemonade|limeade|"
    r"ginger\s+ale|energy\s+drink"
    r")\b",
    re.IGNORECASE,
)

_EGG_MEAT_FISH_RE = re.compile(
    r"\b(?:"
    r"eggs?|whole\s+egg|egg\s+whites?|chicken\s+breast|chicken|poultry|mutton|lamb|goat\s+meat|"
    r"pork|beef|fish|salmon|tuna|rohu|katla|hilsa|pomfret|mackerel|prawns|shrimp|seafood"
    r")\b",
    re.IGNORECASE,
)

_PROTEIN_SUPPLEMENT_RE = re.compile(
    r"\b(?:"
    r"protein\s+powder|whey\s+protein|whey\s+isolate|whey\s+concentrate|"
    r"hydroly[sz]ed\s+whey|yeast\s+protein|fermented\s+yeast\s+protein|"
    r"plant\s+protein|pea\s+protein|soy\s+protein|brown\s+rice\s+protein|"
    r"casein|micellar\s+casein|bcaa|creatine|mass\s+gainer|isolate\s+protein"
    r")\b",
    re.IGNORECASE,
)

_PROTEIN_FIBER_INGREDIENT_RE = re.compile(
    r"\b(?:oats?|psyllium|isabgol|inulin|chicory|flax|chia)\b",
    re.IGNORECASE,
)

_UNFLAVORED_OR_ZERO_SUGAR_RE = re.compile(
    r"\b(?:unflavoured|unflavored|zero\s+sugar|no\s+added\s+sugar|sugar\s+free|0g\s+sugar)\b",
    re.IGNORECASE,
)

_KEY_ALIASES: dict[str, tuple[str, ...]] = {
    "energy_kcal": ("energy_kcal", "energy-kcal_100g", "energy_kcal_100g", "energy-kcal"),
    "protein_g": ("protein_g", "proteins_g", "proteins_100g", "protein_100g", "protein", "proteins"),
    "carbohydrates_g": ("carbohydrates_g", "carbohydrates_100g", "carbohydrate_100g", "carbohydrates", "carbohydrate"),
    "sugars_g": ("sugars_g", "total_sugars_g", "sugars_100g", "sugar_100g", "sugars", "sugar"),
    "added_sugars_g": ("added_sugars_g", "added-sugars_100g", "added_sugars_100g", "added-sugars"),
    "fat_g": ("fat_g", "total_fat_g", "fat_100g", "total-fat_100g", "fat"),
    "saturated_fat_g": ("saturated_fat_g", "saturated-fat_100g", "saturated_fat_100g", "saturated-fat"),
    "trans_fat_g": ("trans_fat_g", "trans-fat_100g", "trans_fat_100g", "trans-fat"),
    "fiber_g": ("fiber_g", "fiber_100g", "fibers_100g", "fiber", "fibers"),
    "sodium_mg": ("sodium_mg", "sodium-mg_100g", "sodium_mg_100g", "sodium-mg"),
    "salt_g": ("salt_g", "salt_100g", "salt"),
    "fvl_percent": ("fvl_percent", "fruit_veg_legume_percent", "fruits-vegetables-nuts_100g"),
}

_NON_FVL_PLAIN_CATEGORIES = frozenset(
    {
        "dairy_plain",
        "dairy_salted_or_cheese",
        "butter_salted",
        "oils_and_ghee",
        "sweeteners_plain",
        "water_plain",
        "tea_coffee_plain",
        "eggs_meat_fish_plain",
        "protein_supplement",
    }
)


@dataclass(frozen=True)
class CategoryNutritionDefaultsResult:
    """Outcome of deterministic category-based food nutrient imputation."""

    matched_category: Optional[str]
    imputed_fields: tuple[str, ...]
    assumptions: tuple[str, ...]
    non_fvl_plain_category: bool = False


def _clean_numeric(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or num < 0:
        return None
    return num


def _read_canonical_nutrient(nutrients: Mapping[str, Any], canonical_key: str) -> Optional[float]:
    for alias in _KEY_ALIASES.get(canonical_key, (canonical_key,)):
        val = _clean_numeric(nutrients.get(alias))
        if val is not None:
            return val
    if canonical_key == "sodium_mg":
        for g_key in ("sodium_g", "sodium_100g", "sodium"):
            val = _clean_numeric(nutrients.get(g_key))
            if val is not None:
                return round(val * 1000.0, 2)
    return None


def _is_food_product(product_data: Mapping[str, Any]) -> bool:
    raw_ptype = product_data.get("product_type") or product_data.get("domain")
    raw_cat = product_data.get("category")
    norm = normalize_product_type(raw_ptype) or normalize_product_type(raw_cat)
    if norm == "cosmetics":
        return False
    detected = detect_product_type(product_data)
    if detected == "cosmetics":
        return False
    if norm == "food" or detected == "food":
        return True
    return False


def _ingredient_blob(product_data: Mapping[str, Any]) -> str:
    parts: list[str] = []
    ings = product_data.get("ingredients")
    if isinstance(ings, Sequence) and not isinstance(ings, (str, bytes)):
        parts.extend(str(item) for item in ings if item)
    elif isinstance(ings, str):
        parts.append(ings)
    for key in ("ingredients_text", "ingredients_text_en", "ingredients_raw"):
        val = product_data.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val)
    return " ".join(parts).strip()


def _identity_blob(product_data: Mapping[str, Any]) -> str:
    parts: list[str] = []
    for key in ("product_name", "name", "sub_category", "category", "variant"):
        val = product_data.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val.strip())
    tags = product_data.get("categories_tags")
    if isinstance(tags, Sequence) and not isinstance(tags, (str, bytes)):
        parts.extend(str(t).replace("en:", "").replace("-", " ") for t in tags if t)
    return " ".join(parts).strip()


def detect_food_default_category(product_data: Mapping[str, Any]) -> Optional[str]:
    """Identify whether a food product belongs to a category with inherent 0.0 nutrients."""
    if not _is_food_product(product_data):
        return None

    identity_text = _identity_blob(product_data)
    ing_text = _ingredient_blob(product_data)
    combined = f"{identity_text} {ing_text}".strip()
    if not combined:
        return None

    # 1. Bottled / mineral / soda water
    if _WATER_RE.search(identity_text) and not _WATER_EXCLUSION_RE.search(combined):
        if not _ADDED_SWEETENER_RE.search(combined):
            return "water_plain"

    # 1b. Protein powders / yeast protein / whey / casein / BCAA / creatine
    if _PROTEIN_SUPPLEMENT_RE.search(combined):
        return "protein_supplement"

    # Compound products (biscuits, cakes, plant milks, nut butters, nuggets, premixes) never get plain defaults.
    if _COMPOUND_OR_PLANT_EXCLUSION_RE.search(identity_text):
        return None

    # 2. Ghee & edible vegetable oils (pure fat)
    if _OIL_OR_GHEE_RE.search(identity_text) and not _FIBER_SOURCE_RE.search(
        re.sub(r"\b(?:mustard|sunflower|groundnut|peanut|coconut|olive|rice\s+bran|sesame|soybean|soya|corn|palm|safflower|flaxseed|avocado)\s+oil\b", " ", combined, flags=re.IGNORECASE)
    ):
        return "oils_and_ghee"

    # 3. Dairy butter & cheese (fiber=0, but retain printed salt/sodium; unsalted butter can zero sodium)
    if _BUTTER_RE.search(identity_text):
        if re.search(r"\bunsalted\b", identity_text, re.IGNORECASE) and not _SALT_OR_SPICE_RE.search(ing_text):
            return "oils_and_ghee"
        return "butter_salted"

    if _CHEESE_RE.search(identity_text):
        return "dairy_salted_or_cheese"

    # 4. Plain dairy: milk, curd/dahi, buttermilk/chaas, lassi, paneer, khoya, cream, plain yogurt
    if _DAIRY_PLAIN_RE.search(identity_text):
        # Flavored or fruit/nut/cocoa dairy might contain fiber; skip fiber=0 if fiber sources appear.
        if _FIBER_SOURCE_RE.search(combined):
            return None
        if _SALT_OR_SPICE_RE.search(combined):
            return "dairy_salted_or_cheese"
        return "dairy_plain"

    # 5. Plain sugar, jaggery, honey
    if _SWEETENER_PLAIN_RE.search(identity_text) and not _FIBER_SOURCE_RE.search(combined):
        return "sweeteners_plain"

    # 6. Plain tea leaves / coffee powder (unflavored, unsweetened)
    if _TEA_COFFEE_PLAIN_RE.search(identity_text) and not _ADDED_SWEETENER_RE.search(ing_text):
        return "tea_coffee_plain"

    # 7. Clear / non-pulpy fruit juices & carbonated soft drinks
    if _JUICE_OR_SOFT_DRINK_RE.search(identity_text):
        if not re.search(r"\b(?:pulpy|pulp|with\s+pulp|chia|sabja|basil\s+seed|aloe\s+vera|oats?)\b", combined, re.IGNORECASE):
            return "juices_and_soft_drinks"

    # 8. Eggs, plain fresh/frozen meat, poultry, fish (unseasoned)
    if _EGG_MEAT_FISH_RE.search(identity_text) and not _FIBER_SOURCE_RE.search(combined):
        return "eggs_meat_fish_plain"

    return None


def _sync_sodium_salt(nutrients: dict[str, float]) -> None:
    sodium_mg = _clean_numeric(nutrients.get("sodium_mg"))
    salt_g = _clean_numeric(nutrients.get("salt_g"))
    if sodium_mg is not None and salt_g is None:
        nutrients["salt_g"] = round((sodium_mg / 1000.0) * 2.5, 4)
    elif salt_g is not None and sodium_mg is None:
        nutrients["sodium_mg"] = round(salt_g * 400.0, 2)


def _category_defaults_spec(
    category_key: str,
    *,
    ing_text: str,
) -> tuple[dict[str, float], str]:
    """Return (default_nutrients_map, human_readable_category_label) for a matched category."""
    has_hydrogenated = bool(_HYDROGENATED_FAT_RE.search(ing_text))
    has_sweetener = bool(_ADDED_SWEETENER_RE.search(ing_text))
    has_salt_or_spice = bool(_SALT_OR_SPICE_RE.search(ing_text))

    if category_key == "dairy_plain":
        defaults: dict[str, float] = {"fiber_g": 0.0, "salt_g": 0.0, "sodium_mg": 0.0}
        if not has_hydrogenated:
            defaults["trans_fat_g"] = 0.0
        if not has_sweetener:
            defaults["added_sugars_g"] = 0.0
        return defaults, "unflavored dairy/milk product"

    if category_key == "dairy_salted_or_cheese":
        defaults = {"fiber_g": 0.0}
        if not has_hydrogenated:
            defaults["trans_fat_g"] = 0.0
        return defaults, "salted/spiced dairy or cheese product"

    if category_key == "butter_salted":
        defaults = {
            "fiber_g": 0.0,
            "carbohydrates_g": 0.0,
            "sugars_g": 0.0,
            "added_sugars_g": 0.0,
            "protein_g": 0.0,
        }
        return defaults, "butter"

    if category_key == "oils_and_ghee":
        defaults = {
            "fiber_g": 0.0,
            "carbohydrates_g": 0.0,
            "sugars_g": 0.0,
            "added_sugars_g": 0.0,
            "protein_g": 0.0,
        }
        if not has_salt_or_spice:
            defaults["sodium_mg"] = 0.0
            defaults["salt_g"] = 0.0
        return defaults, "ghee/edible oil"

    if category_key == "sweeteners_plain":
        defaults = {
            "fiber_g": 0.0,
            "fat_g": 0.0,
            "saturated_fat_g": 0.0,
            "trans_fat_g": 0.0,
            "protein_g": 0.0,
        }
        if not has_salt_or_spice:
            defaults["sodium_mg"] = 0.0
            defaults["salt_g"] = 0.0
        return defaults, "plain sugar/jaggery/honey"

    if category_key == "water_plain":
        defaults = {
            "energy_kcal": 0.0,
            "protein_g": 0.0,
            "carbohydrates_g": 0.0,
            "sugars_g": 0.0,
            "added_sugars_g": 0.0,
            "fat_g": 0.0,
            "saturated_fat_g": 0.0,
            "trans_fat_g": 0.0,
            "fiber_g": 0.0,
            "sodium_mg": 0.0,
            "salt_g": 0.0,
        }
        return defaults, "bottled/mineral water"

    if category_key == "tea_coffee_plain":
        defaults = {
            "fat_g": 0.0,
            "saturated_fat_g": 0.0,
            "trans_fat_g": 0.0,
            "sugars_g": 0.0,
            "added_sugars_g": 0.0,
        }
        if not has_salt_or_spice:
            defaults["sodium_mg"] = 0.0
            defaults["salt_g"] = 0.0
        return defaults, "plain tea/coffee"

    if category_key == "juices_and_soft_drinks":
        defaults = {
            "fiber_g": 0.0,
            "fat_g": 0.0,
            "saturated_fat_g": 0.0,
            "trans_fat_g": 0.0,
        }
        return defaults, "clear juice/soft drink"

    if category_key == "eggs_meat_fish_plain":
        defaults = {
            "fiber_g": 0.0,
            "carbohydrates_g": 0.0,
            "sugars_g": 0.0,
            "added_sugars_g": 0.0,
        }
        return defaults, "unseasoned egg/meat/fish"

    return {}, ""


def _read_existing_canonical(nutrients_map: Mapping[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for canonical in _KEY_ALIASES:
        val = _read_canonical_nutrient(nutrients_map, canonical)
        if val is not None:
            out[canonical] = val
    for extra in ("energy_kj", "fvl_percent"):
        val = _clean_numeric(nutrients_map.get(extra))
        if val is not None:
            out[extra] = val
    return out


def apply_category_nutrition_defaults(
    product_data: dict[str, Any],
    *,
    nutrition_key: str = "nutrition_per_100g",
    use_schema_sugar_fat_names: bool = False,
    is_web_sourced: Optional[bool] = None,
) -> CategoryNutritionDefaultsResult:
    """Apply deterministic 0.0 / category defaults to omitted nutrients for food categories & partial web records.

    Mutates a working copy of the nutrient mapping inside `product_data` (only filling None/missing keys,
    never overwriting printed values), maintains bidirectional `sodium_mg` <-> `salt_g` and
    `sugars_g` <-> `total_sugars_g` sync, and appends transparent notes to `score_assumptions`.
    """
    if not isinstance(product_data, dict):
        return CategoryNutritionDefaultsResult(None, (), (), False)

    if not _is_food_product(product_data):
        return CategoryNutritionDefaultsResult(None, (), (), False)

    target_nutrition_key = nutrition_key
    raw_nutr = product_data.get(nutrition_key)
    if not isinstance(raw_nutr, Mapping):
        for alt_key in ("nutrition_per_100g", "nutrition_facts", "nutriments"):
            cand = product_data.get(alt_key)
            if isinstance(cand, Mapping) and cand:
                raw_nutr = cand
                target_nutrition_key = alt_key
                break

    existing = _read_existing_canonical(raw_nutr) if isinstance(raw_nutr, Mapping) else {}
    _sync_sodium_salt(existing)

    web_sourced = (
        bool(is_web_sourced)
        if is_web_sourced is not None
        else (
            str(product_data.get("_safescan_source") or product_data.get("source") or "").strip().casefold()
            in {"web_search", "web_llm"}
            or bool(product_data.get("_safescan_web_enriched"))
            or bool(product_data.get("_safescan_name_search"))
        )
    )

    matched_cat = detect_food_default_category(product_data)
    ing_text = _ingredient_blob(product_data)
    identity_text = _identity_blob(product_data)
    combined_text = f"{identity_text} {ing_text}".strip()

    imputed: list[str] = []
    assumptions: list[str] = []
    cat_label = ""

    if matched_cat is not None:
        # For non-water categories, only impute when nutrition panel has at least one numeric field.
        if matched_cat != "water_plain" and not existing:
            return CategoryNutritionDefaultsResult(matched_cat, (), (), matched_cat in _NON_FVL_PLAIN_CATEGORIES)

        if matched_cat == "protein_supplement":
            cat_label = "protein/amino supplement"
            sup_defaults: dict[str, float] = {}
            if existing.get("fvl_percent") is None:
                sup_defaults["fvl_percent"] = 0.0
            if existing.get("fiber_g") is None and not _PROTEIN_FIBER_INGREDIENT_RE.search(ing_text):
                sup_defaults["fiber_g"] = 0.0
            if existing.get("saturated_fat_g") is None:
                tot_fat = existing.get("fat_g")
                if tot_fat is None or tot_fat == 0:
                    sup_defaults["saturated_fat_g"] = 0.0
                else:
                    sup_defaults["saturated_fat_g"] = round(tot_fat * 0.5, 2)
            if existing.get("sugars_g") is None:
                carbs = existing.get("carbohydrates_g")
                if carbs is None or carbs == 0 or _UNFLAVORED_OR_ZERO_SUGAR_RE.search(combined_text):
                    sup_defaults["sugars_g"] = 0.0
                else:
                    sup_defaults["sugars_g"] = round(carbs * 0.3, 2)
            if existing.get("added_sugars_g") is None:
                eff_sugars = sup_defaults.get("sugars_g", existing.get("sugars_g"))
                if eff_sugars == 0.0 or _UNFLAVORED_OR_ZERO_SUGAR_RE.search(combined_text):
                    sup_defaults["added_sugars_g"] = 0.0
            if existing.get("trans_fat_g") is None and not _HYDROGENATED_FAT_RE.search(ing_text):
                sup_defaults["trans_fat_g"] = 0.0
            if existing.get("sodium_mg") is None and existing.get("salt_g") is None:
                sup_defaults["sodium_mg"] = 100.0

            for key, default_val in sup_defaults.items():
                if existing.get(key) is None:
                    existing[key] = default_val
                    imputed.append(key)
                    if key == "fvl_percent":
                        assumptions.append("Assumed fruit/veg/legume = 0% (not declared)")
                    elif key == "fiber_g":
                        assumptions.append("Assumed fiber = 0g (protein/amino supplement)")
                    elif key == "sodium_mg":
                        assumptions.append("Assumed sodium_mg = 100.0 (unflavored protein isolate baseline)")
                    else:
                        assumptions.append(f"Assumed {key} = {default_val} ({cat_label})")
        else:
            defaults, cat_label = _category_defaults_spec(matched_cat, ing_text=ing_text)
            if existing.get("sodium_mg") is not None and existing.get("salt_g") is None:
                existing["salt_g"] = round((existing["sodium_mg"] / 1000.0) * 2.5, 4)
            elif existing.get("salt_g") is not None and existing.get("sodium_mg") is None:
                existing["sodium_mg"] = round(existing["salt_g"] * 400.0, 2)

            for key, default_val in defaults.items():
                if existing.get(key) is None:
                    existing[key] = default_val
                    imputed.append(key)

            if imputed:
                if "fiber_g" in imputed:
                    assumptions.append(f"Assumed fiber = 0g ({cat_label})")
                if "salt_g" in imputed or "sodium_mg" in imputed:
                    assumptions.append(f"Assumed salt/sodium = 0 ({cat_label})")
                other_imputed = [f for f in imputed if f not in {"fiber_g", "salt_g", "sodium_mg"}]
                if other_imputed:
                    assumptions.append(
                        f"Assumed {', '.join(other_imputed)} = 0.0 ({cat_label})"
                    )

        _sync_sodium_salt(existing)

    # Fallback for partially populated web-sourced food records that have core macros
    # (energy_kcal AND at least one of protein_g / carbohydrates_g / fat_g).
    has_partial_core_macros = (
        existing.get("energy_kcal") is not None
        and any(existing.get(macro) is not None for macro in ("protein_g", "carbohydrates_g", "fat_g"))
    )
    if web_sourced and has_partial_core_macros:
        partial_imputed: list[str] = []
        for opt_key in ("fiber_g", "saturated_fat_g", "sugars_g", "sodium_mg"):
            if existing.get(opt_key) is None:
                existing[opt_key] = 0.0
                imputed.append(opt_key)
                partial_imputed.append(opt_key)
        _sync_sodium_salt(existing)
        if existing.get("fvl_percent") is None:
            existing["fvl_percent"] = 0.0
            imputed.append("fvl_percent")
            assumptions.append("Assumed fruit/veg/legume = 0% (not declared)")
        if partial_imputed:
            assumptions.append("Partial nutrition data (assumed 0 for unlisted nutrients)")

    if matched_cat is None and not imputed:
        if existing and isinstance(raw_nutr, Mapping):
            merged_back = dict(raw_nutr)
            if "sodium_mg" in existing and merged_back.get("sodium_mg") is None and "sodium-mg_100g" not in merged_back:
                merged_back["sodium_mg"] = existing["sodium_mg"]
            if "salt_g" in existing and merged_back.get("salt_g") is None and "salt_100g" not in merged_back:
                merged_back["salt_g"] = existing["salt_g"]
            if "sugars_g" in existing and merged_back.get("sugars_g") is None:
                merged_back["sugars_g"] = existing["sugars_g"]
            product_data[target_nutrition_key] = merged_back
        return CategoryNutritionDefaultsResult(None, (), (), False)

    # Write back into product_data[target_nutrition_key] preserving any non-conflicting original keys.
    updated_nutr = dict(raw_nutr) if isinstance(raw_nutr, Mapping) else {}
    for k, v in existing.items():
        if use_schema_sugar_fat_names:
            target_k = "total_sugars_g" if k == "sugars_g" else ("total_fat_g" if k == "fat_g" else k)
        else:
            target_k = k
        if updated_nutr.get(target_k) is None:
            updated_nutr[target_k] = v

    if updated_nutr:
        product_data[target_nutrition_key] = updated_nutr

    existing_assumptions = product_data.get("score_assumptions")
    merged_assumptions = list(existing_assumptions) if isinstance(existing_assumptions, list) else []
    for note in assumptions:
        if note not in merged_assumptions:
            merged_assumptions.append(note)
    if merged_assumptions:
        product_data["score_assumptions"] = merged_assumptions

    return CategoryNutritionDefaultsResult(
        matched_category=matched_cat,
        imputed_fields=tuple(imputed),
        assumptions=tuple(assumptions),
        non_fvl_plain_category=(
            (
                matched_cat in _NON_FVL_PLAIN_CATEGORIES
                and (
                    matched_cat == "protein_supplement"
                    or not _FIBER_SOURCE_RE.search(combined_text)
                )
            )
            or (web_sourced and has_partial_core_macros)
        ),
    )
