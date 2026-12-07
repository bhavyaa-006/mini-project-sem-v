import re
from collections.abc import Sequence

from safescan_engines.health.ingredient_matcher import (
    HazardEntry,
    normalize_token,
    split_ingredients,
)
from safescan_engines.schemas import IngredientHit


def check_personal_flags(
    tokens: list[str],
    hits: list[IngredientHit],
    user_allergens: Sequence[str],
    catalog: Sequence[HazardEntry] | None = None,
) -> list[str]:
    triggers = [normalize_token(trigger) for trigger in user_allergens if trigger.strip()]
    if not triggers:
        return []

    normalized_pairs: list[tuple[str, str]] = []
    for raw_token in tokens:
        clean_raw = re.sub(r"\s+", " ", raw_token).strip()
        norm_outer = normalize_token(clean_raw)
        if norm_outer:
            normalized_pairs.append((norm_outer, clean_raw))
        for inner in re.findall(r"\(([^()]*)\)", clean_raw):
            for part in inner.split(","):
                stripped_part = part.strip()
                norm_part = normalize_token(stripped_part)
                if norm_part:
                    normalized_pairs.append((norm_part, clean_raw or stripped_part))

    matched_names: dict[str, str] = {}
    for hit in hits:
        matched_names[normalize_token(hit.matched_canonical)] = hit.matched_canonical
        matched_names[normalize_token(hit.raw_token)] = hit.raw_token

    token_norms = {norm_tok for norm_tok, _ in normalized_pairs}
    if catalog:
        # Only expose catalog canonical/alias terms for entries that actually appear in this product's parsed ingredients.
        for entry in catalog:
            canon_norm = normalize_token(entry.canonical_name)
            alias_norms = [normalize_token(alias) for alias in entry.aliases if normalize_token(alias)]
            entry_present = (
                bool(canon_norm and (canon_norm in token_norms or any(canon_norm in t for t in token_norms)))
                or any(a in token_norms or any(a in t for t in token_norms) for a in alias_norms)
            )
            if not entry_present:
                continue
            if canon_norm:
                matched_names[canon_norm] = entry.canonical_name
            for alias in entry.aliases:
                norm_alias = normalize_token(alias)
                if norm_alias:
                    matched_names[norm_alias] = entry.canonical_name or alias

    alerts: list[str] = []
    seen_triggers: set[str] = set()
    for trigger in triggers:
        if trigger in seen_triggers:
            continue

        matched_display: str | None = None
        for norm_token, display_token in normalized_pairs:
            if trigger in norm_token:
                matched_display = display_token
                break

        if matched_display is None:
            for norm_name, original in matched_names.items():
                if trigger in norm_name:
                    matched_display = original
                    break

        if matched_display is not None:
            seen_triggers.add(trigger)
            alerts.append(
                f"Allergy/Sensitivity Alert: Contains {matched_display} "
                f"(matches profile trigger '{trigger}')"
            )

    return alerts