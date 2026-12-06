import re

from pydantic import BaseModel

from safescan_engines.schemas import ComplianceStatus
from safescan_engines.legal_metrology.parsers.mrp import (
    MrpParseResult,
    _MRP_HEADER_RE,
    _PRICE_RE,
)


class DualMrpResult(BaseModel):
    dual_mrp_detected: bool
    prices_found: list[float]
    status: ComplianceStatus
    note: str


def _explicit_mrp_labelled_prices(mrp_result: MrpParseResult) -> list[float]:
    explicit: list[float] = []
    for match_str in mrp_result.raw_matches:
        if not _MRP_HEADER_RE.search(match_str):
            continue
        price_match = _PRICE_RE.search(_MRP_HEADER_RE.sub("", match_str, count=1))
        if not price_match:
            continue
        try:
            explicit.append(float(price_match.group(1)))
        except (TypeError, ValueError):
            continue
    return list(dict.fromkeys(explicit))


def check_dual_mrp(
    mrp_result: MrpParseResult,
    raw_text: str | None = None,
) -> DualMrpResult:
    unique = list(dict.fromkeys(mrp_result.prices))
    if len(unique) <= 1:
        status = ComplianceStatus.PASS if unique else ComplianceStatus.UNKNOWN
        return DualMrpResult(
            dual_mrp_detected=False,
            prices_found=unique,
            status=status,
            note=(
                "Rule 6(3) / Rule 18: single consistent MRP declaration found."
                if unique
                else "Rule 6(3) / Rule 18: no MRP declaration found to verify."
            ),
        )

    explicit_mrp_prices = _explicit_mrp_labelled_prices(mrp_result)
    revised_or_offer = bool(
        raw_text
        and re.search(r"revised\s+mrp|offer\s+price", raw_text, re.I)
        and min(unique) < max(unique)
    )
    if revised_or_offer or len(explicit_mrp_prices) < 2:
        return DualMrpResult(
            dual_mrp_detected=False,
            prices_found=unique,
            status=ComplianceStatus.UNKNOWN,
            note=(
                "Rule 6(3) / Rule 18: ambiguous multiple prices detected without two distinct "
                "explicitly labelled MRP values; insufficient data to confirm dual-MRP conflict."
            ),
        )

    return DualMrpResult(
        dual_mrp_detected=True,
        prices_found=explicit_mrp_prices,
        status=ComplianceStatus.FAIL,
        note=(
            "Rule 6(3) / Rule 18: conflicting MRP declarations found ("
            + ", ".join(str(p) for p in explicit_mrp_prices)
            + ")."
        ),
    )