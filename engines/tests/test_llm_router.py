"""Unit tests for the shared Groq -> Cloudflare Workers AI LLM & Vision router."""

import asyncio
from io import BytesIO
import json
import time

import httpx
from PIL import Image

from safescan_engines.config import Settings
from safescan_engines.legal_metrology.ai_parser import (
    build_vision_cache_key,
    get_vision_cache,
)
from safescan_engines.llm_client import (
    DEFAULT_CLOUDFLARE_MODEL,
    DEFAULT_CLOUDFLARE_VISION_MODEL,
    DEFAULT_GROQ_MODEL,
    GROQ_MAX_IMAGES_PER_REQUEST,
    build_provider_targets,
    coalesce_json_objects,
    derive_cloudflare_ai_base_url,
    post_chat_json_async,
    split_messages_by_image_limit,
)
from safescan_engines.ocr.vision import (
    extract_label_with_vision_async,
    extract_panels_with_vision_async,
    parse_ocr_text_with_llm,
)
from safescan_engines.web_lookup import (
    extract_web_product_with_llm,
    resolve_product_by_name_with_llm,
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


def test_cloudflare_base_url_derivation(monkeypatch):
    assert derive_cloudflare_ai_base_url(None) is None
    assert derive_cloudflare_ai_base_url("   ") is None
    assert (
        derive_cloudflare_ai_base_url("acct-abc-123")
        == "https://api.cloudflare.com/client/v4/accounts/acct-abc-123/ai/v1"
    )

    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "cf-account-99")
    cfg = Settings()
    assert cfg.groq_model == "qwen/qwen3.8-27b"
    assert cfg.cloudflare_model == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    assert cfg.cloudflare_vision_model == "@cf/meta/llama-3.2-11b-vision-instruct"
    assert (
        cfg.cloudflare_ai_base_url
        == "https://api.cloudflare.com/client/v4/accounts/cf-account-99/ai/v1"
    )


def test_normal_groq_vision_and_web_lookup_json_extraction(monkeypatch):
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
            idx = len(captured_requests)
            if idx == 1:
                return _fake_chat_resp(
                    json_lib.dumps(
                        {
                            "front_panel": "Masala Crunch Oats",
                            "ingredients": "Ingredients: Rolled Oats, Edible Salt",
                            "legal_block": "MRP Rs 95.00 Net Wt 200 g FSSAI 10012011000555",
                            "image_quality_ok": True,
                        }
                    )
                )
            if idx == 2:
                return _fake_chat_resp(
                    json_lib.dumps(
                        {
                            "product_name": {"value": "Masala Crunch Oats", "confidence": "high", "region": "front_panel"},
                            "category": {"value": "food", "confidence": "high", "region": "front_panel"},
                            "ingredients": {"value": ["Rolled Oats", "Edible Salt"], "confidence": "high", "region": "ingredients"},
                            "mrp": {"value": "₹95.00", "confidence": "high", "region": "legal_block"},
                            "net_quantity": {"value": "200 g", "confidence": "high", "region": "legal_block"},
                            "fssai_license_number": {"value": "10012011000555", "confidence": "high", "region": "legal_block"},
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

    import json as json_lib

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    vision_outcome = asyncio.run(
        extract_label_with_vision_async(
            _make_jpeg_bytes(400, 300),
            groq_api_key="gsk-test-primary",
            cloudflare_account_id="cf-acct",
            cloudflare_api_token="cf-tok",
            use_cache=False,
        )
    )
    assert vision_outcome.error is None
    assert vision_outcome.provider_used == "groq"
    assert vision_outcome.model_used == DEFAULT_GROQ_MODEL
    assert vision_outcome.retried_fallback_model is False
    assert vision_outcome.extraction is not None
    assert vision_outcome.extraction.product_name == "Masala Crunch Oats"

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
            groq_api_key="gsk-test-primary",
            cloudflare_account_id="cf-acct",
            cloudflare_api_token="cf-tok",
        )
    )
    assert web_res is not None
    assert web_res.product_name == "Masala Crunch Oats"
    assert web_res.ingredients == ["Rolled Oats", "Edible Salt"]

    assert len(captured_requests) == 3
    for req in captured_requests:
        assert req["url"] == "https://api.groq.com/openai/v1/chat/completions"
        assert req["headers"]["Authorization"] == "Bearer gsk-test-primary"
        assert req["body"]["model"] == "qwen/qwen3.8-27b"
        assert req["body"]["reasoning_effort"] == "none"
        assert req["body"]["response_format"] == {"type": "json_object"}


def test_4_panel_image_batching_respects_3_image_cap_and_coalesces(monkeypatch):
    get_vision_cache().clear()
    panels = [
        _make_jpeg_bytes(320, 240, "white"),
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
            assert url == "https://api.groq.com/openai/v1/chat/completions"
            assert json["model"] == "qwen/qwen3.8-27b"
            assert json["reasoning_effort"] == "none"
            user_content = json["messages"][1]["content"]
            if isinstance(user_content, list):
                img_parts = [p for p in user_content if p.get("type") == "image_url"]
                assert len(img_parts) <= GROQ_MAX_IMAGES_PER_REQUEST
                vision_image_counts.append(len(img_parts))
                if len(img_parts) == 3:
                    return _fake_chat_resp(
                        '{"front_panel": "Crunch Granola", '
                        '"ingredients": "Ingredients: Oats, Honey", '
                        '"nutrition_facts": "Per 100g: Energy 410 kcal, Protein 12g", '
                        '"image_quality_ok": true}'
                    )
                return _fake_chat_resp(
                    '{"legal_block": "MRP Rs 330.00 Net Wt 400 g FSSAI 10012011000888", '
                    '"image_quality_ok": true}'
                )

            # Pass 2 structuring
            if "Crunch Granola" in user_content:
                return _fake_chat_resp(
                    '{"product_name": {"value": "Crunch Granola", "confidence": "high", "region": "front_panel"}, '
                    '"category": {"value": "food", "confidence": "high", "region": "front_panel"}, '
                    '"ingredients": {"value": ["Oats", "Honey"], "confidence": "high", "region": "ingredients"}, '
                    '"nutrition_per_100g": {"value": {"energy_kcal": 410, "protein_g": 12}, "confidence": "high", "region": "nutrition_facts"}}'
                )
            return _fake_chat_resp(
                '{"mrp": {"value": "₹330.00", "confidence": "high", "region": "legal_block"}, '
                '"net_quantity": {"value": "400 g", "confidence": "high", "region": "legal_block"}, '
                '"fssai_license_number": {"value": "10012011000888", "confidence": "high", "region": "legal_block"}}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    outcome = asyncio.run(
        extract_panels_with_vision_async(
            panels,
            groq_api_key="gsk-test-4panel",
            cloudflare_account_id="cf-acct",
            cloudflare_api_token="cf-tok",
            use_cache=False,
        )
    )
    # 4 panels chunked into [panels[:3], panels[3:]] => 3 images then 1 image
    assert vision_image_counts == [3, 1]
    assert outcome.error is None
    assert outcome.provider_used == "groq"
    assert outcome.extraction is not None
    assert outcome.extraction.product_name == "Crunch Granola"
    assert outcome.extraction.ingredients == ["Oats", "Honey"]
    assert outcome.extraction.nutrition_facts["energy_kcal"] == 410.0
    assert outcome.extraction.mrp == "₹330.00"
    assert outcome.extraction.net_quantity == "400 g"
    assert outcome.extraction.fssai_license_number == "10012011000888"

    # Also verify low-level llm_client message splitter + non-destructive JSON coalescer
    msgs = [
        {"role": "system", "content": "sys"},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "transcribe"},
                *[{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{i}"}} for i in range(4)],
            ],
        },
    ]
    chunks = split_messages_by_image_limit(msgs, max_images=3)
    assert len(chunks) == 2
    assert len([p for p in chunks[0][1]["content"] if p["type"] == "image_url"]) == 3
    assert len([p for p in chunks[1][1]["content"] if p["type"] == "image_url"]) == 1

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


def test_groq_429_and_missing_key_failover_to_cloudflare_across_vision_ocr_and_web_lookup(
    monkeypatch,
):
    get_vision_cache().clear()

    async def no_sleep(_):
        return None

    monkeypatch.setattr(asyncio, "sleep", no_sleep)

    called_urls: list[str] = []

    class FailoverAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            called_urls.append(url)
            if "api.groq.com" in url:
                req = httpx.Request("POST", url)
                resp = httpx.Response(429, text="Too Many Requests", request=req)
                raise httpx.HTTPStatusError("429", request=req, response=resp)

            assert url == "https://api.cloudflare.com/client/v4/accounts/cf-acct-42/ai/v1/chat/completions"
            assert headers["Authorization"] == "Bearer cf-token-secret"
            assert json["max_tokens"] == 900
            assert "reasoning_effort" not in json

            sys_prompt = json["messages"][0]["content"]
            if "verbatim packaging label transcriber" in sys_prompt:
                assert json["model"] == DEFAULT_CLOUDFLARE_VISION_MODEL
                return _fake_chat_resp(
                    '<think>checking label</think>\n```json\n'
                    '{"front_panel": "Cloud Oat Milk", "legal_block": "MRP Rs 110.00", "image_quality_ok": true}\n```'
                )
            assert json["model"] == DEFAULT_CLOUDFLARE_MODEL
            if "strict structured-data converter" in sys_prompt:
                return _fake_chat_resp(
                    '```json\n{"product_name": {"value": "Cloud Oat Milk", "confidence": "high", "region": "front_panel"}, '
                    '"mrp": {"value": "₹110.00", "confidence": "high", "region": "legal_block"}}\n```'
                )
            if "product resolver" in sys_prompt:
                return _fake_chat_resp(
                    '```json\n{"resolution_status": "resolved", "match_confidence": "high", '
                    '"sources": ["https://example.com/oatmilk"], '
                    '"extraction": {"product_name": {"value": "Cloud Oat Milk", "confidence": "high", "source": "web_search"}, '
                    '"category": {"value": "food", "confidence": "high", "source": "web_search"}}}\n```'
                )
            return _fake_chat_resp(
                '```json\n{"product_name": "Cloud Oat Milk", "brand": "CloudBrand", "category": "food", '
                '"ingredients": ["Water", "Oats"], "source_urls": ["https://example.com/oatmilk"], '
                '"match_confidence": "high"}\n```'
            )

    monkeypatch.setattr(httpx, "AsyncClient", FailoverAsyncClient)

    # 1) Groq HTTP 429 fails over to Cloudflare for Vision
    vision_out = asyncio.run(
        extract_label_with_vision_async(
            _make_jpeg_bytes(350, 280),
            groq_api_key="gsk-rate-limited",
            cloudflare_account_id="cf-acct-42",
            cloudflare_api_token="cf-token-secret",
            max_retries=1,
            use_cache=True,
        )
    )
    assert vision_out.error is None
    assert vision_out.provider_used == "cloudflare"
    assert vision_out.model_used == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    assert vision_out.retried_fallback_model is True
    assert vision_out.extraction.product_name == "Cloud Oat Milk"
    assert len([u for u in called_urls if "api.groq.com" in u]) == 1
    assert any("api.cloudflare.com" in u for u in called_urls)

    # 2) Missing GROQ_API_KEY triggers Cloudflare directly for web_lookup + name search
    called_urls.clear()
    web_out = asyncio.run(
        extract_web_product_with_llm(
            barcode="8900000111222",
            brand="CloudBrand",
            product_name="Cloud Oat Milk",
            snippets=[{"title": "Cloud Oat Milk", "url": "https://example.com/oatmilk", "snippet": "Water, Oats"}],
            groq_api_key=None,
            cloudflare_account_id="cf-acct-42",
            cloudflare_api_token="cf-token-secret",
        )
    )
    assert web_out is not None
    assert web_out.product_name == "Cloud Oat Milk"
    assert all("api.cloudflare.com" in u for u in called_urls)

    name_res = asyncio.run(
        resolve_product_by_name_with_llm(
            query="Cloud Oat Milk",
            category_hint="food",
            catalog_records=[],
            web_snippets=[{"title": "Cloud Oat Milk", "url": "https://example.com/oatmilk", "snippet": "Water, Oats"}],
            groq_api_key=None,
            cloudflare_account_id="cf-acct-42",
            cloudflare_api_token="cf-token-secret",
        )
    )
    assert name_res is not None
    assert name_res.resolution_status == "resolved"
    assert name_res.model_used == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"

    # 3) Sync OCR parser failover on Groq 5xx
    class FailoverSyncClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            if "api.groq.com" in url:
                req = httpx.Request("POST", url)
                raise httpx.HTTPStatusError("503", request=req, response=httpx.Response(503, request=req))
            return _fake_chat_resp('```json\n{"mrp": "₹110.00", "net_quantity": "1 L"}\n```')

    monkeypatch.setattr(httpx, "Client", FailoverSyncClient)
    parsed_ocr = parse_ocr_text_with_llm(
        "MRP Rs 110.00 Net Qty 1 L",
        groq_api_key="gsk-down",
        cloudflare_account_id="cf-acct-42",
        cloudflare_api_token="cf-token-secret",
        max_retries=0,
    )
    assert parsed_ocr is not None
    assert parsed_ocr.mrp == "₹110.00"
    assert parsed_ocr.net_quantity == "1 L"


def test_vision_cache_namespaces_by_provider_and_model(monkeypatch):
    get_vision_cache().clear()
    raw_bytes = _make_jpeg_bytes(320, 240, "mintcream")
    key_groq = build_vision_cache_key("abc123", provider="groq", model="qwen/qwen3.8-27b")
    key_cf = build_vision_cache_key("abc123", provider="cloudflare", model="@cf/meta/llama-3.3-70b-instruct-fp8-fast")
    assert key_groq != key_cf
    assert ":groq:qwen/qwen3.8-27b:" in key_groq
    assert ":cloudflare:@cf/meta/llama-3.3-70b-instruct-fp8-fast:" in key_cf

    calls: list[str] = []

    class ProviderAwareClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            calls.append(url)
            sys_prompt = json["messages"][0]["content"]
            if "verbatim packaging label transcriber" in sys_prompt:
                name = "Groq Oats" if "api.groq.com" in url else "Cloudflare Oats"
                return _fake_chat_resp(f'{{"front_panel": "{name}", "image_quality_ok": true}}')
            name = "Groq Oats" if "api.groq.com" in url else "Cloudflare Oats"
            return _fake_chat_resp(
                f'{{"product_name": {{"value": "{name}", "confidence": "high", "region": "front_panel"}}}}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", ProviderAwareClient)

    groq_res = asyncio.run(
        extract_label_with_vision_async(
            raw_bytes,
            groq_api_key="gsk-key",
            use_cache=True,
        )
    )
    assert groq_res.extraction.product_name == "Groq Oats"
    assert groq_res.cache_hit is False

    # Same image with Groq unconfigured (Cloudflare active) MUST NOT hit Groq's cache entry
    cf_res = asyncio.run(
        extract_label_with_vision_async(
            raw_bytes,
            groq_api_key=None,
            cloudflare_account_id="cf-acct",
            cloudflare_api_token="cf-tok",
            use_cache=True,
        )
    )
    assert cf_res.cache_hit is False
    assert cf_res.provider_used == "cloudflare"
    assert cf_res.extraction.product_name == "Cloudflare Oats"

    # Repeating Cloudflare hits Cloudflare's cache entry
    cf_res_cached = asyncio.run(
        extract_label_with_vision_async(
            raw_bytes,
            groq_api_key=None,
            cloudflare_account_id="cf-acct",
            cloudflare_api_token="cf-tok",
            use_cache=True,
        )
    )
    assert cf_res_cached.cache_hit is True
    assert cf_res_cached.extraction.product_name == "Cloudflare Oats"
    assert len(calls) == 4


def test_groq_429_immediate_failover_and_cloudflare_zero_retry_strict_timeout(monkeypatch):
    seen: list[tuple[str, str, float, int]] = []
    sleeps: list[float] = []

    async def track_sleep(sec):
        sleeps.append(sec)

    monkeypatch.setattr(asyncio, "sleep", track_sleep)

    class ImmediateClient:
        def __init__(self, *args, **kwargs):
            timeout_arg = kwargs.get("timeout", 0.0)
            self.timeout_val = float(getattr(timeout_arg, "read", timeout_arg) or 0.0)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            seen.append((url, json["model"], self.timeout_val, json.get("max_tokens")))
            if "api.groq.com" in url:
                req = httpx.Request("POST", url)
                raise httpx.HTTPStatusError("429", request=req, response=httpx.Response(429, request=req))
            return _fake_chat_resp('{"ok": true}')

    targets = build_provider_targets(
        groq_api_key="gsk-key",
        cloudflare_account_id="cf-acct",
        cloudflare_api_token="cf-tok",
        fallback_timeout_seconds=15.0,
    )
    assert targets[1].timeout_seconds == 10.0

    t0 = time.perf_counter()
    res = asyncio.run(
        post_chat_json_async(
            targets=targets,
            messages=[{"role": "user", "content": "hello"}],
            max_retries=2,
            backoff_base_seconds=0.75,
            http_client_cls=ImmediateClient,
        )
    )
    elapsed = time.perf_counter() - t0
    assert res.parsed == {"ok": True}
    assert res.provider_used == "cloudflare"
    assert res.model_used == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    assert res.used_fallback is True
    assert sleeps == []
    assert elapsed < 1.0
    assert len(seen) == 2  # 1 Groq attempt + 1 Cloudflare attempt
    assert "api.groq.com" in seen[0][0]
    assert "api.cloudflare.com" in seen[1][0]
    assert seen[1][1] == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    assert seen[1][2] == 10.0
    assert seen[1][3] == 900

    # Cloudflare TimeoutError / 5xx allows at most 1 attempt (0 retries even with max_retries=2)
    cf_attempts = {"n": 0}

    class SlowCloudflareClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            if "api.groq.com" in url:
                req = httpx.Request("POST", url)
                raise httpx.HTTPStatusError("429", request=req, response=httpx.Response(429, request=req))
            cf_attempts["n"] += 1
            raise httpx.ReadTimeout("cloudflare timed out")

    fail_res = asyncio.run(
        post_chat_json_async(
            targets=targets,
            messages=[{"role": "user", "content": "hello"}],
            max_retries=2,
            backoff_base_seconds=0.75,
            http_client_cls=SlowCloudflareClient,
        )
    )
    assert fail_res.parsed is None
    assert cf_attempts["n"] == 1
    assert sleeps == []


def test_web_prompt_context_capped_at_4500_chars_and_cached(monkeypatch):
    from safescan_engines.web_lookup import clear_web_lookup_cache

    clear_web_lookup_cache()
    captured_prompts: list[str] = []

    class CapClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            captured_prompts.append(json["messages"][1]["content"])
            assert json["max_tokens"] == 900
            return _fake_chat_resp(
                '{"resolution_status": "resolved", "match_confidence": "high", '
                '"sources": ["https://example.com/a"], '
                '"extraction": {"product_name": {"value": "Cap Product", "confidence": "high", "source": "web_search"}, '
                '"category": {"value": "food", "confidence": "high", "source": "web_search"}}}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", CapClient)
    big_snippets = [
        {
            "title": "Result A " + ("T" * 120),
            "url": "https://example.com/a",
            "raw_content": "Ingredients: Oats, Sugar. Nutrition: Energy 400 kcal. " + ("X" * 5000),
        },
        {
            "title": "Result B " + ("U" * 120),
            "url": "https://example.com/b",
            "raw_content": "More product details. " + ("Y" * 5000),
        },
    ]

    r1 = asyncio.run(
        resolve_product_by_name_with_llm(
            query="Cap Product",
            category_hint="food",
            catalog_records=[],
            web_snippets=big_snippets,
            groq_api_key="gsk-test",
            use_cache=True,
        )
    )
    r2 = asyncio.run(
        resolve_product_by_name_with_llm(
            query="  cap   product ",
            category_hint="food",
            catalog_records=[],
            web_snippets=big_snippets,
            groq_api_key="gsk-test",
            use_cache=True,
        )
    )
    assert r1 is not None and r2 is not None
    assert len(captured_prompts) == 1
    assert len(captured_prompts[0]) <= 5000


def test_cloudflare_vision_fallback_splits_to_one_image_per_call(monkeypatch):
    get_vision_cache().clear()
    cf_image_counts: list[tuple[str, int]] = []

    async def no_sleep(_):
        return None

    monkeypatch.setattr(asyncio, "sleep", no_sleep)

    class OnePerCallClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            if "api.groq.com" in url:
                req = httpx.Request("POST", url)
                raise httpx.HTTPStatusError("429", request=req, response=httpx.Response(429, request=req))
            content = json["messages"][1]["content"]
            imgs = (
                sum(1 for p in content if isinstance(p, dict) and p.get("type") == "image_url")
                if isinstance(content, list)
                else 0
            )
            cf_image_counts.append((json["model"], imgs))
            if imgs > 0:
                idx = len(cf_image_counts)
                if idx == 1:
                    return _fake_chat_resp('{"front_panel": "Split Oats", "image_quality_ok": true}')
                return _fake_chat_resp('{"ingredients": "Rolled Oats, Salt", "image_quality_ok": true}')
            return _fake_chat_resp(
                '{"product_name": {"value": "Split Oats", "confidence": "high", "region": "front_panel"}, '
                '"ingredients": {"value": ["Rolled Oats", "Salt"], "confidence": "high", "region": "ingredients"}}'
            )

    targets = build_provider_targets(
        groq_api_key="gsk-limit",
        cloudflare_account_id="cf-acct",
        cloudflare_api_token="cf-tok",
    )
    assert targets[1].max_images_per_request == 1

    res = asyncio.run(
        post_chat_json_async(
            targets=targets,
            messages=[
                {"role": "system", "content": "verbatim packaging label transcriber"},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "read both"},
                        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAA"}},
                        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,BBB"}},
                    ],
                },
            ],
            http_client_cls=OnePerCallClient,
        )
    )
    assert res.parsed is not None
    assert cf_image_counts == [
        ("@cf/meta/llama-3.2-11b-vision-instruct", 1),
        ("@cf/meta/llama-3.2-11b-vision-instruct", 1),
    ]
