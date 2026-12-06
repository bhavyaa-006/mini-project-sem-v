"""Regression tests for Phase 2-4 unified resolution waterfall, web lookup, and coalescing."""

import asyncio
import json
import sys
from io import BytesIO
from types import ModuleType

import httpx
from PIL import Image

from safescan_engines.data_sources.normalizer import (
    merge_product_records,
    normalize_nutrition_units,
)
from safescan_engines.legal_metrology.ai_parser import (
    VisionExtractionOutcome,
    VisionLabelExtraction,
)
from safescan_engines.web_lookup import (
    WebProductExtraction,
    lookup_product_on_web_async,
    search_web_snippets,
    web_extraction_to_off_payload,
)
from app.core.config import settings
from app.models.product import Product
from app.services.engine_adapter import EngineAdapter
from app.services.off_client import (
    fetch_product,
    parse_product_fields,
)
from app.services.product_service import get_or_fetch_product


def _auth_headers(client, email_prefix: str = "waterfall"):
    import uuid

    email = f"{email_prefix}-{uuid.uuid4().hex[:8]}@example.com"
    client.post(
        "/api/v1/auth/register",
        json={"name": "SafeScan Tester", "email": email, "password": "Password123!"},
    )
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "Password123!"},
    )
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_cosmetics_waterfall_off_obf_opf_and_nutriscore_suppression(db_session, monkeypatch):
    called_urls: list[str] = []

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            self.kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url: str, headers=None):
            called_urls.append(url)
            req = httpx.Request("GET", url)
            if "openfoodfacts.org" in url:
                return httpx.Response(200, request=req, json={"status": 0})
            if "openbeautyfacts.org" in url:
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "status": 1,
                        "product": {
                            "code": "8901112223334",
                            "product_name": "Gentle Hydrating Cleanser",
                            "brands": "Cetaphil",
                            "ingredients_text": "Aqua, Glycerin, Cetyl Alcohol",
                            "categories_tags": ["en:skin-care", "en:face-washes"],
                            "nutriscore_grade": "d",
                        },
                    },
                )
            return httpx.Response(404, request=req, json={"status": 0})

    monkeypatch.setattr("app.services.off_client.httpx.AsyncClient", FakeAsyncClient)

    raw = asyncio.run(fetch_product("8901112223334", "auto"))
    assert raw is not None
    assert raw["_safescan_source"] == "obf"
    assert raw["_safescan_inferred_category"] == "cosmetic"
    assert any("openfoodfacts.org" in u for u in called_urls)
    assert any("openbeautyfacts.org" in u for u in called_urls)

    parsed = parse_product_fields(raw, "8901112223334", "auto")
    assert parsed["category"] == "cosmetic"
    assert parsed["nutri_score"] is None

    product = Product(**parsed)
    db_session.add(product)
    db_session.flush()
    analysis = EngineAdapter().analyze_product(db_session, product, scan_id="cos-1")
    assert analysis.category == "cosmetic"
    assert analysis.nutri_score is None


def test_web_lookup_ddgs_fallback_and_confidence_guard(monkeypatch):
    # Mock `ddgs` module because offline test venv may not have ddgs installed.
    fake_ddgs_mod = ModuleType("ddgs")

    class FakeDDGS:
        def __init__(self, *, timeout: float):
            assert timeout > 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def text(self, query: str, max_results: int = 5):
            return [
                {
                    "title": "Pintola All Natural Peanut Butter 350g",
                    "href": "https://www.pintola.in/products/classic-peanut-butter",
                    "body": "Ingredients: 100% Roasted Peanuts. Energy 625 kcal per 100g. MRP Rs 225.",
                }
            ]

    fake_ddgs_mod.DDGS = FakeDDGS
    monkeypatch.setitem(sys.modules, "ddgs", fake_ddgs_mod)

    snippets = asyncio.run(search_web_snippets(['"8904000000001"'], max_results=3))
    assert len(snippets) == 1
    assert snippets[0]["url"] == "https://www.pintola.in/products/classic-peanut-butter"

    confidence_to_return = {"value": "high"}

    class FakeOpenRouterClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url: str, headers=None, json=None):
            req = httpx.Request("POST", url)
            payload = {
                "product_name": "All Natural Peanut Butter",
                "brand": "Pintola",
                "category": "food",
                "net_quantity": "350 g",
                "mrp": "₹225",
                "ingredients": ["Roasted Peanuts", "MRP: ₹225"],
                "nutrition_per_100g": {"energy_kcal": 625.0, "protein_g": 30.0},
                "source_urls": ["https://www.pintola.in/products/classic-peanut-butter"],
                "match_confidence": confidence_to_return["value"],
            }
            import json as _json

            return httpx.Response(
                200,
                request=req,
                json={"choices": [{"message": {"content": _json.dumps(payload)}}]},
            )

    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", FakeOpenRouterClient)

    extraction = asyncio.run(
        lookup_product_on_web_async(
            barcode="8904000000001",
            openrouter_api_key="sk-or-test",
        )
    )
    assert extraction is not None
    assert extraction.product_name == "All Natural Peanut Butter"
    # Non-ingredient MRP metadata must be filtered out.
    assert extraction.ingredients == ["Roasted Peanuts"]
    off_payload = web_extraction_to_off_payload(extraction, barcode="8904000000001")
    assert off_payload["_safescan_source"] == "web_search"
    assert off_payload["_safescan_source_urls"] == [
        "https://www.pintola.in/products/classic-peanut-butter"
    ]

    # Guardrail: match_confidence == "none" must be rejected.
    confidence_to_return["value"] = "none"
    rejected = asyncio.run(
        lookup_product_on_web_async(
            barcode="8904000000001",
            openrouter_api_key="sk-or-test",
        )
    )
    assert rejected is None


def test_tavily_enforces_single_basic_credit_search(monkeypatch):
    tavily_payloads: list[dict] = []

    class FakeTavilyClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url: str, headers=None, json=None):
            req = httpx.Request("POST", url)
            tavily_payloads.append(dict(json or {}))
            return httpx.Response(
                200,
                request=req,
                json={
                    "results": [
                        {
                            "title": "Sample Product 100g",
                            "url": "https://example.com/sample-product",
                            "content": "Ingredients: Water, Glycerin",
                        }
                    ]
                },
            )

    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", FakeTavilyClient)

    # Pass 3 queries; even though Tavily returns only 1 result (< max_results=5),
    # only a single 1-credit basic Tavily request should be issued.
    snippets = asyncio.run(
        search_web_snippets(
            [
                '"8901234567890" ingredients OR composition',
                '"8901234567890"',
                '"Brand" "Sample" ingredients nutrition',
            ],
            tavily_api_key="tvly-test-key",
            max_results=5,
        )
    )
    assert len(snippets) == 1
    assert len(tavily_payloads) == 1
    payload = tavily_payloads[0]
    assert payload["search_depth"] == "basic"
    assert payload["country"] == "india"
    assert payload["include_answer"] is False
    assert payload["include_raw_content"] == "markdown"


def test_get_or_fetch_product_triggers_web_lookup_and_exposes_provenance(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-test")

    async def fake_fetch_miss(barcode, category):
        return None

    async def fake_web_lookup(**kwargs):
        return WebProductExtraction(
            product_name="Himalaya Purifying Neem Face Wash",
            brand="Himalaya",
            category="cosmetic",
            net_quantity="150 ml",
            ingredients=["Aqua", "Neem Leaf Extract", "Turmeric"],
            source_urls=["https://himalayawellness.in/products/neem-face-wash"],
            match_confidence="high",
        )

    monkeypatch.setattr("app.services.product_service.fetch_product", fake_fetch_miss)
    monkeypatch.setattr("app.services.product_service.lookup_product_on_web_async", fake_web_lookup)

    product = asyncio.run(get_or_fetch_product(db_session, "8901138831234", "auto"))
    assert product is not None
    assert product.name == "Himalaya Purifying Neem Face Wash"
    assert product.category == "cosmetic"

    headers = _auth_headers(client, "webprov")
    resp = client.post(
        "/api/v1/analyze/",
        headers=headers,
        json={"barcode": "8901138831234", "category": "auto"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "web_search"
    assert body["source_urls"] == ["https://himalayawellness.in/products/neem-face-wash"]
    assert body["category"] == "cosmetic"
    assert body["nutri_score"] is None


def test_nutrition_unit_normalization_and_non_destructive_coalescing():
    normalized = normalize_nutrition_units(
        {"sodium_g": 0.4, "energy_kj": 1673.6, "sugars_g": 5.0}
    )
    assert normalized["sodium_mg"] == 400.0
    assert normalized["salt_g"] == 1.0
    assert round(normalized["energy_kcal"], 1) == 400.0
    assert normalized["sugars_g"] == 5.0

    merged = merge_product_records(
        {
            "product_name": "Tier1 Official Name",
            "brands": "BrandOne",
            "ingredients_text": "Roasted Peanuts, Edible Salt",
            "nutriments": {"energy-kcal_100g": 620.0},
            "_safescan_source": "off",
        },
        {
            "product_name": "Different Incoming Name",
            "brands": "OtherBrand",
            "ingredients_text": "Edible Salt, Dark Chocolate, MRP: ₹330.00, Mfg: 10/2026",
            "nutriments": {"energy-kcal_100g": 500.0, "proteins_100g": 26.0},
            "_safescan_source": "ocr",
        },
    )
    assert merged["product_name"] == "Tier1 Official Name"
    assert merged["brands"] == "BrandOne"
    assert merged["nutriments"]["energy-kcal_100g"] == 620.0
    assert merged["nutriments"]["proteins_100g"] == 26.0
    assert merged["ingredients_text"] == "Roasted Peanuts, Edible Salt, Dark Chocolate"


def test_post_merge_rescoring_after_tier3_ocr_upload(client, monkeypatch, tmp_path):
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-live")

    async def fake_sparse_off(barcode, category):
        return {
            "product_name": "Protein Millet Muesli",
            "brands": "True Elements",
            "ingredients_text": "Rolled Oats, Ragi Flakes",
            "nutriments": {},
        }

    monkeypatch.setattr("app.services.product_service.fetch_product", fake_sparse_off)

    headers = _auth_headers(client, "rescore")
    initial = client.post(
        "/api/v1/analyze/",
        headers=headers,
        json={"barcode": "8908887776661", "category": "food"},
    )
    assert initial.status_code == 200, initial.text
    init_body = initial.json()
    assert init_body["nutri_score"] is None
    assert "Insufficient nutrition/ingredient data" in init_body["summary"]

    img = Image.new("RGB", (300, 200), "white")
    buf = BytesIO()
    img.save(buf, format="JPEG")

    async def fake_vision(*args, **kwargs):
        return VisionExtractionOutcome(
            extraction=VisionLabelExtraction(
                product_name="OCR Differing Name",
                category="food",
                mrp="MRP: ₹399.00",
                net_quantity="400 g",
                manufacture_date="01/2026",
                expiry_date="12/2026",
                batch_number="PM01",
                manufacturer_name="HW Wellness Solutions",
                manufacturer_address="Pune 411045",
                consumer_care_details="1800-222-3333",
                country_of_origin="India",
                fssai_license_number="11521000000123",
                ingredients=["Rolled Oats", "Ragi Flakes", "Pumpkin Seeds"],
                nutrition_facts={
                    "energy_kj": 1673.6,
                    "protein_g": 16.0,
                    "fiber_g": 9.0,
                    "sugars_g": 6.0,
                    "saturated_fat_g": 1.2,
                    "sodium_g": 0.12,
                },
                raw_ocr_text="Ingredients: Rolled Oats, Ragi Flakes, Pumpkin Seeds\nMRP: ₹399.00",
            ),
            model_used="google/gemma-4-26b-a4b-it:free",
        )

    monkeypatch.setattr(
        "app.api.routes.scan.extract_label_with_openrouter_vision_async",
        fake_vision,
    )

    merged_resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        data={"scan_id": init_body["scan_id"], "barcode": "8908887776661"},
        files={"files": ("back.jpg", buf.getvalue(), "image/jpeg")},
    )
    assert merged_resp.status_code == 200, merged_resp.text
    mb = merged_resp.json()
    assert mb["name"] == "Protein Millet Muesli"
    assert mb["nutri_score"] is not None
    assert mb["product_type"] == "food"
    assert mb["nutrition_facts"]["sodium_mg"] == 120.0
    assert mb["nutrition_facts"]["salt_g"] == 0.3
    assert round(mb["nutrition_facts"]["energy_kcal"], 1) == 400.0
    assert "Insufficient nutrition/ingredient data" not in mb["summary"]
    assert not any("Nutri-Score unavailable" in item for item in mb["negative_points"])


def test_food_vs_cosmetics_product_type_separation_and_inci_detection(db_session):
    from safescan_engines.legal_metrology.ai_parser import VisionLabelExtraction
    from safescan_engines.web_lookup import WebProductExtraction

    # Deterministic INCI check catches cosmetics even if an LLM/feed mislabels category="food".
    vision_cos = VisionLabelExtraction(
        product_name="Daily Clarifying Face Wash",
        category="food",
        ingredients=["Aqua", "Sodium Laureth Sulfate", "Glycerin", "Salicylic Acid", "Parfum"],
        nutrition_facts={"energy_kcal": 10.0},
    )
    assert vision_cos.product_type == "cosmetics"
    assert vision_cos.category == "cosmetic"
    assert vision_cos.nutrition_facts == {}

    web_cos = WebProductExtraction(
        product_name="Hydrating Moisturizer Lotion",
        category="food",
        ingredients=["Aqua", "Cetyl Alcohol", "Niacinamide", "Methylparaben"],
        nutrition_per_100g={"energy_kcal": 20.0},
        match_confidence="high",
    )
    assert web_cos.product_type == "cosmetics"
    assert web_cos.category == "cosmetic"
    assert web_cos.nutrition_per_100g == {}

    cosmetic_product = Product(
        barcode="8901119990001",
        name="Niacinamide Barrier Serum",
        brand="GlowLab",
        category="cosmetic",
        ingredients_text="Aqua, Niacinamide, Glycerin, Methylparaben",
        off_data=json.dumps({"nutriments": {"energy-kcal_100g": 50}}),
    )
    empty_cosmetic = Product(
        barcode="8901119990002",
        name="Herbal Cleansing Shampoo",
        brand="Botanica",
        category="food",
        ingredients_text="",
    )
    food_product = Product(
        barcode="8901119990003",
        name="Classic Rolled Oats",
        brand="NutriGrain",
        category="food",
        ingredients_text="100% Wholegrain Oats",
        off_data=json.dumps(
            {
                "nutriments": {
                    "energy-kcal_100g": 370,
                    "proteins_100g": 13,
                    "fiber_100g": 10,
                    "sugars_100g": 1,
                    "saturated-fat_100g": 1.2,
                    "sodium-mg_100g": 5,
                    "fruits-vegetables-nuts_100g": 0,
                }
            }
        ),
    )
    db_session.add_all([cosmetic_product, empty_cosmetic, food_product])
    db_session.flush()

    adapter = EngineAdapter()
    cos_analysis = adapter.analyze_product(db_session, cosmetic_product, scan_id="sep-cos-1")
    assert cos_analysis.product_type == "cosmetics"
    assert cos_analysis.nutri_score is None
    assert cos_analysis.nutrition_facts == {}
    assert "nutri-score unavailable" not in cos_analysis.summary.casefold()
    assert "insufficient nutrition" not in cos_analysis.summary.casefold()
    assert not any(
        "nutri-score" in p.casefold() or "nutrition" in p.casefold()
        for p in (*cos_analysis.positive_points, *cos_analysis.negative_points)
    )

    empty_cos_analysis = adapter.analyze_product(db_session, empty_cosmetic, scan_id="sep-cos-2")
    assert empty_cos_analysis.product_type == "cosmetics"
    assert empty_cos_analysis.nutri_score is None
    assert "insufficient nutrition" not in empty_cos_analysis.summary.casefold()
    assert not any("nutri-score unavailable" in p.casefold() for p in empty_cos_analysis.negative_points)

    food_analysis = adapter.analyze_product(db_session, food_product, scan_id="sep-food-1")
    assert food_analysis.product_type == "food"
    assert food_analysis.nutri_score == "A"


def test_shampoo_barcode_stub_from_off_checks_obf_and_web_lookup_and_classifies_cosmetics(
    client, db_session, monkeypatch, tmp_path
):
    from datetime import datetime, timezone
    from safescan_engines.classifier import classify_product_type

    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-test")
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))

    # Direct classifier parity check for OFF-sourced shampoo.
    assert (
        classify_product_type(
            {
                "_safescan_source": "off",
                "product_name": "Dove Intense Repair Shampoo",
                "ingredients_text": "Aqua, Sodium Laureth Sulfate, Dimethicone",
                "nutriments": {},
            }
        )
        == "cosmetics"
    )

    called_hosts: list[str] = []
    web_lookup_calls: list[str] = []

    class FakeWaterfallClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url: str, headers=None):
            called_hosts.append(url)
            req = httpx.Request("GET", url)
            if "8901030777001" in url:
                if "openfoodfacts.org" in url:
                    # Stub entry on world.openfoodfacts.org with empty nutriments & empty ingredients.
                    return httpx.Response(
                        200,
                        request=req,
                        json={
                            "status": 1,
                            "product": {
                                "code": "8901030777001",
                                "product_name": "Dove Intense Repair Shampoo",
                                "nutriments": {},
                            },
                        },
                    )
                if "openbeautyfacts.org" in url:
                    return httpx.Response(
                        200,
                        request=req,
                        json={
                            "status": 1,
                            "product": {
                                "code": "8901030777001",
                                "product_name": "Dove Intense Repair Shampoo",
                                "brands": "Dove",
                                "ingredients_text": "Aqua, Sodium Laureth Sulfate, Cocamidopropyl Betaine, Dimethicone",
                                "categories_tags": ["en:shampoos", "en:hair-care"],
                            },
                        },
                    )
            if "8901030777002" in url:
                if "openfoodfacts.org" in url:
                    return httpx.Response(
                        200,
                        request=req,
                        json={
                            "status": 1,
                            "product": {
                                "code": "8901030777002",
                                "product_name": "Head & Shoulders Anti-Dandruff Shampoo",
                                "nutriments": {},
                            },
                        },
                    )
                return httpx.Response(200, request=req, json={"status": 0})
            return httpx.Response(404, request=req, json={"status": 0})

    async def fake_web_lookup(**kwargs):
        web_lookup_calls.append(kwargs.get("barcode") or "")
        return WebProductExtraction(
            product_name="Head & Shoulders Anti-Dandruff Shampoo",
            brand="Head & Shoulders",
            category="cosmetic",
            product_type="cosmetics",
            ingredients=["Aqua", "Sodium Laureth Sulfate", "Sodium Lauryl Sulfate", "Dimethicone"],
            source_urls=["https://example.in/head-and-shoulders"],
            match_confidence="high",
        )

    monkeypatch.setattr("app.services.off_client.httpx.AsyncClient", FakeWaterfallClient)
    monkeypatch.setattr("app.services.product_service.lookup_product_on_web_async", fake_web_lookup)

    headers = _auth_headers(client, "shampoo-parity")

    # Case 1: OFF has stub, OBF has full shampoo data -> parallel check picks OBF + classifies cosmetics.
    prod_resp = client.get("/api/v1/products/8901030777001", headers=headers)
    assert prod_resp.status_code == 200, prod_resp.text
    assert prod_resp.json()["product_type"] == "cosmetics"
    assert prod_resp.json()["category"] == "cosmetic"
    assert any("openfoodfacts.org/api/v2/product/8901030777001" in u for u in called_hosts)
    assert any("openbeautyfacts.org/api/v2/product/8901030777001" in u for u in called_hosts)

    analyze_resp = client.post(
        "/api/v1/analyze/",
        headers=headers,
        json={"barcode": "8901030777001", "category": "auto"},
    )
    assert analyze_resp.status_code == 200, analyze_resp.text
    ab = analyze_resp.json()
    assert ab["product_type"] == "cosmetics"
    assert ab["category"] == "cosmetic"
    assert ab["nutri_score"] is None
    assert ab["nutrition_facts"] == {}
    assert "nutri-score unavailable" not in ab["summary"].casefold()
    assert "insufficient nutrition" not in ab["summary"].casefold()
    assert not any("nutri-score" in n.casefold() for n in ab["negative_points"])

    # Case 2: OFF has stub & empty ingredients, OBF misses -> triggers web_lookup BEFORE returning.
    prod2_resp = client.get("/api/v1/products/8901030777002", headers=headers)
    assert prod2_resp.status_code == 200, prod2_resp.text
    assert "8901030777002" in web_lookup_calls
    assert prod2_resp.json()["product_type"] == "cosmetics"
    assert "Sodium Laureth Sulfate" in (prod2_resp.json()["ingredients_text"] or "")

    analyze2_resp = client.post(
        "/api/v1/analyze/",
        headers=headers,
        json={"barcode": "8901030777002", "category": "auto"},
    )
    assert analyze2_resp.status_code == 200, analyze2_resp.text
    ab2 = analyze2_resp.json()
    assert ab2["product_type"] == "cosmetics"
    assert ab2["nutri_score"] is None
    assert ab2["source"] == "web_search"
    assert not any("nutri-score" in n.casefold() for n in ab2["negative_points"])

    # Case 3: Barcode vs. Label OCR parity for the exact same shampoo.
    img = Image.new("RGB", (300, 200), "white")
    buf = BytesIO()
    img.save(buf, format="JPEG")

    async def fake_shampoo_vision(*args, **kwargs):
        return VisionExtractionOutcome(
            extraction=VisionLabelExtraction(
                product_name="Head & Shoulders Anti-Dandruff Shampoo",
                brand="Head & Shoulders",
                ingredients=["Aqua", "Sodium Laureth Sulfate", "Dimethicone"],
                mrp="MRP: ₹240.00",
                net_quantity="180 ml",
                raw_ocr_text="Head & Shoulders Shampoo Ingredients: Aqua, Sodium Laureth Sulfate",
            ),
            model_used="google/gemma-4-26b-a4b-it:free",
        )

    monkeypatch.setattr(
        "app.api.routes.scan.extract_label_with_openrouter_vision_async",
        fake_shampoo_vision,
    )
    ocr_resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"files": ("shampoo.jpg", buf.getvalue(), "image/jpeg")},
    )
    assert ocr_resp.status_code == 200, ocr_resp.text
    ob = ocr_resp.json()
    assert ob["product_type"] == ab2["product_type"] == "cosmetics"
    assert ob["category"] == ab2["category"] == "cosmetic"
    assert ob["nutri_score"] is None

    # Case 4: Previously misclassified cached shampoo ('food') immediately flips to 'cosmetics'.
    stale_product = Product(
        barcode="8901030888001",
        name="Head & Shoulders Anti-Dandruff Shampoo",
        brand="Head & Shoulders",
        category="food",
        nutri_score="D",
        ingredients_text="",
        off_data=json.dumps(
            {
                "_safescan_source": "off",
                "_safescan_last_live_check": datetime.now(timezone.utc).isoformat(),
                "product_name": "Head & Shoulders Anti-Dandruff Shampoo",
                "nutriments": {},
            }
        ),
    )
    db_session.add(stale_product)
    db_session.commit()

    fixed_resp = client.get("/api/v1/products/8901030888001", headers=headers)
    assert fixed_resp.status_code == 200, fixed_resp.text
    assert fixed_resp.json()["product_type"] == "cosmetics"
    assert fixed_resp.json()["category"] == "cosmetic"
    assert fixed_resp.json()["nutri_score"] is None


def test_partial_off_hit_triggers_web_enrichment_and_returns_complete_scored_payload(
    client, db_session, monkeypatch
):
    from safescan_engines.web_lookup import build_web_search_queries
    from app.services.product_service import needs_web_enrichment

    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-test")
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "tvly-test-key")

    # Verify query builder combines barcode + discovered brand + product_name on Query #1.
    queries = build_web_search_queries(
        barcode="8901491101837",
        brand="Lay's",
        product_name="India's Magic Masala Chips",
    )
    assert queries[0] == '"8901491101837" Lay\'s India\'s Magic Masala Chips ingredients nutrition mrp'

    # Partial record missing ingredients, macros, mrp, net_quantity, manufacturer_name triggers enrichment.
    assert needs_web_enrichment(
        {"product_name": "India's Magic Masala Chips", "brands": "Lay's", "ingredients_text": "", "nutriments": {}},
        "food",
    ) is True
    # Record with ingredients + macros still triggers when mrp or manufacturer_name is missing.
    assert needs_web_enrichment(
        {
            "product_name": "Test Oats",
            "brands": "GrainCo",
            "ingredients_text": "Oats",
            "nutriments": {"energy-kcal_100g": 370, "proteins_100g": 12, "carbohydrates_g": 60, "fat_g": 7},
            "quantity": "400 g",
        },
        "food",
    ) is True

    tavily_queries: list[str] = []

    class FakeHttpClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url: str, headers=None):
            req = httpx.Request("GET", url)
            if "openfoodfacts.org" in url and "8901491101837" in url:
                # Partial stub: ONLY product_name and brand, empty ingredients and empty nutriments.
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "status": 1,
                        "product": {
                            "code": "8901491101837",
                            "product_name": "India's Magic Masala Chips",
                            "brands": "Lay's",
                            "nutriments": {},
                        },
                    },
                )
            return httpx.Response(200, request=req, json={"status": 0})

        async def post(self, url: str, headers=None, json=None):
            req = httpx.Request("POST", url)
            body = dict(json or {})
            if "api.tavily.com" in url:
                tavily_queries.append(body.get("query", ""))
                assert body["search_depth"] == "basic"
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "results": [
                            {
                                "title": "Lay's India's Magic Masala Potato Chips 50g MRP 20",
                                "url": "https://www.bigbasket.com/pd/lays-magic-masala-50g",
                                "content": "Ingredients: Potato, Edible Vegetable Oil, Spices & Condiments, Sugar, Salt. Per 100g: Energy 535 kcal, Protein 6.7g, Carbohydrates 53g, Total Fat 33g, Saturated Fat 14.5g, Sugars 3.2g, Sodium 690mg. Net Wt 50 g. MRP Rs 20.00. Mfd by PepsiCo India Holdings Pvt Ltd.",
                            }
                        ]
                    },
                )
            # OpenRouter grounded extraction response
            return httpx.Response(
                200,
                request=req,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json_lib.dumps(
                                    {
                                        "product_name": "Lay's Magic Masala",
                                        "brand": "Lay's",
                                        "product_type": "food",
                                        "net_quantity": "50 g",
                                        "mrp": "₹20.00",
                                        "manufacturer_name": "PepsiCo India Holdings Pvt Ltd",
                                        "ingredients": [
                                            "Potato",
                                            "Edible Vegetable Oil",
                                            "Spices & Condiments",
                                            "Sugar",
                                            "Salt",
                                        ],
                                        "nutrition_per_100g": {
                                            "energy_kcal": 535.0,
                                            "protein_g": 6.7,
                                            "carbohydrates_g": 53.0,
                                            "total_fat_g": 33.0,
                                            "saturated_fat_g": 14.5,
                                            "sugars_g": 3.2,
                                            "sodium_mg": 690.0,
                                            "fiber_g": 4.2,
                                        },
                                        "source_urls": [
                                            "https://www.bigbasket.com/pd/lays-magic-masala-50g"
                                        ],
                                        "match_confidence": "high",
                                    }
                                )
                            }
                        }
                    ]
                },
            )

    import json as json_lib

    monkeypatch.setattr("app.services.off_client.httpx.AsyncClient", FakeHttpClient)
    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", FakeHttpClient)

    headers = _auth_headers(client, "partial-web")
    resp = client.post(
        "/api/v1/analyze/",
        headers=headers,
        json={"barcode": "8901491101837", "category": "auto"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert len(tavily_queries) == 1
    assert "8901491101837" in tavily_queries[0]
    assert "Lay's" in tavily_queries[0]
    # DB identity preserved while missing ingredients, nutrition, mrp, net_quantity, manufacturer filled.
    assert body["name"] == "India's Magic Masala Chips"
    assert body["brand"] == "Lay's"
    assert body["product_type"] == "food"
    assert body["nutri_score"] is not None
    assert body["nutrition_facts"]["energy_kcal"] == 535.0
    assert body["nutrition_facts"]["protein_g"] == 6.7
    assert body["ingredients_list"] == [
        "Potato",
        "Edible Vegetable Oil",
        "Spices & Condiments",
        "Sugar",
        "Salt",
    ]
    # Web price must appear strictly as listed_price (unverified), NEVER feeding legal_metrology.mrp!
    assert body["listed_price"] == "₹20.00"
    assert body["listed_price_label"] == "listed price (unverified)"
    assert body["is_unverified_web_result"] is True
    assert body["unverified_banner"] == "unverified, from web sources"
    assert body["legal_metrology"]["mrp"] is None
    assert body["legal_metrology"]["manufacturer_name"] is None
    assert body["source"] == "web_search"
    assert body["source_urls"] == ["https://www.bigbasket.com/pd/lays-magic-masala-50g"]
