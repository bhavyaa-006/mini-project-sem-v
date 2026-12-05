import re

from pydantic import BaseModel


class MrpParseResult(BaseModel):
    found: bool
    prices: list[float]
    primary_price: float | None
    has_tax_inclusive_text: bool
    raw_matches: list[str]


_MRP_HEADER_RE = re.compile(
    r"(?:M\s*\.?\s*R\s*\.?\s*P\s*\.?|MAX(?:IMUM)?\s*\.?\s*RETAIL\s*PRICE)",
    re.IGNORECASE,
)
_TAX_HEADER_RE = re.compile(
    r"(?:INCL(?:USIVE)?\.?\s*(?:OF)?\s*ALL\s*TAX(?:ES)?)",
    re.IGNORECASE,
)
_BOUNDARY_RE = re.compile(
    r"\b(?:PKD|MFD|MFG|PACKED|DATE\s+OF\s+PKG|EXP(?:IRY)?|USE\s*BY|"
    r"BEST\s*BEFORE|BB|BATCH|B\.?\s*NO|LOT|L\.?\s*NO|"
    r"NET\s*(?:WT|WEIGHT|VOL|QTY|QUANTITY)|FSSAI)\b",
    re.IGNORECASE,
)
_PRICE_RE = re.compile(
    r"[\s:\-]{0,4}(?:(?:₹|Rs\.?|INR)[\s:\-\.]{0,4})?(\d{1,5}(?:\.\d{1,2})?)(?:\s*/-)?"
    r"(?![\d.])(?!\s*/\s*(?:g|gm|gms|kg|ml|l|ltr|unit|pc|pcs|\d)\b)",
    re.IGNORECASE,
)
_STANDALONE_CURRENCY_RE = re.compile(
    r"(?:₹|Rs\.?|INR)\s*(\d{1,5}(?:\.\d{1,2})?)(?:\s*/-)?"
    r"(?![\d.])(?!\s*/\s*(?:g|gm|gms|kg|ml|l|ltr|unit|pc|pcs|\d)\b)",
    re.IGNORECASE,
)


def _extract_prices_near(
    text: str,
    header_re: re.Pattern[str],
) -> tuple[list[float], list[str]]:
    prices: list[float] = []
    raw_matches: list[str] = []
    for header in header_re.finditer(text):
        tail = text[header.end():]
        # Restrict window to 60 chars and at most 2 subsequent lines.
        lines = tail.splitlines(keepends=True)
        window = "".join(lines[:3])[:60]
        boundary = _BOUNDARY_RE.search(window)
        if boundary:
            window = window[:boundary.start()]
        if "|" in window:
            window = window.split("|", 1)[0]
        next_header = header_re.search(window)
        if next_header:
            window = window[:next_header.start()]
        price_match = _PRICE_RE.search(window)
        if not price_match:
            continue
        # Ensure we didn't match a bare integer that is part of a date like 09/2026.
        after_price = window[price_match.end():]
        if after_price.lstrip().startswith("/") and not after_price.lstrip().startswith("/-"):
            continue
        try:
            value = float(price_match.group(1))
        except (TypeError, ValueError):
            continue
        prices.append(value)
        snippet = re.sub(
            r"\s+",
            " ",
            f"{header.group(0)}{window[:price_match.end()]}",
        ).strip()
        raw_matches.append(snippet)
    return prices, raw_matches


def parse_mrp(text: str | None) -> MrpParseResult:
    if not text or not text.strip():
        return MrpParseResult(
            found=False,
            prices=[],
            primary_price=None,
            has_tax_inclusive_text=False,
            raw_matches=[],
        )

    normalized = re.sub(r"[ \t]+", " ", text)
    prices, raw_matches = _extract_prices_near(normalized, _MRP_HEADER_RE)
    if not prices:
        prices, raw_matches = _extract_prices_near(normalized, _TAX_HEADER_RE)

    if not prices:
        currency_matches = list(_STANDALONE_CURRENCY_RE.finditer(normalized))
        unique_currency_values = list(
            dict.fromkeys(float(match.group(1)) for match in currency_matches)
        )
        if len(unique_currency_values) == 1:
            prices.extend(unique_currency_values)
            raw_matches.extend(match.group(0).strip() for match in currency_matches)

    unique = list(dict.fromkeys(prices))
    tax_text = _TAX_HEADER_RE.search(normalized)
    return MrpParseResult(
        found=bool(unique),
        prices=unique,
        primary_price=unique[0] if unique else None,
        has_tax_inclusive_text=tax_text is not None,
        raw_matches=list(dict.fromkeys(raw_matches)),
    )