"""Unit and integration tests for OpenRouter Legal Metrology OCR text structuring."""

from io import BytesIO
import json
import uuid

import httpx
from PIL import Image

from safescan_engines.legal_metrology.ai_parser import (
    ParsedLegalMetrologyFields,
    get_vision_cache,
    parse_ocr_text_with_openrouter,
)
from app.core.config import settings


def _tiny_png() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (32, 32), "white").save(buf, format="PNG")
    return buf.getvalue()


def test_parse_ocr_text_with_openrouter_structures_noisy_indian_label(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            payload = {
                "mrp": "₹95.00",
                "net_quantity": "200 g",
                "manufacture_date": "12.04.26",
                "expiry_date": "12.10.27",
                "batch_number": "AB12-3",
                "manufacturer_name": "Acme Foods Pvt Ltd",
                "manufacturer_address": "Plot 7, Peenya Industrial Area, Bengaluru 560058",
                "consumer_care_details": "1800-123-4567 / care@acmefoods.in",
                "country_of_origin": "India",
                "fssai_license_number": "1O012 02100 0071",
            }
            return {
                "choices": [
                    {
                        "message": {
                            "content": f"```json\n{json.dumps(payload)}\n```"
                        }
                    }
                ]
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            captured["timeout"] = kwargs.get("timeout")

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def post(self, url, headers=None, json=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["body"] = json
            return FakeResponse()

    monkeypatch.setattr(httpx, "Client", FakeClient)

    noisy_ocr = (
        "M R P Rs\n95.OO (incl of tax)\n"
        "NET WT\n2O0 g\n"
        "PKD l2.O4.26\n"
        "EXP l2.1O.27\n"
        "B.NO AB12-3\n"
        "MFD BY Acme Foods Pvt Ltd, Plot 7 Peenya, Bengaluru 560058\n"
        "FSSAI Lic No lO012 02100 0071"
    )
    result = parse_ocr_text_with_openrouter(
        noisy_ocr,
        existing_fields={"net_quantity": "200 g", "mrp": None},
        api_key="or-test-key",
        model="google/gemma-4-26b-a4b-it:free",
        base_url="https://openrouter.ai/api/v1/",
    )

    assert isinstance(result, ParsedLegalMetrologyFields)
    assert captured["timeout"] == 10.0
    assert captured["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer or-test-key"
    assert captured["headers"]["HTTP-Referer"] == "https://safescan.app"
    assert captured["headers"]["X-Title"] == "SafeScan Legal Metrology Parser"
    assert captured["body"]["model"] == "google/gemma-4-26b-a4b-it:free"
    assert captured["body"]["response_format"] == {"type": "json_object"}
    assert captured["body"]["plugins"] == [{"id": "response-healing"}]
    assert result.mrp == "₹95.00"
    assert result.net_quantity == "200 g"
    assert result.manufacture_date == "12.04.26"
    assert result.expiry_date == "12.10.27"
    assert result.batch_number == "AB12-3"
    assert result.manufacturer_name == "Acme Foods Pvt Ltd"
    assert "560058" in result.manufacturer_address
    assert result.consumer_care_details == "1800-123-4567 / care@acmefoods.in"
    assert result.country_of_origin == "India"
    assert result.fssai_license_number == "10012021000071"


def test_parse_ocr_text_with_openrouter_handles_http_errors_cleanly(monkeypatch):
    class FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def post(self, url, headers=None, json=None):
            raise httpx.ReadTimeout("timed out after 12s")

    monkeypatch.setattr(httpx, "Client", FailingClient)
    assert (
        parse_ocr_text_with_openrouter(
            "MRP Rs 50",
            existing_fields={},
            api_key="or-test-key",
        )
        is None
    )
    assert parse_ocr_text_with_openrouter("MRP Rs 50", api_key=None) is None
    assert parse_ocr_text_with_openrouter("   ", api_key="or-test-key") is None


def _register_and_login(client):
    email = f"or-{uuid.uuid4()}@example.com"
    payload = {"name": "OpenRouter Test", "email": email, "password": "password123"}
    assert client.post("/api/v1/auth/register", json=payload).status_code == 201
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": payload["password"]},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_scan_upload_uses_openrouter_to_fill_gaps_and_falls_back_when_unset(
    client, monkeypatch, tmp_path
):
    async def fake_fetch_product(barcode, category):
        return {
            "product_name": "Masala Chips",
            "brands": "Crunch Co",
            "ingredients_text": "potatoes, edible vegetable oil, salt",
            "quantity": "150 g",
            "origins": "India",
            "nutriments": {"energy-kcal_100g": 520},
        }

    monkeypatch.setattr("app.services.product_service.fetch_product", fake_fetch_product)
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    headers = _register_and_login(client)

    analyzed = client.post(
        "/api/v1/analyze/",
        json={"barcode": "8909999000011", "category": "food"},
        headers=headers,
    )
    assert analyzed.status_code == 200
    scan_id = analyzed.json()["scan_id"]

    noisy_ocr = (
        "Mfd. By: Crunch Co, MIDC Pune\n"
        "MaxPrice F 45.00 (Incl. of all taxes)\n"
        "Pkd 04/26\n"
        "UseBy 10/26\n"
        "BNo X99\n"
        "CARE 1800 555 0199\n"
        "Lic 10012011000999"
    )
    monkeypatch.setattr(
        "app.api.routes.scan.extract_text_from_image",
        lambda image_bytes: noisy_ocr,
    )

    # 1) When OPENROUTER_API_KEY is unset, falls back cleanly to local regex output.
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", None)
    called = []
    monkeypatch.setattr(
        "app.services.engine_adapter.parse_ocr_text_with_openrouter",
        lambda *args, **kwargs: called.append(args) or None,
    )
    fallback_resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        data={"scan_id": scan_id, "barcode": "8909999000011"},
        files={"file": ("label1.png", _tiny_png(), "image/png")},
    )
    assert fallback_resp.status_code == 200
    assert called == []
    fallback_legal = fallback_resp.json()["legal_metrology"]
    assert fallback_legal["net_quantity"] == "Net quantity: 150 g"
    assert fallback_legal["country_of_origin"] == "India"
    assert fallback_legal["manufacture_date"] is None
    assert fallback_legal["expiry_date"] is None

    # 2) When OPENROUTER_API_KEY is set, Stage 3 fills remaining empty/incomplete fields.
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "or-live-key")
    monkeypatch.setattr(settings, "OPENROUTER_MODEL", "openrouter/free")

    def fake_openrouter(ocr_text, existing_fields=None, api_key=None, model=None, base_url=None):
        assert api_key == "or-live-key"
        assert model == "openrouter/free"
        assert existing_fields["net_quantity"] == "Net quantity: 150 g"
        return ParsedLegalMetrologyFields(
            mrp="₹45.00",
            net_quantity="150 g",
            manufacture_date="04/2026",
            expiry_date="10/2026",
            batch_number="X99",
            manufacturer_name="Crunch Co Foods Pvt Ltd",
            manufacturer_address="MIDC Phase 2, Pune - 411026",
            consumer_care_details="1800-555-0199",
            country_of_origin="India",
            fssai_license_number="10012011000999",
        )

    monkeypatch.setattr(
        "app.services.engine_adapter.parse_ocr_text_with_openrouter",
        fake_openrouter,
    )
    ai_resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        data={"scan_id": scan_id, "barcode": "8909999000011"},
        files={"file": ("label2.png", _tiny_png(), "image/png")},
    )
    assert ai_resp.status_code == 200
    ai_legal = ai_resp.json()["legal_metrology"]
    assert ai_legal["net_quantity"] == "Net quantity: 150 g"  # Stage 1 OFF preserved
    assert ai_legal["country_of_origin"] == "India"
    assert ai_legal["manufacture_date"] == "04/2026"
    assert ai_legal["expiry_date"] == "10/2026"
    assert ai_legal["batch_number"] == "X99"
    assert ai_legal["manufacturer_address"] == "MIDC Phase 2, Pune - 411026"
    assert ai_legal["fssai_license_number"] == "10012011000999"
    assert ai_legal["compliant"] is True
    assert ai_legal["missing_fields"] == []
    assert any(
        check["field"] == "manufacture_date" and check["source"] == "ocr_ai"
        for check in ai_legal["clause_checks"]
    )
    persisted = client.get(f"/api/v1/results/{scan_id}", headers=headers)
    assert persisted.status_code == 200
    assert persisted.json()["legal_metrology"] == ai_legal


def test_scan_upload_returns_422_when_ocr_text_is_empty(
    client, monkeypatch, tmp_path
):
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.api.routes.scan.extract_text_from_image",
        lambda image_bytes: None,
    )
    headers = _register_and_login(client)

    resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("blank.png", _tiny_png(), "image/png")},
    )
    assert resp.status_code == 422
    assert resp.json()["detail"] == "Could not read text from image — try closer lighting"


def test_scan_upload_falls_back_to_barcode_when_scan_id_omitted(
    client, monkeypatch, tmp_path
):
    async def fake_fetch_product(barcode, category):
        return {
            "product_name": "Fallback Cookie",
            "brands": "Cookie Co",
            "ingredients_text": "wheat flour, sugar",
            "nutriments": {"energy-kcal_100g": 420},
        }

    monkeypatch.setattr("app.services.product_service.fetch_product", fake_fetch_product)
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    headers = _register_and_login(client)

    analyzed = client.post(
        "/api/v1/analyze/",
        json={"barcode": "8901111222233", "category": "food"},
        headers=headers,
    )
    assert analyzed.status_code == 200
    scan_id = analyzed.json()["scan_id"]

    monkeypatch.setattr(
        "app.api.routes.scan.extract_text_from_image",
        lambda image_bytes: "MRP Rs. 60.00 (Incl. of all taxes)\nNet Wt 120 g\nB.NO C42",
    )
    uploaded = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        data={"barcode": "8901111222233"},
        files={"file": ("back.png", _tiny_png(), "image/png")},
    )
    assert uploaded.status_code == 200
    body = uploaded.json()
    assert body["scan_id"] == scan_id
    assert body["legal_metrology"]["mrp"] == "MRP Rs. 60.00"
    assert body["legal_metrology"]["batch_number"] == "C42"


def test_scan_upload_falls_back_cleanly_when_openrouter_times_out(
    client, monkeypatch, tmp_path
):
    import asyncio

    async def hanging_async_parser(*args, **kwargs):
        await asyncio.sleep(5)
        return None

    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr("app.api.routes.scan._AI_WAIT_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(
        "app.api.routes.scan.parse_ocr_text_with_openrouter_async",
        hanging_async_parser,
    )
    monkeypatch.setattr(
        "app.api.routes.scan.extract_text_from_image",
        lambda _: "Ingredients: Sugar, Salt\nMRP Rs. 50.00\nNet Wt 100 g",
    )
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "or-live-key")
    headers = _register_and_login(client)

    resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("timeout.png", _tiny_png(), "image/png")},
    )
    assert resp.status_code == 200, resp.text
    legal = resp.json()["legal_metrology"]
    assert legal["mrp"] == "MRP Rs. 50.00"
    assert legal["net_quantity"] == "Net Wt 100 g"


def test_extract_label_with_openrouter_vision_encodes_and_parses(monkeypatch):
    import asyncio
    from io import BytesIO
    from PIL import Image
    from safescan_engines.legal_metrology.ai_parser import (
        VisionLabelExtraction,
        extract_label_with_openrouter_vision_async,
    )

    get_vision_cache().clear()
    img = Image.new("RGB", (2000, 1000), "white")
    buf = BytesIO()
    img.save(buf, format="PNG")
    raw_bytes = buf.getvalue()

    captured_calls = []

    class FakeResp:
        def __init__(self, payload: dict):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(self._payload)}}]}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            self.timeout = kwargs.get("timeout")

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, json=None):
            captured_calls.append({"url": url, "headers": headers, "body": json, "timeout": self.timeout})
            if len(captured_calls) == 1:
                return FakeResp(
                    {
                        "front_panel": "NutriBite Roasted Masala Oats",
                        "ingredients": "Ingredients: Oats, Edible Salt, Spices. Allergens: Gluten",
                        "nutrition_facts": "Per 100g: Energy 380 kcal, Protein 11.5 g",
                        "legal_block": (
                            "MRP Rs 85.00 Net Wt 200 g MFD 10/2026 EXP 09/2027 "
                            "Batch NB42 Mfd by NutriBite Foods Pvt Ltd Whitefield Bengaluru 560066 "
                            "Customer Care 1800-222-3333 Country of Origin: India FSSAI 10012011000555"
                        ),
                        "barcode_area": None,
                        "other": None,
                        "image_quality_ok": True,
                        "unusable_reasons": [],
                        "quality_notes": None,
                    }
                )
            return FakeResp(
                {
                    "product_name": {"value": "Roasted Masala Oats", "confidence": "high", "region": "front_panel"},
                    "brand": {"value": "NutriBite", "confidence": "high", "region": "front_panel"},
                    "category": {"value": "food", "confidence": "high", "region": "front_panel"},
                    "mrp": {"value": "₹85.00", "confidence": "high", "region": "legal_block"},
                    "net_quantity": {"value": "200 g", "confidence": "high", "region": "legal_block"},
                    "manufacture_date": {"value": "10/2026", "confidence": "high", "region": "legal_block"},
                    "expiry_date": {"value": "09/2027", "confidence": "high", "region": "legal_block"},
                    "batch_number": {"value": "NB42", "confidence": "high", "region": "legal_block"},
                    "manufacturer_name": {"value": "NutriBite Foods Pvt Ltd", "confidence": "high", "region": "legal_block"},
                    "manufacturer_address": {"value": "Whitefield, Bengaluru 560066", "confidence": "high", "region": "legal_block"},
                    "consumer_care_details": {"value": "1800-222-3333", "confidence": "high", "region": "legal_block"},
                    "country_of_origin": {"value": "India", "confidence": "high", "region": "legal_block"},
                    "fssai_license_number": {"value": "10012011000555", "confidence": "high", "region": "legal_block"},
                    "ingredients": {"value": ["Oats", "Edible Salt", "Spices"], "confidence": "high", "region": "ingredients"},
                    "allergens": {"value": ["Gluten"], "confidence": "high", "region": "ingredients"},
                    "nutrition_per_100g": {"value": {"energy_kcal": 380, "protein_g": 11.5}, "confidence": "high", "region": "nutrition_facts"},
                }
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    outcome = asyncio.run(
        extract_label_with_openrouter_vision_async(
            raw_bytes,
            api_key="sk-or-v1-test",
            model="google/gemma-4-26b-a4b-it:free",
            fallback_model="google/gemma-4-31b-it:free",
            primary_timeout=18.0,
            fallback_timeout=15.0,
            use_cache=False,
        )
    )
    assert outcome.model_used == "google/gemma-4-26b-a4b-it:free"
    assert outcome.retried_fallback_model is False
    assert isinstance(outcome.extraction, VisionLabelExtraction)
    assert len(captured_calls) == 2
    assert captured_calls[0]["timeout"] == 18.0
    assert captured_calls[0]["headers"]["X-Title"] == "SafeScan"
    assert captured_calls[0]["body"]["provider"] == {"require_parameters": True}
    # 2000x1000 image emits full image + 2 overlapping tiles
    user_content = captured_calls[0]["body"]["messages"][1]["content"]
    image_items = [item for item in user_content if item["type"] == "image_url"]
    assert len(image_items) == 3
    assert all(item["image_url"]["url"].startswith("data:image/jpeg;base64,") for item in image_items)
    assert outcome.extraction.product_name == "Roasted Masala Oats"
    assert outcome.extraction.ingredients == ["Oats", "Edible Salt", "Spices"]
    assert outcome.extraction.nutrition_facts["energy_kcal"] == 380.0


def test_extract_label_with_openrouter_vision_retries_on_429(monkeypatch):
    import asyncio
    from io import BytesIO
    from PIL import Image
    from safescan_engines.legal_metrology.ai_parser import (
        extract_label_with_openrouter_vision_async,
    )

    get_vision_cache().clear()
    img = Image.new("RGB", (600, 400), "white")
    buf = BytesIO()
    img.save(buf, format="JPEG")

    calls = []
    sleeps = []

    async def fake_sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            self.timeout = kwargs.get("timeout")

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, json=None):
            calls.append((json["model"], self.timeout))
            if json["model"] == "google/gemma-4-26b-a4b-it:free":
                req = httpx.Request("POST", url)
                resp = httpx.Response(429, request=req)
                raise httpx.HTTPStatusError("rate limited", request=req, response=resp)

            payload = (
                {
                    "legal_block": "MRP Rs 40.00 Net Wt 100 g",
                    "image_quality_ok": True,
                }
                if len(calls) == 4
                else {
                    "mrp": {"value": "₹40.00", "confidence": "high", "region": "legal_block"},
                    "net_quantity": {"value": "100 g", "confidence": "high", "region": "legal_block"},
                }
            )

            class OkResp:
                def raise_for_status(self):
                    return None

                def json(self):
                    return {"choices": [{"message": {"content": __import__("json").dumps(payload)}}]}

            return OkResp()

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    outcome = asyncio.run(
        extract_label_with_openrouter_vision_async(
            buf.getvalue(),
            api_key="sk-or-v1-test",
            model="google/gemma-4-26b-a4b-it:free",
            fallback_model="google/gemma-4-31b-it:free",
            primary_timeout=18.0,
            fallback_timeout=15.0,
            max_retries=2,
            backoff_base_seconds=0.5,
            use_cache=False,
        )
    )
    assert calls == [
        ("google/gemma-4-26b-a4b-it:free", 18.0),
        ("google/gemma-4-26b-a4b-it:free", 18.0),
        ("google/gemma-4-26b-a4b-it:free", 18.0),
        ("google/gemma-4-31b-it:free", 15.0),
        ("google/gemma-4-31b-it:free", 15.0),
    ]
    assert sleeps == [0.5, 1.0]
    assert outcome.retried_fallback_model is True
    assert outcome.model_used == "google/gemma-4-31b-it:free"
    assert outcome.extraction is not None
    assert outcome.extraction.mrp == "₹40.00"


def test_scan_upload_uses_vision_direct_and_falls_back_to_tesseract(
    client, monkeypatch, tmp_path
):
    from io import BytesIO
    from PIL import Image
    import pytesseract
    from safescan_engines.legal_metrology.ai_parser import (
        VisionExtractionOutcome,
        VisionLabelExtraction,
    )

    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-or-v1-live")

    img = Image.new("RGB", (600, 400), "white")
    buf = BytesIO()
    img.save(buf, format="JPEG")
    img_bytes = buf.getvalue()

    headers = _register_and_login(client)

    # 1) Vision succeeds -> populates Legal Metrology + ingredients + identity without Tesseract
    async def fake_vision_ok(*args, **kwargs):
        return VisionExtractionOutcome(
            extraction=VisionLabelExtraction(
                product_name="Classic Salted Peanuts",
                brand="CrunchBrand",
                category="food",
                mrp="₹50.00",
                net_quantity="150 g",
                manufacture_date="05/2026",
                expiry_date="11/2026",
                batch_number="PB09",
                manufacturer_name="CrunchBrand Foods",
                manufacturer_address="Pune 411001",
                consumer_care_details="1800-111-2222",
                country_of_origin="India",
                fssai_license_number="10012011000888",
                ingredients=["Peanuts", "Edible Salt"],
                allergens=["Peanuts"],
                nutrition_facts={"energy_kcal": 580.0},
                raw_ocr_text="Classic Salted Peanuts\nIngredients: Peanuts, Edible Salt\nMRP Rs 50.00",
            ),
            model_used="google/gemma-4-26b-a4b-it:free",
            retried_fallback_model=False,
        )

    monkeypatch.setattr(
        "app.api.routes.scan.extract_label_with_openrouter_vision_async",
        fake_vision_ok,
    )
    resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("vision.jpg", img_bytes, "image/jpeg")},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["name"] == "Classic Salted Peanuts"
    assert body["brand"] == "CrunchBrand"
    assert body["category"] == "food"
    assert body["ingredients_list"] == ["Peanuts", "Edible Salt"]
    assert body["nutrition_facts"]["energy_kcal"] == 580.0
    assert body["legal_metrology"]["mrp"] == "MRP Rs 50.00"
    assert body["legal_metrology"]["net_quantity"] == "150 g"
    assert body["legal_metrology"]["fssai_license_number"] == "10012011000888"

    # 2) Vision fails -> falls back to local Tesseract + regex cleanly
    async def fake_vision_fail(*args, **kwargs):
        return VisionExtractionOutcome(
            extraction=None,
            model_used=None,
            retried_fallback_model=True,
            error="http_503",
        )

    monkeypatch.setattr(
        "app.api.routes.scan.extract_label_with_openrouter_vision_async",
        fake_vision_fail,
    )
    empty_dict = {
        "text": [], "conf": [], "block_num": [], "par_num": [], "line_num": [],
        "left": [], "top": [], "width": [], "height": [],
    }
    monkeypatch.setattr(
        pytesseract,
        "image_to_string",
        lambda *args, **kwargs: "Ingredients: Corn, Salt\nMRP Rs. 30.00\nNet Wt 80 g",
    )
    monkeypatch.setattr(pytesseract, "image_to_data", lambda *args, **kwargs: empty_dict)

    fallback_resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("fallback.jpg", img_bytes, "image/jpeg")},
    )
    assert fallback_resp.status_code == 200, fallback_resp.text
    fb = fallback_resp.json()
    assert fb["ingredients_list"] == ["Corn", "Salt"]
    assert fb["legal_metrology"]["mrp"] == "MRP Rs. 30.00"


def test_mrp_compliant_nutrition_table_and_merged_verified_card(
    client, monkeypatch, tmp_path
):
    from io import BytesIO
    from PIL import Image
    from safescan_engines.legal_metrology.ai_parser import (
        VisionExtractionOutcome,
        VisionLabelExtraction,
    )

    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-or-v1-live")

    img = Image.new("RGB", (400, 300), "white")
    buf = BytesIO()
    img.save(buf, format="JPEG")
    img_bytes = buf.getvalue()

    headers = _register_and_login(client)

    # 1) Direct label scan (no barcode): MRP: ₹330.00 (no tax words) + nutrition table
    async def fake_direct_label(*args, **kwargs):
        return VisionExtractionOutcome(
            extraction=VisionLabelExtraction(
                product_name="Protein Granola",
                brand="GrainCraft",
                category="food",
                mrp=None,
                mrp_value=330.0,
                mrp_raw="MRP: ₹330.00",
                net_quantity="400 g",
                manufacture_date="10/2026",
                expiry_date="09/2027",
                manufacturer_name="GrainCraft Foods Pvt Ltd",
                manufacturer_address="Bengaluru 560064",
                ingredients=["Rolled Oats", "Almonds"],
                nutrition_facts={
                    "energy_kcal": 410.0,
                    "protein_g": 14.0,
                    "carbohydrates_g": 58.0,
                    "sugars_g": 12.0,
                    "total_fat_g": 11.0,
                    "saturated_fat_g": 2.0,
                    "sodium_mg": 120.0,
                    "fiber_g": 8.0,
                    "fvl_percent": 0.0,
                },
                raw_ocr_text="Protein Granola\nMRP: ₹330.00\nNet Wt 400 g",
            ),
            model_used="google/gemma-4-26b-a4b-it:free",
        )

    monkeypatch.setattr(
        "app.api.routes.scan.extract_label_with_openrouter_vision_async",
        fake_direct_label,
    )
    direct = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("direct.jpg", img_bytes, "image/jpeg")},
    )
    assert direct.status_code == 200, direct.text
    direct_body = direct.json()
    assert direct_body["nutri_score"] is not None
    assert direct_body["score"] is not None
    assert direct_body["nutrition_facts"]["fat_g"] == 11.0
    assert direct_body["nutrition_facts"]["protein_g"] == 14.0
    assert direct_body["legal_metrology"]["mrp"] == "MRP: ₹330.00"
    assert direct_body["legal_metrology"]["field_statuses"]["MRP"] == "compliant"
    assert any("Verified label declarations:" in p for p in direct_body["positive_points"])

    # 2) Barcode scan -> back-label verification merges legal fields and preserves OFF nutrition
    async def fake_fetch_product(barcode, category):
        return {
            "product_name": "Crunch Granola",
            "brands": "CrunchBrand",
            "ingredients_text": "oats, honey",
            "nutriments": {
                "energy-kcal_100g": 450,
                "sugars_100g": 8,
                "saturated-fat_100g": 1.5,
                "sodium_100g": 0.1,
                "fiber_100g": 9,
                "proteins_100g": 15,
                "fruits-vegetables-nuts_100g": 50,
            },
        }

    monkeypatch.setattr("app.services.product_service.fetch_product", fake_fetch_product)
    analyzed = client.post(
        "/api/v1/analyze/",
        json={"barcode": "8908888777766", "category": "food"},
        headers=headers,
    )
    assert analyzed.status_code == 200
    scan_id = analyzed.json()["scan_id"]
    off_energy = analyzed.json()["nutrition_facts"]["energy_kcal"]
    off_grade = analyzed.json()["nutri_score"]

    async def fake_back_label(*args, **kwargs):
        return VisionExtractionOutcome(
            extraction=VisionLabelExtraction(
                mrp="MRP: ₹330.00",
                net_quantity="400 g",
                manufacture_date="10/2026",
                expiry_date="09/2027",
                batch_number="G99",
                manufacturer_name="CrunchBrand Foods Pvt Ltd",
                manufacturer_address="Plot 5, Bengaluru 560064",
                consumer_care_details="1800-555-0100",
                country_of_origin="India",
                fssai_license_number="10012011000888",
                nutrition_facts={"energy_kcal": 999.0},
                raw_ocr_text="MRP: ₹330.00\nNet Wt 400 g\nMFD 10/2026\nEXP 09/2027",
            ),
            model_used="google/gemma-4-26b-a4b-it:free",
        )

    monkeypatch.setattr(
        "app.api.routes.scan.extract_label_with_openrouter_vision_async",
        fake_back_label,
    )
    verified = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        data={"scan_id": scan_id, "barcode": "8908888777766"},
        files={"file": ("back.jpg", img_bytes, "image/jpeg")},
    )
    assert verified.status_code == 200, verified.text
    vb = verified.json()
    assert vb["name"] == "Crunch Granola"
    assert vb["nutrition_facts"]["energy_kcal"] == off_energy  # OFF nutrition preserved
    assert vb["nutri_score"] == off_grade
    assert vb["legal_metrology"]["field_statuses"]["MRP"] == "compliant"
    assert vb["legal_metrology"]["compliant"] is True
    assert vb["legal_metrology"]["missing_fields"] == []
    assert not any(n.startswith("Missing label fields:") for n in vb["negative_points"])
    assert any("All mandatory label fields present" in p for p in vb["positive_points"])


def test_multi_panel_merge_and_strict_ingredient_mrp_separation(
    client, monkeypatch, tmp_path
):
    from io import BytesIO
    from PIL import Image
    from safescan_engines.legal_metrology.ai_parser import (
        VisionExtractionOutcome,
        VisionLabelExtraction,
    )

    # Guard rejects MRP / date / batch / FSSAI tokens even if Vision outputs them.
    guarded = VisionLabelExtraction(
        ingredients=[
            "Rolled Oats",
            "MRP: ₹330.00",
            "Mfg: 31.08.2026",
            "Batch No: B12",
            "Net Wt: 400 g",
            "10012011000888",
            "Honey",
        ]
    )
    assert guarded.ingredients == ["Rolled Oats", "Honey"]

    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-or-v1-live")

    def _make_img(color: str) -> bytes:
        img = Image.new("RGB", (300, 200), color)
        b = BytesIO()
        img.save(b, format="JPEG")
        return b.getvalue()

    p1 = _make_img("white")
    p2 = _make_img("ivory")
    p3 = _make_img("linen")

    # Map each distinct panel image bytes to a different panel extraction.
    async def fake_panel_vision(raw_bytes, *args, **kwargs):
        if raw_bytes == p1:
            return VisionExtractionOutcome(
                extraction=VisionLabelExtraction(
                    product_name="Honey Oat Granola",
                    brand="GrainCraft",
                    category="food",
                    ingredients=["Rolled Oats", "Honey", "Almonds"],
                    raw_ocr_text="Ingredients: Rolled Oats, Honey, Almonds",
                ),
                model_used="google/gemma-4-26b-a4b-it:free",
            )
        if raw_bytes == p2:
            return VisionExtractionOutcome(
                extraction=VisionLabelExtraction(
                    category="food",
                    nutrition_facts={
                        "energy_kcal": 410.0,
                        "protein_g": 12.0,
                        "carbohydrates_g": 62.0,
                        "sugars_g": 14.0,
                        "total_fat_g": 9.5,
                        "saturated_fat_g": 1.8,
                        "sodium_mg": 95.0,
                        "fiber_g": 7.5,
                        "fvl_percent": 0.0,
                    },
                    raw_ocr_text="Nutritional Information per 100g: Energy 410 kcal",
                ),
                model_used="google/gemma-4-26b-a4b-it:free",
            )
        return VisionExtractionOutcome(
            extraction=VisionLabelExtraction(
                mrp="MRP: ₹330.00",
                net_quantity="400 g",
                manufacture_date="31.08.2026",
                expiry_date="30.08.2027",
                batch_number="GC08",
                manufacturer_name="GrainCraft Foods Pvt Ltd",
                manufacturer_address="Bengaluru 560064",
                consumer_care_details="1800-111-2222",
                country_of_origin="India",
                fssai_license_number="10012011000888",
                ingredients=["MRP: ₹330.00", "Mfg: 31.08.2026"],  # must be stripped!
                raw_ocr_text="MRP: ₹330.00\nMfg: 31.08.2026\nExp: 30.08.2027\nNet Wt: 400 g",
            ),
            model_used="google/gemma-4-26b-a4b-it:free",
        )

    monkeypatch.setattr(
        "app.api.routes.scan.extract_label_with_openrouter_vision_async",
        fake_panel_vision,
    )
    headers = _register_and_login(client)

    multi_resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files=[
            ("files", ("panel1.jpg", p1, "image/jpeg")),
            ("files", ("panel2.jpg", p2, "image/jpeg")),
            ("files", ("panel3.jpg", p3, "image/jpeg")),
        ],
    )
    assert multi_resp.status_code == 200, multi_resp.text
    mb = multi_resp.json()
    assert mb["name"] == "Honey Oat Granola"
    assert mb["ingredients_list"] == ["Rolled Oats", "Honey", "Almonds"]
    assert mb["nutrition_facts"]["fat_g"] == 9.5
    assert mb["nutri_score"] is not None
    assert mb["legal_metrology"]["mrp"] == "MRP: ₹330.00"
    assert mb["legal_metrology"]["net_quantity"] == "Net Wt: 400 g"
    assert mb["legal_metrology"]["manufacture_date"] == "31.08.2026"
    assert mb["legal_metrology"]["expiry_date"] == "30.08.2027"
    assert mb["legal_metrology"]["fssai_license_number"] == "10012011000888"
    assert mb["legal_metrology"]["field_statuses"]["MRP"] == "compliant"
    assert mb["legal_metrology"]["overall_status"] == "compliant"
    assert any(
        "Legal Metrology compliant" in p or "Verified label declarations:" in p
        for p in mb["positive_points"]
    )

    # Single MRP/Mfg-only panel without "Ingredients:" header yields [] ingredients.
    only_mrp_resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("mrp_only.jpg", p3, "image/jpeg")},
    )
    assert only_mrp_resp.status_code == 200, only_mrp_resp.text
    ob = only_mrp_resp.json()
    assert ob["ingredients_list"] == []
    assert ob["legal_metrology"]["mrp"] == "MRP: ₹330.00"


def test_merged_summary_clears_stale_text_and_deduplicates_preference_alerts(
    client, monkeypatch, tmp_path
):
    from io import BytesIO
    from PIL import Image
    from safescan_engines.legal_metrology.ai_parser import (
        VisionExtractionOutcome,
        VisionLabelExtraction,
    )

    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-or-v1-live")

    async def fake_fetch_product(barcode, category):
        return {
            "product_name": "Crunchy Dark Chocolate Peanut Butter",
            "brands": "Pintola",
            "nutriscore_grade": "c",
            "ingredients_text": "Roasted Peanuts, Dark Chocolate Compound (Sugar, Vegetable Palm Oil)",
            "nutriments": {"energy-kcal_100g": 620},
        }

    monkeypatch.setattr("app.services.product_service.fetch_product", fake_fetch_product)
    headers = _register_and_login(client)
    assert client.put(
        "/api/v1/user/profile",
        headers=headers,
        json={"ingredient_preferences": ["palm oil"]},
    ).status_code == 200

    analyzed = client.post(
        "/api/v1/analyze/",
        json={"barcode": "8909998887771", "category": "food"},
        headers=headers,
    )
    assert analyzed.status_code == 200
    scan_id = analyzed.json()["scan_id"]

    img = Image.new("RGB", (300, 200), "white")
    buf = BytesIO()
    img.save(buf, format="JPEG")

    async def fake_vision(*args, **kwargs):
        return VisionExtractionOutcome(
            extraction=VisionLabelExtraction(
                product_name="Crunchy Dark Chocolate Peanut Butter",
                category="food",
                mrp="MRP: ₹330.00",
                net_quantity="400 g",
                manufacture_date="31.08.2026",
                expiry_date="30.08.2027",
                batch_number="PB10",
                manufacturer_name="Das Foodtech Pvt Ltd",
                manufacturer_address="Mehsana 384002",
                consumer_care_details="1800-111-2222",
                country_of_origin="India",
                fssai_license_number="10012021000123",
                ingredients=[
                    "Roasted Peanuts",
                    "Dark Chocolate Compound 20% (Sugar, Vegetable Palm Oil, Cocoa Solids)",
                ],
                raw_ocr_text=(
                    "Ingredients: Roasted Peanuts, Dark Chocolate Compound 20% "
                    "(Sugar, Vegetable Palm Oil, Cocoa Solids)\n"
                    "MRP: ₹330.00\nNet Wt 400 g\nMFD 31.08.2026\nEXP 30.08.2027"
                ),
            ),
            model_used="google/gemma-4-26b-a4b-it:free",
        )

    monkeypatch.setattr(
        "app.api.routes.scan.extract_label_with_openrouter_vision_async",
        fake_vision,
    )
    uploaded = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        data={"scan_id": scan_id, "barcode": "8909998887771"},
        files={"files": ("panel.jpg", buf.getvalue(), "image/jpeg")},
    )
    assert uploaded.status_code == 200, uploaded.text
    body = uploaded.json()
    assert body["nutri_score"] == "C"
    assert "Insufficient nutrition/ingredient data" not in body["summary"]
    assert "Partial label read" not in body["summary"]
    assert "Legal Metrology: Compliant across all verified mandatory declarations." in body["summary"]
    assert not any("Nutri-Score unavailable" in n for n in body["negative_points"])

    palm_alerts = [
        n for n in body["negative_points"] if "palm oil" in n.casefold()
    ]
    assert len(palm_alerts) == 1
    compound_entries = [
        item for item in body["ingredients_list"] if "compound" in item.casefold()
    ]
    assert compound_entries == [
        "Dark Chocolate Compound 20% (Sugar, Vegetable Palm Oil, Cocoa Solids)"
    ]
