"""Deterministic Stage 5 alternatives filtering, unit pricing, and explanation builders."""

from collections.abc import Sequence
import re
from typing import Optional

from safescan_engines.health.ingredient_matcher import IngredientHit, normalize_token
from safescan_engines.legal_metrology.parsers.mrp import parse_mrp
from safescan_engines.legal_metrology.parsers.net_quantity import parse_net_quantity
from safescan_engines.schemas import NutrientProfile, ProductDomain, SeverityTier

_ALLERGEN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "peanut": ("peanut", "peanuts", "groundnut", "groundnuts", "arachis"),
    "peanuts": ("peanut", "peanuts", "groundnut", "groundnuts", "arachis"),
    "milk": ("milk", "dairy", "whey", "casein", "lactose", "milk solids", "skimmed milk", "butter", "cream", "ghee", "cheese", "paneer"),
    "dairy": ("milk", "dairy", "whey", "casein", "lactose", "milk solids", "butter", "cream", "ghee", "cheese", "paneer"),
    "soy": ("soy", "soya", "soybean", "soybeans", "soyabean", "soy lecithin", "soya lecithin"),
    "soya": ("soy", "soya", "soybean", "soybeans", "soyabean", "soy lecithin", "soya lecithin"),
    "gluten": ("wheat", "maida", "barley", "rye", "malt", "semolina", "suji", "gluten"),
    "wheat": ("wheat", "maida", "semolina", "suji", "whole wheat", "wheat flour"),
    "tree nuts": ("almond", "almonds", "cashew", "cashews", "walnut", "walnuts", "hazelnut", "hazelnuts", "pistachio", "pecan", "macadamia"),
    "nuts": ("almond", "almonds", "cashew", "cashews", "walnut", "walnuts", "hazelnut", "hazelnuts", "pistachio", "pecan", "macadamia", "peanut", "peanuts"),
    "egg": ("egg", "eggs", "egg white", "egg yolk", "albumin", "ovalbumin"),
    "eggs": ("egg", "eggs", "egg white", "egg yolk", "albumin", "ovalbumin"),
    "sesame": ("sesame", "til", "tahini"),
    "fish": ("fish", "anchovy", "salmon", "tuna", "cod", "fish oil"),
    "shellfish": ("shellfish", "shrimp", "prawn", "crab", "lobster"),
}

_DIET_CONFLICTS: dict[str, tuple[str, ...]] = {
    "vegan": (
        "milk", "dairy", "whey", "casein", "lactose", "milk solids", "honey",
        "egg", "eggs", "gelatin", "gelatine", "ghee", "butter", "cheese",
        "paneer", "meat", "chicken", "beef", "pork", "fish", "shrimp", "prawn",
        "lard", "tallow", "beeswax", "carmine", "lanolin", "collagen",
    ),
    "vegetarian": (
        "meat", "chicken", "beef", "pork", "mutton", "fish", "anchovy",
        "shrimp", "prawn", "seafood", "gelatin", "gelatine", "lard", "tallow",
        "rennet",
    ),
    "veg": (
        "meat", "chicken", "beef", "pork", "mutton", "fish", "anchovy",
        "shrimp", "prawn", "seafood", "gelatin", "gelatine", "lard", "tallow",
        "rennet",
    ),
    "gluten_free": ("wheat", "maida", "barley", "rye", "malt", "semolina", "suji", "gluten"),
    "gluten-free": ("wheat", "maida", "barley", "rye", "malt", "semolina", "suji", "gluten"),
    "dairy_free": ("milk", "dairy", "whey", "casein", "lactose", "milk solids", "butter", "cream", "ghee", "cheese", "paneer"),
    "dairy-free": ("milk", "dairy", "whey", "casein", "lactose", "milk solids", "butter", "cream", "ghee", "cheese", "paneer"),
    "sugar_free": ("sugar", "sucrose", "glucose", "fructose", "corn syrup", "high fructose corn syrup", "jaggery", "cane sugar"),
    "sugar-free": ("sugar", "sucrose", "glucose", "fructose", "corn syrup", "high fructose corn syrup", "jaggery", "cane sugar"),
}


def parse_price_and_unit_price(
    mrp_text: Optional[str],
    quantity_text: Optional[str],
) -> tuple[Optional[float], Optional[float], Optional[str]]:
    """Return (price_inr, normalized_unit_price, unit_label) when both are valid."""
    mrp = parse_mrp(mrp_text)
    qty = parse_net_quantity(quantity_text)
    if not mrp.found or mrp.primary_price is None or mrp.primary_price <= 0:
        return None, None, None
    price = float(mrp.primary_price)
    if not qty.found or not qty.is_standard_si or qty.value is None or qty.value <= 0:
        return price, None, None

    unit = qty.unit
    val = float(qty.value)
    if unit == "kg":
        grams = val * 1000.0
        return price, round((price / grams) * 100.0, 2), "100g"
    if unit == "g":
        return price, round((price / val) * 100.0, 2), "100g"
    if unit == "l":
        ml = val * 1000.0
        return price, round((price / ml) * 100.0, 2), "100ml"
    if unit == "ml":
        return price, round((price / val) * 100.0, 2), "100ml"
    if unit == "N":
        return price, round(price / val, 2), "unit"
    return price, None, None


_DAIRY_FALSE_POSITIVE_PHRASES: tuple[str, ...] = (
    "coconut milk",
    "almond milk",
    "oat milk",
    "soy milk",
    "soya milk",
    "rice milk",
    "cashew milk",
    "hemp milk",
    "macadamia milk",
    "shea butter",
    "cocoa butter",
    "kokum butter",
    "mango butter",
    "peanut butter",
    "almond butter",
    "cashew butter",
    "sunflower butter",
    "body butter",
    "cream of tartar",
)

_NUT_FALSE_POSITIVE_PHRASES: tuple[str, ...] = (
    "nutmeg",
    "coconut milk",
    "coconut oil",
    "coconut water",
    "coconut",
    "butternut",
    "water chestnut",
    "chestnut",
    "donut",
    "doughnut",
)

_DAIRY_CONFLICT_KEYS = {"milk", "dairy", "dairy_free", "dairy-free", "vegan"}
_NUT_CONFLICT_KEYS = {"nuts", "tree nuts", "tree_nuts", "tree-nuts"}

_OFF_ALLERGEN_TAG_SYNONYMS: dict[str, tuple[str, ...]] = {
    "milk": ("milk", "dairy", "lactose", "whey", "casein"),
    "peanuts": ("peanut", "peanuts", "groundnut", "nuts"),
    "nuts": ("nuts", "tree nuts", "almond", "cashew", "walnut", "hazelnut", "pistachio", "pecan", "macadamia"),
    "tree nuts": ("nuts", "tree nuts", "almond", "cashew", "walnut", "hazelnut", "pistachio", "pecan", "macadamia"),
    "soybeans": ("soy", "soya", "soybean", "soybeans"),
    "gluten": ("gluten", "wheat"),
    "wheat": ("wheat", "gluten"),
    "eggs": ("egg", "eggs"),
    "fish": ("fish",),
    "crustaceans": ("shellfish", "crustaceans", "shrimp", "prawn", "crab", "lobster"),
    "sesame seeds": ("sesame", "sesame seeds"),
}


def _strip_phrases(text: str, phrases: Sequence[str]) -> str:
    cleaned = text
    for phrase in sorted(phrases, key=len, reverse=True):
        cleaned = re.sub(rf"\b{re.escape(phrase)}\b", " ", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip()


def _excluded_phrases_for_rule(rule_key: str, *, requested_term: str) -> tuple[str, ...]:
    norm_rule = normalize_token(rule_key)
    norm_req = normalize_token(requested_term)
    if norm_rule in _DAIRY_CONFLICT_KEYS or rule_key in _DAIRY_CONFLICT_KEYS:
        if any(p in norm_req for p in _DAIRY_FALSE_POSITIVE_PHRASES):
            return ()
        return _DAIRY_FALSE_POSITIVE_PHRASES
    if norm_rule in _NUT_CONFLICT_KEYS or rule_key in _NUT_CONFLICT_KEYS:
        return tuple(p for p in _NUT_FALSE_POSITIVE_PHRASES if p not in norm_req)
    return ()


def _term_matches_blob(
    term: str,
    normalized_tokens: Sequence[str],
    blob: str,
    *,
    exclude_phrases: Sequence[str] = (),
) -> bool:
    norm = normalize_token(term)
    if not norm:
        return False
    pattern = re.compile(rf"\b{re.escape(norm)}\b", re.IGNORECASE)
    if exclude_phrases:
        filtered_tokens = [_strip_phrases(tok, exclude_phrases) for tok in normalized_tokens]
        filtered_blob = _strip_phrases(blob, exclude_phrases)
    else:
        filtered_tokens = list(normalized_tokens)
        filtered_blob = blob
    if any(pattern.search(tok) for tok in filtered_tokens if tok):
        return True
    return bool(pattern.search(filtered_blob))


def _off_allergen_tags_conflict(
    allergens_tags: Sequence[str],
    synonyms: Sequence[str],
) -> bool:
    syn_set = {normalize_token(s) for s in synonyms if normalize_token(s)}
    if not syn_set:
        return False
    for raw_tag in allergens_tags or ():
        tag = str(raw_tag or "").strip().lower()
        if ":" in tag:
            tag = tag.split(":", 1)[1]
        norm_tag = normalize_token(tag.replace("-", " "))
        if not norm_tag:
            continue
        expanded = {norm_tag, *_OFF_ALLERGEN_TAG_SYNONYMS.get(norm_tag, ())}
        if expanded & syn_set:
            return True
    return False


def candidate_conflicts_with_user(
    *,
    candidate_name: Optional[str],
    ingredients_list: Sequence[str],
    ingredients_raw: Optional[str] = None,
    labels_tags: Sequence[str] = (),
    allergens_tags: Sequence[str] = (),
    ingredients_confidence: Optional[str] = None,
    veg_non_veg_mark: Optional[str] = None,
    nutrients: Optional[NutrientProfile] = None,
    allergies: Sequence[str] = (),
    dietary_preferences: Sequence[str] = (),
    ingredient_preferences: Sequence[str] = (),
) -> list[str]:
    """Return list of user allergy / dietary / ingredient-preference conflicts found on candidate."""
    has_ingredients = bool(ingredients_list) or bool(ingredients_raw and ingredients_raw.strip())
    if (allergies or dietary_preferences) and (
        not has_ingredients or ingredients_confidence == "low"
    ):
        reason = "missing_ingredients" if not has_ingredients else "low_confidence_ingredients"
        return [f"unverified_ingredients:{reason}"]

    normalized_tokens = [normalize_token(t) for t in ingredients_list if t]
    blob = normalize_token(
        " ".join(
            part
            for part in (
                candidate_name or "",
                ingredients_raw or "",
                " ".join(ingredients_list),
            )
            if part
        )
    )
    labels_low = " ".join(str(tag).lower() for tag in labels_tags)
    conflicts: list[str] = []

    for allergy in allergies or ():
        key = normalize_token(allergy)
        if not key:
            continue
        syns = _ALLERGEN_SYNONYMS.get(key, (key,))
        excludes = _excluded_phrases_for_rule(key, requested_term=allergy)
        if _off_allergen_tags_conflict(allergens_tags, syns) or any(
            _term_matches_blob(s, normalized_tokens, blob, exclude_phrases=excludes)
            for s in syns
        ):
            conflicts.append(f"allergy:{allergy}")

    for pref in ingredient_preferences or ():
        key = normalize_token(pref)
        if not key:
            continue
        syns = _ALLERGEN_SYNONYMS.get(key, (key,))
        excludes = _excluded_phrases_for_rule(key, requested_term=pref)
        if _off_allergen_tags_conflict(allergens_tags, syns) or any(
            _term_matches_blob(s, normalized_tokens, blob, exclude_phrases=excludes)
            for s in syns
        ):
            conflicts.append(f"ingredient_preference:{pref}")

    for diet in dietary_preferences or ():
        key = str(diet).strip().lower()
        norm_key = normalize_token(diet)
        if not key:
            continue
        if key in {"vegan", "vegetarian", "veg"} and veg_non_veg_mark in {"non_veg", "non-veg"}:
            conflicts.append(f"diet:{diet}")
            continue
        if key == "vegan" and veg_non_veg_mark == "egg":
            conflicts.append(f"diet:{diet}")
            continue
        if key in {"vegetarian", "veg"} and "non-vegetarian" in labels_low:
            conflicts.append(f"diet:{diet}")
            continue
        if key == "vegan" and any(x in labels_low for x in ("non-vegetarian", "contains-milk", "contains-egg")):
            conflicts.append(f"diet:{diet}")
            continue
        if key in {"sugar-free", "sugar_free"} and nutrients is not None and (nutrients.sugars_g or 0) > 5.0:
            conflicts.append(f"diet:{diet}")
            continue
        terms = _DIET_CONFLICTS.get(key) or _DIET_CONFLICTS.get(norm_key) or (norm_key,)
        excludes = _excluded_phrases_for_rule(key, requested_term=diet)
        if _off_allergen_tags_conflict(allergens_tags, terms) or any(
            _term_matches_blob(t, normalized_tokens, blob, exclude_phrases=excludes)
            for t in terms
        ):
            conflicts.append(f"diet:{diet}")

    return list(dict.fromkeys(conflicts))


def hazard_summary_tuple(hits: Sequence[IngredientHit]) -> tuple[int, int, int, int]:
    """Return (weighted_score, high_count, moderate_count, low_count)."""
    high = sum(1 for h in hits if h.severity == SeverityTier.HIGH)
    mod = sum(1 for h in hits if h.severity == SeverityTier.MODERATE)
    low = sum(1 for h in hits if h.severity == SeverityTier.LOW)
    return (high * 3 + mod * 2 + low, high, mod, low)


def compliance_rank(status: Optional[str]) -> int:
    if status == "compliant":
        return 2
    if status == "insufficient_data":
        return 1
    return 0


def build_alternative_reasoning(
    *,
    domain: ProductDomain,
    target_score: float,
    candidate_score: float,
    target_nutri_grade: Optional[str] = None,
    candidate_nutri_grade: Optional[str] = None,
    target_nutrients: Optional[NutrientProfile] = None,
    candidate_nutrients: Optional[NutrientProfile] = None,
    target_hits: Sequence[IngredientHit] = (),
    candidate_hits: Sequence[IngredientHit] = (),
    target_compliance_status: Optional[str] = None,
    candidate_compliance_status: Optional[str] = None,
    target_mrp: Optional[str] = None,
    target_quantity: Optional[str] = None,
    candidate_mrp: Optional[str] = None,
    candidate_quantity: Optional[str] = None,
    candidate_price_per_unit: Optional[float] = None,
    candidate_price_unit: Optional[str] = None,
    target_price_per_unit: Optional[float] = None,
    target_price_unit: Optional[str] = None,
    candidate_has_ingredients: bool = True,
    candidate_fvl_derived: bool = False,
) -> tuple[str, list[str], list[str], list[str]]:
    """Build deterministic (highlight_reason, why_better, trade_offs, unverified_fields)."""
    why_better: list[str] = []
    trade_offs: list[str] = []
    unverified_fields: list[str] = []

    diff = candidate_score - target_score
    if domain == ProductDomain.FOOD and candidate_nutri_grade and target_nutri_grade:
        why_better.append(
            f"Nutri-Score {candidate_nutri_grade} vs {target_nutri_grade} (score {candidate_score:.1f} vs {target_score:.1f}, +{diff:.1f} pts)"
        )
    elif domain == ProductDomain.FOOD:
        why_better.append(f"Health score {candidate_score:.1f} vs {target_score:.1f} (+{diff:.1f} pts)")
    else:
        why_better.append(f"Safety score {candidate_score:.1f}/100 vs {target_score:.1f}/100 (+{diff:.1f} pts)")

    if domain == ProductDomain.FOOD and target_nutrients and candidate_nutrients:
        # Compare negative nutrients (lower is better)
        for attr, label, unit, sig_diff in (
            ("sugars_g", "sugars", "g", 1.0),
            ("saturated_fat_g", "saturated fat", "g", 0.5),
            ("sodium_mg", "sodium", "mg", 25.0),
            ("energy_kcal", "calories", "kcal", 20.0),
        ):
            tv = getattr(target_nutrients, attr, None)
            cv = getattr(candidate_nutrients, attr, None)
            if tv is None or cv is None:
                continue
            if cv <= tv - sig_diff:
                why_better.append(f"{label} {cv:g}{unit} vs {tv:g}{unit} per 100g")
            elif cv >= tv + sig_diff:
                trade_offs.append(f"Higher {label} ({cv:g}{unit} vs {tv:g}{unit} per 100g)")
        # Compare positive nutrients (higher is better)
        for attr, label, sig_diff in (
            ("fiber_g", "fiber", 1.0),
            ("protein_g", "protein", 1.5),
        ):
            tv = getattr(target_nutrients, attr, None)
            cv = getattr(candidate_nutrients, attr, None)
            if tv is None or cv is None:
                continue
            if cv >= tv + sig_diff:
                why_better.append(f"{label} {cv:g}g vs {tv:g}g per 100g")
            elif cv <= tv - sig_diff:
                trade_offs.append(f"Lower {label} ({cv:g}g vs {tv:g}g per 100g)")

    cand_names = {h.matched_canonical for h in candidate_hits}
    avoided = sorted(
        {
            h.matched_canonical
            for h in target_hits
            if h.severity in (SeverityTier.HIGH, SeverityTier.MODERATE)
            and h.matched_canonical not in cand_names
        }
    )
    if len(candidate_hits) == 0 and len(target_hits) > 0:
        why_better.append(f"no flagged hazard ingredients vs {len(target_hits)}")
    elif len(candidate_hits) < len(target_hits):
        why_better.append(f"{len(candidate_hits)} flagged hazard ingredient(s) vs {len(target_hits)}")
    if avoided:
        why_better.append("Avoids " + ", ".join(avoided[:3]))
    if candidate_hits:
        trade_offs.append(f"Contains {len(candidate_hits)} flagged ingredient(s)")

    if candidate_compliance_status == "compliant" and target_compliance_status != "compliant":
        why_better.append("Verified Legal Metrology compliant")
    if candidate_compliance_status == "insufficient_data":
        unverified_fields.append("legal_metrology_compliance")

    # Unit price comparison (only when both comparable; never excludes)
    if (
        candidate_price_per_unit is not None
        and target_price_per_unit is not None
        and candidate_price_unit == target_price_unit
        and candidate_price_unit is not None
    ):
        price_diff = candidate_price_per_unit - target_price_per_unit
        if price_diff >= 0.5:
            trade_offs.append(
                f"Price per {candidate_price_unit} higher by ₹{price_diff:.2f} (₹{candidate_price_per_unit:.2f} vs ₹{target_price_per_unit:.2f})"
            )
        elif price_diff <= -0.5:
            why_better.append(
                f"Price per {candidate_price_unit} lower by ₹{abs(price_diff):.2f} (₹{candidate_price_per_unit:.2f} vs ₹{target_price_per_unit:.2f})"
            )
    else:
        unverified_fields.append("unit_price")

    if not candidate_mrp:
        unverified_fields.append("mrp")
    if not candidate_quantity:
        unverified_fields.append("net_quantity")
    if domain == ProductDomain.FOOD and not candidate_has_ingredients:
        unverified_fields.append("ingredients")
    if candidate_fvl_derived:
        unverified_fields.append("fvl_percent_derived")

    highlight = why_better[0]
    if len(why_better) > 1:
        highlight = f"{why_better[0]}; {why_better[1]}"

    return (
        highlight,
        why_better,
        trade_offs,
        list(dict.fromkeys(unverified_fields)),
    )
