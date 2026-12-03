import uuid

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

    request = {"barcode": "phase3-12345", "category": "food"}
    first = client.post("/api/v1/analyze/", json=request, headers=headers)
    assert first.status_code == 200
    first_body = first.json()
    scan_id = first_body["scan_id"]
    uuid.UUID(scan_id)
    assert first_body["id"] != scan_id

    second = client.post("/api/v1/analyze/", json=request, headers=headers)
    assert second.status_code == 200
    assert second.json()["scan_id"] == scan_id
    assert calls == [("phase3-12345", "food")]

    lookup = client.get("/api/v1/products/phase3-12345", headers=headers)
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
        files={"file": ("label.png", b"test-image", "image/png")},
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
