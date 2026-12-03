import shutil
import uuid
from io import BytesIO

import pytest
import pytesseract
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from app.models import HazardIngredient, Result, Scan, User
from app.services.engine_adapter import extract_text_from_image
from tests.conftest import TestingSession


OCR_AVAILABLE = shutil.which("tesseract") is not None


def _synthetic_label_image() -> bytes:
    image = Image.new("RGB", (1800, 1000), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=48)
    lines = (
        "INGREDIENTS: Sugar, Tartrazine (INS 102), Salt",
        "Mfd by ABC Foods Pvt Ltd, Bengaluru - 560064",
        "Consumer Care 1800-123-4567",
        "Net Wt 100 g",
        "MFD 09/2026",
        "BEST BEFORE 9 MONTHS",
        "MRP Rs. 50.00 (Incl. of all taxes)",
        "FSSAI License No. 10012011000000",
    )
    for index, line in enumerate(lines):
        draw.text((60, 50 + index * 100), line, fill="black", font=font)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _register_and_login(client: TestClient) -> tuple[str, dict[str, str]]:
    email = f"ocr-{uuid.uuid4()}@example.com"
    password = "password123"
    registration = client.post(
        "/api/v1/auth/register",
        json={"name": "OCR Integration", "email": email, "password": password},
    )
    assert registration.status_code == 201
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200
    return email, {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_corrupt_image_bytes_return_none():
    assert extract_text_from_image(b"not an encoded image") is None


@pytest.mark.skipif(not OCR_AVAILABLE, reason="System Tesseract is not installed")
def test_blank_image_returns_none():
    image = Image.new("RGB", (1200, 800), "white")
    output = BytesIO()
    image.save(output, format="PNG")
    assert extract_text_from_image(output.getvalue()) is None


def test_missing_tesseract_binary_returns_none(monkeypatch):
    image_bytes = _synthetic_label_image()

    def raise_missing_binary(*args, **kwargs):
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(pytesseract, "image_to_data", raise_missing_binary)
    assert extract_text_from_image(image_bytes) is None


def test_upload_without_identity_returns_unavailable_fields(
    client,
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(
        "app.api.routes.scan.extract_text_from_image",
        lambda _: "Ingredients: Sugar, Salt\nMRP Rs. 50.00",
    )
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    email, headers = _register_and_login(client)

    response = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("label.jpg", b"mock image bytes", "image/jpeg")},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] is None
    assert body["name"] is None
    assert body["brand"] is None
    assert body["category"] is None
    assert body["image_url"] is None
    assert body["score"] is None
    assert body["ingredients_text"] == "Sugar, Salt"
    assert body["ingredients_list"] == ["Sugar", "Salt"]
    assert body["legal_metrology"]["mrp"] is not None
    assert body["legal_metrology"]["compliant"] is False
    assert "category could not be verified" in body["summary"].lower()

    with TestingSession() as db:
        scan = db.query(Scan).filter(Scan.id == uuid.UUID(body["scan_id"])).one()
        assert scan.product_id is None
        assert scan.result is not None
        db.delete(scan.result)
        db.delete(scan)
        db.flush()
        db.query(User).filter(User.email == email).delete(synchronize_session=False)
        db.commit()


@pytest.mark.skipif(not OCR_AVAILABLE, reason="System Tesseract is not installed")
def test_synthetic_label_upload_runs_ocr_hazard_and_compliance(
    client,
    monkeypatch,
    tmp_path,
):
    image_bytes = _synthetic_label_image()
    extracted_text = extract_text_from_image(image_bytes)
    assert extracted_text is not None
    assert "Tartrazine" in extracted_text
    assert "MRP" in extracted_text

    hazard_name = "Tartrazine"
    with TestingSession() as db:
        db.add(
            HazardIngredient(
                name=hazard_name,
                aliases=["Tartrazine", "INS 102"],
                category="food",
                hazard_level="high",
                regulatory_source="FSSAI/JECFA",
                reason="Synthetic OCR integration test hazard.",
                e_number="INS 102",
            )
        )
        db.commit()

    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    email, headers = _register_and_login(client)
    response_body = None
    try:
        response = client.post(
            "/api/v1/scan/upload",
            headers=headers,
            files={"file": ("synthetic-label.png", image_bytes, "image/png")},
        )
        assert response.status_code == 200, response.text
        response_body = response.json()

        assert "Tartrazine" in response_body["ingredients_text"]
        assert response_body["flagged_ingredients"] == []
        assert response_body["score"] is None
        assert response_body["name"] is None
        assert response_body["category"] is None
        assert response_body["legal_metrology"]["mrp"] is not None
        assert response_body["legal_metrology"]["net_quantity"] is not None
        assert response_body["legal_metrology"]["fssai_license_number"] == (
            "10012011000000"
        )
        assert response_body["legal_metrology"]["compliant"] is False
        assert response_body["alternatives"] == []
        assert "category could not be identified" in response_body["summary"].lower()
    finally:
        with TestingSession() as db:
            if response_body is not None:
                scan_id = uuid.UUID(response_body["scan_id"])
                db.query(Result).filter(Result.scan_id == scan_id).delete(
                    synchronize_session=False
                )
                db.query(Scan).filter(Scan.id == scan_id).delete(
                    synchronize_session=False
                )
            db.query(User).filter(User.email == email).delete(
                synchronize_session=False
            )
            db.query(HazardIngredient).filter(
                HazardIngredient.name == hazard_name
            ).delete(synchronize_session=False)
            db.commit()
