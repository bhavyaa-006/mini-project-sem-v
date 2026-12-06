"""Stage 1 contract tests for extraction, tri-state metrology, nullable scores, alternatives, retake, and history schemas."""
import pytest
from pydantic import ValidationError

from safescan_engines.schemas import (
    CertificationMark,
    ExtractedField,
    ExtractionConflict,
    LabelRegionTranscription,
    ProductExtractionResult,
    ScoreFactor,
)
from app.schemas.alternatives import AlternativesResponse
from app.schemas.analysis import (
    AlternativeProduct,
    LegalMetrology,
    LegalMetrologyCheck,
    ProductAnalysisResponse,
)
from app.schemas.history import ScanHistoryItem
from app.schemas.scan import RetakePhotoResponse


def test_product_extraction_result_defaults_missing_fields_to_null():
    extraction = ProductExtractionResult()
    assert extraction.product_name.value is None
    assert extraction.product_name.confidence is None
    assert extraction.product_name.source is None
    assert extraction.ingredients.value is None
    assert extraction.nutrition_per_100g.value is None
    assert extraction.nutrition_per_serving.value is None
    assert extraction.other_certifications == []
    assert extraction.conflicts == []
    assert extraction.veg_non_veg_mark.value is None


def test_product_extraction_result_full_population_and_roundtrip():
    extraction = ProductExtractionResult(
        product_name=ExtractedField(value="Classic Oats", confidence="high", source="panel_0:front_panel", image_index=0, region="front_panel"),
        brand=ExtractedField(value="NutriCo", confidence="high", source="panel_0:front_panel"),
        category=ExtractedField(value="food", confidence="high", source="panel_0:front_panel"),
        sub_category=ExtractedField(value="breakfast_cereals", confidence="medium", source="panel_0:front_panel"),
        variant=ExtractedField(value="Masala", confidence="high", source="panel_0:front_panel"),
        ingredients=ExtractedField(value=["Rolled Oats", "Salt"], confidence="high", source="panel_1:ingredients"),
        nutrition_per_100g=ExtractedField(value={"energy_kcal": 380.0}, confidence="high", source="panel_1:nutrition_facts"),
        nutrition_per_serving=ExtractedField(value={"energy_kcal": 114.0}, confidence="medium", source="panel_1:nutrition_facts"),
        serving_size=ExtractedField(value="30 g", confidence="medium", source="panel_1:nutrition_facts"),
        allergens=ExtractedField(value=["Gluten"], confidence="high", source="panel_1:ingredients"),
        claims=ExtractedField(value=["High Fibre"], confidence="medium", source="panel_0:front_panel"),
        warnings=ExtractedField(value=["May contain traces of nuts"], confidence="medium", source="panel_1:ingredients"),
        net_quantity=ExtractedField(value="500 g", confidence="high", source="panel_1:legal_block"),
        mrp=ExtractedField(value="MRP ₹180.00 (Incl. of all taxes)", confidence="high", source="panel_1:legal_block"),
        mrp_value=ExtractedField(value=180.0, confidence="high", source="panel_1:legal_block"),
        batch_number=ExtractedField(value="B2609", confidence="high", source="panel_1:legal_block"),
        manufacture_date=ExtractedField(value="09/2026", confidence="high", source="panel_1:legal_block"),
        expiry_date=ExtractedField(value="09/2027", confidence="high", source="panel_1:legal_block"),
        manufacturer_name=ExtractedField(value="NutriCo Foods Pvt Ltd", confidence="high", source="panel_1:legal_block"),
        manufacturer_address=ExtractedField(value="Bengaluru 560064", confidence="high", source="panel_1:legal_block"),
        country_of_origin=ExtractedField(value="India", confidence="high", source="panel_1:legal_block"),
        fssai_license_number=ExtractedField(value="10012011000104", confidence="high", source="panel_1:legal_block"),
        isi_bis_number=ExtractedField(value=None, confidence=None, source=None),
        other_certifications=[CertificationMark(scheme="AGMARK", number="12345", confidence="low", source="panel_1:legal_block", is_valid_format=True)],
        barcode=ExtractedField(value="8901234567890", confidence="high", source="panel_1:barcode_area"),
        consumer_care_details=ExtractedField(value="1800-123-4567", confidence="high", source="panel_1:legal_block"),
        veg_non_veg_mark=ExtractedField(value="veg", confidence="high", source="panel_0:front_panel"),
        raw_transcription=LabelRegionTranscription(front_panel="NutriCo Classic Oats Masala", image_quality_ok=True),
        conflicts=[ExtractionConflict(field="mrp", values=["₹180", "₹190"], sources=["panel_0", "panel_1"], chosen_value="₹180", chosen_source="panel_1", reason="Higher clarity")],
    )
    restored = ProductExtractionResult.model_validate_json(extraction.model_dump_json())
    assert restored == extraction


def test_legal_metrology_tristate_and_compliant_derivation():
    lm_compliant = LegalMetrology(
        overall_status="compliant",
        checks=[
            LegalMetrologyCheck(
                clause_id="6(1)(e)",
                title="Maximum Retail Price",
                status="pass",
                check_status="pass",
                field="mrp",
                extracted_value="₹100.00",
                reason="Valid MRP present",
                confidence="high",
            )
        ],
    )
    assert lm_compliant.compliant is True

    lm_insufficient = LegalMetrology(overall_status="insufficient_data", missing_required_fields=["mrp"])
    assert lm_insufficient.compliant is False

    lm_non_compliant = LegalMetrology(overall_status="non_compliant", failed_fields=["expiry_date"])
    assert lm_non_compliant.compliant is False

    # Stage 3+: compliant is ONLY derived from overall_status; passing compliant=True without overall_status is ignored.
    legacy = LegalMetrology(compliant=True)
    assert legacy.overall_status == "insufficient_data"
    assert legacy.compliant is False


def test_nullable_safety_score_and_alternatives_contracts():
    analysis = ProductAnalysisResponse(
        scan_id="scan-1",
        score=None,
        safety_score=None,
        score_status="insufficient_data",
        score_confidence=None,
        score_reason="Ingredients and nutrition facts were not visible.",
        missing_score_fields=["ingredients", "nutrition_per_100g"],
        score_factors=[],
        summary="Insufficient data for scoring.",
        legal_metrology=LegalMetrology(overall_status="insufficient_data"),
        alternatives=[],
        alternatives_status="insufficient_data",
        alternatives_reason="Cannot recommend alternatives without target score or sub-category.",
    )
    assert analysis.score is None
    assert analysis.safety_score is None
    assert analysis.score_status == "insufficient_data"

    scored = ProductAnalysisResponse(
        scan_id="scan-2",
        score=82.0,
        safety_score=82.0,
        score_status="ok",
        score_confidence="high",
        score_factors=[ScoreFactor(factor="Sugars", impact="positive", detail="Low sugar 1.2g/100g", points=2.0, source="label")],
        summary="Good profile.",
        legal_metrology=LegalMetrology(overall_status="compliant"),
        alternatives=[
            AlternativeProduct(
                id="alt-1",
                name="Organic Rolled Oats",
                brand="CleanCo",
                category="food",
                sub_category="breakfast_cereals",
                score=90.0,
                safety_score=90.0,
                rating_tier="excellent",
                compliance_status="compliant",
                highlight_reason="Lower sodium and fully compliant label",
                why_better=["Safety score 90.0 vs 82.0", "50% less sodium"],
                trade_offs=["Higher price per 100g (₹45 vs ₹36)"],
                price_per_unit=45.0,
                price_unit="per 100g",
            )
        ],
        alternatives_status="ok",
    )
    assert scored.alternatives[0].trade_offs == ["Higher price per 100g (₹45 vs ₹36)"]

    alt_resp = AlternativesResponse(alternatives=[], total=0, status="insufficient_data", reason="Missing nutrition")
    assert alt_resp.total == 0


def test_retake_photo_and_history_item_contracts():
    retake = RetakePhotoResponse(
        detail="Image is too blurry to read the nutrition and legal declarations.",
        reason="blurry",
        reasons=["blurry", "too_dark"],
        guidance="Hold the camera steady in bright light and fill the frame with the back panel.",
        panel_index=0,
    )
    assert retake.code == "retake_photo"
    assert retake.status == "retake_photo"

    with pytest.raises(ValidationError):
        RetakePhotoResponse(
            detail="Bad",
            reason="invalid_reason",
            guidance="Retake",
        )

    history_item = ScanHistoryItem(
        id="scan-1",
        product_name="Unreadable Pack",
        score=None,
        safety_score=None,
        score_status="insufficient_data",
        is_compliant=False,
        compliance_status="insufficient_data",
        flagged_count=0,
        alternatives_count=0,
        timestamp="2026-12-06T12:00:00Z",
    )
    assert history_item.is_compliant is False
    assert history_item.score_status == "insufficient_data"
