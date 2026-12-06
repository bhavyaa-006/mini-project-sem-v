from datetime import date

from safescan_engines.legal_metrology.compliance import evaluate_legal_metrology
from safescan_engines.legal_metrology.parsers.expiry_date import parse_dates
from safescan_engines.legal_metrology.parsers.manufacturer_address import (
    parse_manufacturer_and_contact,
)
from safescan_engines.legal_metrology.parsers.mrp import parse_mrp
from safescan_engines.legal_metrology.parsers.net_quantity import parse_net_quantity
from safescan_engines.schemas import ComplianceStatus, ProductDomain


def check(result, clause_id):
    return next(check for check in result.checks if check.clause_id == clause_id)


def test_fully_compliant_indian_food_pack():
    text = (
        "Mfd. by: ABC Foods Pvt. Ltd., Bengaluru - 560064\n"
        "Consumer Care: 1800-123-4567 / care@abcfoods.in\n"
        "Net Wt.: 250 g\n"
        "MFD: 09/2026\n"
        "BEST BEFORE 9 MONTHS FROM MFD\n"
        "MRP Rs. 120.00 (Incl. of all taxes)"
    )
    result = evaluate_legal_metrology(
        text,
        product_name="ABC Masala Oats",
        reference_date=date(2026, 11, 22),
    )
    assert result.overall_status == ComplianceStatus.PASS
    assert not [item for item in result.checks if item.status == ComplianceStatus.FAIL]
    assert check(result, "6(1)(da)").extracted_value is not None


def test_valid_mrp_without_tax_clause_passes_and_missing_is_unknown():
    result = evaluate_legal_metrology("MRP: ₹330.00", product_name="Test Snack")
    assert check(result, "6(1)(e)").status == ComplianceStatus.PASS
    missing = evaluate_legal_metrology("Net Wt: 100 g", product_name="Test Snack")
    assert check(missing, "6(1)(e)").status == ComplianceStatus.UNKNOWN


def test_non_si_quantity_fails():
    result = evaluate_legal_metrology("Net Wt: 8 oz", product_name="Test Snack")
    parsed = parse_net_quantity("Net Wt: 8 oz")
    assert parsed.found is True
    assert parsed.is_standard_si is False
    assert check(result, "6(1)(c)").status == ComplianceStatus.FAIL


def test_expired_relative_best_before_sets_warning_not_metrology_fail():
    dates = parse_dates(
        "MFD: 01/2025, BEST BEFORE 6 MONTHS",
        reference_date=date(2026, 11, 22),
    )
    assert dates.expiry_year_month == (2025, 7)
    assert dates.is_expired is True

    result = evaluate_legal_metrology(
        "MFD: 01/2025, BEST BEFORE 6 MONTHS",
        product_name="Test Snack",
        reference_date=date(2026, 11, 22),
    )
    assert result.product_expired is True
    assert result.expiry_warning is not None
    assert check(result, "6(1)(da)").status == ComplianceStatus.PASS
    assert result.overall_status != ComplianceStatus.FAIL


def test_dual_mrp_fails():
    mrp = parse_mrp("MRP ₹150.00 and MRP ₹180.00")
    assert len(mrp.prices) == 2
    result = evaluate_legal_metrology(
        "MRP ₹150.00 and MRP ₹180.00",
        product_name="Test Snack",
    )
    assert result.dual_mrp_detected is True
    assert check(result, "6(3)").status == ComplianceStatus.FAIL


def test_blurry_text_returns_unknown():
    result = evaluate_legal_metrology(
        "Crunchy Masala Oats, Batch A12",
    )
    assert result.overall_status == ComplianceStatus.UNKNOWN
    assert all(
        item.status != ComplianceStatus.FAIL
        for item in result.checks
    )


def test_cosmetic_veg_mark_is_optional_when_not_detected():
    result = evaluate_legal_metrology(
        (
            "Mfd. by: Beauty Labs Pvt. Ltd., Bengaluru - 560001\n"
            "Net Quantity: 100 ml\n"
            "MFD: 08/2026\n"
            "BEST BEFORE 12 MONTHS\n"
            "MRP: Rs. 250.00 (Incl. of all taxes)\n"
            "Consumer Care: care@beauty.in"
        ),
        domain=ProductDomain.COSMETIC,
        product_name="Face Cream",
    )
    assert check(result, "6(8)").status == ComplianceStatus.UNKNOWN
    assert result.overall_status == ComplianceStatus.PASS


def test_ddmmyyyy_expiry_and_packed_on():
    dates = parse_dates(
        "PACKED ON 15/08/2026, EXP: 25/08/2027",
        reference_date=date(2026, 11, 22),
    )
    assert dates.mfg_year_month == (2026, 8)
    assert dates.expiry_year_month == (2027, 8)
    assert dates.is_expired is False


def test_common_ocr_currency_and_quantity_variants():
    assert parse_mrp("Rs. 20").primary_price == 20.0
    assert parse_mrp("₹20").primary_price == 20.0
    assert parse_mrp("MRP 20.00").primary_price == 20.0
    assert parse_net_quantity("56.7g").raw_match == "56.7g"
    assert parse_net_quantity("NET WT 100g").raw_match == "NET WT 100g"


def test_common_packing_manufacture_and_expiry_labels():
    dates = parse_dates("PKD 10/2026\nMFD BY 10/2026\nUSE BY 10/2027")
    assert dates.mfg_date_raw == "10/2026"
    assert dates.expiry_raw == "10/2027"
    assert parse_dates("BEST BEFORE 10/2027").expiry_raw == "10/2027"
    assert parse_manufacturer_and_contact("MARKETED BY Acme Foods").entity_snippet


def test_multiline_inkjet_declarations_and_wrapped_contact_blocks():
    text = (
        "MRP\nRs.\n95/-\n"
        "PKD\n12.04.25\n"
        "USE BY\n12.10.25\n"
        "B.NO\nAB12-3\n"
        "MFD. BY\nAcme Foods Pvt Ltd\nBengaluru\n560064\n"
        "1800 123 4567\n"
        "FSSAI 10012 02100 0071"
    )

    mrp = parse_mrp(text)
    dates = parse_dates(text)
    manufacturer = parse_manufacturer_and_contact(text)
    evaluated = evaluate_legal_metrology(text, product_name="Test Food")

    assert mrp.primary_price == 95.0
    assert parse_mrp("₹0.95/g").found is False
    assert dates.mfg_date_raw == "12.04.25"
    assert dates.expiry_raw == "12.10.25"
    assert manufacturer.manufacturer_name == "Acme Foods Pvt Ltd"
    assert "Bengaluru" in (manufacturer.manufacturer_address or "")
    assert manufacturer.pin_code == "560064"
    assert manufacturer.consumer_care_phone == "1800 123 4567"
    assert evaluated.declarations["batch_number"] == "AB12-3"
    assert evaluated.declarations["fssai_license_number"] == "10012021000071"
    assert evaluated.checks[0].field == "manufacturer_name"


def test_multiline_date_aliases_and_relative_days():
    dates = parse_dates(
        "MFG\n12 MAR 25\nBB\n30 DAYS FROM PKD",
        reference_date=date(2025, 3, 1),
    )
    assert dates.mfg_date_raw == "12 MAR 25"
    assert dates.expiry_raw == "30 DAYS FROM PKD"
    assert dates.relative_shelf_life_months is None

    assert parse_dates("MFD 12/03/25").mfg_date_raw == "12/03/25"
    assert parse_dates("EXP 12-03-2025").expiry_raw == "12-03-2025"
    assert parse_dates("PKD 12.03.25").mfg_date_raw == "12.03.25"
    assert parse_dates("DATE OF PKG\n15.08.2026").mfg_date_raw == "15.08.2026"


def test_proximity_headers_consumer_care_and_batch_exclusions():
    text = (
        "Mfd. & Mktd. by: Herbal Co Pvt Ltd, Plot 12, Pune - 411001\n"
        "Consumer Care: 1860-425-1234 / care@herbal.co.in\n"
        "QUANTITY\n250 g\n"
        "LOT NO.\nDATE\n"
        "BATCH NO:\nL99-AB\n"
        "INCL OF ALL TAXES\nRs. 149/-\n"
    )
    evaluated = evaluate_legal_metrology(text, product_name="Herbal Mix")
    assert evaluated.declarations["mrp"] == "INCL OF ALL TAXES Rs. 149/-"
    assert evaluated.declarations["net_quantity"] == "QUANTITY\n250 g"
    assert evaluated.declarations["batch_number"] == "L99-AB"
    assert evaluated.declarations["manufacturer_name"] == "Herbal Co Pvt Ltd"
    assert "411001" in evaluated.declarations["manufacturer_address"]
    assert "1860-425-1234" in evaluated.declarations["consumer_care_details"]
    assert "care@herbal.co.in" in evaluated.declarations["consumer_care_details"]