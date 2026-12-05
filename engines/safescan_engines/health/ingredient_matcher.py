import re
from collections.abc import Sequence

from pydantic import BaseModel
from rapidfuzz import fuzz, process

from safescan_engines.config import settings
from safescan_engines.schemas import (
    IngredientHit,
    ProductDomain,
    SeverityTier,
)


class HazardEntry(BaseModel):
    canonical_name: str
    aliases: list[str] = []
    severity: SeverityTier
    domain: ProductDomain
    reason: str
    source_url: str | None = None


_NON_INGREDIENT_PATTERNS = (
    re.compile(r"₹|\b(?:M\.?\s*R\.?\s*P|Rs\.?|INR)\b", re.I),
    re.compile(r"/\s*(?:g|gm|gms|kg|ml|l|ltr|pack|unit|pc|pcs)\b", re.I),
    re.compile(
        r"\b(?:M\.?F\.?D|M\.?F\.?G|P\.?K\.?D|PACKED\s+ON|EXP(?:IRY)?|"
        r"BEST\s+BEFORE|USE\s+BY|NET\s*(?:WT|WEIGHT|QTY|QUANTITY|VOL)|"
        r"BATCH|B\.?\s*NO|LOT|L\.?\s*NO|FSSAI|CDSCO|LIC\.?\s*NO|"
        r"INCL(?:USIVE)?\.?\s*(?:OF)?\s*ALL\s*TAX(?:ES)?)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:Mfd\.?\s*by|Manufactured\s+by|Marketed\s+by|Imported\s+by|"
        r"Packed\s+by|Consumer\s*Care|Customer\s*Care)\b",
        re.I,
    ),
    re.compile(r"^\s*\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\s*$"),
    re.compile(r"^\s*\d{1,2}[./-]\d{2,4}\s*$"),
    re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:g|gm|gms|kg|ml|l|ltr)?\s*$", re.I),
)


def is_non_ingredient_metadata(token: str) -> bool:
    """Return True when token looks like Legal Metrology/pricing/date metadata."""
    cleaned = token.strip()
    if not cleaned:
        return True
    if any(pattern.search(cleaned) for pattern in _NON_INGREDIENT_PATTERNS):
        return True
    if re.search(r"\b[12]\d{13}\b", cleaned):
        return True
    return False


def _ingredient_base_key(token: str) -> str:
    """Normalize an ingredient token by stripping parenthetical lists and percentages."""
    stripped = re.sub(r"\([^()]*\)|\[[^\[\]]*\]|\{[^{}]*\}", "", token)
    stripped = re.sub(r"\b\d+(?:\.\d+)?\s*%", "", stripped)
    stripped = re.sub(r"[^a-z0-9]+", " ", stripped.casefold()).strip()
    return stripped or token.casefold()


def filter_ingredient_tokens(tokens: Sequence[str]) -> list[str]:
    """Strip non-ingredient metadata and deduplicate overlapping entries keeping the richer one."""
    ordered_keys: list[str] = []
    chosen_by_key: dict[str, str] = {}
    for token in tokens:
        text = re.sub(r"\s+", " ", str(token)).strip()
        if not text or is_non_ingredient_metadata(text):
            continue
        base_key = _ingredient_base_key(text)
        existing = chosen_by_key.get(base_key)
        if existing is None:
            ordered_keys.append(base_key)
            chosen_by_key[base_key] = text
        elif len(text) > len(existing):
            chosen_by_key[base_key] = text
    return [chosen_by_key[key] for key in ordered_keys]


def split_ingredients(raw_text: str | None) -> list[str]:
    if raw_text is None or not raw_text.strip():
        return []

    tokens: list[str] = []
    start = 0
    expected_closers: list[str] = []
    closing_for = {"(": ")", "[": "]", "{": "}"}
    for index, char in enumerate(raw_text):
        if char in closing_for:
            expected_closers.append(closing_for[char])
        elif expected_closers and char == expected_closers[-1]:
            expected_closers.pop()
        elif char in ",;" and not expected_closers:
            token = raw_text[start:index].strip()
            if token:
                tokens.append(token)
            start = index + 1
    tail = raw_text[start:].strip()
    if tail:
        tokens.append(tail)
    return filter_ingredient_tokens(tokens)


def normalize_token(token: str) -> str:
    norm = token.strip().lower().rstrip(".")
    norm = re.sub(r"^contains\s*:\s*", "", norm)
    norm = re.sub(r"\(?\s*\d+(?:\.\d+)?\s*%\s*\)?", "", norm)
    norm = re.sub(r"\bins[\s-]*([0-9]+)\b", r"ins\1", norm)
    norm = re.sub(r"\be[\s-]*([0-9]+)\b", r"e\1", norm)
    norm = norm.replace("sulphate", "sulfate").replace("colour", "color")
    norm = re.sub(r"\s+", " ", norm).strip()
    return norm


def _parenthetical_tokens(raw_token: str) -> list[str]:
    matches = re.findall(r"\(([^()]*)\)", raw_token)
    inner: list[str] = []
    for match in matches:
        inner.extend(part.strip() for part in match.split(",") if part.strip())
    return inner


def match_ingredients(
    tokens: list[str],
    catalog: Sequence[HazardEntry],
    threshold: int = settings.fuzzy_match_threshold,
    min_fuzzy_len: int = settings.min_fuzzy_token_length,
    domain: ProductDomain | None = None,
    allow_fuzzy: bool = True,
) -> list[IngredientHit]:
    exact_lookup: dict[str, HazardEntry] = {}
    for entry in catalog:
        if domain is not None and entry.domain != domain:
            continue
        names = [entry.canonical_name, *entry.aliases]
        for name in names:
            normalized = normalize_token(name)
            if normalized:
                exact_lookup.setdefault(normalized, entry)

    exact_keys = list(exact_lookup)
    hits: list[IngredientHit] = []

    for position, raw_token in enumerate(tokens, start=1):

        stripped_outer = re.sub(r"\([^()]*\)", "", raw_token).strip()
        candidates = [
            raw_token,
            stripped_outer,
            *_parenthetical_tokens(raw_token),
        ]

        matched_norm: str | None = None
        matched_entry: HazardEntry | None = None
        match_type: str | None = None
        match_score = 0.0
        matched_raw = raw_token

        for candidate in candidates:
            candidate_norm = normalize_token(candidate)
            if candidate_norm in exact_lookup:
                matched_norm = candidate_norm
                matched_entry = exact_lookup[candidate_norm]
                match_type = "exact"
                match_score = 100.0
                matched_raw = candidate
                break

        if matched_entry is None and allow_fuzzy:
            best_match: tuple[str, float] | None = None
            for candidate in candidates:
                candidate_norm = normalize_token(candidate)
                if len(candidate_norm) < min_fuzzy_len:
                    continue
                match = process.extractOne(
                    candidate_norm,
                    exact_keys,
                    scorer=fuzz.WRatio,
                    score_cutoff=threshold,
                )
                if match:
                    candidate_matched_norm, candidate_score, _ = match
                    candidate_score = round(float(candidate_score), 2)
                    if best_match is None or candidate_score > best_match[1]:
                        best_match = (candidate_matched_norm, candidate_score)

            if best_match is not None:
                matched_norm, match_score = best_match
                matched_entry = exact_lookup[matched_norm]
                match_type = "fuzzy"
                matched_raw = raw_token

        if matched_entry is not None and match_type is not None:
            hits.append(
                IngredientHit(
                    raw_token=matched_raw.strip(),
                    matched_canonical=matched_entry.canonical_name,
                    match_type=match_type,
                    match_score=match_score,
                    severity=matched_entry.severity,
                    position=position,
                    position_factor=1.0,
                    points_deducted=0.0,
                    reason=matched_entry.reason,
                    source_url=matched_entry.source_url,
                )
            )

    deduplicated: dict[str, IngredientHit] = {}
    for hit in hits:
        existing = deduplicated.get(hit.matched_canonical.lower())
        if existing is None:
            deduplicated[hit.matched_canonical.lower()] = hit
            continue
        if hit.position < existing.position:
            deduplicated[hit.matched_canonical.lower()] = hit

    return list(deduplicated.values())