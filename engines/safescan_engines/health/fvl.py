"""Deterministic Nutri-Score fruit/vegetable/legume/nut (FVL) derivation helper."""

from collections.abc import Sequence
from dataclasses import dataclass
import re
from typing import Literal, Optional

from safescan_engines.schemas import ConfidenceLevel, ScoreFactor

# Curated keywords for Nutri-Score FVL ingredients (fruits, vegetables, legumes, nuts).
# Whole-word matching prevents false positives (e.g. 'nutmeg', 'donut', 'butternut').
FVL_KEYWORDS: tuple[str, ...] = (
    # Fruits
    "apple",
    "apricot",
    "avocado",
    "banana",
    "blackberry",
    "blueberry",
    "cherry",
    "coconut",
    "cranberry",
    "date",
    "dates",
    "fig",
    "figs",
    "fruit",
    "grape",
    "grapes",
    "guava",
    "jackfruit",
    "kiwi",
    "lemon",
    "lime",
    "lychee",
    "mango",
    "orange",
    "papaya",
    "passion fruit",
    "peach",
    "pear",
    "pineapple",
    "plum",
    "pomegranate",
    "prune",
    "raisin",
    "raisins",
    "raspberry",
    "strawberry",
    "tamarind",
    "watermelon",
    "amla",
    # Vegetables
    "beet",
    "beetroot",
    "bell pepper",
    "bitter gourd",
    "bottle gourd",
    "brinjal",
    "broccoli",
    "cabbage",
    "capsicum",
    "carrot",
    "cauliflower",
    "celery",
    "cucumber",
    "eggplant",
    "garlic",
    "ginger",
    "green chilli",
    "red chilli",
    "kale",
    "leek",
    "lettuce",
    "mushroom",
    "okra",
    "onion",
    "palak",
    "pea",
    "peas",
    "potato",
    "pumpkin",
    "radish",
    "shallot",
    "spinach",
    "sweet corn",
    "sweet potato",
    "tomato",
    "turnip",
    "vegetable",
    "vegetables",
    "zucchini",
    # Legumes & pulses
    "bean",
    "beans",
    "besan",
    "black gram",
    "chana",
    "chickpea",
    "chickpeas",
    "cowpea",
    "dal",
    "edamame",
    "gram flour",
    "green gram",
    "horse gram",
    "kidney bean",
    "lentil",
    "lentils",
    "moong",
    "mung",
    "pulses",
    "rajma",
    "red gram",
    "soy",
    "soya",
    "soyabean",
    "soybean",
    "soybeans",
    "split pea",
    "toor",
    "urad",
    "legume",
    "legumes",
    # Nuts
    "almond",
    "almonds",
    "cashew",
    "cashews",
    "chestnut",
    "groundnut",
    "hazelnut",
    "hazelnuts",
    "macadamia",
    "peanut",
    "peanuts",
    "pecan",
    "pine nut",
    "pistachio",
    "walnut",
    "walnuts",
)

# Non-FVL culinary oils/starches/spices containing fruit/nut/legume words.
_NON_FVL_PHRASES_RE = re.compile(
    r"\b(?:"
    r"palm\s+oil|palm\s+kernel\s+oil|coconut\s+oil|soybean\s+oil|soya\s+oil|"
    r"peanut\s+oil|groundnut\s+oil|corn\s+oil|sunflower\s+oil|rice\s+bran\s+oil|"
    r"cottonseed\s+oil|mustard\s+oil|vegetable\s+oil|edible\s+vegetable\s+oil|"
    r"corn\s+flour|corn\s+starch|potato\s+starch|tapioca\s+starch|"
    r"coconut\s+butter|cocoa\s+butter|nutmeg|donut|butternut"
    r")\b",
    re.IGNORECASE,
)

_FVL_MATCH_RE = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in sorted(FVL_KEYWORDS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class FvlResolution:
    fvl_percent: Optional[float]
    mode: Literal["printed", "derived_zero", "assumed_lowest_bracket", "unavailable"]
    assumption: Optional[str] = None
    factor: Optional[ScoreFactor] = None
    cap_confidence_medium: bool = False
    matched_ingredients: tuple[str, ...] = ()


def contains_fvl_ingredient(
    ingredients_list: Sequence[str],
    ingredients_raw: Optional[str] = None,
) -> list[str]:
    """Return ingredient/keyword matches if any ingredient is fruit, vegetable, legume, or nut."""
    tokens = list(ingredients_list)
    if not tokens and ingredients_raw:
        tokens = [part.strip() for part in ingredients_raw.split(",") if part.strip()]

    matched: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        cleaned = _NON_FVL_PHRASES_RE.sub(" ", token)
        m = _FVL_MATCH_RE.search(cleaned)
        if not m:
            continue
        label = m.group(1).lower()
        if label not in seen:
            seen.add(label)
            matched.append(label)
    return matched


def resolve_fvl_percent(
    printed_fvl_percent: Optional[float],
    *,
    ingredients_list: Sequence[str],
    ingredients_raw: Optional[str] = None,
    ingredients_confidence: Optional[ConfidenceLevel] = None,
    ingredients_read: bool = True,
) -> FvlResolution:
    """Resolve Nutri-Score FVL% without guessing when ingredients are missing or low-confidence."""
    if printed_fvl_percent is not None:
        return FvlResolution(
            fvl_percent=min(100.0, max(0.0, float(printed_fvl_percent))),
            mode="printed",
        )

    has_ingredients = bool(ingredients_read and (ingredients_list or (ingredients_raw and ingredients_raw.strip())))
    if not has_ingredients or ingredients_confidence == "low":
        return FvlResolution(
            fvl_percent=None,
            mode="unavailable",
        )

    matched = contains_fvl_ingredient(ingredients_list, ingredients_raw)
    if not matched:
        assumption = (
            "fvl_percent derived as 0% (0 Nutri-Score points): ingredient list was read "
            "and contains no fruit, vegetable, legume, or nut ingredients."
        )
        return FvlResolution(
            fvl_percent=0.0,
            mode="derived_zero",
            assumption=assumption,
            factor=ScoreFactor(
                factor="fvl_percent_derived",
                impact="neutral",
                detail=assumption,
                points=0.0,
                source="derived_rule",
            ),
            cap_confidence_medium=False,
        )

    matched_preview = ", ".join(matched[:3])
    assumption = (
        f"fvl_percent assumed in lowest Nutri-Score bracket (0 points) because "
        f"fruit/vegetable/legume/nut ingredient(s) ({matched_preview}) are present "
        f"without a printed percentage; score confidence capped at medium."
    )
    return FvlResolution(
        fvl_percent=0.0,
        mode="assumed_lowest_bracket",
        assumption=assumption,
        factor=ScoreFactor(
            factor="fvl_percent_assumed",
            impact="neutral",
            detail=assumption,
            points=0.0,
            source="assumed_rule",
        ),
        cap_confidence_medium=True,
        matched_ingredients=tuple(matched),
    )
