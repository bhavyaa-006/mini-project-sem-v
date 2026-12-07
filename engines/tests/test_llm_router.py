"""Unit tests for the direct Google Gemini LLM & Vision client with fast failover."""

import asyncio
from io import BytesIO
import json as json_lib
import time

import httpx
from PIL import Image

from safescan_engines.config import Settings
from safescan_engines.legal_metrology.ai_parser import (
    build_vision_cache_key,
    get_vision_cache,
)
from safescan_engines.llm_client import (
    DEFAULT_GEMINI_BASE_URL,
    DEFAULT_GEMINI_FALLBACK_MODEL,
    DEFAULT_GEMINI_PRIMARY_MODEL,
    GEMINI_FALLBACK_TIMEOUT_SECONDS,
    GEMINI_MAX_IMAGES_PER_REQUEST,
    GEMINI_PRIMARY_TIMEOUT_SECONDS,
    GEMINI_PROVIDER,
    build_provider_targets,
    coalesce_json_objects,
    post_chat_json_async,
    split_messages_by_image_limit,
)
from safescan_engines.ocr.preprocess import (
    normalize_image_upload_to_jpeg,
    prepare_gemini_vision_image,
)
from safescan_engines.ocr.vision import (
    extract_label_with_vision_async,
    extract_panels_with_vision_async,
    parse_ocr_text_with_llm,
)
from safescan_engines.web_lookup import (
    extract_web_product_with_llm,
    resolve_product_by_name_with_llm,
    search_web_snippets,
)


def _make_jpeg_bytes(width: int = 400, height: int = 300, color: str = "white") -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="JPEG")
    return buf.getvalue()


def _fake_chat_resp(content: str):
    class Resp:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": content}}]}

    return Resp()


def test_gemini_settings_and_targets(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key-123")
    cfg = Settings()
    assert cfg.gemini_primary_model == "gemini-2.5-flash"
    assert cfg.gemini_fallback_model == "gemini-2.0-flash"
    assert cfg.gemini_base_url == "https://generativelanguage.googleapis.com/v1beta/openai"

    targets = build_provider_targets(gemini_api_key="gem-key-123")
    assert len(targets) == 2
    assert targets[0].provider == GEMINI_PROVIDER
    assert targets[0].model == DEFAULT_GEMINI_PRIMARY_MODEL == "gemini-2.5-flash"
    assert targets[0].timeout_seconds == GEMINI_PRIMARY_TIMEOUT_SECONDS == 12.0
    assert targets[0].endpoint == f"{DEFAULT_GEMINI_BASE_URL}/chat/completions"

    assert targets[1].provider == GEMINI_PROVIDER
    assert targets[1].model == DEFAULT_GEMINI_FALLBACK_MODEL == "gemini-2.0-flash"
    assert targets[1].timeout_seconds == GEMINI_FALLBACK_TIMEOUT_SECONDS == 10.0

    assert build_provider_targets(gemini_api_key="") == []


def test_single_call_gemini_vision_and_web_lookup_json_extraction(monkeypatch):
    get_vision_cache().clear()
    captured_requests: list[dict] = []

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            captured_requests.append(
                {"url": url, "headers": dict(headers or {}), "body": dict(json or {})}
            )
            if len(captured_requests) == 1:
                return _fake_chat_resp(
                    json_lib.dumps(
                        {
                            "image_quality_ok": True,
                            "product_name": "Masala Crunch Oats",
                            "brand": "NutriGrain",
                            "category": "food",
                            "ingredients": ["Rolled Oats", "Edible Salt"],
                            "nutrition_per_100g": {"energy_kcal": 380.0, "protein_g": 12.0},
                            "mrp": "₹95.00",
                            "net_quantity": "200 g",
                            "fssai_license_number": "10012011000555",
                        }
                    )
                )
            return _fake_chat_resp(
                json_lib.dumps(
                    {
                        "product_name": "Masala Crunch Oats",
                        "brand": "NutriGrain",
                        "category": "food",
                        "net_quantity": "200 g",
                        "mrp": "₹95.00",
                        "ingredients": ["Rolled Oats", "Edible Salt"],
                        "nutrition_per_100g": {"energy_kcal": 380.0, "protein_g": 12.0},
                        "source_urls": ["https://example.com/oats"],
                        "match_confidence": "high",
                    }
                )
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    vision_outcome = asyncio.run(
        extract_label_with_vision_async(
            _make_jpeg_bytes(400, 300),
            gemini_api_key="gem-test-primary",
            use_cache=False,
        )
    )
    assert vision_outcome.error is None
    assert vision_outcome.provider_used == "gemini"
    assert vision_outcome.model_used == "gemini-2.5-flash"
    assert vision_outcome.retried_fallback_model is False
    assert vision_outcome.extraction is not None
    assert vision_outcome.extraction.product_name == "Masala Crunch Oats"
    assert vision_outcome.extraction.fssai_license_number == "10012011000555"

    web_res = asyncio.run(
        extract_web_product_with_llm(
            barcode="8901234567890",
            brand="NutriGrain",
            product_name="Masala Crunch Oats",
            snippets=[
                {
                    "title": "Masala Crunch Oats 200g",
                    "url": "https://example.com/oats",
                    "snippet": "Ingredients: Rolled Oats, Edible Salt. Energy 380 kcal.",
                }
            ],
            gemini_api_key="gem-test-primary",
        )
    )
    assert web_res is not None
    assert web_res.product_name == "Masala Crunch Oats"
    assert web_res.ingredients == ["Rolled Oats", "Edible Salt"]

    # 1 multimodal call for Vision + 1 call for web lookup = 2 calls total
    assert len(captured_requests) == 2
    for req in captured_requests:
        assert req["url"] == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
        assert req["headers"]["Authorization"] == "Bearer gem-test-primary"
        assert req["body"]["model"] == "gemini-2.5-flash"
        assert "reasoning_effort" not in req["body"]
        assert req["body"]["response_format"] == {"type": "json_object"}


def test_4_panel_single_multimodal_gemini_vision_call(monkeypatch):
    get_vision_cache().clear()
    panels = [
        _make_jpeg_bytes(1800, 1200, "white"),
        _make_jpeg_bytes(320, 240, "ivory"),
        _make_jpeg_bytes(320, 240, "linen"),
        _make_jpeg_bytes(320, 240, "beige"),
    ]
    vision_image_counts: list[int] = []

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            assert url == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
            assert json["model"] == "gemini-2.5-flash"
            user_content = json["messages"][1]["content"]
            img_parts = [p for p in user_content if p.get("type") == "image_url"]
            vision_image_counts.append(len(img_parts))
            return _fake_chat_resp(
                json_lib.dumps(
                    {
                        "image_quality_ok": True,
                        "product_name": "Crunch Granola",
                        "category": "food",
                        "ingredients": ["Oats", "Honey"],
                        "nutrition_per_100g": {"energy_kcal": 410, "protein_g": 12},
                        "mrp": "₹330.00",
                        "net_quantity": "400 g",
                        "fssai_license_number": "10012011000888",
                    }
                )
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    outcome = asyncio.run(
        extract_panels_with_vision_async(
            panels,
            gemini_api_key="gem-test-4panel",
            use_cache=False,
        )
    )
    # All 4 panels sent in ONE single multimodal call
    assert vision_image_counts == [4]
    assert outcome.error is None
    assert outcome.provider_used == "gemini"
    assert outcome.extraction is not None
    assert outcome.extraction.product_name == "Crunch Granola"
    assert outcome.extraction.ingredients == ["Oats", "Honey"]
    assert outcome.extraction.nutrition_facts["energy_kcal"] == 410.0
    assert outcome.extraction.mrp == "₹330.00"
    assert outcome.extraction.net_quantity == "400 g"
    assert outcome.extraction.fssai_license_number == "10012011000888"

    # Verify image resize to max width 1400px at quality 85
    ok, err, dims, compressed = normalize_image_upload_to_jpeg(panels[0], max_width=1400, jpeg_quality=85)
    assert ok and err is None
    assert dims == (1400, 933)
    data_url = prepare_gemini_vision_image(panels[0], max_width=1400, jpeg_quality=85)
    assert data_url.startswith("data:image/jpeg;base64,")

    # Also verify low-level splitter + coalescer
    msgs = [
        {"role": "system", "content": "sys"},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "transcribe"},
                *[{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{i}"}} for i in range(5)],
            ],
        },
    ]
    chunks = split_messages_by_image_limit(msgs, max_images=GEMINI_MAX_IMAGES_PER_REQUEST)
    assert len(chunks) == 2

    coalesced = coalesce_json_objects(
        [
            {"product_name": "Crunch Granola", "ingredients": ["Oats"], "mrp": None},
            {"product_name": None, "ingredients": ["oats", "Honey"], "mrp": "₹330.00"},
        ]
    )
    assert coalesced == {
        "product_name": "Crunch Granola",
        "ingredients": ["Oats", "Honey"],
        "mrp": "₹330.00",
    }


def test_gemini_429_timeout_5xx_immediate_failover_with_zero_retries(monkeypatch):
    get_vision_cache().clear()
    seen: list[tuple[str, str, float]] = []
    sleeps: list[float] = []

    async def track_sleep(sec):
        sleeps.append(sec)

    monkeypatch.setattr(asyncio, "sleep", track_sleep)

    class FailoverAsyncClient:
        def __init__(self, *args, **kwargs):
            timeout_arg = kwargs.get("timeout", 0.0)
            self.timeout_val = float(getattr(timeout_arg, "read", timeout_arg) or 0.0)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            seen.append((url, json["model"], self.timeout_val))
            if json["model"] == "gemini-2.5-flash":
                req = httpx.Request("POST", url)
                raise httpx.HTTPStatusError("429", request=req, response=httpx.Response(429, request=req))
            assert json["model"] == "gemini-2.0-flash"
            return _fake_chat_resp(
                '```json\n{"image_quality_ok": true, "product_name": "Cloud Oat Milk", '
                '"category": "food", "ingredients": ["Water", "Oats"], "mrp": "₹110.00"}\n```'
            )

    monkeypatch.setattr(httpx, "AsyncClient", FailoverAsyncClient)

    # 1) Vision 429 on gemini-2.5-flash -> immediate 0-retry failover to gemini-2.0-flash
    vision_out = asyncio.run(
        extract_label_with_vision_async(
            _make_jpeg_bytes(350, 280),
            gemini_api_key="gem-rate-limited",
            max_retries=2,  # Gemini enforces 0 automatic retries regardless
            use_cache=False,
        )
    )
    assert vision_out.error is None
    assert vision_out.provider_used == "gemini"
    assert vision_out.model_used == "gemini-2.0-flash"
    assert vision_out.retried_fallback_model is True
    assert vision_out.extraction is not None
    assert vision_out.extraction.product_name == "Cloud Oat Milk"
    assert sleeps == []
    assert seen == [
        ("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "gemini-2.5-flash", 12.0),
        ("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "gemini-2.0-flash", 10.0),
    ]

    # 2) Timeout on both models returns cleanly after 1 attempt each (no retries, no hang)
    seen.clear()

    class TimeoutClient:
        def __init__(self, *args, **kwargs):
            timeout_arg = kwargs.get("timeout", 0.0)
            self.timeout_val = float(getattr(timeout_arg, "read", timeout_arg) or 0.0)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            seen.append((url, json["model"], self.timeout_val))
            raise httpx.ReadTimeout("timed out")

    targets = build_provider_targets(gemini_api_key="gem-timeout")
    t0 = time.perf_counter()
    fail_res = asyncio.run(
        post_chat_json_async(
            targets=targets,
            messages=[{"role": "user", "content": "hello"}],
            max_retries=3,
            backoff_base_seconds=0.75,
            http_client_cls=TimeoutClient,
        )
    )
    assert time.perf_counter() - t0 < 1.0
    assert fail_res.parsed is None
    assert len(seen) == 2
    assert seen[0][1] == "gemini-2.5-flash" and seen[0][2] == 12.0
    assert seen[1][1] == "gemini-2.0-flash" and seen[1][2] == 10.0
    assert sleeps == []

    # 3) Sync OCR parser failover on 5xx
    class FailoverSyncClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            if json["model"] == "gemini-2.5-flash":
                req = httpx.Request("POST", url)
                raise httpx.HTTPStatusError("503", request=req, response=httpx.Response(503, request=req))
            return _fake_chat_resp('```json\n{"mrp": "₹110.00", "net_quantity": "1 L"}\n```')

    monkeypatch.setattr(httpx, "Client", FailoverSyncClient)
    parsed_ocr = parse_ocr_text_with_llm(
        "MRP Rs 110.00 Net Qty 1 L",
        gemini_api_key="gem-down",
    )
    assert parsed_ocr is not None
    assert parsed_ocr.mrp == "₹110.00"
    assert parsed_ocr.net_quantity == "1 L"


def test_vision_cache_namespaces_by_provider_and_model(monkeypatch):
    get_vision_cache().clear()
    raw_bytes = _make_jpeg_bytes(320, 240, "mintcream")
    key_25 = build_vision_cache_key("abc123", provider="gemini", model="gemini-2.5-flash")
    key_20 = build_vision_cache_key("abc123", provider="gemini", model="gemini-2.0-flash")
    assert key_25 != key_20
    assert ":gemini:gemini-2.5-flash:" in key_25
    assert ":gemini:gemini-2.0-flash:" in key_20

    calls: list[str] = []

    class ModelAwareClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            calls.append(json["model"])
            name = "Oats 2.5" if json["model"] == "gemini-2.5-flash" else "Oats 2.0"
            return _fake_chat_resp(
                f'{{"image_quality_ok": true, "product_name": "{name}", "category": "food"}}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", ModelAwareClient)

    res1 = asyncio.run(
        extract_label_with_vision_async(
            raw_bytes,
            gemini_api_key="gem-key",
            gemini_primary_model="gemini-2.5-flash",
            use_cache=True,
        )
    )
    assert res1.extraction.product_name == "Oats 2.5"
    assert res1.cache_hit is False

    res2 = asyncio.run(
        extract_label_with_vision_async(
            raw_bytes,
            gemini_api_key="gem-key",
            gemini_primary_model="gemini-2.0-flash",
            gemini_fallback_model="",
            use_cache=True,
        )
    )
    assert res2.cache_hit is False
    assert res2.extraction.product_name == "Oats 2.0"

    res3 = asyncio.run(
        extract_label_with_vision_async(
            raw_bytes,
            gemini_api_key="gem-key",
            gemini_primary_model="gemini-2.0-flash",
            gemini_fallback_model="",
            use_cache=True,
        )
    )
    assert res3.cache_hit is True
    assert len(calls) == 2


def test_tavily_limits_3_results_4_5s_timeout_and_400_char_snippet_truncation(monkeypatch):
    from safescan_engines.web_lookup import clear_web_lookup_cache

    clear_web_lookup_cache()
    captured_prompts: list[str] = []
    captured_tavily_bodies: list[dict] = []

    class CompactWebClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            if "tavily.com" in str(url):
                captured_tavily_bodies.append(dict(json or {}))
                return httpx.Response(
                    200,
                    request=httpx.Request("POST", url),
                    json={
                        "results": [
                            {
                                "title": f"Result {i}",
                                "url": f"https://example.com/{i}",
                                "content": "Ingredients: Oats, Sugar. " + ("X" * 900),
                            }
                            for i in range(5)
                        ]
                    },
                )
            captured_prompts.append(json["messages"][1]["content"])
            return _fake_chat_resp(
                '{"resolution_status": "resolved", "match_confidence": "high", '
                '"sources": ["https://example.com/0"], '
                '"extraction": {"product_name": {"value": "Cap Product", "confidence": "high", "source": "web_search"}, '
                '"category": {"value": "food", "confidence": "high", "source": "web_search"}}}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", CompactWebClient)
    snippets = asyncio.run(
        search_web_snippets(
            ["Cap Product ingredients"],
            tavily_api_key="tvly-test",
            max_results=10,
        )
    )
    assert captured_tavily_bodies[0]["max_results"] == 3
    assert len(snippets) == 3
    assert all(len(s["snippet"]) <= 400 for s in snippets)

    big_snippets = [
        {
            "title": f"Result {i}",
            "url": f"https://example.com/{i}",
            "raw_content": "Ingredients: Oats, Sugar. Nutrition: Energy 400 kcal. " + ("X" * 2000),
        }
        for i in range(5)
    ]

    r1 = asyncio.run(
        resolve_product_by_name_with_llm(
            query="Cap Product",
            category_hint="food",
            catalog_records=[],
            web_snippets=big_snippets,
            gemini_api_key="gem-test",
            use_cache=True,
        )
    )
    r2 = asyncio.run(
        resolve_product_by_name_with_llm(
            query="  cap   product ",
            category_hint="food",
            catalog_records=[],
            web_snippets=big_snippets,
            gemini_api_key="gem-test",
            use_cache=True,
        )
    )
    assert r1 is not None and r2 is not None
    assert len(captured_prompts) == 1
    payload = json_lib.loads(captured_prompts[0])
    assert len(payload["retrieved_web_snippets"]) == 3
    assert all(len(s["snippet"]) <= 403 for s in payload["retrieved_web_snippets"])
