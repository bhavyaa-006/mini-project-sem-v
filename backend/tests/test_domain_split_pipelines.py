"""Backend integration tests verifying isolated Food (FSSAI) and Cosmetics (CDSCO) pipelines."""

import io
import uuid

import httpx
import pytest
from PIL import Image

from app.core.config import settings
from safescan_engines.extraction_schema import (
    COSMETIC_EXTRACTION_PROMPT,
    FOOD_EXTRACTION_PROMPT,
)


def _auth_headers(client, prefix: str = "ds") -> dict[str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"
    pw = "DomainSplit123!"
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Domain Tester", "email": email, "password": pw},
    )
    assert reg.status_code == 201, reg.text
    login = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _make_jpeg_bytes(width: int = 320, height: int = 240, color: tuple[int, int, int] = (242, 242, 242)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="JPEG")
    return buf.getvalue()


def _fake_chat_resp(content: str) -> httpx.Response:
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]}, request=req)


def test_shampoo_text_search_uses_cosmetic_pipeline_with_null_nutrition_and_nutriscore(client, monkeypatch):
    headers = _auth_headers(client, "shampoo-text")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-test-domain")
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "tvly-test")

    seen_prompts: list[str] = []

    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None, headers=None):
            req = httpx.Request("GET", str(url))
            return httpx.Response(200, json={"products": [], "count": 0}, request=req)

        async def post(self, url, headers=None, json=None):
            if "tavily.com" in str(url):
                req = httpx.Request("POST", str(url))
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "title": "ScalpFresh Anti-Dandruff Shampoo 200ml",
                                "url": "https://shop.example.com/scalpfresh-shampoo",
                                "content": "Ingredients: Aqua, Sodium Laureth Sulfate, Zinc Pyrithione, Cocamidopropyl Betaine, Parfum, Limonene. MRP Rs 299. For external use only. Avoid contact with eyes.",
                            }
                        ]
                    },
                    request=req,
                )
            sys_prompt = json["messages"][0]["content"]
            seen_prompts.append(sys_prompt)
            assert "COSMETICS - CDSCO" in sys_prompt
            assert "FOOD - FSSAI" not in sys_prompt
            return _fake_chat_resp(
                '{"resolution_status": "resolved", "match_confidence": "high", '
                '"listed_price": "₹299.00", '
                '"sources": ["https://shop.example.com/scalpfresh-shampoo"], '
                '"extraction": {'
                '"product_name": "ScalpFresh Anti-Dandruff Shampoo", '
                '"brand": "ScalpFresh", '
                '"category": "Anti-Dandruff Shampoo", '
                '"net_quantity": "200 ml", '
                '"ingredients_raw": "Aqua, Sodium Laureth Sulfate, Zinc Pyrithione, Cocamidopropyl Betaine, Parfum, Limonene", '
                '"ingredients": ["Aqua", "Sodium Laureth Sulfate", "Zinc Pyrithione", "Cocamidopropyl Betaine", "Parfum", "Limonene"], '
                '"active_ingredients": ["Zinc Pyrithione 1%"], '
                '"fragrance_and_allergens": ["Parfum", "Limonene"], '
                '"skin_or_hair_type": "Dandruff-Prone Scalp", '
                '"cosmetic_compliance": {'
                '  "cdsco_license": "M-COS/2022/418", '
                '  "pao_months": "12M", '
                '  "directions_for_use": "Apply to wet hair and massage gently. Rinse well.", '
                '  "warnings_and_precautions": ["For external use only", "Avoid contact with eyes"]'
                '}'
                '}}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", MockAsyncClient)

    res = client.post(
        "/api/v1/analyze/",
        json={"product_name": "ScalpFresh Anti-Dandruff Shampoo", "category": "auto"},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert len(seen_prompts) == 1
    assert body["category"] == "cosmetic"
    assert body["product_type"] == "cosmetics"
    assert body["nutrition_per_100g"] is None
    assert body["nutrition_facts"] == {}
    assert body["nutri_score"] is None
    assert body["fssai_license"] is None
    assert body["veg_non_veg_mark"] is None
    assert "Zinc Pyrithione" in body["ingredients_list"]
    assert body["active_ingredients"] == ["Zinc Pyrithione 1%"]
    assert body["fragrance_and_allergens"] == ["Parfum", "Limonene"]
    assert body["skin_or_hair_type"] == "Dandruff-Prone Scalp"
    assert body["cdsco_license"] == "M-COS/2022/418"
    assert body["pao_months"] == "12M"
    assert body["directions_for_use"] == "Apply to wet hair and massage gently. Rinse well."
    assert "For external use only" in body["warnings_and_precautions"]


def test_shampoo_image_scan_selects_cosmetic_prompt_and_preserves_zero_food_fields(client, monkeypatch):
    headers = _auth_headers(client, "shampoo-scan")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-test-domain")

    seen_prompts: list[str] = []

    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            sys_prompt = json["messages"][0]["content"]
            seen_prompts.append(sys_prompt)
            if "verbatim packaging label transcriber" in sys_prompt:
                return _fake_chat_resp(
                    '{"front_panel": "SilkRoots Repair Hair Conditioner 180 ml", '
                    '"ingredients": "Aqua, Cetearyl Alcohol, Argania Spinosa Kernel Oil, Parfum, Linalool", '
                    '"legal_block": "MRP Rs 349.00 Net Qty 180 ml M-COS/7712 For external use only", '
                    '"detected_product_type": "cosmetics", "image_quality_ok": true}'
                )
            assert sys_prompt is COSMETIC_EXTRACTION_PROMPT
            return _fake_chat_resp(
                '{"product_type": "cosmetics", '
                '"product_name": "SilkRoots Repair Hair Conditioner", '
                '"brand": "SilkRoots", '
                '"category": "Hair Conditioner", '
                '"ingredients_raw": "Aqua, Cetearyl Alcohol, Argania Spinosa Kernel Oil, Parfum, Linalool", '
                '"ingredients": ["Aqua", "Cetearyl Alcohol", "Argania Spinosa Kernel Oil", "Parfum", "Linalool"], '
                '"active_ingredients": ["Argania Spinosa Kernel Oil"], '
                '"fragrance_and_allergens": ["Parfum", "Linalool"], '
                '"skin_or_hair_type": "Dry & Damaged Hair", '
                '"cosmetic_compliance": {'
                '  "cdsco_license": "M-COS/7712", '
                '  "mrp": "₹349.00", '
                '  "net_quantity": "180 ml", '
                '  "pao_months": "12M", '
                '  "manufacture_date": "01/2026", '
                '  "expiry_date": "01/2029", '
                '  "batch_number": "BC908", '
                '  "manufacturer_name": "SilkRoots Personal Care Pvt Ltd", '
                '  "manufacturer_address": "Mumbai 400001", '
                '  "consumer_care": "care@silkroots.example.com", '
                '  "country_of_origin": "India", '
                '  "directions_for_use": "Apply on damp hair from mid-lengths to ends.", '
                '  "warnings_and_precautions": ["For external use only"]'
                '}, '
                '"match_confidence": "high"}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", MockAsyncClient)

    res = client.post(
        "/api/v1/scan/upload",
        files=[("files", ("shampoo.jpg", _make_jpeg_bytes(330, 240, (241, 242, 243)), "image/jpeg"))],
        headers=headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert COSMETIC_EXTRACTION_PROMPT in seen_prompts
    assert FOOD_EXTRACTION_PROMPT not in seen_prompts
    assert body["category"] == "cosmetic"
    assert body["nutrition_per_100g"] is None
    assert body["nutri_score"] is None
    assert body["fssai_license"] is None
    assert body["veg_non_veg_mark"] is None
    assert "180 ml" in (body["legal_metrology"]["net_quantity"] or "")
    assert "349" in (body["legal_metrology"]["mrp"] or "")
    assert body["cdsco_license"] == "M-COS/7712"
    assert body["active_ingredients"] == ["Argania Spinosa Kernel Oil"]
    assert body["warnings_and_precautions"] == ["For external use only"]


def test_food_text_search_and_scan_populate_nutrition_fssai_veg_and_allergens(client, monkeypatch):
    headers = _auth_headers(client, "food-domain")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-test-domain")
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "tvly-test")

    seen_prompts: list[str] = []

    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None, headers=None):
            req = httpx.Request("GET", str(url))
            return httpx.Response(200, json={"products": [], "count": 0}, request=req)

        async def post(self, url, headers=None, json=None):
            if "tavily.com" in str(url):
                req = httpx.Request("POST", str(url))
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "title": "NutriCrisp Oats Biscuit 100g",
                                "url": "https://shop.example.com/nutricrisp-biscuits",
                                "content": "Ingredients: Whole Wheat Flour, Rolled Oats, Sugar, Vegetable Oil, INS 322. Contains Wheat, Oats, Soy. Veg. Per 100g: Energy 450 kcal, Fat 16g, Sugars 18g, Protein 8g, Salt 0.6g.",
                            }
                        ]
                    },
                    request=req,
                )
            sys_prompt = json["messages"][0]["content"]
            seen_prompts.append(sys_prompt)
            if "verbatim packaging label transcriber" in sys_prompt:
                return _fake_chat_resp(
                    '{"front_panel": "NutriCrisp Oats Biscuits 100 g Veg", '
                    '"ingredients": "Whole Wheat Flour, Rolled Oats, Sugar, Vegetable Oil, INS 322. Contains Wheat, Soy.", '
                    '"nutrition_facts": "Per 25g serve: Energy 471 kJ, Fat 4g, Saturated Fat 1.5g, Carbohydrates 17g, Sugars 4.5g, Protein 2g, Fiber 1g, Salt 0.15g", '
                    '"legal_block": "MRP Rs 45.00 Net Wt 100 g FSSAI Lic No 10012011000555 MFD 01/2026 EXP 12/2026 Batch F12 Mfd by CrispCo Foods Mumbai 400001 India", '
                    '"detected_product_type": "food", "image_quality_ok": true}'
                )
            if sys_prompt is FOOD_EXTRACTION_PROMPT:
                return _fake_chat_resp(
                    '{"product_type": "food", '
                    '"product_name": "NutriCrisp Oats Biscuits", '
                    '"brand": "NutriCrisp", '
                    '"category": "Biscuits", '
                    '"ingredients_raw": "Whole Wheat Flour, Rolled Oats, Sugar, Vegetable Oil, INS 322", '
                    '"ingredients": ["Whole Wheat Flour", "Rolled Oats", "Sugar", "Vegetable Oil", "INS 322"], '
                    '"allergens": ["Contains Wheat", "Contains Soy"], '
                    '"nutrition_per_100g": {"serving_size": "25g", "energy_kj": 1884.0, "protein_g": 8.0, "carbohydrates_g": 68.0, "total_sugars_g": 18.0, "total_fat_g": 16.0, "saturated_fat_g": 6.0, "fiber_g": 4.0, "salt_g": 0.6}, '
                    '"food_compliance": {"fssai_license": "10012011000555", "veg_non_veg_mark": "veg", "mrp": "₹45.00", "net_quantity": "100 g", "manufacture_date": "01/2026", "expiry_date": "12/2026", "batch_number": "F12", "manufacturer_name": "CrispCo Foods", "manufacturer_address": "Mumbai 400001", "country_of_origin": "India"}, '
                    '"extraction_notes": ["Normalized 25g serve values x4 to per 100g"], '
                    '"match_confidence": "high"}'
                )
            assert "FOOD - FSSAI" in sys_prompt
            return _fake_chat_resp(
                '{"resolution_status": "resolved", "match_confidence": "high", '
                '"listed_price": "₹45.00", '
                '"sources": ["https://shop.example.com/nutricrisp-biscuits"], '
                '"extraction": {'
                '"product_name": "NutriCrisp Oats Biscuits", '
                '"brand": "NutriCrisp", '
                '"category": "Biscuits", '
                '"net_quantity": "100 g", '
                '"ingredients": ["Whole Wheat Flour", "Rolled Oats", "Sugar", "Vegetable Oil", "INS 322"], '
                '"allergens": ["Contains Wheat", "Contains Soy"], '
                '"veg_non_veg_mark": "veg", '
                '"nutrition_per_100g": {"energy_kcal": 450.0, "fat_g": 16.0, "sugars_g": 18.0, "protein_g": 8.0, "salt_g": 0.6}, '
                '"food_compliance": {"fssai_license": "10012011000555", "veg_non_veg_mark": "veg"}'
                '}}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", MockAsyncClient)

    # 1) Packaged food text search
    txt_res = client.post(
        "/api/v1/analyze/",
        json={"product_name": "NutriCrisp Oats Biscuit", "category": "auto"},
        headers=headers,
    )
    assert txt_res.status_code == 200, txt_res.text
    tbody = txt_res.json()
    assert tbody["category"] == "food"
    assert tbody["nutrition_per_100g"]["energy_kcal"] == pytest.approx(450.0)
    assert tbody["fssai_license"] == "10012011000555"
    assert tbody["veg_non_veg_mark"] == "veg"
    assert "Contains Wheat" in tbody["allergens"]
    assert tbody["cdsco_license"] is None
    assert tbody["cosmetic_compliance"] is None

    # 2) Packaged food image scan
    seen_prompts.clear()
    scan_res = client.post(
        "/api/v1/scan/upload",
        files=[("files", ("biscuits.jpg", _make_jpeg_bytes(344, 244, (244, 243, 240)), "image/jpeg"))],
        headers=headers,
    )
    assert scan_res.status_code == 200, scan_res.text
    sbody = scan_res.json()
    assert FOOD_EXTRACTION_PROMPT in seen_prompts
    assert COSMETIC_EXTRACTION_PROMPT not in seen_prompts
    assert sbody["category"] == "food"
    assert sbody["nutrition_per_100g"]["energy_kcal"] == pytest.approx(450.29, rel=1e-2)
    assert sbody["nutrition_per_100g"]["sodium_mg"] == pytest.approx(240.0, rel=1e-2)
    assert sbody["fssai_license"] == "10012011000555"
    assert sbody["veg_non_veg_mark"] == "veg"
    assert "Contains Wheat" in sbody["allergens"]
    assert "Normalized 25g serve values x4 to per 100g" in sbody["extraction_notes"]
    assert sbody["cdsco_license"] is None
    assert sbody["active_ingredients"] == []
