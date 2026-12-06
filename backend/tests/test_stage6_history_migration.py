"""Stage 6 tests: paginated history, scan snapshots, file cleanup, IDOR isolation, and Alembic migration."""

from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
import uuid

from alembic import command
from alembic.config import Config
from PIL import Image
from sqlalchemy import create_engine, inspect

from app.core.config import settings
from app.core.rate_limit import scan_user_limiter
from app.core.security import hash_password
from app.models.product import Product
from app.models.result import Result
from app.models.scan import Scan
from app.models.user import User
from safescan_engines.legal_metrology.ai_parser import (
    VisionExtractionOutcome,
    product_extraction_to_vision_extraction,
)
from safescan_engines.schemas import ExtractedField, ProductExtractionResult


def _register_and_login(client, prefix: str = "s6") -> tuple[dict[str, str], str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"
    password = "TestPassword123!"
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": f"{prefix} User", "email": email, "password": password},
    )
    assert reg.status_code == 201, reg.text
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, email


def _make_jpeg_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (240, 180), "white").save(buf, format="JPEG")
    return buf.getvalue()


def _mock_vision_chips():
    structured = ProductExtractionResult(
        product_name=ExtractedField(value="Snapshot Test Oats", confidence="high"),
        brand=ExtractedField(value="SnapBrand", confidence="high"),
        category=ExtractedField(value="food", confidence="high"),
        sub_category=ExtractedField(value="breakfast_cereals", confidence="high"),
        ingredients=ExtractedField(value=["Rolled oats", "Sea salt"], confidence="high"),
        nutrition_per_100g=ExtractedField(
            value={
                "energy_kcal": 360.0,
                "sugars_g": 1.0,
                "saturated_fat_g": 1.2,
                "sodium_mg": 120.0,
                "fiber_g": 10.0,
                "protein_g": 12.0,
                "fvl_percent": 0.0,
            },
            confidence="high",
        ),
        mrp=ExtractedField(value="MRP ₹180.00", confidence="high"),
        net_quantity=ExtractedField(value="500 g", confidence="high"),
        manufacturer_details=ExtractedField(
            value="Snap Foods Pvt Ltd, Bengaluru 560001",
            confidence="high",
        ),
        consumer_care=ExtractedField(value="care@snapfoods.in", confidence="high"),
        country_of_origin=ExtractedField(value="Product of India", confidence="high"),
    )

    async def fake_vision(*args, **kwargs):
        return VisionExtractionOutcome(
            extraction=product_extraction_to_vision_extraction(structured),
            structured_extraction=structured,
            model_used="google/gemma-4-26b-a4b-it:free",
        )

    return fake_vision


def test_history_pagination_headers_cors_and_pending_scan_without_result(client, db_session):
    headers, email = _register_and_login(client, "s6page")
    headers["Origin"] = "http://localhost:5173"
    user = db_session.query(User).filter(User.email == email).one()

    base_ts = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    created_ids: list[str] = []
    for idx in range(4):
        scan = Scan(
            user_id=user.id,
            barcode=f"890600000000{idx}",
            product_snapshot_json=json.dumps(
                {
                    "name": f"Paginated Product {idx}",
                    "brand": "PageBrand",
                    "category": "food",
                    "sub_category": "biscuits",
                    "barcode": f"890600000000{idx}",
                }
            ),
            scanned_at=base_ts + timedelta(minutes=idx),
        )
        db_session.add(scan)
        db_session.flush()
        db_session.add(
            Result(
                scan_id=scan.id,
                health_score=40.0 + idx * 10,
                rating_tier="good",
                score_status="ok",
                score_confidence="high",
                overall_status="compliant",
                is_compliant=True,
                compliance_score=100.0,
                alternatives_count=1,
                report_json=json.dumps(
                    {
                        "name": f"Paginated Product {idx}",
                        "brand": "PageBrand",
                        "category": "food",
                        "sub_category": "biscuits",
                        "score_status": "ok",
                        "score_confidence": "high",
                        "legal_metrology": {"overall_status": "compliant"},
                        "alternatives": [{"id": "alt-1", "name": "Better"}],
                        "flagged_ingredients": [],
                    }
                ),
            )
        )
        created_ids.append(str(scan.id))

    # Add a 5th newest Scan WITHOUT a Result row — must NOT be dropped silently!
    pending_scan = Scan(
        user_id=user.id,
        barcode="8906000000099",
        product_snapshot_json=json.dumps(
            {
                "name": "Pending Result Product",
                "brand": "PendingBrand",
                "category": "food",
            }
        ),
        scanned_at=base_ts + timedelta(minutes=10),
    )
    db_session.add(pending_scan)
    db_session.commit()

    page1 = client.get("/api/v1/history/?page=1&limit=2", headers=headers)
    assert page1.status_code == 200, page1.text
    assert page1.headers.get("x-total-count") == "5"
    assert page1.headers.get("access-control-expose-headers") == "X-Total-Count"
    p1_data = page1.json()
    assert isinstance(p1_data, list)
    assert len(p1_data) == 2
    assert p1_data[0]["id"] == str(pending_scan.id)
    assert p1_data[0]["product_name"] == "Pending Result Product"
    assert p1_data[0]["score_status"] == "insufficient_data"
    assert p1_data[0]["compliance_status"] == "insufficient_data"
    assert p1_data[0]["is_compliant"] is False
    assert p1_data[1]["id"] == created_ids[3]

    page2 = client.get("/api/v1/history/?page=2&limit=2", headers=headers)
    assert page2.status_code == 200
    assert page2.headers.get("x-total-count") == "5"
    assert [row["id"] for row in page2.json()] == [created_ids[2], created_ids[1]]

    page3 = client.get("/api/v1/history/?page=3&limit=2", headers=headers)
    assert page3.status_code == 200
    assert page3.headers.get("x-total-count") == "5"
    assert [row["id"] for row in page3.json()] == [created_ids[0]]


def test_history_and_results_use_immutable_snapshots_when_product_mutates(
    client, db_session, monkeypatch
):
    headers, _ = _register_and_login(client, "s6snap")
    barcode = "8901234999888"
    prod = Product(
        barcode=barcode,
        name="Original Snapshot Biscuit",
        brand="OrigBrand",
        category="food",
        ingredients_text="Oats, Olive oil",
        image_url="https://example.com/orig.jpg",
        off_data=json.dumps(
            {
                "product_name": "Original Snapshot Biscuit",
                "brands": "OrigBrand",
                "categories_tags": ["en:biscuits"],
                "nutriments": {
                    "energy-kcal_100g": 200,
                    "sugars_100g": 2,
                    "saturated-fat_100g": 1,
                    "sodium-mg_100g": 80,
                    "fiber_100g": 6,
                    "proteins_100g": 9,
                    "fruits-vegetables-nuts_100g": 0,
                },
            }
        ),
    )
    db_session.add(prod)
    db_session.commit()

    monkeypatch.setattr("app.services.off_client.search_products_by_category", lambda *a, **k: [])
    analyze_resp = client.post(
        "/api/v1/analyze/",
        headers=headers,
        json={"barcode": barcode, "category": "food"},
    )
    assert analyze_resp.status_code == 200, analyze_resp.text
    scan_id = analyze_resp.json()["scan_id"]
    orig_score = analyze_resp.json()["score"]

    # Mutate shared Product row after scan and forbid external calls on history/result reopen
    prod.name = "MUTATED PRODUCT NAME"
    prod.brand = "MUTATED BRAND"
    prod.health_score = 1.0
    prod.image_url = "https://example.com/mutated.jpg"
    db_session.commit()

    def _forbid_network(*args, **kwargs):
        raise AssertionError("Historical reopen must not call OFF or LLM")

    monkeypatch.setattr("app.services.off_client.search_products_by_category", _forbid_network)
    monkeypatch.setattr(
        "app.api.routes.scan.extract_label_with_openrouter_vision_async",
        _forbid_network,
    )

    hist = client.get("/api/v1/history/", headers=headers)
    assert hist.status_code == 200
    assert hist.json()[0]["product_name"] == "Original Snapshot Biscuit"
    assert hist.json()[0]["brand"] == "OrigBrand"
    assert hist.json()[0]["score"] == orig_score
    assert hist.json()[0]["thumbnail_url"] == "https://example.com/orig.jpg"

    res = client.get(f"/api/v1/results/{scan_id}", headers=headers)
    assert res.status_code == 200
    assert res.json()["name"] == "Original Snapshot Biscuit"
    assert res.json()["score"] == orig_score

    # Submitting POST /analyze/ with new ocr_text creates a NEW Scan row rather than mutating the old one
    second_resp = client.post(
        "/api/v1/analyze/",
        headers=headers,
        json={"barcode": barcode, "category": "food", "ocr_text": "MRP Rs 40 Net Wt 100 g"},
    )
    assert second_resp.status_code == 200
    new_scan_id = second_resp.json()["scan_id"]
    assert new_scan_id != scan_id
    hist_after = client.get("/api/v1/history/", headers=headers)
    assert hist_after.headers.get("x-total-count") == "2"
    old_item = next(item for item in hist_after.json() if item["id"] == scan_id)
    assert old_item["product_name"] == "Original Snapshot Biscuit"


def test_delete_history_cleans_up_uploaded_panels_and_pdf_and_idor_enforced(
    client, db_session, monkeypatch, tmp_path
):
    scan_user_limiter.reset()
    upload_dir = tmp_path / "uploads"
    reports_dir = tmp_path / "reports"
    upload_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr("app.services.report_service.REPORTS_DIR", str(reports_dir))
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(
        "app.api.routes.scan.extract_label_with_openrouter_vision_async",
        _mock_vision_chips(),
    )
    monkeypatch.setattr("app.services.off_client.search_products_by_category", lambda *a, **k: [])

    headers_a, _ = _register_and_login(client, "s6ownera")
    headers_b, _ = _register_and_login(client, "s6userb")

    jpeg = _make_jpeg_bytes()
    upload_resp = client.post(
        "/api/v1/scan/upload",
        headers=headers_a,
        files=[
            ("files", ("front.jpg", jpeg, "image/jpeg")),
            ("files", ("back.jpg", jpeg, "image/jpeg")),
        ],
    )
    assert upload_resp.status_code == 200, upload_resp.text
    scan_id = upload_resp.json()["scan_id"]

    scan_row = db_session.query(Scan).filter(Scan.id == uuid.UUID(scan_id)).one()
    panel_paths = json.loads(scan_row.image_paths_json)
    assert len(panel_paths) == 2
    for p in panel_paths:
        assert Path(p).is_file()

    # Generate PDF for User A
    pdf_resp = client.get(f"/report/{scan_id}/pdf", headers=headers_a)
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    pdf_file = reports_dir / f"report_{scan_id}.pdf"
    assert pdf_file.is_file()

    # IDOR checks: User B MUST receive 404 on every resource referencing User A's scan
    assert client.get("/api/v1/history/", headers=headers_b).json() == []
    assert client.get(f"/api/v1/history/{scan_id}", headers=headers_b).status_code == 404
    assert client.delete(f"/api/v1/history/{scan_id}", headers=headers_b).status_code == 404
    assert client.get(f"/api/v1/results/{scan_id}", headers=headers_b).status_code == 404
    assert client.get(f"/report/{scan_id}/pdf", headers=headers_b).status_code == 404
    assert (
        client.patch(
            f"/api/v1/scan/{scan_id}/legal-metrology",
            headers=headers_b,
            json={"field": "mrp", "value": "MRP Rs 10"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/scan/upload",
            headers=headers_b,
            data={"scan_id": scan_id},
            files={"file": ("extra.jpg", jpeg, "image/jpeg")},
        ).status_code
        == 404
    )

    # Confirm User A's files are still intact after User B's failed delete attempt
    for p in panel_paths:
        assert Path(p).is_file()
    assert pdf_file.is_file()

    # Delete as User A -> DB row AND both uploaded panel images AND PDF report are removed
    del_resp = client.delete(f"/api/v1/history/{scan_id}", headers=headers_a)
    assert del_resp.status_code == 200
    for p in panel_paths:
        assert not Path(p).exists()
    assert not pdf_file.exists()
    assert client.get(f"/api/v1/results/{scan_id}", headers=headers_a).status_code == 404

    # Create another scan + PDF for User A and a separate scan + PDF for User B, then clear User A's history
    up_a2 = client.post(
        "/api/v1/scan/upload",
        headers=headers_a,
        files={"file": ("a2.jpg", jpeg, "image/jpeg")},
    )
    up_b = client.post(
        "/api/v1/scan/upload",
        headers=headers_b,
        files={"file": ("b.jpg", jpeg, "image/jpeg")},
    )
    assert up_a2.status_code == 200 and up_b.status_code == 200
    scan_a2_id = up_a2.json()["scan_id"]
    scan_b_id = up_b.json()["scan_id"]
    assert client.get(f"/report/{scan_a2_id}/pdf", headers=headers_a).status_code == 200
    assert client.get(f"/report/{scan_b_id}/pdf", headers=headers_b).status_code == 200

    row_a2 = db_session.query(Scan).filter(Scan.id == uuid.UUID(scan_a2_id)).one()
    row_b = db_session.query(Scan).filter(Scan.id == uuid.UUID(scan_b_id)).one()
    img_a2 = row_a2.image_path
    img_b = row_b.image_path

    clear_resp = client.delete("/api/v1/history/", headers=headers_a)
    assert clear_resp.status_code == 200
    assert not Path(img_a2).exists()
    assert not (reports_dir / f"report_{scan_a2_id}.pdf").exists()
    assert Path(img_b).is_file()
    assert (reports_dir / f"report_{scan_b_id}.pdf").is_file()


def _alembic_cfg(db_url: str) -> Config:
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.attributes["sqlalchemy_url"] = db_url
    return cfg


def test_alembic_migration_fresh_db_and_existing_backfill_and_downgrade(tmp_path):
    # 1) Fresh empty SQLite DB -> upgrade head -> idempotent re-run
    fresh_db = tmp_path / "fresh_mig.db"
    fresh_url = f"sqlite:///{fresh_db}"
    fresh_cfg = _alembic_cfg(fresh_url)
    command.upgrade(fresh_cfg, "head")
    command.upgrade(fresh_cfg, "head")

    fresh_engine = create_engine(fresh_url)
    fresh_insp = inspect(fresh_engine)
    for table in ("users", "products", "ingredients", "hazard_ingredients", "scans", "results"):
        assert fresh_insp.has_table(table)
    scan_cols = {c["name"] for c in fresh_insp.get_columns("scans")}
    result_cols = {c["name"] for c in fresh_insp.get_columns("results")}
    assert {"image_paths_json", "product_snapshot_json"}.issubset(scan_cols)
    assert {
        "overall_status",
        "score_status",
        "score_confidence",
        "score_assumptions_json",
        "alternatives_status",
        "alternatives_reason",
        "alternatives_count",
        "extraction_snapshot_json",
        "alternatives_snapshot_json",
    }.issubset(result_cols)
    fresh_engine.dispose()

    # 2) Pre-existing legacy create_all DB (without Stage 6 columns or ingredient_preferences) -> upgrade head -> backfill -> downgrade -> upgrade
    legacy_db = tmp_path / "legacy_mig.db"
    legacy_url = f"sqlite:///{legacy_db}"
    uid = uuid.uuid4().hex
    pid = uuid.uuid4().hex
    sid = uuid.uuid4().hex
    rid = uuid.uuid4().hex
    report_blob = json.dumps(
        {
            "name": "Legacy Oat Crackers",
            "brand": "LegacyCo",
            "category": "food",
            "sub_category": "crackers",
            "score_status": "ok",
            "score_confidence": "medium",
            "score_assumptions": ["Derived FVL=0%"],
            "legal_metrology": {"overall_status": "compliant", "raw_ocr_text": "MRP Rs 45"},
            "alternatives": [{"id": "alt-1", "name": "Healthier Cracker"}],
            "alternatives_status": "ok",
            "flagged_ingredients": [],
        }
    )

    conn = sqlite3.connect(str(legacy_db))
    conn.executescript(
        """
        CREATE TABLE users (
            id CHAR(32) PRIMARY KEY,
            name VARCHAR(255) NOT NULL,
            email VARCHAR(255) NOT NULL UNIQUE,
            hashed_password VARCHAR(255) NOT NULL,
            role VARCHAR(20) NOT NULL DEFAULT 'user',
            skin_type VARCHAR(50),
            dietary_preferences TEXT NOT NULL DEFAULT '[]',
            allergies TEXT NOT NULL DEFAULT '[]',
            is_active BOOLEAN NOT NULL DEFAULT 1,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME
        );
        CREATE TABLE products (
            id CHAR(32) PRIMARY KEY,
            barcode VARCHAR(50) UNIQUE,
            name VARCHAR(255) NOT NULL,
            brand VARCHAR(255),
            category VARCHAR(20) NOT NULL,
            health_score FLOAT,
            nutri_score VARCHAR(2),
            safety_score FLOAT,
            ingredients_text TEXT,
            image_url VARCHAR(500),
            off_data TEXT,
            cached_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE scans (
            id CHAR(32) PRIMARY KEY,
            user_id CHAR(32) NOT NULL,
            product_id CHAR(32),
            image_path VARCHAR(500),
            barcode VARCHAR(50),
            scanned_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE results (
            id CHAR(32) PRIMARY KEY,
            scan_id CHAR(32) NOT NULL UNIQUE,
            health_score FLOAT,
            rating_tier VARCHAR(20),
            nutri_score VARCHAR(2),
            safety_score FLOAT,
            is_compliant BOOLEAN NOT NULL DEFAULT 0,
            compliance_score FLOAT,
            missing_fields TEXT,
            report_json TEXT,
            generated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    conn.execute(
        "INSERT INTO users (id, name, email, hashed_password) VALUES (?, ?, ?, ?)",
        (uid, "Legacy User", "legacy@example.com", hash_password("Secret123!")),
    )
    conn.execute(
        "INSERT INTO products (id, barcode, name, brand, category) VALUES (?, ?, ?, ?, ?)",
        (pid, "8909998887771", "Legacy Oat Crackers", "LegacyCo", "food"),
    )
    conn.execute(
        "INSERT INTO scans (id, user_id, product_id, image_path, barcode) VALUES (?, ?, ?, ?, ?)",
        (sid, uid, pid, "uploads/legacy_panel.jpg", "8909998887771"),
    )
    conn.execute(
        "INSERT INTO results (id, scan_id, health_score, rating_tier, is_compliant, compliance_score, report_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (rid, sid, 74.0, "good", 1, 100.0, report_blob),
    )
    conn.commit()
    conn.close()

    legacy_cfg = _alembic_cfg(legacy_url)
    command.upgrade(legacy_cfg, "head")

    conn = sqlite3.connect(str(legacy_db))
    conn.row_factory = sqlite3.Row
    srow = conn.execute("SELECT * FROM scans WHERE id = ?", (sid,)).fetchone()
    rrow = conn.execute("SELECT * FROM results WHERE id = ?", (rid,)).fetchone()
    assert json.loads(srow["image_paths_json"]) == ["uploads/legacy_panel.jpg"]
    snap = json.loads(srow["product_snapshot_json"])
    assert snap["name"] == "Legacy Oat Crackers"
    assert snap["sub_category"] == "crackers"
    assert rrow["overall_status"] == "compliant"
    assert rrow["score_status"] == "ok"
    assert rrow["score_confidence"] == "medium"
    assert rrow["alternatives_count"] == 1
    assert json.loads(rrow["score_assumptions_json"]) == ["Derived FVL=0%"]
    assert json.loads(rrow["alternatives_snapshot_json"])[0]["name"] == "Healthier Cracker"
    conn.close()

    # Verify downgrade removes only Stage 6 columns and preserves existing rows, then re-upgrade works
    command.downgrade(legacy_cfg, "20261203_01")
    legacy_engine = create_engine(legacy_url)
    down_insp = inspect(legacy_engine)
    assert "product_snapshot_json" not in {c["name"] for c in down_insp.get_columns("scans")}
    assert "overall_status" not in {c["name"] for c in down_insp.get_columns("results")}
    legacy_engine.dispose()

    command.upgrade(legacy_cfg, "head")
    conn = sqlite3.connect(str(legacy_db))
    row_after = conn.execute("SELECT overall_status FROM results WHERE id = ?", (rid,)).fetchone()
    assert row_after[0] == "compliant"
    conn.close()
