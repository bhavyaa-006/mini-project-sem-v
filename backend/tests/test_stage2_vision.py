"""Stage 2 mocked tests for two-pass Vision extraction, repair, backoff, caching, retake, merge, and upload guardrails."""

import asyncio
from io import BytesIO
import json
import uuid

import httpx
from PIL import Image
import pytest

from safescan_engines.legal_metrology.ai_parser import (
    ParsedLegalMetrologyFields,
    ScanCallBudget,
    extract_label_with_openrouter_vision_async,
    get_vision_cache,
    merge_product_extractions,
)
from safescan_engines.legal_metrology import prompts as prompts_module
from safescan_engines.legal_metrology.validators import (
    is_valid_gs1_checksum,
    normalize_nutrition_dict,
    validate_extraction,
)
from safescan_engines.schemas import ExtractedField, ProductExtractionResult
from app.core.config import settings
from app.core.rate_limit import scan_user_limiter
from app.models import Result, Scan
from tests.conftest import TestingSession


def _make_jpeg_bytes(width: int = 400, height: int = 300, color: str = "white") -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="JPEG")
    return buf.getvalue()


def _register_and_login(client, prefix: str = "s2") -> tuple[str, dict[str, str]]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"
    pw = "Password123!"
    reg = client.post("/api/v1/auth/register", json={"name": "Stage2 Tester", "email": email, "password": pw})
    assert reg.status_code == 201
    login = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200
    return email, {"Authorization": f"Bearer {login.json()['access_token']}"}


def _fake_resp(content: str):
    class Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": content}}]}

    return Resp()


def test_invalid_json_then_repair_retry_succeeds(monkeypatch):
    get_vision_cache().clear()
    raw_bytes = _make_jpeg_bytes(500, 400)
    calls = []

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            calls.append(json)
            if len(calls) == 1:
                # Primary returns broken JSON missing closing brace
                return _fake_resp('{"product_name": "Crunch Oats", "image_quality_ok": true')
            # Repair retry fixes JSON in single-call schema
            return _fake_resp(
                '{"image_quality_ok": true, "product_type": "food", '
                '"product_name": "Crunch Oats", '
                '"ingredients": ["Rolled Oats", "Salt"], '
                '"food_compliance": {"mrp": "MRP Rs 120.00", "net_quantity": "250 gms"}}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    outcome = asyncio.run(
        extract_label_with_openrouter_vision_async(
            raw_bytes,
            api_key="AIza-test",
            model="gemini-2.5-flash",
            fallback_model="gemini-2.0-flash",
            use_cache=False,
        )
    )
    assert len(calls) == 2
    assert outcome.retried_fallback_model is False
    assert outcome.structured_extraction is not None
    assert outcome.structured_extraction.product_name.value == "Crunch Oats"
    assert outcome.structured_extraction.net_quantity.value == "250 g"  # normalized from 250 gms


def test_kannada_english_front_panel_extracts_identity_fields(monkeypatch):
    """A readable front panel yields identity even when back-panel fields are absent."""
    get_vision_cache().clear()
    raw_bytes = _make_jpeg_bytes()
    calls = []
    from safescan_engines.ocr import preprocess
    monkeypatch.setattr(preprocess, "prepare_gemini_vision_image", lambda _image, **kw: "data:image/jpeg;base64,mocked")

    async def _run_inline(func, *args, **kwargs):
        return func(*args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", _run_inline)

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            calls.append(json)
            return _fake_resp(
                '{"image_quality_ok": true, "product_type": "food", '
                '"brand": "Nandini Shubham", '
                '"product_name": "Pasteurised Standardised Milk", '
                '"sub_category": "milk", "variant": "Standardised", '
                '"net_quantity": "500 ml"}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    outcome = asyncio.run(
        extract_label_with_openrouter_vision_async(
            raw_bytes,
            api_key="AIza-test",
            model="gemini-2.5-flash",
            fallback_model=None,
            use_cache=False,
        )
    )
    extracted = outcome.structured_extraction
    assert extracted is not None
    assert extracted.brand.value == "Nandini Shubham"
    assert extracted.product_name.value == "Pasteurised Standardised Milk"
    assert extracted.variant.value == "Standardised"
    assert extracted.category.value == "food"
    assert "Kannada" in prompts_module.GEMINI_VISION_LABEL_SYSTEM_PROMPT


def test_429_immediately_fails_over_without_retry_to_gemini_fallback(monkeypatch):
    get_vision_cache().clear()
    raw_bytes = _make_jpeg_bytes(400, 300)
    sleeps = []
    attempts: list[str] = []

    async def fake_sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            attempts.append(json["model"])
            if json["model"] == "gemini-2.5-flash":
                req = httpx.Request("POST", url)
                raise httpx.HTTPStatusError("429", request=req, response=httpx.Response(429, request=req))
            return _fake_resp(
                '{"image_quality_ok": true, "product_type": "food", '
                '"food_compliance": {"mrp": "₹50.00", "net_quantity": "100 g"}}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    outcome = asyncio.run(
        extract_label_with_openrouter_vision_async(
            raw_bytes,
            api_key="AIza-test",
            model="gemini-2.5-flash",
            fallback_model="gemini-2.0-flash",
            max_retries=2,
            backoff_base_seconds=0.5,
            use_cache=False,
        )
    )
    assert attempts == ["gemini-2.5-flash", "gemini-2.0-flash"]
    assert sleeps == []
    assert outcome.model_used == "gemini-2.0-flash"
    assert outcome.retried_fallback_model is True
    assert outcome.structured_extraction.mrp.value == "₹50.00"


def test_timeout_falls_through_to_fallback_model(monkeypatch):
    get_vision_cache().clear()
    raw_bytes = _make_jpeg_bytes(400, 300)
    models_called = []

    async def no_sleep(_):
        return None

    monkeypatch.setattr(asyncio, "sleep", no_sleep)

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            models_called.append(json["model"])
            if json["model"] == "gemini-2.5-flash":
                raise httpx.ReadTimeout("timed out")
            return _fake_resp(
                '{"image_quality_ok": true, "product_type": "cosmetics", '
                '"product_name": "Herbal Soap"}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    outcome = asyncio.run(
        extract_label_with_openrouter_vision_async(
            raw_bytes,
            api_key="AIza-test",
            model="gemini-2.5-flash",
            fallback_model="gemini-2.0-flash",
            max_retries=1,
            use_cache=False,
        )
    )
    assert models_called == [
        "gemini-2.5-flash",
        "gemini-2.0-flash",
    ]
    assert outcome.retried_fallback_model is True
    assert outcome.model_used == "gemini-2.0-flash"
    assert outcome.structured_extraction.product_name.value == "Herbal Soap"


def test_both_models_failing_and_empty_extraction(monkeypatch):
    get_vision_cache().clear()
    raw_bytes = _make_jpeg_bytes(400, 300)

    async def no_sleep(_):
        return None

    monkeypatch.setattr(asyncio, "sleep", no_sleep)

    class FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            req = httpx.Request("POST", url)
            raise httpx.HTTPStatusError("503", request=req, response=httpx.Response(503, request=req))

    monkeypatch.setattr(httpx, "AsyncClient", FailingClient)
    fail_outcome = asyncio.run(
        extract_label_with_openrouter_vision_async(
            raw_bytes,
            api_key="sk-or-test",
            model="google/gemma-4-26b-a4b-it:free",
            fallback_model="google/gemma-4-31b-it:free",
            max_retries=0,
            use_cache=False,
        )
    )
    assert fail_outcome.extraction is None
    assert fail_outcome.retried_fallback_model is True
    assert fail_outcome.error == "http_503"

    class EmptyClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            return _fake_resp('{"image_quality_ok": true}')

    monkeypatch.setattr(httpx, "AsyncClient", EmptyClient)
    empty_outcome = asyncio.run(
        extract_label_with_openrouter_vision_async(
            raw_bytes,
            api_key="sk-or-test",
            model="google/gemma-4-26b-a4b-it:free",
            fallback_model="google/gemma-4-31b-it:free",
            max_retries=0,
            use_cache=False,
        )
    )
    assert empty_outcome.extraction is None
    assert empty_outcome.error == "empty_extraction"


def test_retake_photo_returns_422_without_db_or_disk_artifacts(client, monkeypatch, tmp_path):
    get_vision_cache().clear()
    scan_user_limiter.reset()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "AIza-test")
    _, headers = _register_and_login(client, "retake")

    class BlurryClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            return _fake_resp(
                '{"image_quality_ok": false, "unusable_reasons": ["blurry", "too_dark"], '
                '"quality_notes": "Image is too blurry and dark to read any label text."}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", BlurryClient)

    with TestingSession() as db:
        before_scans = db.query(Scan).count()
        before_results = db.query(Result).count()

    resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("blurry.jpg", _make_jpeg_bytes(400, 300), "image/jpeg")},
    )
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == "retake_photo"
    assert body["status"] == "retake_photo"
    assert body["reason"] == "blurry"
    assert body["reasons"] == ["blurry", "too_dark"]
    assert "detail" in body and body["detail"]
    assert "guidance" in body and body["guidance"]

    # Must not create Scan/Result rows or leave uploaded image files behind
    with TestingSession() as db:
        assert db.query(Scan).count() == before_scans
        assert db.query(Result).count() == before_results
    assert list(tmp_path.iterdir()) == []


def test_multi_image_merge_picks_clearest_and_flags_conflicts():
    p0 = ProductExtractionResult(
        product_name=ExtractedField(value="NutriOats", confidence="high", source="panel_0:front_panel", image_index=0, region="front_panel"),
        mrp=ExtractedField(value="₹180", confidence="low", source="panel_0:front_panel", image_index=0, region="front_panel"),
    )
    p1 = ProductExtractionResult(
        mrp=ExtractedField(value="MRP ₹190.00 (Incl. of all taxes)", confidence="high", source="panel_1:legal_block", image_index=1, region="legal_block"),
        net_quantity=ExtractedField(value="500 g", confidence="high", source="panel_1:legal_block", image_index=1, region="legal_block"),
    )
    merged = merge_product_extractions([p0, p1])
    assert merged is not None
    assert merged.product_name.value == "NutriOats"
    assert merged.mrp.value == "MRP ₹190.00 (Incl. of all taxes)"
    assert merged.mrp.source == "panel_1:legal_block"
    assert merged.net_quantity.value == "500 g"
    assert len(merged.conflicts) == 1
    assert merged.conflicts[0].field == "mrp"
    assert set(merged.conflicts[0].values) == {"₹180", "MRP ₹190.00 (Incl. of all taxes)"}


def test_cache_hit_by_image_hash_skips_second_llm_call(monkeypatch):
    get_vision_cache().clear()
    raw_bytes = _make_jpeg_bytes(400, 300, "ivory")
    post_count = {"n": 0}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            post_count["n"] += 1
            return _fake_resp(
                '{"image_quality_ok": true, "product_type": "food", '
                '"product_name": "Cached Oats", '
                '"food_compliance": {"mrp": "₹90.00"}}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    first = asyncio.run(
        extract_label_with_openrouter_vision_async(
            raw_bytes,
            api_key="AIza-test",
            model="gemini-2.5-flash",
            use_cache=True,
        )
    )
    second = asyncio.run(
        extract_label_with_openrouter_vision_async(
            raw_bytes,
            api_key="AIza-test",
            model="gemini-2.5-flash",
            use_cache=True,
        )
    )
    assert post_count["n"] == 1
    assert first.cache_hit is False
    assert second.cache_hit is True
    assert second.structured_extraction.product_name.value == "Cached Oats"


def test_bad_file_magic_and_oversize_rejected_before_disk_write(client, monkeypatch, tmp_path):
    scan_user_limiter.reset()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "SCAN_MAX_UPLOAD_BYTES", 1024)
    _, headers = _register_and_login(client, "badfile")

    # Wrong magic bytes
    bad_magic = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("evil.jpg", b"<html>not an image</html>", "image/jpeg")},
    )
    assert bad_magic.status_code == 422
    assert "unsupported" in bad_magic.json()["detail"].lower()
    assert list(tmp_path.iterdir()) == []

    # Oversize valid PNG
    oversize_bytes = _make_jpeg_bytes(800, 800)
    assert len(oversize_bytes) > 1024
    too_big = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("huge.jpg", oversize_bytes, "image/jpeg")},
    )
    assert too_big.status_code == 422
    assert "exceeds" in too_big.json()["detail"].lower()
    assert list(tmp_path.iterdir()) == []


def test_per_user_rate_limit_blocks_excess_uploads(client, monkeypatch, tmp_path):
    scan_user_limiter.reset()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "SCAN_USER_RATE_LIMIT_PER_MINUTE", 2)
    monkeypatch.setattr("app.api.routes.scan.extract_text_from_image", lambda _: "MRP Rs 20 Net Wt 50 g")

    _, headers_u1 = _register_and_login(client, "rl1")
    _, headers_u2 = _register_and_login(client, "rl2")
    img = _make_jpeg_bytes(100, 100)

    assert client.post("/api/v1/scan/upload", headers=headers_u1, files={"file": ("1.jpg", img, "image/jpeg")}).status_code == 200
    assert client.post("/api/v1/scan/upload", headers=headers_u1, files={"file": ("2.jpg", img, "image/jpeg")}).status_code == 200
    limited = client.post("/api/v1/scan/upload", headers=headers_u1, files={"file": ("3.jpg", img, "image/jpeg")})
    assert limited.status_code == 429
    assert limited.json()["code"] == "rate_limit_exceeded"

    # Second user still has independent quota
    assert client.post("/api/v1/scan/upload", headers=headers_u2, files={"file": ("1.jpg", img, "image/jpeg")}).status_code == 200


def test_deterministic_validators_and_barcode_enrichment(client, monkeypatch, tmp_path):
    scan_user_limiter.reset()
    assert is_valid_gs1_checksum("8909876543210") is True
    assert is_valid_gs1_checksum("8909876543211") is False

    validated = validate_extraction(
        ProductExtractionResult(
            net_quantity=ExtractedField(value="250 gms", confidence="high", source="panel_0:legal_block"),
            fssai_license_number=ExtractedField(value="12345", confidence="high", source="panel_0:legal_block"),
            mrp=ExtractedField(value="₹0.50/g", confidence="high", source="panel_0:legal_block"),
            barcode=ExtractedField(value="8909876543211", confidence="high", source="panel_0:barcode_area"),
        )
    )
    assert validated.net_quantity.value == "250 g"
    assert validated.fssai_license_number.confidence == "low"
    assert validated.mrp.value is None  # unit price rejected
    assert validated.barcode.value is None  # invalid GS1 checksum rejected

    # Photo scan reads valid EAN-13 -> queries OFF/OBF/OPF with web search disabled, label wins over DB
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "AIza-live")
    monkeypatch.setattr(settings, "SCAN_USER_RATE_LIMIT_PER_MINUTE", 10)

    from safescan_engines.legal_metrology.ai_parser import (
        VisionExtractionOutcome,
        product_extraction_to_vision_extraction,
    )

    structured = ProductExtractionResult(
        product_name=ExtractedField(value="Magic Masala Chips", confidence="high", source="panel_0:front_panel"),
        category=ExtractedField(value="food", confidence="high", source="panel_0:front_panel"),
        mrp=ExtractedField(value="MRP ₹20.00 (Incl. of all taxes)", confidence="high", source="panel_0:legal_block"),
        net_quantity=ExtractedField(value="50 g", confidence="high", source="panel_0:legal_block"),
        barcode=ExtractedField(value="8909876543210", confidence="high", source="panel_0:barcode_area"),
        field_sources={
            "product_name": "panel_0:front_panel",
            "mrp": "panel_0:legal_block",
            "net_quantity": "panel_0:legal_block",
            "barcode": "panel_0:barcode_area",
        },
        raw_ocr_text="Magic Masala Chips\nMRP ₹20.00 (Incl. of all taxes)\nNet Wt 50 g\n8909876543210",
    )

    async def fake_vision(*args, **kwargs):
        return VisionExtractionOutcome(
            extraction=product_extraction_to_vision_extraction(structured),
            structured_extraction=structured,
            model_used="google/gemma-4-26b-a4b-it:free",
        )

    web_calls = []

    async def fake_fetch_product(barcode, category):
        return {
            "product_name": "DB Name Should Not Override Label",
            "brands": "Lay's",
            "mrp": "₹99.00",  # DB MRP must NOT override label MRP ₹20.00
            "ingredients_text": "Potato, Edible Vegetable Oil, Salt",
            "nutriments": {"energy-kcal_100g": 535, "sugars_100g": 3, "saturated-fat_100g": 14, "sodium-mg_100g": 690, "proteins_100g": 6.7},
            "_safescan_source": "off",
        }

    async def forbid_web_lookup(*args, **kwargs):
        web_calls.append(args)
        return None

    monkeypatch.setattr("app.api.routes.scan.extract_label_with_openrouter_vision_async", fake_vision)
    monkeypatch.setattr("app.services.product_service.fetch_product", fake_fetch_product)
    monkeypatch.setattr("app.services.product_service.lookup_product_on_web_async", forbid_web_lookup)

    _, headers = _register_and_login(client, "enrich")
    resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("chips.jpg", _make_jpeg_bytes(400, 300), "image/jpeg")},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert web_calls == []  # Web search stayed OFF
    assert body["barcode"] == "8909876543210"
    assert body["brand"] == "Lay's"  # Filled gap from OFF
    assert "₹20" in body["legal_metrology"]["mrp"]  # Label priority preserved
    assert body["field_sources"]["mrp"] == "panel_0:legal_block"
    assert body["field_sources"]["brand"] == "off"

    # Barcode format validation on /products/{barcode} and /analyze/
    assert client.get("/api/v1/products/bad-code!").status_code == 422
    assert client.post("/api/v1/analyze/", headers=headers, json={"barcode": "123"}).status_code == 422


def test_tesseract_fallback_runs_async_ai_parser_within_budget(client, monkeypatch, tmp_path):
    scan_user_limiter.reset()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "AIza-test")
    monkeypatch.setattr(settings, "SCAN_USER_RATE_LIMIT_PER_MINUTE", 10)

    async def fake_vision_fail(*args, **kwargs):
        from safescan_engines.legal_metrology.ai_parser import VisionExtractionOutcome

        return VisionExtractionOutcome(extraction=None, model_used=None, error="http_503")

    import pytesseract

    monkeypatch.setattr("app.api.routes.scan.extract_label_with_openrouter_vision_async", fake_vision_fail)
    monkeypatch.setattr(pytesseract, "image_to_string", lambda *a, **k: "MRP Rs 45.00\nNet Wt 150 g")
    monkeypatch.setattr(
        pytesseract,
        "image_to_data",
        lambda *a, **k: {"text": [], "conf": [], "block_num": [], "par_num": [], "line_num": [], "left": [], "top": [], "width": [], "height": []},
    )

    async_ai_called = {"n": 0}

    async def fake_async_parser(*args, **kwargs):
        async_ai_called["n"] += 1
        return ParsedLegalMetrologyFields(mrp="₹45.00", net_quantity="150 g", batch_number="B77")

    monkeypatch.setattr("app.api.routes.scan.parse_ocr_text_with_openrouter_async", fake_async_parser)

    _, headers = _register_and_login(client, "tessfb")
    resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("tess.jpg", _make_jpeg_bytes(200, 200), "image/jpeg")},
    )
    assert resp.status_code == 200, resp.text
    assert async_ai_called["n"] == 1
    assert resp.json()["legal_metrology"]["batch_number"] == "B77"


def test_gemini_json_mode_and_429_failover_to_fallback_model(monkeypatch):
    from safescan_engines.ocr.vision import extract_label_with_vision_async

    get_vision_cache().clear()
    raw_bytes = _make_jpeg_bytes(350, 300, "mintcream")
    seen_calls = []

    async def no_sleep(_):
        return None

    monkeypatch.setattr(asyncio, "sleep", no_sleep)

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            self.timeout = kwargs.get("timeout")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            seen_calls.append({"url": url, "headers": dict(headers or {}), "body": dict(json or {}), "timeout": self.timeout})
            if json["model"] == "gemini-2.5-flash":
                req = httpx.Request("POST", url)
                resp = httpx.Response(429, text="rate limit exceeded", request=req)
                raise httpx.HTTPStatusError("429", request=req, response=resp)
            return _fake_resp(
                '```json\n{"image_quality_ok": true, "product_type": "food", '
                '"product_name": "Herbal Tea", "food_compliance": {"mrp": "₹120.00"}}\n```'
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    outcome = asyncio.run(
        extract_label_with_vision_async(
            raw_bytes,
            gemini_api_key="AIza-test",
            max_retries=0,
            use_cache=False,
        )
    )
    assert len(seen_calls) == 2
    assert seen_calls[0]["url"] == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    assert seen_calls[0]["body"]["model"] == "gemini-2.5-flash"
    assert seen_calls[0]["timeout"] == 12.0
    assert seen_calls[0]["body"]["response_format"] == {"type": "json_object"}
    assert seen_calls[1]["url"] == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    assert seen_calls[1]["body"]["model"] == "gemini-2.0-flash"
    assert seen_calls[1]["timeout"] == 10.0
    assert outcome.error is None
    assert outcome.provider_used == "gemini"
    assert outcome.model_used == "gemini-2.0-flash"
    assert outcome.retried_fallback_model is True
    assert outcome.structured_extraction.product_name.value == "Herbal Tea"
    assert outcome.structured_extraction.mrp.value == "₹120.00"


def test_cache_key_includes_model_and_prompt_version(monkeypatch):
    get_vision_cache().clear()
    raw_bytes = _make_jpeg_bytes(320, 240, "azure")
    post_count = {"n": 0}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            post_count["n"] += 1
            return _fake_resp('{"image_quality_ok": true, "product_type": "food", "product_name": "Spiced Nuts"}')

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    first = asyncio.run(
        extract_label_with_openrouter_vision_async(
            raw_bytes,
            api_key="AIza-test",
            model="gemini-2.5-flash",
            use_cache=True,
        )
    )
    assert first.cache_hit is False
    assert post_count["n"] == 1

    # Different model -> cache miss
    second = asyncio.run(
        extract_label_with_openrouter_vision_async(
            raw_bytes,
            api_key="AIza-test",
            model="gemini-2.0-flash",
            use_cache=True,
        )
    )
    assert second.cache_hit is False
    assert post_count["n"] == 2

    # Same model + bumped PROMPT_VERSION -> cache miss
    monkeypatch.setattr(prompts_module, "PROMPT_VERSION", "4.1-test")
    third = asyncio.run(
        extract_label_with_openrouter_vision_async(
            raw_bytes,
            api_key="AIza-test",
            model="gemini-2.5-flash",
            use_cache=True,
        )
    )
    assert third.cache_hit is False
    assert post_count["n"] == 3


def test_llm_call_budget_cap_and_log(client, monkeypatch, tmp_path, caplog):
    scan_user_limiter.reset()
    get_vision_cache().clear()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "AIza-test")
    monkeypatch.setattr(settings, "MAX_LLM_CALLS_PER_SCAN", 1)
    monkeypatch.setattr(settings, "SCAN_USER_RATE_LIMIT_PER_MINUTE", 10)

    post_count = {"n": 0}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            post_count["n"] += 1
            return _fake_resp(
                '{"image_quality_ok": true, "product_type": "food", '
                '"product_name": "Bar 1", "food_compliance": {"mrp": "₹30.00", "net_quantity": "40 g"}}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    import pytesseract

    monkeypatch.setattr(pytesseract, "image_to_string", lambda *a, **k: "MRP Rs 30 Net Wt 40 g")
    monkeypatch.setattr(
        pytesseract,
        "image_to_data",
        lambda *a, **k: {"text": [], "conf": [], "block_num": [], "par_num": [], "line_num": [], "left": [], "top": [], "width": [], "height": []},
    )

    _, headers = _register_and_login(client, "budget")
    caplog.clear()
    # 5 panels exceed single-batch cap (4) -> per-panel path runs Panel 1 within budget=1 and blocks Panels 2..5
    resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files=[
            ("files", ("p1.jpg", _make_jpeg_bytes(300, 300, "white"), "image/jpeg")),
            ("files", ("p2.jpg", _make_jpeg_bytes(300, 300, "black"), "image/jpeg")),
            ("files", ("p3.jpg", _make_jpeg_bytes(300, 300, "gray"), "image/jpeg")),
            ("files", ("p4.jpg", _make_jpeg_bytes(300, 300, "red"), "image/jpeg")),
            ("files", ("p5.jpg", _make_jpeg_bytes(300, 300, "blue"), "image/jpeg")),
        ],
    )
    assert resp.status_code == 200, resp.text
    assert post_count["n"] == 1
    assert any("step=llm_budget calls=1 cap=1" in rec.message for rec in caplog.records)

    budget = ScanCallBudget(max_calls=1)
    assert budget.try_consume() is True
    assert budget.try_consume() is False
    assert budget.exhausted is True


def test_normalize_nutrition_dict_unit_conversions():
    normalized = normalize_nutrition_dict(
        {
            "energy_kj": "1673.6 kJ",
            "total_fat_g": "12.5 g",
            "saturated_fat": "3.2 gm",
            "sugars": "18 g",
            "sodium": "0.4 g",
            "fiber": "4.5 g",
            "proteins_g": "8 g",
        }
    )
    assert normalized["energy_kcal"] == pytest.approx(400.0, abs=0.1)
    assert normalized["fat_g"] == 12.5
    assert normalized["saturated_fat_g"] == 3.2
    assert normalized["sugars_g"] == 18.0
    assert normalized["sodium_mg"] == 400.0
    assert normalized["fiber_g"] == 4.5
    assert normalized["protein_g"] == 8.0

    # Salt -> sodium conversion (salt_g * 1000 * 0.4 = mg sodium) and sodium_mg unit scaling
    salt_norm = normalize_nutrition_dict({"salt_g": "1.0 g", "sodium_mg": "120 mg", "energy_kcal": 250})
    assert salt_norm["sodium_mg"] == 120.0
    assert salt_norm["energy_kcal"] == 250.0

    salt_only = normalize_nutrition_dict({"salt": "1.0 g"})
    assert salt_only["sodium_mg"] == 400.0

    # Validation integrates unit conversion on ProductExtractionResult (both numeric aliases and JSON string units)
    from safescan_engines.legal_metrology.ai_parser import _parse_pass2_dict

    parsed_from_json = _parse_pass2_dict(
        {
            "nutrition_per_100g": {
                "value": {"sodium": "0.5 g", "energy_kj": "418.4 kJ", "proteins_g": "6 g"},
                "confidence": "high",
            }
        },
        panel_index=0,
        transcription=None,
        image_hash="abc",
        model_used="test-model",
    )
    assert parsed_from_json.nutrition_per_100g.value["sodium_mg"] == 500.0
    assert parsed_from_json.nutrition_per_100g.value["energy_kcal"] == pytest.approx(100.0, abs=0.1)
    assert parsed_from_json.nutrition_per_100g.value["protein_g"] == 6.0

    extracted = validate_extraction(
        ProductExtractionResult(
            nutrition_per_100g=ExtractedField(
                value={"sodium_g": 0.5, "energy_kj": 418.4, "proteins_g": 6},
                confidence="high",
            )
        )
    )
    assert extracted.nutrition_per_100g.value["sodium_mg"] == 500.0
    assert extracted.nutrition_per_100g.value["energy_kcal"] == pytest.approx(100.0, abs=0.1)
    assert extracted.nutrition_per_100g.value["protein_g"] == 6.0


def test_4_panel_scan_upload_batches_to_4_images_and_fails_over_on_429(
    client, monkeypatch, tmp_path
):
    scan_user_limiter.reset()
    get_vision_cache().clear()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "AIza-live-4panel")
    monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 0)
    monkeypatch.setattr(settings, "SCAN_USER_RATE_LIMIT_PER_MINUTE", 10)

    image_counts: list[int] = []
    seen_models: list[tuple[str, str]] = []
    simulate_429 = {"enabled": False}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            seen_models.append((url, json["model"]))
            assert json["response_format"] == {"type": "json_object"}
            if simulate_429["enabled"] and json["model"] == "gemini-2.5-flash":
                req = httpx.Request("POST", url)
                raise httpx.HTTPStatusError("429", request=req, response=httpx.Response(429, request=req))

            user_content = json["messages"][1]["content"]
            imgs = [p for p in user_content if isinstance(p, dict) and p.get("type") == "image_url"]
            image_counts.append(len(imgs))
            return _fake_resp(
                '{"image_quality_ok": true, "product_type": "food", '
                '"product_name": "Golden Millet Biscuits", '
                '"ingredients": ["Millet Flour", "Jaggery", "Butter"], '
                '"nutrition_per_100g": {"energy_kcal": 440, "protein_g": 8, "carbohydrates_g": 66, "sugars_g": 18, "fat_g": 15, "saturated_fat_g": 6, "fiber_g": 5, "sodium_mg": 180}, '
                '"food_compliance": {"mrp": "₹80.00", "net_quantity": "200 g", "manufacture_date": "10/2026", "expiry_date": "09/2027", "batch_number": "MB04", "manufacturer_name": "Millet Co", "manufacturer_address": "Bengaluru 560001", "fssai_license": "10012011000777"}}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    _, headers = _register_and_login(client, "4panel")

    files = [
        ("files", ("p1.jpg", _make_jpeg_bytes(320, 240, "white"), "image/jpeg")),
        ("files", ("p2.jpg", _make_jpeg_bytes(320, 240, "ivory"), "image/jpeg")),
        ("files", ("p3.jpg", _make_jpeg_bytes(320, 240, "linen"), "image/jpeg")),
        ("files", ("p4.jpg", _make_jpeg_bytes(320, 240, "beige"), "image/jpeg")),
    ]

    # 1) Normal Gemini 4-panel upload -> single multimodal call with all 4 images
    resp1 = client.post("/api/v1/scan/upload", headers=headers, files=files)
    assert resp1.status_code == 200, resp1.text
    b1 = resp1.json()
    assert image_counts == [4]
    assert b1["name"] == "Golden Millet Biscuits"
    assert b1["ingredients_list"] == ["Millet Flour", "Jaggery", "Butter"]
    assert b1["nutrition_facts"]["energy_kcal"] == 440.0
    assert "80.00" in b1["legal_metrology"]["mrp"]
    assert b1["legal_metrology"]["fssai_license_number"] == "10012011000777"
    assert seen_models == [
        ("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "gemini-2.5-flash")
    ]

    # 2) gemini-2.5-flash returns HTTP 429 -> immediately fails over to gemini-2.0-flash in a single call
    get_vision_cache().clear()
    image_counts.clear()
    seen_models.clear()
    simulate_429["enabled"] = True

    resp2 = client.post("/api/v1/scan/upload", headers=headers, files=files)
    assert resp2.status_code == 200, resp2.text
    b2 = resp2.json()
    assert b2["name"] == "Golden Millet Biscuits"
    assert b2["extraction_path"] == "vision_fallback_model"
    assert image_counts == [4]
    assert seen_models == [
        ("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "gemini-2.5-flash"),
        ("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "gemini-2.0-flash"),
    ]
