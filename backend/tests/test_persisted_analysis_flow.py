import uuid
import asyncio
from io import BytesIO
import json

from PIL import Image

from app.models.product import Product
from app.services.product_service import get_or_fetch_product


def _tiny_png() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (32, 32), "white").save(buf, format="PNG")
    return buf.getvalue()


def _register_and_login(client):
    email = f"{uuid.uuid4()}@example.com"
    payload = {"name": "Phase Three", "email": email, "password": "password123"}
    registered = client.post("/api/v1/auth/register", json=payload)
    assert registered.status_code == 201
    assert registered.json()["user"]["email"] == email
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": payload["password"]},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_barcode_analysis_persists_and_reuses_scan(client, monkeypatch, tmp_path):
    calls = []

    async def fake_fetch_product(barcode, category):
        calls.append((barcode, category))
        return {
            "product_name": "Test Cereal",
            "brands": "Test Foods",
            "ingredients_text": "whole oats, sugar",
            "nutriscore_grade": "b",
            "image_url": None,
        }

    monkeypatch.setattr("app.services.product_service.fetch_product", fake_fetch_product)
    monkeypatch.setattr("app.services.report_service.REPORTS_DIR", str(tmp_path))
    headers = _register_and_login(client)

    request = {"barcode": "8900000031234", "category": "food"}
    first = client.post("/api/v1/analyze/", json=request, headers=headers)
    assert first.status_code == 200
    first_body = first.json()
    scan_id = first_body["scan_id"]
    uuid.UUID(scan_id)
    assert first_body["id"] != scan_id

    second = client.post("/api/v1/analyze/", json=request, headers=headers)
    assert second.status_code == 200
    assert second.json()["scan_id"] == scan_id
    assert calls == [("8900000031234", "food")]

    lookup = client.get("/api/v1/products/8900000031234", headers=headers)
    assert lookup.status_code == 200
    assert lookup.json()["barcode"] == request["barcode"]
    assert len(calls) == 1

    result = client.get(f"/api/v1/results/{scan_id}", headers=headers)
    assert result.status_code == 200
    assert result.json() == first_body

    history = client.get("/api/v1/history/", headers=headers)
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["id"] == scan_id

    report = client.get(f"/report/{scan_id}/pdf", headers=headers)
    assert report.status_code == 200
    assert report.headers["content-type"] == "application/pdf"

    deleted = client.delete(f"/api/v1/history/{scan_id}", headers=headers)
    assert deleted.status_code == 200
    assert client.get("/api/v1/history/", headers=headers).json() == []
    assert client.get(f"/api/v1/results/{scan_id}", headers=headers).status_code == 404


def test_scan_upload_persists_scan_and_result(client, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "app.api.routes.scan.extract_text_from_image",
        lambda image_bytes: "MRP Rs 25 Net Wt 50 g",
    )
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    headers = _register_and_login(client)

    response = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("label.png", _tiny_png(), "image/png")},
    )
    assert response.status_code == 200
    scan_id = response.json()["scan_id"]
    assert client.get(f"/api/v1/results/{scan_id}", headers=headers).status_code == 200
    history = client.get("/api/v1/history/", headers=headers).json()
    assert [item["id"] for item in history] == [scan_id]
    cleared = client.delete("/api/v1/history/", headers=headers)
    assert cleared.status_code == 200
    assert cleared.json()["deleted_count"] == 1
    assert client.get("/api/v1/history/", headers=headers).json() == []


def test_data_side_upload_updates_existing_scan(client, monkeypatch, tmp_path):
    async def fake_fetch_product(barcode, category):
        return {
            "product_name": "Back Label Cereal",
            "brands": "Test Foods",
            "ingredients_text": "whole oats, sugar",
            "nutriments": {"energy-kcal_100g": 250},
        }

    monkeypatch.setattr("app.services.product_service.fetch_product", fake_fetch_product)
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    headers = _register_and_login(client)
    analyzed = client.post(
        "/api/v1/analyze/",
        json={"barcode": "8900000041234", "category": "food"},
        headers=headers,
    )
    assert analyzed.status_code == 200
    original = analyzed.json()

    monkeypatch.setattr(
        "app.api.routes.scan.extract_text_from_image",
        lambda image_bytes: (
            "MRP Rs 20.00 NET WT 100g Batch No B123 FSSAI 12345678901234"
        ),
    )
    merged = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        data={"scan_id": original["scan_id"], "barcode": "8900000041234"},
        files={"file": ("back.png", _tiny_png(), "image/png")},
    )
    assert merged.status_code == 200
    assert merged.json()["scan_id"] == original["scan_id"]
    assert merged.json()["name"] == original["name"]
    assert merged.json()["legal_metrology"]["net_quantity"] is not None
    assert merged.json()["legal_metrology"]["mrp"] is not None
    assert len(client.get("/api/v1/history/", headers=headers).json()) == 1


def test_cached_product_refreshes_and_merges_sparse_off_data(
    db_session, monkeypatch
):
    product = Product(
        barcode="refresh-12345",
        name="Cached Cereal",
        brand="Cached Brand",
        category="food",
        ingredients_text="oats",
        off_data=json.dumps(
            {
                "product_name": "Cached Cereal",
                "ingredients_text": "oats",
                "nutriments": {"energy-kcal_100g": 123},
            }
        ),
    )
    db_session.add(product)
    db_session.commit()

    async def fake_fetch_product(barcode, category):
        return {
            "product_name": "Fresh Cereal",
            "brands": "Fresh Brand",
            "ingredients_text": "oats, sugar",
            "manufacturing_places": "Pune, India",
            "packaging_text": "FSSAI 12345678901234",
            "nutriments": {"proteins_100g": 4},
            "labels_tags": ["en:vegetarian"],
        }

    monkeypatch.setattr("app.services.product_service.fetch_product", fake_fetch_product)
    try:
        refreshed = asyncio.run(
            get_or_fetch_product(db_session, "refresh-12345", "food")
        )
        off_data = json.loads(refreshed.off_data)
        assert refreshed.name == "Fresh Cereal"
        assert off_data["nutriments"] == {
            "energy-kcal_100g": 123,
            "proteins_100g": 4,
        }
        assert off_data["manufacturing_places"] == "Pune, India"
        assert off_data["labels_tags"] == ["en:vegetarian"]
        assert off_data["packaging_text"] == "FSSAI 12345678901234"
    finally:
        db_session.rollback()


def test_manual_legal_confirmation_persists_on_existing_scan(client, monkeypatch):
    async def fake_fetch_product(barcode, category):
        return {
            "product_name": "Manual Confirm Product",
            "brands": "Test Foods",
            "ingredients_text": "oats, sugar",
            "nutriments": {"energy-kcal_100g": 250},
        }

    monkeypatch.setattr("app.services.product_service.fetch_product", fake_fetch_product)
    headers = _register_and_login(client)
    analyzed = client.post(
        "/api/v1/analyze/",
        json={"barcode": "8900000061234", "category": "food"},
        headers=headers,
    )
    assert analyzed.status_code == 200
    scan_id = analyzed.json()["scan_id"]

    confirmed = client.patch(
        f"/api/v1/scan/{scan_id}/legal-metrology",
        headers=headers,
        json={"field": "batch_number", "value": " AB-123 "},
    )
    assert confirmed.status_code == 200
    legal = confirmed.json()["legal_metrology"]
    assert legal["batch_number"] == "AB-123"
    assert "Batch number" in legal["verified_fields"]
    assert "Batch number" in legal["verified_declarations"]
    assert any(
        check["field"] == "batch_number"
        and check["source"] == "user_confirmed"
        for check in legal["clause_checks"]
    )
    persisted = client.get(f"/api/v1/results/{scan_id}", headers=headers)
    assert persisted.json()["legal_metrology"] == legal


def test_auth_profile_and_errors_have_contract_fields(client):
    headers = _register_and_login(client)

    profile = client.get("/api/v1/user/profile", headers=headers)
    assert profile.status_code == 200
    assert profile.json()["ingredient_preferences"] == []

    updated = client.put(
        "/api/v1/user/profile",
        json={"ingredient_preferences": ["fragrance"]},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["ingredient_preferences"] == ["fragrance"]

    unauthorized = client.get("/api/v1/user/profile")
    assert unauthorized.status_code == 401
    assert set(unauthorized.json()) == {"detail", "code"}
    assert unauthorized.json()["code"] == "unauthorized"

    invalid = client.post("/api/v1/auth/register", json={"email": "not-an-email"})
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "validation_error"


def test_multiline_dot_matrix_ocr_priority_merge_and_scan_id_persistence(
    client, monkeypatch, tmp_path
):
    async def fake_fetch_product(barcode, category):
        return {
            "product_name": "Masala Oats",
            "brands": "Acme Foods",
            "ingredients_text": "whole oats, salt",
            "quantity": "250 g",
            "origins": "India",
            "nutriments": {"energy-kcal_100g": 360},
        }

    monkeypatch.setattr("app.services.product_service.fetch_product", fake_fetch_product)
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    headers = _register_and_login(client)

    analyzed = client.post(
        "/api/v1/analyze/",
        json={"barcode": "8901234500001", "category": "food"},
        headers=headers,
    )
    assert analyzed.status_code == 200
    scan_id = analyzed.json()["scan_id"]
    initial_legal = analyzed.json()["legal_metrology"]
    assert initial_legal["net_quantity"] == "Net quantity: 250 g"
    assert initial_legal["country_of_origin"] == "India"
    assert initial_legal["mrp"] is None

    dot_matrix_ocr = (
        "MRP\nRs.\n95.00 (Incl. of all taxes)\n"
        "PKD\n12.04.28\n"
        "USE BY\n12.10.29\n"
        "B.NO\nAB12-3\n"
        "MFD. BY\nAcme Foods Pvt Ltd\nBengaluru\n560064\n"
        "1800 123 4567\n"
        "FSSAI 10012 02100 0071"
    )
    monkeypatch.setattr(
        "app.api.routes.scan.extract_text_from_image",
        lambda image_bytes: dot_matrix_ocr,
    )
    uploaded = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        data={"scan_id": scan_id, "barcode": "8901234500001"},
        files={"file": ("back.png", _tiny_png(), "image/png")},
    )
    assert uploaded.status_code == 200
    merged_legal = uploaded.json()["legal_metrology"]
    assert merged_legal["raw_ocr_text"] == dot_matrix_ocr
    # Priority 1 OFF values preserved where OCR did not overwrite
    assert merged_legal["net_quantity"] == "Net quantity: 250 g"
    assert merged_legal["country_of_origin"] == "India"
    # Priority 2 OCR values extracted and upgraded to compliant + source="ocr"
    assert merged_legal["mrp"] == "MRP Rs. 95.00"
    assert merged_legal["manufacture_date"] == "12.04.28"
    assert merged_legal["expiry_date"] == "12.10.29"
    assert merged_legal["batch_number"] == "AB12-3"
    assert merged_legal["manufacturer_name"] == "Acme Foods Pvt Ltd"
    assert "Bengaluru" in merged_legal["manufacturer_address"]
    assert merged_legal["consumer_care_details"] == "1800 123 4567"
    assert merged_legal["fssai_license_number"] == "10012021000071"
    assert merged_legal["compliant"] is True
    assert merged_legal["missing_fields"] == []
    assert any(
        check["field"] == "mrp" and check["source"] == "ocr"
        for check in merged_legal["clause_checks"]
    )
    assert any(
        check["field"] == "batch_number" and check["source"] == "ocr"
        for check in merged_legal["clause_checks"]
    )

    persisted = client.get(f"/api/v1/results/{scan_id}", headers=headers)
    assert persisted.status_code == 200
    assert persisted.json()["legal_metrology"] == merged_legal
