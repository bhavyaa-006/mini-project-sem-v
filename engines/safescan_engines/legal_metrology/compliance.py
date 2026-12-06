from datetime import date
import re

from safescan_engines.schemas import (
    ClauseCheck,
    ComplianceResult,
    ComplianceStatus,
    ConfidenceLevel,
    ProductDomain,
    ProductExtractionResult,
)
from safescan_engines.legal_metrology.dual_mrp import check_dual_mrp
from safescan_engines.legal_metrology.parsers.expiry_date import parse_dates
from safescan_engines.legal_metrology.parsers.manufacturer_address import (
    parse_manufacturer_and_contact,
)
from safescan_engines.legal_metrology.parsers.mrp import parse_mrp
from safescan_engines.legal_metrology.parsers.net_quantity import parse_net_quantity
from safescan_engines.legal_metrology.rules import LM_RULES

_PIN_CODE_RE = re.compile(r"\b([1-9]\d{5})\b")
_UNIVERSAL_MANDATORY_CLAUSES = {
    "6(1)(a)",
    "6(1)(b)",
    "6(1)(c)",
    "6(1)(d)",
    "6(1)(da)",
    "6(1)(e)",
    "6(2)",
    "6(3)",
}


def _check(
    clause_id: str,
    status: ComplianceStatus,
    extracted_value: str | None = None,
    note: str = "",
    field: str | None = None,
    confidence: ConfidenceLevel | None = None,
    source: str | None = None,
) -> ClauseCheck:
    rule = LM_RULES[clause_id]
    return ClauseCheck(
        clause_id=clause_id,
        title=rule.title,
        status=status,
        field=field,
        extracted_value=extracted_value,
        note=note or rule.description,
        confidence=confidence,
        source=source,
    )


def _apply_confidence_guard(
    status: ComplianceStatus,
    confidence: ConfidenceLevel | None,
    note: str,
) -> tuple[ComplianceStatus, str]:
    """Low-confidence extractions can never trigger a FAIL check."""
    if status == ComplianceStatus.FAIL and confidence == "low":
        reason = "Low extraction confidence prevents a definitive failure; marked insufficient data for manual review."
        return ComplianceStatus.UNKNOWN, (f"{note} {reason}".strip() if note else reason)
    return status, note


def _ext_scalar(
    extraction: ProductExtractionResult | None,
    attr: str,
) -> tuple[str | None, ConfidenceLevel | None, str | None]:
    if extraction is None:
        return None, None, None
    field_obj = getattr(extraction, attr, None)
    if field_obj is None:
        return None, None, None
    val = field_obj.value
    if val is None:
        return None, field_obj.confidence, field_obj.source
    text = str(val).strip()
    return (text or None), field_obj.confidence, field_obj.source


def _combine_confidences(*confs: ConfidenceLevel | None) -> ConfidenceLevel | None:
    present = [c for c in confs if c is not None]
    if not present:
        return None
    rank = {"low": 0, "medium": 1, "high": 2}
    return min(present, key=lambda c: rank[c])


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
    domain: ProductDomain | None = ProductDomain.FOOD,
    product_name: str | None = None,
    reference_date: date | None = None,
    extraction: ProductExtractionResult | None = None,
) -> ComplianceResult:
    has_raw = bool(raw_text and raw_text.strip())
    if not has_raw and extraction is None:
        mandatory_ids = [
            "6(1)(a)", "6(1)(b)", "6(1)(c)", "6(1)(d)",
            "6(1)(da)", "6(1)(e)", "6(2)", "6(3)",
        ]
        checks = [
            _check(
                clause_id,
                ComplianceStatus.UNKNOWN,
                note="No label text or structured extraction available to verify this clause.",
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
                _check(
                    "6(8)",
                    ComplianceStatus.UNKNOWN,
                    note="No label text available to check veg/non-veg mark.",
                    field="veg_mark",
                )
            )
        return ComplianceResult(
            overall_status=ComplianceStatus.UNKNOWN,
            checks=checks,
            dual_mrp_detected=False,
        )

    text = raw_text or ""
    ext_mfg_name, conf_mfg_name, src_mfg_name = _ext_scalar(extraction, "manufacturer_name")
    ext_mfg_addr, conf_mfg_addr, src_mfg_addr = _ext_scalar(extraction, "manufacturer_address")
    ext_origin, conf_origin, src_origin = _ext_scalar(extraction, "country_of_origin")
    ext_name, conf_name, src_name = _ext_scalar(extraction, "product_name")
    ext_qty, conf_qty, src_qty = _ext_scalar(extraction, "net_quantity")
    ext_mfg_date, conf_mfg_date, src_mfg_date = _ext_scalar(extraction, "manufacture_date")
    ext_exp_date, conf_exp_date, src_exp_date = _ext_scalar(extraction, "expiry_date")
    ext_mrp, conf_mrp, src_mrp = _ext_scalar(extraction, "mrp")
    ext_mrp_val, conf_mrp_val, src_mrp_val = _ext_scalar(extraction, "mrp_value")
    ext_care, conf_care, src_care = _ext_scalar(extraction, "consumer_care_details")
    ext_batch, _, _ = _ext_scalar(extraction, "batch_number")
    ext_fssai, _, _ = _ext_scalar(extraction, "fssai_license_number")
    ext_bis, _, _ = _ext_scalar(extraction, "isi_bis_number")
    ext_cdsco, _, _ = _ext_scalar(extraction, "cdsco_license_number")
    ext_veg, conf_veg, src_veg = _ext_scalar(extraction, "veg_non_veg_mark")

    # Parse both raw OCR text and structured fields so either input path works cleanly.
    manufacturer_input = text
    if not text.strip() and (ext_mfg_name or ext_mfg_addr or ext_care or ext_origin):
        manufacturer_input = "\n".join(
            part
            for part in (
                f"Mfd. by: {ext_mfg_name or ''}".strip() if (ext_mfg_name or ext_mfg_addr) else "",
                ext_mfg_addr or "",
                f"Consumer Care: {ext_care}" if ext_care else "",
                f"Country of Origin: {ext_origin}" if ext_origin else "",
            )
            if part
        )
    manufacturer = parse_manufacturer_and_contact(manufacturer_input)

    resolved_mfg_name = ext_mfg_name or manufacturer.manufacturer_name
    resolved_mfg_addr = ext_mfg_addr or manufacturer.manufacturer_address
    pin_source_text = " ".join(
        part for part in (resolved_mfg_addr, manufacturer.entity_snippet, text) if part
    )
    has_pin = bool(_PIN_CODE_RE.search(pin_source_text)) if (resolved_mfg_name or resolved_mfg_addr or manufacturer.has_entity_declaration) else False
    has_entity = bool(resolved_mfg_name or resolved_mfg_addr or manufacturer.has_entity_declaration)

    mrp_source = text
    if ext_mrp:
        mrp_source = f"MRP {ext_mrp}\n{text}" if "mrp" not in ext_mrp.casefold() else f"{ext_mrp}\n{text}"
    mrp = parse_mrp(mrp_source)
    if not mrp.found and ext_mrp_val is not None:
        try:
            numeric_val = float(ext_mrp_val)
            mrp = mrp.model_copy(
                update={
                    "found": True,
                    "prices": [numeric_val],
                    "primary_price": numeric_val,
                    "raw_matches": [f"MRP ₹{numeric_val:.2f}"],
                }
            )
        except (TypeError, ValueError):
            pass

    qty_source = ext_qty or text
    net_qty = parse_net_quantity(qty_source)
    if not net_qty.found and ext_qty and text:
        net_qty = parse_net_quantity(text)

    date_input_parts = []
    if ext_mfg_date:
        date_input_parts.append(ext_mfg_date if re.search(r"\b(?:MFG|MFD|PKD|PACKED)\b", ext_mfg_date, re.I) else f"MFD {ext_mfg_date}")
    if ext_exp_date:
        date_input_parts.append(ext_exp_date if re.search(r"\b(?:EXP|USE\s*BY|BEST\s*BEFORE|BB)\b", ext_exp_date, re.I) else f"EXP {ext_exp_date}")
    if text:
        date_input_parts.append(text)
    dates = parse_dates("\n".join(date_input_parts), reference_date)

    dual = check_dual_mrp(mrp, mrp_source)

    checks: list[ClauseCheck] = []

    # 6(1)(a): Manufacturer / Packer / Importer Name & Address with PIN
    mfg_conf = _combine_confidences(conf_mfg_name, conf_mfg_addr)
    mfg_src = src_mfg_addr or src_mfg_name
    if has_entity and has_pin:
        mfg_status = ComplianceStatus.PASS
        mfg_note = "Manufacturer/packer/importer declaration with valid 6-digit Indian PIN code found."
    elif has_entity:
        mfg_status = ComplianceStatus.UNKNOWN
        mfg_note = "Manufacturer/packer/importer block present, but full address or 6-digit Indian PIN code is missing or truncated."
    else:
        mfg_status = ComplianceStatus.UNKNOWN
        mfg_note = "Manufacturer/packer/importer declaration not readable on label."
    mfg_status, mfg_note = _apply_confidence_guard(mfg_status, mfg_conf, mfg_note)
    checks.append(
        _check(
            "6(1)(a)",
            mfg_status,
            resolved_mfg_name or resolved_mfg_addr,
            mfg_note,
            field="manufacturer_name",
            confidence=mfg_conf,
            source=mfg_src,
        )
    )

    # 6(1)(aa): Country of origin (mandatory for imported products)
    resolved_origin = ext_origin or manufacturer.country_of_origin
    imported = bool(
        (manufacturer.entity_snippet and "imported by" in manufacturer.entity_snippet.lower())
        or "imported by" in text.lower()
        or "country of origin" in text.lower()
        or resolved_origin
    )
    if resolved_origin:
        origin_status = ComplianceStatus.PASS
        origin_note = f"Country of origin declared ({resolved_origin})."
    elif imported:
        origin_status = ComplianceStatus.UNKNOWN
        origin_note = "Imported/origin block indicated, but country of origin value was not readable."
    else:
        origin_status = ComplianceStatus.PASS
        origin_note = "Domestic pack (no import declaration detected)."
    origin_status, origin_note = _apply_confidence_guard(origin_status, conf_origin, origin_note)
    checks.append(
        _check(
            "6(1)(aa)",
            origin_status,
            resolved_origin,
            origin_note,
            field="country_of_origin",
            confidence=conf_origin,
            source=src_origin,
        )
    )

    # 6(1)(b): Common / Generic Name
    generic_value = (ext_name or (product_name.strip() if product_name and product_name.strip() else None))
    if generic_value:
        generic_status = ComplianceStatus.PASS
        generic_note = "Common/generic commodity name is declared."
    else:
        generic_status = ComplianceStatus.UNKNOWN
        generic_note = "Product or generic commodity name was not readable on label."
    generic_status, generic_note = _apply_confidence_guard(generic_status, conf_name, generic_note)
    checks.append(
        _check(
            "6(1)(b)",
            generic_status,
            generic_value,
            generic_note,
            field="product_name",
            confidence=conf_name,
            source=src_name,
        )
    )

    # 6(1)(c): Net Quantity (SI units)
    if net_qty.found:
        qty_status = ComplianceStatus.PASS if net_qty.is_standard_si else ComplianceStatus.FAIL
        qty_value = ext_qty or net_qty.raw_match
        qty_note = (
            "Net quantity declared in standard Legal Metrology units."
            if net_qty.is_standard_si
            else f"Net quantity '{qty_value}' uses non-standard / non-SI units under Rule 6(1)(c)."
        )
    elif ext_qty:
        qty_status = ComplianceStatus.UNKNOWN
        qty_value = ext_qty
        qty_note = "Net quantity text was extracted but could not be verified against standard SI units."
    else:
        qty_status = ComplianceStatus.UNKNOWN
        qty_value = None
        qty_note = "Net quantity declaration was not readable on label."
    qty_status, qty_note = _apply_confidence_guard(qty_status, conf_qty, qty_note)
    checks.append(
        _check(
            "6(1)(c)",
            qty_status,
            qty_value,
            qty_note,
            field="net_quantity",
            confidence=conf_qty,
            source=src_qty,
        )
    )

    # 6(1)(d): Month & Year of Manufacture / Packing
    resolved_mfg_date = ext_mfg_date or dates.mfg_date_raw
    if resolved_mfg_date:
        mfg_date_status = ComplianceStatus.PASS
        mfg_date_note = "Manufacturing/packing date declaration found."
    else:
        mfg_date_status = ComplianceStatus.UNKNOWN
        mfg_date_note = "Manufacturing/packing date was not readable on label."
    mfg_date_status, mfg_date_note = _apply_confidence_guard(mfg_date_status, conf_mfg_date, mfg_date_note)
    checks.append(
        _check(
            "6(1)(d)",
            mfg_date_status,
            resolved_mfg_date,
            mfg_date_note,
            field="manufacture_date",
            confidence=conf_mfg_date,
            source=src_mfg_date,
        )
    )

    # 6(1)(da): Expiry / Best Before / Use By (declaration presence — expiry itself is a safety warning, not a Legal Metrology fail)
    expiry_value = ext_exp_date or dates.expiry_raw or (
        f"{dates.relative_shelf_life_months} months"
        if dates.relative_shelf_life_months is not None
        else None
    )
    product_expired = bool(dates.is_expired is True and conf_exp_date != "low")
    expiry_warning = (
        f"Safety warning: product appears expired (printed date: {expiry_value})."
        if product_expired and expiry_value
        else "Safety warning: product appears expired."
        if product_expired
        else None
    )
    if expiry_value:
        expiry_status = ComplianceStatus.PASS
        expiry_note = (
            "Best-before / expiry declaration found (printed date is past reference month — flagged as safety warning)."
            if dates.is_expired is True
            else "Best-before / expiry declaration found."
        )
    else:
        expiry_status = ComplianceStatus.UNKNOWN
        expiry_note = "Expiry / best-before declaration was not readable on label."
    expiry_status, expiry_note = _apply_confidence_guard(expiry_status, conf_exp_date, expiry_note)
    checks.append(
        _check(
            "6(1)(da)",
            expiry_status,
            expiry_value,
            expiry_note,
            field="expiry_date",
            confidence=conf_exp_date,
            source=src_exp_date,
        )
    )

    # 6(1)(e): Maximum Retail Price
    effective_mrp_conf = conf_mrp or conf_mrp_val
    effective_mrp_src = src_mrp or src_mrp_val
    if mrp.found:
        valid_price = mrp.primary_price is not None and mrp.primary_price > 0
        mrp_status = ComplianceStatus.PASS if valid_price else ComplianceStatus.FAIL
        mrp_value = ext_mrp or ", ".join(str(price) for price in mrp.prices)
        mrp_note = (
            "MRP and inclusive-of-all-taxes declaration found."
            if mrp.has_tax_inclusive_text and valid_price
            else "Valid printed MRP detected."
            if valid_price
            else "Malformed or zero/negative MRP declaration."
        )
    elif ext_mrp:
        mrp_status = ComplianceStatus.UNKNOWN
        mrp_value = ext_mrp
        mrp_note = "MRP text was extracted but could not be parsed cleanly as a positive retail price."
    else:
        mrp_status = ComplianceStatus.UNKNOWN
        mrp_value = None
        mrp_note = "Maximum Retail Price (MRP) was not readable on label."
    mrp_status, mrp_note = _apply_confidence_guard(mrp_status, effective_mrp_conf, mrp_note)
    checks.append(
        _check(
            "6(1)(e)",
            mrp_status,
            mrp_value,
            mrp_note,
            field="mrp",
            confidence=effective_mrp_conf,
            source=effective_mrp_src,
        )
    )

    # 6(2): Consumer Care Contact Details
    care_value = ext_care or manufacturer.consumer_care_phone or manufacturer.consumer_care_email
    if care_value:
        care_status = ComplianceStatus.PASS
        care_note = "Consumer care contact details declared."
    else:
        care_status = ComplianceStatus.UNKNOWN
        care_note = "Consumer care phone or email was not readable on label."
    care_status, care_note = _apply_confidence_guard(care_status, conf_care, care_note)
    checks.append(
        _check(
            "6(2)",
            care_status,
            care_value,
            care_note,
            field="consumer_care_details",
            confidence=conf_care,
            source=src_care,
        )
    )

    # 6(3): Dual MRP check
    dual_status, dual_note = _apply_confidence_guard(dual.status, effective_mrp_conf, dual.note)
    dual_detected = bool(dual.dual_mrp_detected and dual_status == ComplianceStatus.FAIL)
    checks.append(
        _check(
            "6(3)",
            dual_status,
            ", ".join(str(price) for price in dual.prices_found),
            dual_note,
            field="mrp",
            confidence=effective_mrp_conf,
            source=effective_mrp_src,
        )
    )

    # 6(8): Cosmetic Veg / Non-Veg mark (only when category is cosmetic)
    if domain == ProductDomain.COSMETIC:
        if ext_veg:
            veg_status = ComplianceStatus.PASS
            veg_value = ext_veg
            veg_note = f"Vegetarian/non-vegetarian mark detected ({ext_veg})."
        elif re_search_veg_mark(text.lower()):
            veg_status = ComplianceStatus.PASS
            veg_value = "Vegetarian mark"
            veg_note = "Vegetarian mark detected on cosmetic pack."
        else:
            veg_status = ComplianceStatus.UNKNOWN
            veg_value = None
            veg_note = "Veg/non-veg symbol was not detected on cosmetic label."
        checks.append(
            _check(
                "6(8)",
                veg_status,
                veg_value,
                veg_note,
                field="veg_mark",
                confidence=conf_veg,
                source=src_veg,
            )
        )

    if any(check.status == ComplianceStatus.FAIL for check in checks):
        overall = ComplianceStatus.FAIL
    elif all(
        check.status == ComplianceStatus.PASS
        for check in checks
        if check.clause_id in _UNIVERSAL_MANDATORY_CLAUSES
    ):
        overall = ComplianceStatus.PASS
    else:
        overall = ComplianceStatus.UNKNOWN

    care_decl = ext_care or (
        " / ".join(
            value
            for value in (
                manufacturer.consumer_care_phone,
                manufacturer.consumer_care_email,
            )
            if value
        )
        or None
    )

    return ComplianceResult(
        overall_status=overall,
        checks=checks,
        dual_mrp_detected=dual_detected,
        product_expired=product_expired,
        expiry_warning=expiry_warning,
        declarations={
            key: value
            for key, value in {
                "mrp": ext_mrp or (", ".join(mrp.raw_matches) or None),
                "net_quantity": ext_qty or net_qty.raw_match,
                "manufacture_date": resolved_mfg_date,
                "expiry_date": expiry_value,
                "batch_number": ext_batch or parse_batch_number(text),
                "manufacturer_name": resolved_mfg_name,
                "manufacturer_address": resolved_mfg_addr,
                "consumer_care_details": care_decl,
                "country_of_origin": resolved_origin,
                "fssai_license_number": ext_fssai or parse_fssai_license(text),
                "isi_bis_number": ext_bis,
                "cdsco_license_number": ext_cdsco,
                "veg_non_veg_mark": ext_veg,
            }.items()
            if value
        },
    )


def re_search_veg_mark(text: str) -> bool:
    import re
    return bool(re.search(r"100%\s*vegetarian|(?:^|\W)veg(?:\W|$)|green\s*(?:dot|circle)", text, re.I))