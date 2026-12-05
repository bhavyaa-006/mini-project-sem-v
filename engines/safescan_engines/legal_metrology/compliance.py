from datetime import date
import re

from safescan_engines.schemas import (
    ClauseCheck,
    ComplianceResult,
    ComplianceStatus,
    ProductDomain,
)
from safescan_engines.legal_metrology.dual_mrp import check_dual_mrp
from safescan_engines.legal_metrology.parsers.expiry_date import parse_dates
from safescan_engines.legal_metrology.parsers.manufacturer_address import (
    parse_manufacturer_and_contact,
)
from safescan_engines.legal_metrology.parsers.mrp import parse_mrp
from safescan_engines.legal_metrology.parsers.net_quantity import parse_net_quantity
from safescan_engines.legal_metrology.rules import LM_RULES


def _check(
    clause_id: str,
    status: ComplianceStatus,
    extracted_value: str | None = None,
    note: str = "",
    field: str | None = None,
) -> ClauseCheck:
    rule = LM_RULES[clause_id]
    return ClauseCheck(
        clause_id=clause_id,
        title=rule.title,
        status=status,
        field=field,
        extracted_value=extracted_value,
        note=note,
    )


def parse_batch_number(text: str) -> str | None:
    match = re.search(
        r"\b(?:BATCH|B\.?\s*NO\.?|LOT|L\.?\s*NO\.?)"
        r"(?:[\s:.\-/]*\b(?:NO\.?|NUMBER|CODE|DATE)\b)?"
        r"[\s:.\-\n]{0,60}"
        r"(?!(?:NO|NUMBER|CODE|DATE|PKD|MFD|MFG|EXP|MRP|NET|FSSAI)\b)"
        r"([A-Z0-9][A-Z0-9/\-]{1,18})\b",
        text,
        re.I,
    )
    return match.group(1) if match else None


def parse_fssai_license(text: str) -> str | None:
    match = re.search(r"(?<!\d)([12](?:[ \t]*\d){13})(?![ \t]*\d)", text)
    return re.sub(r"\s+", "", match.group(1)) if match else None


def evaluate_legal_metrology(
    raw_text: str | None,
    domain: ProductDomain = ProductDomain.FOOD,
    product_name: str | None = None,
    reference_date: date | None = None,
) -> ComplianceResult:
    if not raw_text or not raw_text.strip():
        mandatory_ids = [
            "6(1)(a)", "6(1)(b)", "6(1)(c)", "6(1)(d)",
            "6(1)(da)", "6(1)(e)", "6(2)", "6(3)",
        ]
        checks = [
            _check(
                clause_id,
                ComplianceStatus.UNKNOWN,
                field={
                    "6(1)(a)": "manufacturer_name",
                    "6(1)(b)": "product_name",
                    "6(1)(c)": "net_quantity",
                    "6(1)(d)": "manufacture_date",
                    "6(1)(da)": "expiry_date",
                    "6(1)(e)": "mrp",
                    "6(2)": "consumer_care_details",
                    "6(3)": "mrp",
                }[clause_id],
            )
            for clause_id in mandatory_ids
        ]
        if domain == ProductDomain.COSMETIC:
            checks.append(
                _check("6(8)", ComplianceStatus.UNKNOWN, field="veg_mark")
            )
        return ComplianceResult(
            overall_status=ComplianceStatus.UNKNOWN,
            checks=checks,
            dual_mrp_detected=False,
        )

    mrp = parse_mrp(raw_text)
    net_qty = parse_net_quantity(raw_text)
    dates = parse_dates(raw_text, reference_date)
    manufacturer = parse_manufacturer_and_contact(raw_text)
    dual = check_dual_mrp(mrp, raw_text)

    checks: list[ClauseCheck] = []

    if manufacturer.has_entity_declaration:
        status = ComplianceStatus.PASS if manufacturer.has_valid_pin else ComplianceStatus.FAIL
    else:
        status = ComplianceStatus.UNKNOWN
    checks.append(_check(
        "6(1)(a)", status,
        manufacturer.manufacturer_name,
        "Valid 6-digit Indian PIN code found." if manufacturer.has_valid_pin
        else "Manufacturer/packer/importer block present without a valid 6-digit PIN."
        if manufacturer.has_entity_declaration else "",
        field="manufacturer_name",
    ))

    imported = bool(
        manufacturer.entity_snippet
        and "imported by" in manufacturer.entity_snippet.lower()
    ) or "country of origin" in raw_text.lower()
    if imported:
        origin_status = ComplianceStatus.PASS if manufacturer.country_of_origin else ComplianceStatus.UNKNOWN
    else:
        origin_status = ComplianceStatus.PASS
    checks.append(_check(
        "6(1)(aa)", origin_status,
        manufacturer.country_of_origin,
        "Country of origin declaration." if manufacturer.country_of_origin
        else ("Imported product; origin declaration is missing." if imported else "Not applicable."),
        field="country_of_origin",
    ))

    generic_value = product_name.strip() if product_name and product_name.strip() else None
    if generic_value:
        generic_status = ComplianceStatus.PASS
    else:
        generic_status = ComplianceStatus.UNKNOWN
    checks.append(
        _check("6(1)(b)", generic_status, generic_value, field="product_name")
    )

    if net_qty.found:
        qty_status = ComplianceStatus.PASS if net_qty.is_standard_si else ComplianceStatus.FAIL
        qty_value = net_qty.raw_match
    else:
        qty_status = ComplianceStatus.UNKNOWN
        qty_value = None
    checks.append(
        _check("6(1)(c)", qty_status, qty_value, field="net_quantity")
    )

    mfg_status = ComplianceStatus.PASS if dates.mfg_date_raw else ComplianceStatus.UNKNOWN
    checks.append(_check(
        "6(1)(d)", mfg_status,
        dates.mfg_date_raw,
        field="manufacture_date",
    ))

    if dates.is_expired is True:
        expiry_status = ComplianceStatus.FAIL
    elif dates.expiry_raw or dates.relative_shelf_life_months is not None:
        expiry_status = ComplianceStatus.PASS
    else:
        expiry_status = ComplianceStatus.UNKNOWN
    expiry_value = dates.expiry_raw or (
        f"{dates.relative_shelf_life_months} months"
        if dates.relative_shelf_life_months is not None else None
    )
    checks.append(_check(
        "6(1)(da)", expiry_status, expiry_value,
        "Expiry date is before the reference month." if dates.is_expired else "",
        field="expiry_date",
    ))

    if mrp.found:
        valid_price = mrp.primary_price is not None and mrp.primary_price > 0
        mrp_status = ComplianceStatus.PASS if valid_price else ComplianceStatus.FAIL
        mrp_value = ", ".join(str(price) for price in mrp.prices)
        mrp_note = (
            "MRP and inclusive-of-all-taxes declaration found."
            if mrp.has_tax_inclusive_text
            else "Valid printed MRP detected."
            if valid_price
            else "Malformed MRP declaration."
        )
    else:
        mrp_status = ComplianceStatus.UNKNOWN
        mrp_value = None
        mrp_note = ""
    checks.append(_check("6(1)(e)", mrp_status, mrp_value, mrp_note, field="mrp"))

    care_value = manufacturer.consumer_care_phone or manufacturer.consumer_care_email
    care_status = ComplianceStatus.PASS if care_value else ComplianceStatus.UNKNOWN
    checks.append(
        _check("6(2)", care_status, care_value, field="consumer_care_details")
    )

    checks.append(_check(
        "6(3)", dual.status,
        ", ".join(str(price) for price in dual.prices_found),
        dual.note,
        field="mrp",
    ))

    if domain == ProductDomain.COSMETIC:
        veg_match = raw_text.lower()
        if re_search_veg_mark(veg_match):
            veg_status = ComplianceStatus.PASS
            veg_value = "Vegetarian mark"
        else:
            veg_status = ComplianceStatus.UNKNOWN
            veg_value = None
        checks.append(_check("6(8)", veg_status, veg_value, field="veg_mark"))

    if any(check.status == ComplianceStatus.FAIL for check in checks):
        overall = ComplianceStatus.FAIL
    elif all(
        check.status == ComplianceStatus.PASS
        for check in checks
        if check.clause_id in {
            "6(1)(a)", "6(1)(b)", "6(1)(c)", "6(1)(d)",
            "6(1)(da)", "6(1)(e)", "6(2)", "6(3)",
        }
    ):
        overall = ComplianceStatus.PASS
    else:
        overall = ComplianceStatus.UNKNOWN

    return ComplianceResult(
        overall_status=overall,
        checks=checks,
        dual_mrp_detected=dual.dual_mrp_detected,
        declarations={
            key: value
            for key, value in {
                "mrp": ", ".join(mrp.raw_matches) or None,
                "net_quantity": net_qty.raw_match,
                "manufacture_date": dates.mfg_date_raw,
                "expiry_date": dates.expiry_raw
                or (
                    f"{dates.relative_shelf_life_months} months"
                    if dates.relative_shelf_life_months is not None
                    else None
                ),
                "batch_number": parse_batch_number(raw_text),
                "manufacturer_name": manufacturer.manufacturer_name,
                "manufacturer_address": manufacturer.manufacturer_address,
                "consumer_care_details": " / ".join(
                    value
                    for value in (
                        manufacturer.consumer_care_phone,
                        manufacturer.consumer_care_email,
                    )
                    if value
                )
                or None,
                "country_of_origin": manufacturer.country_of_origin,
                "fssai_license_number": parse_fssai_license(raw_text),
            }.items()
            if value
        },
    )


def re_search_veg_mark(text: str) -> bool:
    import re
    return bool(re.search(r"100%\s*vegetarian|(?:^|\W)veg(?:\W|$)|green\s*(?:dot|circle)", text, re.I))