"""Stage 4 tests for nullable safety/health score, confidence rules, factors, and null-safe consumers."""

import json
import shutil
import subprocess
from types import SimpleNamespace
import uuid

import pytest

from app.models.hazard_ingredient import HazardIngredient
from app.models.product import Product
from app.models.result import Result
from app.models.scan import Scan
from app.models.user import User
from app.services.engine_adapter import EngineAdapter
from app.services.history_service import get_user_history
from app.services.report_service import generate_pdf_report
from safescan_engines.health.weights import HIGH_SEVERITY_SCORE_CAP
from safescan_engines.schemas import ExtractedField, ProductExtractionResult


def _product(
    name: str,
    category: str,
    ingredients_text: str | None = None,
    off_data: dict | None = None,
) -> Product:
    return Product(
        id=uuid.uuid4(),
        barcode=f"890{uuid.uuid4().hex[:10]}",
        name=name,
        brand="TestBrand",
        category=category,
        ingredients_text=ingredients_text,
        off_data=json.dumps(off_data) if off_data is not None else None,
    )


def _add_food_hazard(db_session, name: str = "Tartrazine", severity: str = "high") -> None:
    db_session.add(
        HazardIngredient(
            id=uuid.uuid4(),
            name=name,
            aliases=json.dumps(["INS 102", "E102"]),
            category="food",
            hazard_level=severity,
            reason="Synthetic colorant hazard.",
            regulatory_source="FSSAI/JECFA",
        )
    )
    db_session.flush()


def _add_cosmetic_hazard(db_session, name: str = "Methylparaben", severity: str = "high") -> None:
    db_session.add(
        HazardIngredient(
            id=uuid.uuid4(),
            name=name,
            aliases=json.dumps(["Parabens"]),
            category="cosmetic",
            hazard_level=severity,
            reason="Endocrine concern.",
            regulatory_source="CDSCO",
        )
    )
    db_session.flush()


def test_food_no_data_and_partial_data_never_impute_and_still_flag_hazards(db_session):
    _add_food_hazard(db_session)

    # 1) No nutrition at all -> null score, insufficient_data, no alternatives
    empty_food = _product("Empty Snack", "food", None, None)
    db_session.add(empty_food)
    db_session.flush()

    r_empty = EngineAdapter().analyze_product(db_session, empty_food, scan_id="s4-empty")
    assert r_empty.score is None
    assert r_empty.nutri_score is None
    assert r_empty.score_status == "insufficient_data"
    assert r_empty.score_confidence is None
    assert r_empty.rating_tier is None
    assert r_empty.rating_label is None
    assert set(r_empty.missing_score_fields) == {
        "energy_kcal",
        "sugars_g",
        "saturated_fat_g",
        "sodium_mg",
        "fiber_g",
        "protein_g",
        "fvl_percent",
    }
    assert r_empty.score_reason
    assert r_empty.alternatives == []
    assert r_empty.alternatives_status == "insufficient_data"
    assert r_empty.alternatives_reason

    # 2) Partial nutrients (fiber_g and fvl_percent missing) + hazardous ingredient ->
    #    must NOT impute 0.0; returns score=None + hazard flag separately!
    partial_food = _product(
        "Partial Chips",
        "food",
        "Corn, Tartrazine, Salt",
        {
            "nutriments": {
                "energy-kcal_100g": 450,
                "sugars_100g": 4,
                "saturated-fat_100g": 6,
                "sodium-mg_100g": 500,
                "proteins_100g": 5,
            }
        },
    )
    db_session.add(partial_food)
    db_session.flush()

    r_partial = EngineAdapter().analyze_product(db_session, partial_food, scan_id="s4-partial")
    assert r_partial.score is None
    assert r_partial.score_status == "insufficient_data"
    assert r_partial.score_confidence is None
    assert r_partial.rating_tier is None
    assert r_partial.rating_label is None
    assert r_partial.missing_score_fields == ["fiber_g"]
    assert "fiber_g" in (r_partial.score_reason or "")
    # User still sees flagged hazard ingredients even without a numeric score!
    assert [f.name for f in r_partial.flagged_ingredients] == ["Tartrazine"]


def test_food_full_data_emits_score_factors_and_high_confidence(db_session):
    _add_food_hazard(db_session)
    full_food = _product(
        "Oat & Veg Bar",
        "food",
        "Whole oats, Tartrazine",
        {
            "nutriments": {
                "energy-kcal_100g": 320,
                "sugars_100g": 12,
                "saturated-fat_100g": 3,
                "sodium-mg_100g": 200,
                "fiber_100g": 6,
                "proteins_100g": 8,
                "fruits-vegetables-nuts_100g": 45,
            }
        },
    )
    db_session.add(full_food)
    db_session.flush()

    resp = EngineAdapter().analyze_product(db_session, full_food, scan_id="s4-full-food")
    assert resp.score is not None
    assert resp.nutri_score in {"A", "B", "C", "D", "E"}
    assert resp.score_status == "ok"
    assert resp.score_confidence == "high"
    assert resp.rating_tier is not None
    assert resp.rating_label is not None
    factor_names = [f.factor for f in resp.score_factors]
    assert "nutri_score_grade" in factor_names
    assert "energy_kcal" in factor_names
    assert "fiber_g" in factor_names
    assert "hazard:Tartrazine" in factor_names
    hazard_factor = next(f for f in resp.score_factors if f.factor == "hazard:Tartrazine")
    assert hazard_factor.impact == "negative"
    assert hazard_factor.points == -15.0


def test_cosmetic_scoring_missing_low_confidence_and_full_with_factors(db_session):
    _add_cosmetic_hazard(db_session)

    # 1) Cosmetic without ingredients -> null score, insufficient_data
    no_ing = _product("Mystery Balm", "cosmetic", None, None)
    db_session.add(no_ing)
    db_session.flush()

    r_none = EngineAdapter().analyze_product(db_session, no_ing, scan_id="s4-cos-none")
    assert r_none.score is None
    assert r_none.safety_score is None
    assert r_none.score_status == "insufficient_data"
    assert r_none.score_confidence is None
    assert r_none.missing_score_fields == ["ingredients"]
    assert r_none.rating_tier is None
    assert r_none.alternatives_status == "insufficient_data"

    # 2) Cosmetic with low-confidence extracted ingredients -> null score
    low_conf = EngineAdapter().analyze_unidentified_label(
        scan_id="s4-cos-low",
        ocr_text="Aqua, Methylparaben",
        db=db_session,
        category_hint="cosmetic",
        structured_extraction=ProductExtractionResult(
            product_name=ExtractedField(value="Blurry Serum", confidence="high"),
            category=ExtractedField(value="cosmetic", confidence="high"),
            ingredients=ExtractedField(
                value=["Aqua", "Methylparaben", "Glycerin"],
                confidence="low",
                source="panel_0:ingredients",
            ),
        ),
    )
    assert low_conf.score is None
    assert low_conf.safety_score is None
    assert low_conf.score_status == "insufficient_data"
    assert low_conf.score_confidence is None
    assert "low confidence" in (low_conf.score_reason or "").lower()

    # 3) Cosmetic with valid ingredients & high-severity hazard -> capped score + factors
    full_cos = _product(
        "Barrier Cream",
        "cosmetic",
        "Aqua, Methylparaben, Glycerin, Tocopherol",
    )
    db_session.add(full_cos)
    db_session.flush()

    r_full = EngineAdapter().analyze_product(db_session, full_cos, scan_id="s4-cos-ok")
    assert r_full.score is not None
    assert r_full.safety_score == r_full.score
    assert r_full.score <= HIGH_SEVERITY_SCORE_CAP
    assert r_full.score_status == "ok"
    assert r_full.score_confidence == "high"
    factor_keys = [f.factor for f in r_full.score_factors]
    assert "base_cosmetic_score" in factor_keys
    assert "hazard:Methylparaben" in factor_keys
    assert "high_severity_cap" in factor_keys
    cap_factor = next(f for f in r_full.score_factors if f.factor == "high_severity_cap")
    assert cap_factor.impact == "cap"


def test_deterministic_score_confidence_rules(db_session):
    _add_food_hazard(db_session, name="Sodium Benzoate", severity="moderate")
    _add_cosmetic_hazard(db_session, name="Phenoxyethanol", severity="moderate")

    def _food_ext(nutr_conf: str, ing_conf: str, ingredients: list[str] | None):
        return ProductExtractionResult(
            product_name=ExtractedField(value="Conf Snack", confidence="high"),
            category=ExtractedField(value="food", confidence="high"),
            nutrition_per_100g=ExtractedField(
                value={
                    "energy_kcal": 200.0,
                    "sugars_g": 5.0,
                    "saturated_fat_g": 1.0,
                    "sodium_mg": 100.0,
                    "fiber_g": 3.0,
                    "protein_g": 6.0,
                    "fvl_percent": 0.0,
                },
                confidence=nutr_conf,
            ),
            ingredients=ExtractedField(
                value=ingredients,
                confidence=ing_conf if ingredients else None,
            ),
        )

    adapter = EngineAdapter()

    # Food: high nutrition + high ingredients -> high confidence
    r_high = adapter.analyze_unidentified_label(
        scan_id="conf-high",
        db=db_session,
        structured_extraction=_food_ext("high", "high", ["Oats", "Salt"]),
    )
    assert r_high.score_status == "ok"
    assert r_high.score_confidence == "high"

    # Food: high nutrition + medium ingredients -> lowest confidence ('medium')
    r_med_ing = adapter.analyze_unidentified_label(
        scan_id="conf-med-ing",
        db=db_session,
        structured_extraction=_food_ext("high", "medium", ["Oats", "Salt"]),
    )
    assert r_med_ing.score_confidence == "medium"

    # Food: high nutrition + missing ingredients -> downgraded to 'medium'
    r_no_ing = adapter.analyze_unidentified_label(
        scan_id="conf-no-ing",
        db=db_session,
        structured_extraction=_food_ext("high", "high", None),
    )
    assert r_no_ing.score_confidence == "medium"

    # Food: low-confidence nutrition -> 'low'
    r_low_nutr = adapter.analyze_unidentified_label(
        scan_id="conf-low-nutr",
        db=db_session,
        structured_extraction=_food_ext("low", "high", ["Oats", "Salt"]),
    )
    assert r_low_nutr.score_confidence == "low"

    # Cosmetic: fuzzy hazard match lowers high -> medium
    fuzzy_cos = _product("Fuzzy Wash", "cosmetic", "Aqua, Phenoxyethanl, Glycerin")
    db_session.add(fuzzy_cos)
    db_session.flush()
    r_fuzzy = adapter.analyze_product(db_session, fuzzy_cos, scan_id="conf-fuzzy")
    assert r_fuzzy.score_confidence == "medium"


def test_null_score_preserved_through_history_db_and_pdf(db_session, monkeypatch, tmp_path):
    user = User(
        id=uuid.uuid4(),
        name="Null Score Tester",
        email=f"nullscore-{uuid.uuid4().hex[:6]}@example.com",
        hashed_password="x",
        role="user",
    )
    product = _product("Sparse Cereal", "food", "Oats", None)
    scan_id = uuid.uuid4()
    report_payload = {
        "score": None,
        "score_status": "insufficient_data",
        "score_confidence": None,
        "score_reason": "Missing nutrients: sugars_g, fiber_g.",
        "summary": "Insufficient nutrition data.",
        "flagged_ingredients": [],
        "legal_metrology": {
            "overall_status": "insufficient_data",
            "compliant": False,
            "missing_fields": ["mrp"],
        },
        "alternatives": [],
    }
    scan = Scan(id=scan_id, user_id=user.id, product_id=product.id)
    result = Result(
        id=uuid.uuid4(),
        scan_id=scan_id,
        health_score=None,
        rating_tier=None,
        nutri_score=None,
        safety_score=None,
        is_compliant=False,
        compliance_score=None,
        missing_fields=json.dumps(["mrp"]),
        report_json=json.dumps(report_payload),
    )
    db_session.add_all([user, product, scan, result])
    db_session.flush()

    history = get_user_history(db_session, user.id)
    assert len(history) == 1
    item = history[0]
    assert item.score is None
    assert item.safety_score is None
    assert item.score_status == "insufficient_data"
    assert item.score_confidence is None
    assert item.rating_tier is None
    assert item.rating_label is None
    assert item.compliance_status == "insufficient_data"
    assert item.is_compliant is False
    assert item.compliance_score is None

    if shutil.which("pdftotext") is not None:
        monkeypatch.setattr("app.services.report_service.REPORTS_DIR", str(tmp_path))
        pdf_path = generate_pdf_report(
            SimpleNamespace(id=scan_id, product=product, result=result)
        )
        text = subprocess.run(
            ["pdftotext", pdf_path, "-"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        assert "Insufficient data" in text
        assert "0.0 / 100" not in text

        # Genuine 0.0 score must still render as 0.0 / 100, NOT Insufficient data
        zero_res = SimpleNamespace(
            health_score=0.0,
            safety_score=None,
            rating_tier="poor",
            is_compliant=False,
            compliance_score=0.0,
            missing_fields="[]",
            report_json=json.dumps({"score_status": "ok", "legal_metrology": {"overall_status": "non_compliant"}}),
        )
        zero_pdf = generate_pdf_report(
            SimpleNamespace(id=uuid.uuid4(), product=product, result=zero_res)
        )
        zero_text = subprocess.run(
            ["pdftotext", zero_pdf, "-"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        assert "0.0 / 100" in zero_text


def test_null_score_api_roundtrip_results_history_and_pdf(client, monkeypatch, tmp_path):
    from io import BytesIO
    from PIL import Image
    from app.core.config import settings
    from app.core.rate_limit import scan_user_limiter
    from safescan_engines.legal_metrology.ai_parser import (
        VisionExtractionOutcome,
        product_extraction_to_vision_extraction,
    )

    scan_user_limiter.reset()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr("app.services.report_service.REPORTS_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(settings, "SCAN_USER_RATE_LIMIT_PER_MINUTE", 20)

    structured = ProductExtractionResult(
        product_name=ExtractedField(value="Sparse Snack", confidence="high"),
        category=ExtractedField(value="food", confidence="high"),
        nutrition_per_100g=ExtractedField(
            value={"energy_kcal": 400.0, "sugars_g": 12.0},
            confidence="high",
        ),
        mrp=ExtractedField(value="MRP ₹30.00", confidence="high"),
        net_quantity=ExtractedField(value="100 g", confidence="high"),
    )

    async def fake_vision(*args, **kwargs):
        return VisionExtractionOutcome(
            extraction=product_extraction_to_vision_extraction(structured),
            structured_extraction=structured,
            model_used="google/gemma-4-26b-a4b-it:free",
        )

    monkeypatch.setattr("app.api.routes.scan.extract_label_with_openrouter_vision_async", fake_vision)

    email = f"s4http-{uuid.uuid4().hex[:8]}@example.com"
    pw = "Password123!"
    assert client.post("/api/v1/auth/register", json={"name": "S4 HTTP", "email": email, "password": pw}).status_code == 201
    tok = client.post("/api/v1/auth/login", json={"email": email, "password": pw}).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    buf = BytesIO()
    Image.new("RGB", (300, 200), "white").save(buf, format="JPEG")
    up = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("sparse.jpg", buf.getvalue(), "image/jpeg")},
    )
    assert up.status_code == 200, up.text
    body = up.json()
    scan_id = body["scan_id"]
    assert body["score"] is None
    assert body["score_status"] == "insufficient_data"
    assert body["score_confidence"] is None
    assert body["rating_tier"] is None
    assert body["rating_label"] is None
    assert "fiber_g" in body["missing_score_fields"]
    assert body["pack_verified"] is False

    res_resp = client.get(f"/api/v1/results/{scan_id}", headers=headers)
    assert res_resp.status_code == 200
    assert res_resp.json()["score"] is None
    assert res_resp.json()["rating_tier"] is None

    hist_resp = client.get("/api/v1/history/", headers=headers)
    assert hist_resp.status_code == 200
    hist_item = next(item for item in hist_resp.json() if item["id"] == scan_id)
    assert hist_item["score"] is None
    assert hist_item["score_status"] == "insufficient_data"
    assert hist_item["rating_tier"] is None
    assert hist_item["is_compliant"] is False

    pdf_resp = client.get(f"/report/{scan_id}/pdf", headers=headers)
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"].startswith("application/pdf")


def test_fvl_percent_derivation_policy_cases(db_session):
    from safescan_engines.health.fvl import contains_fvl_ingredient, resolve_fvl_percent

    # False-positive protection on keyword matcher
    assert contains_fvl_ingredient(["Wheat flour", "Palm oil", "Coconut oil", "Nutmeg", "Sugar"]) == []
    assert "peanuts" in contains_fvl_ingredient(["Roasted Peanuts", "Salt"])
    assert "tomato" in contains_fvl_ingredient(["Tomato puree", "Salt"])

    adapter = EngineAdapter()

    def _chip_ext(ingredients, ing_conf, printed_fvl=None):
        nutr = {
            "energy_kcal": 180.0,
            "sugars_g": 4.0,
            "saturated_fat_g": 1.0,
            "sodium_mg": 100.0,
            "fiber_g": 5.0,
            "protein_g": 6.0,
        }
        if printed_fvl is not None:
            nutr["fvl_percent"] = printed_fvl
        return ProductExtractionResult(
            product_name=ExtractedField(value="FVL Test Pack", confidence="high"),
            category=ExtractedField(value="food", confidence="high"),
            nutrition_per_100g=ExtractedField(value=nutr, confidence="high"),
            ingredients=ExtractedField(value=ingredients, confidence=ing_conf),
        )

    # 1) No fruit/veg/legume/nut ingredients read with high conf -> derived 0%, assumption recorded, not in printed nutrition_facts
    r_no_fvl = adapter.analyze_unidentified_label(
        scan_id="fvl-derived-zero",
        db=db_session,
        structured_extraction=_chip_ext(["Wheat flour", "Sugar", "Edible vegetable oil", "Salt"], "high"),
    )
    assert r_no_fvl.score_status == "ok"
    assert r_no_fvl.score is not None
    assert r_no_fvl.score_confidence == "high"
    assert "fvl_percent" not in r_no_fvl.nutrition_facts
    assert any("derived as 0%" in a.lower() for a in r_no_fvl.score_assumptions)
    assert any(f.factor == "fvl_percent_derived" for f in r_no_fvl.score_factors)

    # 2) Fruit/veg/nut ingredient present without printed % -> lowest bracket (0 pts), score_confidence capped at medium
    r_fruit_no_pct = adapter.analyze_unidentified_label(
        scan_id="fvl-assumed-low",
        db=db_session,
        structured_extraction=_chip_ext(["Rolled oats", "Almonds", "Raisins"], "high"),
    )
    assert r_fruit_no_pct.score_status == "ok"
    assert r_fruit_no_pct.score is not None
    assert r_fruit_no_pct.score_confidence == "medium"
    assert "fvl_percent" not in r_fruit_no_pct.nutrition_facts
    assert any("lowest nutri-score bracket" in a.lower() for a in r_fruit_no_pct.score_assumptions)
    assert any(f.factor == "fvl_percent_assumed" for f in r_fruit_no_pct.score_factors)

    # 3) Printed % on label -> uses printed value cleanly without cap
    r_printed = adapter.analyze_unidentified_label(
        scan_id="fvl-printed",
        db=db_session,
        structured_extraction=_chip_ext(["Tomato puree", "Salt"], "high", printed_fvl=85.0),
    )
    assert r_printed.score_status == "ok"
    assert r_printed.score_confidence == "high"
    assert r_printed.nutrition_facts["fvl_percent"] == 85.0
    assert r_printed.score_assumptions == []

    # 4) Missing ingredient list (only 6 printed nutrients) -> fvl_percent stays missing, score=None
    r_no_ing = adapter.analyze_unidentified_label(
        scan_id="fvl-no-ing",
        db=db_session,
        structured_extraction=_chip_ext(None, None),
    )
    assert r_no_ing.score is None
    assert r_no_ing.score_status == "insufficient_data"
    assert "fvl_percent" in r_no_ing.missing_score_fields

    # 5) Low-confidence ingredient list -> fvl_percent stays missing, score=None
    r_low_ing = adapter.analyze_unidentified_label(
        scan_id="fvl-low-ing",
        db=db_session,
        structured_extraction=_chip_ext(["Wheat flour", "Salt"], "low"),
    )
    assert r_low_ing.score is None
    assert r_low_ing.score_status == "insufficient_data"
    assert "fvl_percent" in r_low_ing.missing_score_fields

    # Unit check on resolve_fvl_percent
    assert resolve_fvl_percent(None, ingredients_list=["Oats"], ingredients_confidence="medium").fvl_percent == 0.0
    assert resolve_fvl_percent(None, ingredients_list=["Oats"], ingredients_confidence="low").fvl_percent is None
