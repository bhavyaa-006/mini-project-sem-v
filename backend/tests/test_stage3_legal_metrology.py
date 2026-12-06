"""Stage 3 tests for deterministic tri-state Legal Metrology evaluation and guards."""

from datetime import date
import uuid

from app.schemas.analysis import LegalMetrology, LegalMetrologyCheck
from app.services.engine_adapter import EngineAdapter
from safescan_engines.legal_metrology.compliance import evaluate_legal_metrology
from safescan_engines.legal_metrology.dual_mrp import check_dual_mrp
from safescan_engines.legal_metrology.parsers.mrp import MrpParseResult, parse_mrp
from safescan_engines.schemas import (
    ComplianceStatus,
    ExtractedField,
    ProductDomain,
    ProductExtractionResult,
)


def _clause(result, clause_id: str):
    return next(c for c in result.checks if c.clause_id == clause_id)


def _register_and_login(client, prefix: str = "s3") -> dict[str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"
    pw = "Password123!"
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Stage3 Tester", "email": email, "password": pw},
    )
    assert reg.status_code == 201
    login = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_structured_pass_populates_tristate_reasons_and_confidences():
    extraction = ProductExtractionResult(
        product_name=ExtractedField(value="Rolled Oats", confidence="high", source="panel_0:front_panel"),
        mrp=ExtractedField(value="MRP ₹180.00 (Incl. of all taxes)", confidence="high", source="panel_0:legal_block"),
        net_quantity=ExtractedField(value="500 g", confidence="high", source="panel_0:legal_block"),
        manufacture_date=ExtractedField(value="09/2026", confidence="medium", source="panel_0:legal_block"),
        expiry_date=ExtractedField(value="09/2027", confidence="high", source="panel_0:legal_block"),
        manufacturer_name=ExtractedField(value="GrainCo India Pvt. Ltd.", confidence="high", source="panel_0:legal_block"),
        manufacturer_address=ExtractedField(value="Plot 9, Industrial Estate, Bengaluru - 560064", confidence="high", source="panel_0:legal_block"),
        consumer_care_details=ExtractedField(value="1800-111-2222 / care@grainco.in", confidence="high", source="panel_0:legal_block"),
        field_sources={
            "mrp": "panel_0:legal_block",
            "net_quantity": "panel_0:legal_block",
        },
    )
    engine_res = evaluate_legal_metrology(
        None,
        domain=ProductDomain.FOOD,
        reference_date=date(2026, 11, 22),
        extraction=extraction,
    )
    assert engine_res.overall_status == ComplianceStatus.PASS
    assert _clause(engine_res, "6(1)(a)").confidence == "high"
    assert _clause(engine_res, "6(1)(d)").confidence == "medium"

    adapter_resp = EngineAdapter().analyze_unidentified_label(
        scan_id="s3-pass-1",
        ocr_text="Rolled Oats\nMRP ₹180.00\nNet Wt 500 g\nMFD 09/2026\nEXP 09/2027",
        structured_extraction=extraction,
    )
    legal = adapter_resp.legal_metrology
    assert legal.overall_status == "compliant"
    assert legal.compliant is True
    assert legal.failed_fields == []
    assert legal.missing_required_fields == []
    assert adapter_resp.pack_verified is True
    assert legal.field_confidences["mrp"] == "high"
    assert legal.field_confidences["manufacture_date"] == "medium"
    mrp_check = next(c for c in legal.checks if c.clause_id == "6(1)(e)")
    assert mrp_check.status == "pass"
    assert mrp_check.check_status == "pass"
    assert mrp_check.confidence == "high"
    assert mrp_check.reason


def test_fail_cases_non_si_and_explicit_dual_mrp():
    non_si = evaluate_legal_metrology(
        "Net Wt: 8 oz",
        domain=ProductDomain.FOOD,
        product_name="Snack",
    )
    assert non_si.overall_status == ComplianceStatus.FAIL
    assert _clause(non_si, "6(1)(c)").status == ComplianceStatus.FAIL

    # Expired expiry date triggers product_expired safety warning, NOT Legal Metrology FAIL
    expired = evaluate_legal_metrology(
        "MFD: 01/2025, BEST BEFORE 6 MONTHS",
        domain=ProductDomain.FOOD,
        product_name="Snack",
        reference_date=date(2026, 11, 22),
    )
    assert expired.product_expired is True
    assert expired.expiry_warning is not None
    assert expired.overall_status != ComplianceStatus.FAIL
    assert _clause(expired, "6(1)(da)").status == ComplianceStatus.PASS

    expired_adapter = EngineAdapter().analyze_unidentified_label(
        scan_id="s3-expired-warn",
        ocr_text="Mfd. by: Peak Foods, Bengaluru - 560064\nNet Wt: 100 g\nMFD: 01/2025\nEXP: 06/2025\nMRP: Rs. 50.00\nConsumer Care: 1800-111-2222",
        structured_extraction=ProductExtractionResult(
            product_name=ExtractedField(value="Snack", confidence="high"),
            expiry_date=ExtractedField(value="06/2025", confidence="high"),
        ),
    )
    assert expired_adapter.legal_metrology.overall_status == "compliant"
    assert expired_adapter.legal_metrology.compliant is True
    assert expired_adapter.pack_verified is True
    assert expired_adapter.product_expired is True
    assert expired_adapter.expiry_warning is not None
    assert any("expired" in w.lower() for w in expired_adapter.warnings)

    dual = evaluate_legal_metrology(
        "MRP ₹150.00 and MRP ₹180.00",
        domain=ProductDomain.FOOD,
        product_name="Snack",
    )
    assert dual.overall_status == ComplianceStatus.FAIL
    assert dual.dual_mrp_detected is True
    assert _clause(dual, "6(3)").status == ComplianceStatus.FAIL

    adapter_fail = EngineAdapter().analyze_unidentified_label(
        scan_id="s3-fail-1",
        ocr_text="Snack Pack\nNet Wt: 8 oz\nMRP ₹150.00 and MRP ₹180.00",
    )
    assert adapter_fail.legal_metrology.overall_status == "non_compliant"
    assert adapter_fail.legal_metrology.compliant is False
    assert adapter_fail.pack_verified is False
    assert "net_quantity" in adapter_fail.legal_metrology.failed_fields
    assert "mrp" in adapter_fail.legal_metrology.failed_fields


def test_truncated_address_missing_pin_and_ambiguous_dual_mrp_give_insufficient_data():
    # Manufacturer block with truncated address and NO 6-digit PIN -> UNKNOWN (insufficient_data), not FAIL
    truncated = evaluate_legal_metrology(
        (
            "Mfd. by: Acme Foods Pvt. Ltd., Plot 42, Industrial Area, Mumbai\n"
            "Net Wt: 100 g\nMFD: 09/2026\nBEST BEFORE 9 MONTHS\n"
            "MRP: ₹60.00\nConsumer Care: 1800-123-4567"
        ),
        domain=ProductDomain.FOOD,
        product_name="Test Biscuits",
        reference_date=date(2026, 11, 22),
    )
    addr_check = _clause(truncated, "6(1)(a)")
    assert addr_check.status == ComplianceStatus.UNKNOWN
    assert "pin" in addr_check.note.lower() or "truncated" in addr_check.note.lower()
    assert truncated.overall_status == ComplianceStatus.UNKNOWN

    # Ambiguous stray/promotional/revised pricing without two clear MRP labels -> UNKNOWN, not FAIL
    ambiguous_revised = check_dual_mrp(
        parse_mrp("MRP ₹150.00 and Revised MRP ₹180.00"),
        "MRP ₹150.00 and Revised MRP ₹180.00",
    )
    assert ambiguous_revised.status == ComplianceStatus.UNKNOWN
    assert ambiguous_revised.dual_mrp_detected is False

    ambiguous_tax_only = check_dual_mrp(
        parse_mrp("Incl. of all taxes ₹150.00\nIncl. of all taxes ₹120.00"),
        "Incl. of all taxes ₹150.00\nIncl. of all taxes ₹120.00",
    )
    assert ambiguous_tax_only.status == ComplianceStatus.UNKNOWN
    assert ambiguous_tax_only.dual_mrp_detected is False

    stray_unlabelled = check_dual_mrp(
        MrpParseResult(
            found=True,
            prices=[85.0, 90.0],
            primary_price=85.0,
            has_tax_inclusive_text=False,
            raw_matches=["₹85.00", "₹90.00"],
        ),
        "₹85.00 and ₹90.00",
    )
    assert stray_unlabelled.status == ComplianceStatus.UNKNOWN
    assert stray_unlabelled.dual_mrp_detected is False

    # Promo savings alongside a single MRP does not fail 6(3)
    single_mrp_with_promo = evaluate_legal_metrology(
        "MRP ₹120.00 (Save ₹20!)\nNet Wt: 200 g",
        product_name="Test Chips",
    )
    assert _clause(single_mrp_with_promo, "6(3)").status == ComplianceStatus.PASS


def test_low_confidence_field_can_never_produce_fail():
    extraction = ProductExtractionResult(
        product_name=ExtractedField(value="Blurry Jar", confidence="high"),
        net_quantity=ExtractedField(value="8 oz", confidence="low", source="panel_0:legal_block"),
        expiry_date=ExtractedField(value="01/2020", confidence="low", source="panel_0:legal_block"),
        mrp=ExtractedField(value="MRP ₹100.00 and MRP ₹140.00", confidence="low", source="panel_0:legal_block"),
    )
    res = evaluate_legal_metrology(
        None,
        domain=ProductDomain.FOOD,
        reference_date=date(2026, 11, 22),
        extraction=extraction,
    )
    assert _clause(res, "6(1)(c)").status == ComplianceStatus.UNKNOWN
    assert _clause(res, "6(1)(da)").status == ComplianceStatus.PASS
    assert res.product_expired is False
    assert _clause(res, "6(3)").status == ComplianceStatus.UNKNOWN
    assert res.dual_mrp_detected is False
    assert res.overall_status == ComplianceStatus.UNKNOWN

    adapter_resp = EngineAdapter().analyze_unidentified_label(
        scan_id="s3-lowconf",
        ocr_text="",
        structured_extraction=extraction,
    )
    assert adapter_resp.legal_metrology.overall_status == "insufficient_data"
    assert adapter_resp.legal_metrology.failed_fields == []


def test_unresolved_category_runs_universal_clauses_only():
    extraction = ProductExtractionResult(
        product_name=ExtractedField(value="Mystery Household Item", confidence="high"),
        mrp=ExtractedField(value="MRP ₹250.00 (Incl. of all taxes)", confidence="high"),
        net_quantity=ExtractedField(value="500 ml", confidence="high"),
        manufacture_date=ExtractedField(value="08/2026", confidence="high"),
        expiry_date=ExtractedField(value="08/2028", confidence="high"),
        manufacturer_name=ExtractedField(value="Universal Pack Co.", confidence="high"),
        manufacturer_address=ExtractedField(value="12 MG Road, Pune - 411001", confidence="high"),
        consumer_care_details=ExtractedField(value="1800-222-3333", confidence="high"),
    )
    # Directly with domain=None: universal clauses only (no 6(8) veg_mark)
    raw_res = evaluate_legal_metrology(
        None,
        domain=None,
        reference_date=date(2026, 11, 22),
        extraction=extraction,
    )
    assert raw_res.overall_status == ComplianceStatus.PASS
    assert not any(c.clause_id == "6(8)" for c in raw_res.checks)

    resp = EngineAdapter().analyze_unidentified_label(
        scan_id="s3-unres-pass",
        ocr_text="Universal Pack Co. Pune - 411001",
        structured_extraction=extraction,
    )
    assert resp.category is None
    assert resp.legal_metrology.overall_status == "compliant"
    assert resp.legal_metrology.compliant is True
    assert resp.pack_verified is True
    assert not any(c.clause_id == "6(8)" for c in resp.legal_metrology.checks)
    assert "were not run" not in (resp.legal_metrology.notes or "")

    # Partial unresolved category -> insufficient_data (never blanket fail)
    partial_resp = EngineAdapter().analyze_unidentified_label(
        scan_id="s3-unres-partial",
        ocr_text="Mystery Pack\nMRP ₹50.00",
    )
    assert partial_resp.category is None
    assert partial_resp.legal_metrology.overall_status == "insufficient_data"
    assert partial_resp.legal_metrology.compliant is False
    assert "universal Legal Metrology clauses" in (partial_resp.legal_metrology.notes or "")


def test_confirm_legal_metrology_field_checks_for_fail_clauses(client, monkeypatch, tmp_path):
    from app.core.config import settings
    from safescan_engines.legal_metrology.ai_parser import (
        VisionExtractionOutcome,
        product_extraction_to_vision_extraction,
    )

    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(settings, "SCAN_USER_RATE_LIMIT_PER_MINUTE", 20)

    structured = ProductExtractionResult(
        product_name=ExtractedField(value="Crunchy Mystery Bars", confidence="high", source="panel_0:front_panel"),
        mrp=ExtractedField(value="MRP Rs. 99.00", confidence="high", source="panel_0:legal_block"),
        net_quantity=ExtractedField(value="8 oz", confidence="high", source="panel_0:legal_block"),
        manufacture_date=ExtractedField(value="09/2026", confidence="high", source="panel_0:legal_block"),
        expiry_date=ExtractedField(value="09/2027", confidence="high", source="panel_0:legal_block"),
        manufacturer_name=ExtractedField(value="Peak Foods", confidence="high", source="panel_0:legal_block"),
        manufacturer_address=ExtractedField(value="Industrial Park, Bengaluru - 560064", confidence="high", source="panel_0:legal_block"),
        consumer_care_details=ExtractedField(value="1800-555-0199", confidence="high", source="panel_0:legal_block"),
        raw_ocr_text=(
            "Crunchy Mystery Bars\n"
            "Mfd. by: Peak Foods, Industrial Park, Bengaluru - 560064\n"
            "Consumer Care: 1800-555-0199\n"
            "Net Wt: 8 oz\nMFD: 09/2026\nEXP: 09/2027\nMRP: Rs. 99.00"
        ),
    )

    async def fake_vision(*args, **kwargs):
        return VisionExtractionOutcome(
            extraction=product_extraction_to_vision_extraction(structured),
            structured_extraction=structured,
            model_used="google/gemma-4-26b-a4b-it:free",
        )

    monkeypatch.setattr("app.api.routes.scan.extract_label_with_openrouter_vision_async", fake_vision)

    from io import BytesIO
    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (300, 200), "white").save(buf, format="JPEG")
    headers = _register_and_login(client, "confirmfail")

    up = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("label.jpg", buf.getvalue(), "image/jpeg")},
    )
    assert up.status_code == 200, up.text
    scan_data = up.json()
    scan_id = scan_data["scan_id"]
    assert scan_data["legal_metrology"]["overall_status"] == "non_compliant"
    assert scan_data["legal_metrology"]["compliant"] is False
    assert "net_quantity" in scan_data["legal_metrology"]["failed_fields"]

    # Confirming batch_number must NOT mark compliant while 6(1)(c) net_quantity is FAIL
    patch1 = client.patch(
        f"/api/v1/scan/{scan_id}/legal-metrology",
        headers=headers,
        json={"field": "batch_number", "value": "B-101"},
    )
    assert patch1.status_code == 200, patch1.text
    lm1 = patch1.json()["legal_metrology"]
    assert lm1["overall_status"] == "non_compliant"
    assert lm1["compliant"] is False
    assert patch1.json()["pack_verified"] is False

    # Fixing the failed field (net_quantity) clears the last failure -> compliant
    patch2 = client.patch(
        f"/api/v1/scan/{scan_id}/legal-metrology",
        headers=headers,
        json={"field": "net_quantity", "value": "227 g"},
    )
    assert patch2.status_code == 200, patch2.text
    lm2 = patch2.json()["legal_metrology"]
    assert lm2["overall_status"] == "compliant"
    assert lm2["compliant"] is True
    assert patch2.json()["pack_verified"] is True


def test_legacy_compliant_true_without_overall_status_is_ignored():
    lm = LegalMetrology(
        compliant=True,
        checks=[
            LegalMetrologyCheck(
                clause_id="6(1)(e)",
                title="Maximum Retail Price",
                status="pass",
                check_status="pass",
            )
        ],
    )
    assert lm.overall_status == "insufficient_data"
    assert lm.compliant is False
