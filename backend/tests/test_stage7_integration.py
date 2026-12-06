"""Stage 7 integration, security fail-fast, admin rotation preservation, and backward-compatible migration tests."""

import asyncio
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import uuid

from alembic import command
from alembic.config import Config
from PIL import Image
import pytest

from app.core.admin_seed import ensure_admin_user, rotate_admin_password
from app.core.config import Settings, settings, validate_security_settings
from app.core.rate_limit import alternatives_user_limiter, scan_user_limiter
from app.core.security import verify_password
from app.main import app as fastapi_app, lifespan
from app.models.hazard_ingredient import HazardIngredient
from app.models.product import Product
from app.models.result import Result
from app.models.scan import Scan
from safescan_engines.legal_metrology.ai_parser import (
    VisionExtractionOutcome,
    get_vision_cache,
    product_extraction_to_vision_extraction,
)
from safescan_engines.schemas import ExtractedField, ProductExtractionResult


def _register_and_login(client, prefix: str) -> dict[str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"
    password = "StrongUserPw123!"
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": f"{prefix} User", "email": email, "password": password},
    )
    assert reg.status_code == 201, reg.text
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _jpeg_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (320, 220), "white").save(buf, format="JPEG")
    return buf.getvalue()


def test_old_backend_insert_pattern_works_on_migrated_db(tmp_path):
    # Every Stage 6 added column on scans and results must be nullable
    # so old backend inserts succeed during rolling deploys.
    stage6_scan_cols = {"image_paths_json", "product_snapshot_json"}
    stage6_result_cols = {
        "score_status",
        "score_confidence",
        "score_assumptions_json",
        "overall_status",
        "alternatives_status",
        "alternatives_reason",
        "alternatives_count",
        "extraction_snapshot_json",
        "alternatives_snapshot_json",
    }
    for col_name in stage6_scan_cols:
        assert Scan.__table__.columns[col_name].nullable is True
    for col_name in stage6_result_cols:
        assert Result.__table__.columns[col_name].nullable is True

    db_path = tmp_path / "rolling_deploy.db"
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.attributes["sqlalchemy_url"] = f"sqlite:///{db_path}"
    command.upgrade(cfg, "head")

    uid = uuid.uuid4().hex
    pid = uuid.uuid4().hex
    sid = uuid.uuid4().hex
    rid = uuid.uuid4().hex
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "INSERT INTO users (id, name, email, hashed_password, dietary_preferences, allergies, ingredient_preferences) "
            "VALUES (?, ?, ?, ?, '[]', '[]', '[]')",
            (uid, "Rolling User", "rolling@example.com", "hashedpw"),
        )
        conn.execute(
            "INSERT INTO products (id, barcode, name, category) VALUES (?, ?, ?, ?)",
            (pid, "8901234000001", "Legacy Bar", "food"),
        )
        # Old Scan INSERT omitting Stage 6 columns
        conn.execute(
            "INSERT INTO scans (id, user_id, product_id, image_path, barcode) VALUES (?, ?, ?, ?, ?)",
            (sid, uid, pid, "uploads/legacy.jpg", "8901234000001"),
        )
        # Old Result INSERT omitting Stage 6 columns
        conn.execute(
            "INSERT INTO results (id, scan_id, health_score, rating_tier, is_compliant, compliance_score, report_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (rid, sid, 64.0, "good", 1, 100.0, json.dumps({"name": "Legacy Bar"})),
        )
        conn.commit()
        srow = conn.execute("SELECT id, image_path, product_snapshot_json FROM scans WHERE id = ?", (sid,)).fetchone()
        rrow = conn.execute("SELECT id, health_score, overall_status FROM results WHERE id = ?", (rid,)).fetchone()
        assert srow == (sid, "uploads/legacy.jpg", None)
        assert rrow == (rid, 64.0, None)
    finally:
        conn.close()


def test_non_dev_fail_fast_and_admin_password_not_reset(client, db_session, monkeypatch):
    # Non-development Settings must fail fast on default SECRET_KEY or default ADMIN_PASSWORD
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(
            _env_file=None,
            APP_ENV="production",
            SECRET_KEY="dev_secret_key_change_in_production",
            ADMIN_PASSWORD="StrongPassword123!",
        )

    with pytest.raises(ValueError, match="ADMIN_PASSWORD"):
        Settings(
            _env_file=None,
            APP_ENV="production",
            SECRET_KEY="a_very_strong_random_secret_key_32chars",
            ADMIN_PASSWORD="admin123",
        )

    prod_ok = Settings(
        _env_file=None,
        APP_ENV="production",
        SECRET_KEY="a_very_strong_random_secret_key_32chars",
        ADMIN_PASSWORD="StrongPassword123!",
    )
    validate_security_settings(prod_ok)

    # Lifespan startup aborts immediately in production if default SECRET_KEY is active
    monkeypatch.setattr(settings, "APP_ENV", "production")

    async def _boot():
        async with lifespan(fastapi_app):
            pass

    with pytest.raises(ValueError, match="SECRET_KEY"):
        asyncio.run(_boot())
    monkeypatch.undo()

    # Rotating the admin password persists across ensure_admin_user() and login attempts
    try:
        ensure_admin_user(db_session)
        rotate_admin_password(db_session, "RotatedAdminPw!99")

        admin_after = ensure_admin_user(db_session)
        assert verify_password("RotatedAdminPw!99", admin_after.hashed_password)
        assert not verify_password(settings.ADMIN_PASSWORD, admin_after.hashed_password)

        old_login = client.post(
            "/api/v1/auth/login",
            json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
        )
        assert old_login.status_code == 401

        new_login = client.post(
            "/api/v1/auth/login",
            json={"email": settings.ADMIN_EMAIL, "password": "RotatedAdminPw!99"},
        )
        assert new_login.status_code == 200
        assert new_login.json()["user"]["is_admin"] is True

        # Old default password still was NOT re-enabled by the login route
        still_old_login = client.post(
            "/api/v1/auth/login",
            json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
        )
        assert still_old_login.status_code == 401
    finally:
        rotate_admin_password(db_session, settings.ADMIN_PASSWORD)


def test_stage7_e2e_good_blurry_nodata_allergies_and_two_user_isolation(
    client, db_session, monkeypatch, tmp_path
):
    scan_user_limiter.reset()
    alternatives_user_limiter.reset()
    get_vision_cache().clear()
    upload_dir = tmp_path / "uploads"
    reports_dir = tmp_path / "reports"
    upload_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr("app.services.report_service.REPORTS_DIR", str(reports_dir))
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-or-test-stage7")
    monkeypatch.setattr("app.services.off_client.search_products_by_category", lambda *a, **k: [])

    # Seed hazard rule + clean & conflicting local cookie alternatives
    if not db_session.query(HazardIngredient).filter(HazardIngredient.name == "Tartrazine").first():
        db_session.add(
            HazardIngredient(
                name="Tartrazine",
                aliases=["INS 102", "E102"],
                category="food",
                hazard_level="high",
                regulatory_source="FSSAI",
                reason="Synthetic yellow food dye.",
            )
        )
    conflicting_peanut_alt = Product(
        barcode="8907000000101",
        name="High-Protein Peanut Cookies",
        brand="NutCo",
        category="food",
        ingredients_text="Roasted Peanuts, Rolled oats",
        off_data=json.dumps(
            {
                "categories_tags": ["en:biscuits"],
                "sub_category": "biscuits",
                "nutriments": {
                    "energy-kcal_100g": 180,
                    "sugars_100g": 2,
                    "saturated-fat_100g": 0.8,
                    "sodium-mg_100g": 50,
                    "fiber_100g": 8,
                    "proteins_100g": 14,
                    "fruits-vegetables-nuts_100g": 45,
                },
            }
        ),
    )
    safe_coconut_milk_alt = Product(
        barcode="8907000000102",
        name="Coconut Milk Oat Crisps",
        brand="CleanCo",
        category="food",
        ingredients_text="Rolled oats, Coconut milk, Nutmeg, Olive oil",
        off_data=json.dumps(
            {
                "categories_tags": ["en:biscuits"],
                "sub_category": "biscuits",
                "nutriments": {
                    "energy-kcal_100g": 170,
                    "sugars_100g": 2,
                    "saturated-fat_100g": 0.9,
                    "sodium-mg_100g": 45,
                    "fiber_100g": 12,
                    "proteins_100g": 20,
                    "fruits-vegetables-nuts_100g": 90,
                },
            }
        ),
    )
    nodata_prod = Product(
        barcode="8907000000199",
        name="Sparse Unknown Mystery Item",
        category="food",
        ingredients_text=None,
        off_data=json.dumps({}),
    )
    db_session.add_all([conflicting_peanut_alt, safe_coconut_milk_alt, nodata_prod])
    db_session.commit()

    headers_a = _register_and_login(client, "s7a")
    headers_b = _register_and_login(client, "s7b")

    # Configure User A allergies + dietary preferences
    prof_resp = client.put(
        "/api/v1/user/profile",
        headers=headers_a,
        json={
            "allergies": ["peanuts", "dairy"],
            "dietary_preferences": ["vegan"],
            "ingredient_preferences": [],
        },
    )
    assert prof_resp.status_code == 200

    # 1) Good image scan with allergen trigger + alternatives + history + PDF
    good_structured = ProductExtractionResult(
        product_name=ExtractedField(value="Choco Peanut Dye Cookies", confidence="high"),
        brand=ExtractedField(value="SnackBrand", confidence="high"),
        category=ExtractedField(value="food", confidence="high"),
        sub_category=ExtractedField(value="biscuits", confidence="high"),
        ingredients=ExtractedField(
            value=["Refined wheat flour", "Sugar", "Peanuts", "Milk solids", "Tartrazine"],
            confidence="high",
        ),
        nutrition_per_100g=ExtractedField(
            value={
                "energy_kcal": 490.0,
                "sugars_g": 28.0,
                "saturated_fat_g": 11.0,
                "sodium_mg": 520.0,
                "fiber_g": 1.5,
                "protein_g": 5.0,
                "fvl_percent": 0.0,
            },
            confidence="high",
        ),
        mrp=ExtractedField(value="MRP ₹50.00", confidence="high"),
        net_quantity=ExtractedField(value="100 g", confidence="high"),
        manufacturer_details=ExtractedField(
            value="SnackBrand Pvt Ltd, Pune 411001",
            confidence="high",
        ),
        consumer_care=ExtractedField(value="care@snackbrand.in", confidence="high"),
        country_of_origin=ExtractedField(value="Product of India", confidence="high"),
    )

    async def _good_vision(*args, **kwargs):
        return VisionExtractionOutcome(
            extraction=product_extraction_to_vision_extraction(good_structured),
            structured_extraction=good_structured,
            model_used="google/gemma-4-26b-a4b-it:free",
        )

    monkeypatch.setattr(
        "app.api.routes.scan.extract_label_with_openrouter_vision_async",
        _good_vision,
    )
    good_resp = client.post(
        "/api/v1/scan/upload",
        headers=headers_a,
        files={"file": ("good.jpg", _jpeg_bytes(), "image/jpeg")},
    )
    assert good_resp.status_code == 200, good_resp.text
    good_body = good_resp.json()
    good_scan_id = good_body["scan_id"]
    assert good_body["score_status"] == "ok"
    assert good_body["score"] is not None
    assert good_body["nutri_score"] in {"A", "B", "C", "D", "E"}
    assert any("Allergy/Sensitivity Alert:" in p for p in good_body["negative_points"])
    assert any(h["name"] == "Tartrazine" for h in good_body["flagged_ingredients"])
    # Peanut cookie excluded due to allergy; coconut-milk cookie NOT falsely flagged as dairy!
    alt_names = [a["name"] for a in good_body["alternatives"]]
    assert "Coconut Milk Oat Crisps" in alt_names
    assert "High-Protein Peanut Cookies" not in alt_names
    assert client.get(f"/report/{good_scan_id}/pdf", headers=headers_a).status_code == 200

    # 2) Blurry / unreadable image -> 422 retake_photo and NO history row created
    async def _blurry_vision(*args, **kwargs):
        return VisionExtractionOutcome(
            extraction=None,
            retake_photo={
                "reason": "blurry",
                "guidance": "Hold steady in bright lighting and retake the photo.",
                "detail": "Label text is blurry — hold steady and retake.",
            },
            model_used="google/gemma-4-26b-a4b-it:free",
        )

    monkeypatch.setattr(
        "app.api.routes.scan.extract_label_with_openrouter_vision_async",
        _blurry_vision,
    )
    blurry_resp = client.post(
        "/api/v1/scan/upload",
        headers=headers_a,
        files={"file": ("blurry.jpg", _jpeg_bytes(), "image/jpeg")},
    )
    assert blurry_resp.status_code == 422
    blurry_body = blurry_resp.json()
    assert blurry_body["code"] == "retake_photo"
    assert blurry_body["status"] == "retake_photo"
    assert blurry_body["detail"]
    hist_a_after_blur = client.get("/api/v1/history/", headers=headers_a)
    assert hist_a_after_blur.headers.get("x-total-count") == "1"

    # 3) No-data product -> null score, null rating_label, insufficient_data
    nodata_resp = client.post(
        "/api/v1/analyze/",
        headers=headers_a,
        json={"barcode": "8907000000199", "category": "food"},
    )
    assert nodata_resp.status_code == 200, nodata_resp.text
    nd = nodata_resp.json()
    assert nd["score"] is None
    assert nd["safety_score"] is None
    assert nd["rating_label"] is None
    assert nd["score_status"] == "insufficient_data"
    assert nd["legal_metrology"]["overall_status"] == "insufficient_data"
    assert nd["legal_metrology"]["compliant"] is False
    assert nd["alternatives_status"] == "insufficient_data"

    # 4) Two-user history & IDOR isolation
    hist_b = client.get("/api/v1/history/", headers=headers_b)
    assert hist_b.status_code == 200
    assert hist_b.json() == []
    assert hist_b.headers.get("x-total-count") == "0"
    assert client.get(f"/api/v1/results/{good_scan_id}", headers=headers_b).status_code == 404
    assert client.get(f"/api/v1/history/{good_scan_id}", headers=headers_b).status_code == 404
    assert client.delete(f"/api/v1/history/{good_scan_id}", headers=headers_b).status_code == 404
    assert client.get(f"/report/{good_scan_id}/pdf", headers=headers_b).status_code == 404
