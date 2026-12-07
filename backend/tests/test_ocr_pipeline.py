import shutil
import uuid
from io import BytesIO

import pytest
import pytesseract
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from app.core.config import settings
from app.models import HazardIngredient, Result, Scan, User
from app.services.engine_adapter import extract_text_from_image
from safescan_engines.legal_metrology.ai_parser import ParsedLegalMetrologyFields
from safescan_engines.ocr.preprocess import load_pil_image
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

    buf = BytesIO()
    Image.new("RGB", (32, 32), "white").save(buf, format="JPEG")
    response = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("label.jpg", buf.getvalue(), "image/jpeg")},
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
        assert "category could not be verified" in response_body["summary"].lower()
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


def _exif_rotated_portrait_jpeg(width: int = 3000, height: int = 4000) -> bytes:
    """Create a 3000x4000 upright portrait image stored sideways (4000x3000) with EXIF Orientation=6."""
    upright = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(upright)
    font = ImageFont.load_default(size=64)
    lines = (
        "MRP Rs. 95.00 (Incl. of all taxes)",
        "NET WT 200 g",
        "PKD 12/04/2026",
        "USE BY 12/10/2027",
        "B.NO AB12-3",
        "MFD. BY Acme Foods Pvt Ltd, Bengaluru 560064",
        "FSSAI 10012021000071",
    )
    for index, line in enumerate(lines):
        draw.text((120, 200 + index * 140), line, fill="black", font=font)

    # Rotate 90 degrees CCW so raw pixel buffer is 4000x3000, and mark EXIF Orientation=6 (Rotate 90 CW)
    stored = upright.rotate(90, expand=True)
    assert stored.size == (4000, 3000)
    exif = Image.Exif()
    exif[274] = 6  # Orientation = 6 (90 CW restores upright 3000x4000)
    output = BytesIO()
    stored.save(output, format="JPEG", exif=exif.tobytes())
    return output.getvalue()


def test_high_res_exif_portrait_upload_downscales_extracts_and_runs_openrouter(
    client, monkeypatch, tmp_path
):
    raw_bytes = _exif_rotated_portrait_jpeg(3000, 4000)

    # 1. Verify EXIF orientation and 1024px LANCZOS downscaling
    pil_upright = load_pil_image(raw_bytes)
    assert pil_upright.size == (768, 1024)

    # 2. Verify clean grayscale Pass 1 + Pass 2 + Pass 3 orientation rescue
    seen_sizes = []
    empty_dict = {
        "text": [],
        "conf": [],
        "block_num": [],
        "par_num": [],
        "line_num": [],
        "left": [],
        "top": [],
        "width": [],
        "height": [],
    }

    def fake_image_to_string(img, config="", **kwargs):
        seen_sizes.append((img.size, img.mode, config, kwargs.get("timeout")))
        if "--psm 6" in config:
            return (
                "MRP Rs. 95.00 (Incl. of all taxes)\n"
                "NET WT 200 g\n"
                "PKD 12/04/2026\n"
                "USE BY 12/10/2027\n"
                "B.NO AB12-3"
            )
        return ""

    monkeypatch.setattr(pytesseract, "image_to_string", fake_image_to_string)
    monkeypatch.setattr(pytesseract, "image_to_data", lambda *args, **kwargs: empty_dict)
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "gem-test-key")
    monkeypatch.setattr(settings, "GEMINI_PRIMARY_MODEL", "gemini-2.5-flash")

    openrouter_calls = []

    def fake_openrouter(ocr_text, existing_fields=None, api_key=None, model=None, base_url=None):
        openrouter_calls.append(ocr_text)
        return ParsedLegalMetrologyFields(
            mrp="₹95.00",
            net_quantity="200 g",
            manufacture_date="12/04/2026",
            expiry_date="12/10/2027",
            batch_number="AB12-3",
            manufacturer_name="Acme Foods Pvt Ltd",
            manufacturer_address="Bengaluru 560064",
            consumer_care_details="1800-123-4567",
            country_of_origin="India",
            fssai_license_number="10012021000071",
        )

    monkeypatch.setattr(
        "app.services.engine_adapter.parse_ocr_text_with_openrouter",
        fake_openrouter,
    )

    email, headers = _register_and_login(client)
    response_body = None
    try:
        response = client.post(
            "/api/v1/scan/upload",
            headers=headers,
            files={"file": ("android-camera.jpg", raw_bytes, "image/jpeg")},
        )
        assert response.status_code == 200, response.text
        response_body = response.json()

        # Pass 1 received upright 768x1024 grayscale ("L") image with timeout=6
        assert seen_sizes[0] == ((768, 1024), "L", "--oem 3 --psm 6", 6)
        assert len(openrouter_calls) == 1
        assert "MRP Rs. 95.00" in openrouter_calls[0]
        legal = response_body["legal_metrology"]
        assert legal["mrp"] == "MRP Rs. 95.00"
        assert legal["batch_number"] == "AB12-3"
        assert legal["fssai_license_number"] == "10012021000071"
        assert legal["manufacturer_address"] == "Bengaluru 560064"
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
            db.commit()


def test_orientation_rescue_picks_highest_alphanumeric_rotation(monkeypatch):
    import pytesseract as pt
    from PIL import Image as PilImage
    from safescan_engines.ocr.tesseract_ocr import run_tesseract_ensemble

    img = PilImage.new("RGB", (800, 600), "white")
    empty_dict = {
        "text": [],
        "conf": [],
        "block_num": [],
        "par_num": [],
        "line_num": [],
        "left": [],
        "top": [],
        "width": [],
        "height": [],
    }

    calls = {"n": 0}

    def fake_string(pil_img, config="", **kwargs):
        calls["n"] += 1
        assert kwargs.get("timeout") == 6
        # Call 1 = upright Pass 1 (sparse < 20 alnum), Call 2 = single 90-degree rescue pass
        if calls["n"] == 1:
            return "MRP"
        return "MRP Rs 95.00 NET WT 200 g PKD 12/04/2026 EXP 12/10/2027"

    monkeypatch.setattr(pt, "image_to_string", fake_string)
    monkeypatch.setattr(pt, "image_to_data", lambda *args, **kwargs: empty_dict)

    result = run_tesseract_ensemble(img)
    assert "MRP Rs 95.00" in result.full_text
    assert "NET WT 200 g" in result.full_text
    assert calls["n"] == 2
