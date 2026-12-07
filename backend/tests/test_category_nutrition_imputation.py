"""Backend integration tests for full-field LLM enrichment and category nutrient imputation."""

import io
import json
import uuid

import httpx
import pytest
from PIL import Image

from app.core.config import settings
from app.services.name_search_service import get_name_search_cache
from app.services.product_service import clear_product_hot_cache
from safescan_engines.extraction_schema import (
    INDIAN_COSMETIC_LOOKUP_PROMPT,
    INDIAN_FOOD_LOOKUP_PROMPT,
)
from safescan_engines.legal_metrology.ai_parser import get_vision_cache
from safescan_engines.web_lookup import clear_web_lookup_cache


def _auth_headers(client, prefix: str = "imp") -> dict[str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"
    pw = "ImputationPass123!"
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Imputation Tester", "email": email, "password": pw},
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


def test_amul_taaza_milk_scan_imputes_fiber_and_salt_computes_nutri_score_and_persists(
    client, monkeypatch, tmp_path
):
    get_vision_cache().clear()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-test-milk")
    headers = _auth_headers(client, "milk-scan")

    class MilkVisionClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            sys_prompt = json["messages"][0]["content"]
            if "verbatim packaging label transcriber" in sys_prompt:
                return _fake_chat_resp(
                    '{"front_panel": "Amul Taaza Toned Milk 1 L Veg", '
                    '"ingredients": "Pasteurized Toned Milk", '
                    '"nutrition_facts": "Per 100ml: Energy 58 kcal, Protein 3.0g, Fat 3.0g, Saturated Fat 2.0g, Carbohydrate 4.7g, Total Sugars 4.7g", '
                    '"legal_block": "MRP Rs 74.00 Net Qty 1 L FSSAI Lic No 10012021000071 Mfd by GCMMF Ltd Anand 388001 India", '
                    '"detected_product_type": "food", "image_quality_ok": true}'
                )
            assert sys_prompt is INDIAN_FOOD_LOOKUP_PROMPT
            # Simulate LLM omitting fiber_g and salt_g/sodium_mg despite prompt instruction;
            # deterministic backend backstop must still impute 0.0 and compute a valid Nutri-Score.
            return _fake_chat_resp(
                json_lib.dumps(
                    {
                        "product_type": "food",
                        "product_name": "Amul Taaza Toned Milk",
                        "brand": "Amul",
                        "category": "Toned Milk",
                        "ingredients": ["Pasteurized Toned Milk"],
                        "allergens": ["Milk"],
                        "nutrition_per_100g": {
                            "energy_kcal": 58.0,
                            "protein_g": 3.0,
                            "carbohydrates_g": 4.7,
                            "total_sugars_g": 4.7,
                            "total_fat_g": 3.0,
                            "saturated_fat_g": 2.0,
                        },
                        "food_compliance": {
                            "fssai_license": "10012021000071",
                            "veg_non_veg_mark": "veg",
                            "mrp": "₹74.00",
                            "net_quantity": "1 L",
                            "manufacturer_name": "GCMMF Ltd",
                            "manufacturer_address": "Anand 388001",
                            "country_of_origin": "India",
                        },
                        "match_confidence": "high",
                    }
                )
            )

    json_lib = json
    monkeypatch.setattr("safescan_engines.llm_client.httpx.AsyncClient", MilkVisionClient)

    res = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files=[("files", ("amul_taaza.jpg", _make_jpeg_bytes(340, 250), "image/jpeg"))],
    )
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["product_name"] == "Amul Taaza Toned Milk"
    assert body["brand"] == "Amul"
    assert body["product_type"] == "food"
    assert body["score_status"] == "ok"
    assert body["score"] is not None
    assert body["nutri_score"] in {"A", "B", "C", "D", "E"}
    assert body["nutrition_per_100g"]["fiber_g"] == 0.0
    assert body["nutrition_per_100g"]["salt_g"] == 0.0
    assert body["nutrition_per_100g"]["sodium_mg"] == 0.0
    assert body["nutrition_facts"]["fiber_g"] == 0.0
    assert body["nutrition_facts"]["salt_g"] == 0.0
    assert body["fssai_license"] == "10012021000071"
    assert body["veg_non_veg_mark"] == "veg"
    assert body["allergens"] == ["Milk"]
    assert any("fiber = 0g" in note for note in body["score_assumptions"])
    assert any("salt/sodium = 0" in note for note in body["score_assumptions"])

    # Verify PostgreSQL persistence via GET /results/{scan_id} and GET /history/
    scan_id = body["scan_id"]
    result_resp = client.get(f"/api/v1/results/{scan_id}", headers=headers)
    assert result_resp.status_code == 200, result_resp.text
    rbody = result_resp.json()
    assert rbody["score_status"] == "ok"
    assert rbody["nutri_score"] == body["nutri_score"]
    assert rbody["nutrition_per_100g"]["fiber_g"] == 0.0
    assert rbody["nutrition_per_100g"]["salt_g"] == 0.0
    assert any("fiber = 0g" in note for note in rbody["score_assumptions"])

    hist_resp = client.get("/api/v1/history/", headers=headers)
    assert hist_resp.status_code == 200, hist_resp.text
    hist_item = next(item for item in hist_resp.json() if item["id"] == scan_id)
    assert hist_item["score_status"] == "ok"
    assert hist_item["nutri_score"] == body["nutri_score"]
    assert hist_item["product_name"] == "Amul Taaza Toned Milk"


def test_salted_butter_barcode_retains_sodium_sets_fiber_zero_and_passes_catalog_to_llm(
    client, monkeypatch
):
    clear_product_hot_cache()
    get_name_search_cache().clear()
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-test-butter")
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "tvly-test-butter")
    headers = _auth_headers(client, "butter-bc")

    seen_llm_user_payloads: list[str] = []

    class ButterClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None, headers=None):
            req = httpx.Request("GET", str(url))
            if "openfoodfacts.org/api/v2/product/8901262010023" in str(url):
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "status": 1,
                        "product": {
                            "code": "8901262010023",
                            "product_name": "Amul Pasteurised Butter",
                            "brands": "Amul",
                            "countries_tags": ["en:india"],
                            "ingredients_text": "Milk Fat, Common Salt",
                            "nutriments": {
                                "energy-kcal_100g": 722.0,
                                "fat_100g": 80.0,
                                "saturated-fat_100g": 51.0,
                                "sodium-mg_100g": 800.0,
                            },
                        },
                    },
                )
            return httpx.Response(200, request=req, json={"status": 0})

        async def post(self, url, headers=None, json=None):
            req = httpx.Request("POST", str(url))
            if "tavily.com" in str(url):
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "results": [
                            {
                                "title": "Amul Pasteurised Butter 100g - BigBasket",
                                "url": "https://www.bigbasket.com/pd/amul-butter-100g",
                                "content": "Amul Butter 100g. MRP Rs 60. Veg. FSSAI 10012021000071. Energy 722 kcal, Fat 80g, Saturated Fat 51g, Sodium 800mg.",
                            }
                        ]
                    },
                )
            assert json["messages"][0]["content"] is INDIAN_FOOD_LOOKUP_PROMPT
            seen_llm_user_payloads.append(json["messages"][1]["content"])
            return httpx.Response(
                200,
                request=req,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json_lib.dumps(
                                    {
                                        "product_type": "food",
                                        "product_name": "Amul Pasteurised Butter",
                                        "brand": "Amul",
                                        "category": "Butter",
                                        "barcode": "8901262010023",
                                        "ingredients": ["Milk Fat", "Common Salt"],
                                        "allergens": ["Milk"],
                                        "nutrition_per_100g": {
                                            "energy_kcal": 722.0,
                                            "total_fat_g": 80.0,
                                            "saturated_fat_g": 51.0,
                                            "sodium_mg": 800.0,
                                        },
                                        "food_compliance": {
                                            "fssai_license": "10012021000071",
                                            "veg_non_veg_mark": "veg",
                                            "mrp": "₹60.00",
                                            "net_quantity": "100 g",
                                            "manufacturer_name": "GCMMF Ltd",
                                        },
                                        "match_confidence": "high",
                                    }
                                )
                            }
                        }
                    ]
                },
            )

    json_lib = json
    monkeypatch.setattr("app.services.off_client.httpx.AsyncClient", ButterClient)
    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", ButterClient)

    res = client.post(
        "/api/v1/analyze/",
        headers=headers,
        json={"barcode": "8901262010023", "category": "auto"},
    )
    assert res.status_code == 200, res.text
    body = res.json()

    # Catalog context (OFF fields) was passed into the LLM prompt
    assert len(seen_llm_user_payloads) == 1
    assert "catalog_record" in seen_llm_user_payloads[0]
    assert "Milk Fat, Common Salt" in seen_llm_user_payloads[0]

    assert body["score_status"] == "ok"
    assert body["nutri_score"] in {"D", "E"}
    assert body["nutrition_per_100g"]["sodium_mg"] == 800.0
    assert body["nutrition_per_100g"]["salt_g"] == pytest.approx(2.0, rel=1e-4)
    assert body["nutrition_per_100g"]["fiber_g"] == 0.0
    assert body["nutrition_per_100g"]["carbohydrates_g"] == 0.0
    assert body["nutrition_per_100g"]["protein_g"] == 0.0
    assert body["fssai_license"] == "10012021000071"
    assert body["veg_non_veg_mark"] == "veg"


def test_cosmetic_sunscreen_does_not_run_food_nutrition_defaults(client, monkeypatch, tmp_path):
    get_vision_cache().clear()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-test-sunscreen")
    headers = _auth_headers(client, "sunscreen")

    class SunscreenClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            sys_prompt = json["messages"][0]["content"]
            if "verbatim packaging label transcriber" in sys_prompt:
                return _fake_chat_resp(
                    '{"front_panel": "SunShield SPF 50 PA++++ Sunscreen 50 g", '
                    '"ingredients": "Aqua, Zinc Oxide, Milk Protein, Glycerin, Parfum", '
                    '"legal_block": "MRP Rs 499.00 Net Wt 50 g M-COS/2023/90 For external use only", '
                    '"detected_product_type": "cosmetics", "image_quality_ok": true}'
                )
            assert sys_prompt is INDIAN_COSMETIC_LOOKUP_PROMPT
            return _fake_chat_resp(
                json_lib.dumps(
                    {
                        "product_type": "cosmetics",
                        "product_name": "SunShield SPF 50 Sunscreen",
                        "brand": "SunShield",
                        "category": "Sunscreen",
                        "ingredients": ["Aqua", "Zinc Oxide", "Milk Protein", "Glycerin", "Parfum"],
                        "active_ingredients": ["Zinc Oxide"],
                        "fragrance_and_allergens": ["Parfum"],
                        "spf_or_pa_rating": "SPF 50 PA++++",
                        "cosmetic_compliance": {
                            "cdsco_license": "M-COS/2023/90",
                            "mrp": "₹499.00",
                            "net_quantity": "50 g",
                            "pao_months": "12M",
                            "warnings_and_precautions": ["For external use only"],
                        },
                        "match_confidence": "high",
                    }
                )
            )

    json_lib = json
    monkeypatch.setattr("safescan_engines.llm_client.httpx.AsyncClient", SunscreenClient)

    res = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files=[("files", ("sunscreen.jpg", _make_jpeg_bytes(330, 250), "image/jpeg"))],
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["product_type"] == "cosmetics"
    assert body["category"] == "cosmetic"
    assert body["nutrition_per_100g"] is None
    assert body["nutrition_facts"] == {}
    assert body["nutri_score"] is None
    assert body["score_assumptions"] == []
    assert body["cdsco_license"] == "M-COS/2023/90"


def test_front_panel_food_scan_auto_discovers_ingredients_preserving_mrp_and_batch(
    client, monkeypatch, tmp_path
):
    get_vision_cache().clear()
    clear_web_lookup_cache()
    get_name_search_cache().clear()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-test-maggi")
    headers = _auth_headers(client, "maggi-front")

    async def fake_search_web_snippets(queries, **kwargs):
        return [
            {
                "title": "Maggi 2-Minute Masala Noodles - BigBasket",
                "url": "https://www.bigbasket.com/pd/maggi-masala-noodles",
                "snippet": (
                    "Ingredients: Refined Wheat Flour (Maida), Palm Oil, Salt, "
                    "Flavour Enhancer (INS 635), Spices. Energy 427 kcal, Protein 8g, Sodium 820mg."
                ),
            }
        ]

    async def fake_enrich(snippets, **kwargs):
        return snippets

    monkeypatch.setattr("safescan_engines.web_lookup.search_web_snippets", fake_search_web_snippets)
    monkeypatch.setattr("safescan_engines.web_lookup.enrich_snippets_with_full_pages", fake_enrich)

    class MaggiClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            sys_prompt = json["messages"][0]["content"]
            user_prompt = json["messages"][1]["content"]
            if "verbatim packaging label transcriber" in sys_prompt:
                return _fake_chat_resp(
                    '{"front_panel": "Maggi 2-Minute Masala Noodles", '
                    '"legal_block": "MRP Rs 14.00 Batch No B2026X", '
                    '"detected_product_type": "food", "image_quality_ok": true}'
                )
            if "BigBasket" in str(user_prompt):
                return _fake_chat_resp(
                    json_lib.dumps(
                        {
                            "product_type": "food",
                            "product_name": "Maggi 2-Minute Masala Noodles",
                            "brand": "Maggi",
                            "category": "Instant Noodles",
                            "ingredients": [
                                "Refined Wheat Flour (Maida)",
                                "Palm Oil",
                                "Salt",
                                "Flavour Enhancer (INS 635)",
                            ],
                            "ingredients_raw": "Refined Wheat Flour (Maida), Palm Oil, Salt, Flavour Enhancer (INS 635)",
                            "allergens": ["Wheat"],
                            "nutrition_per_100g": {
                                "energy_kcal": 427.0,
                                "protein_g": 8.0,
                                "carbohydrates_g": 63.5,
                                "total_sugars_g": 2.0,
                                "total_fat_g": 15.7,
                                "saturated_fat_g": 6.8,
                                "sodium_mg": 820.0,
                            },
                            "food_compliance": {
                                "mrp": "₹15.00",
                                "net_quantity": "70 g",
                                "fssai_license": "10012011000168",
                                "veg_non_veg_mark": "veg",
                            },
                            "match_confidence": "high",
                        }
                    )
                )
            # Vision Pass 2 front-panel extraction (no variant/net_quantity, no ingredients, photo MRP=₹14.00, batch=B2026X)
            return _fake_chat_resp(
                json_lib.dumps(
                    {
                        "product_name": {"value": "Maggi 2-Minute Masala Noodles", "confidence": "high"},
                        "brand": {"value": "Maggi", "confidence": "high"},
                        "category": {"value": "food", "confidence": "high"},
                        "mrp": {"value": "₹14.00", "confidence": "high"},
                        "batch_number": {"value": "B2026X", "confidence": "high"},
                    }
                )
            )

    json_lib = json
    monkeypatch.setattr("safescan_engines.llm_client.httpx.AsyncClient", MaggiClient)

    res = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files=[("files", ("maggi_front.jpg", _make_jpeg_bytes(350, 260), "image/jpeg"))],
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert "Refined Wheat Flour (Maida)" in body["ingredients"]
    assert "Flavour Enhancer (INS 635)" in body["ingredients"]
    assert body["ingredients_raw"] == "Refined Wheat Flour (Maida), Palm Oil, Salt, Flavour Enhancer (INS 635)"
    assert "Ingredients enriched via Indian product lookup" in body["extraction_notes"]
    # Photo-extracted MRP and batch number must NEVER be overwritten by web lookup's ₹15.00
    assert body["legal_metrology"]["mrp"] is not None
    assert "14" in body["legal_metrology"]["mrp"]
    assert "15" not in body["legal_metrology"]["mrp"]
    assert body["legal_metrology"]["batch_number"] == "B2026X"
    assert body["fssai_license"] == "10012011000168"


def test_front_panel_amul_milk_discovers_ingredients_and_imputes_zero_fiber_salt(
    client, monkeypatch, tmp_path
):
    get_vision_cache().clear()
    clear_web_lookup_cache()
    get_name_search_cache().clear()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-test-amul-disc")
    headers = _auth_headers(client, "amul-front")

    async def fake_search_web_snippets(queries, **kwargs):
        return [
            {
                "title": "Amul Taaza Toned Milk - BigBasket",
                "url": "https://www.bigbasket.com/pd/amul-taaza-toned-milk",
                "snippet": (
                    "Amul Taaza Toned Milk 1 L. Ingredients: Pasteurized Toned Milk. "
                    "Nutrition per 100ml: Energy 58 kcal, Protein 3.0g, Carbohydrates 4.7g, "
                    "Total Sugars 4.7g, Total Fat 3.0g, Saturated Fat 2.0g. Veg. FSSAI 10012021000071."
                ),
            }
        ]

    async def fake_enrich(snippets, **kwargs):
        return snippets

    monkeypatch.setattr("safescan_engines.web_lookup.search_web_snippets", fake_search_web_snippets)
    monkeypatch.setattr("safescan_engines.web_lookup.enrich_snippets_with_full_pages", fake_enrich)

    class AmulDiscClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            sys_prompt = json["messages"][0]["content"]
            user_prompt = json["messages"][1]["content"]
            if "verbatim packaging label transcriber" in sys_prompt:
                return _fake_chat_resp(
                    '{"front_panel": "Amul Taaza Toned Milk", '
                    '"legal_block": "MRP Rs 74.00", '
                    '"detected_product_type": "food", "image_quality_ok": true}'
                )
            if "BigBasket" in str(user_prompt):
                return _fake_chat_resp(
                    json_lib.dumps(
                        {
                            "product_type": "food",
                            "product_name": "Amul Taaza Toned Milk",
                            "brand": "Amul",
                            "category": "Toned Milk",
                            "ingredients": ["Pasteurized Toned Milk"],
                            "ingredients_raw": "Pasteurized Toned Milk",
                            "allergens": ["Milk"],
                            "nutrition_per_100g": {
                                "energy_kcal": 58.0,
                                "protein_g": 3.0,
                                "carbohydrates_g": 4.7,
                                "total_sugars_g": 4.7,
                                "total_fat_g": 3.0,
                                "saturated_fat_g": 2.0,
                            },
                            "food_compliance": {
                                "fssai_license": "10012021000071",
                                "veg_non_veg_mark": "veg",
                            },
                            "match_confidence": "high",
                        }
                    )
                )
            return _fake_chat_resp(
                json_lib.dumps(
                    {
                        "product_name": {"value": "Amul Taaza Toned Milk", "confidence": "high"},
                        "brand": {"value": "Amul", "confidence": "high"},
                        "category": {"value": "food", "confidence": "high"},
                        "mrp": {"value": "₹74.00", "confidence": "high"},
                    }
                )
            )

    json_lib = json
    monkeypatch.setattr("safescan_engines.llm_client.httpx.AsyncClient", AmulDiscClient)

    res = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files=[("files", ("amul_front.jpg", _make_jpeg_bytes(355, 260), "image/jpeg"))],
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ingredients"] == ["Pasteurized Toned Milk"]
    assert body["nutrition_facts"]["fiber_g"] == 0.0
    assert body["nutrition_facts"]["salt_g"] == 0.0
    assert body["nutrition_facts"]["sodium_mg"] == 0.0
    assert body["nutri_score"] in {"A", "B", "C", "D", "E"}
    assert "Ingredients enriched via Indian product lookup" in body["extraction_notes"]
    assert any("fiber = 0g" in note for note in body["score_assumptions"])


def test_front_panel_cosmetic_scan_discovers_inci_and_omits_nutrition(
    client, monkeypatch, tmp_path
):
    get_vision_cache().clear()
    clear_web_lookup_cache()
    get_name_search_cache().clear()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-test-loreal")
    headers = _auth_headers(client, "loreal-front")

    async def fake_search_web_snippets(queries, **kwargs):
        return [
            {
                "title": "L'Oreal Paris Hyaluron Moisture Shampoo - Nykaa",
                "url": "https://www.nykaa.com/loreal-hyaluron-moisture-shampoo",
                "snippet": "INCI: Aqua, Sodium Laureth Sulfate, Sodium Hyaluronate, Salicylic Acid, Parfum. MRP Rs 349.",
            }
        ]

    async def fake_enrich(snippets, **kwargs):
        return snippets

    monkeypatch.setattr("safescan_engines.web_lookup.search_web_snippets", fake_search_web_snippets)
    monkeypatch.setattr("safescan_engines.web_lookup.enrich_snippets_with_full_pages", fake_enrich)

    class LorealClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            sys_prompt = json["messages"][0]["content"]
            user_prompt = json["messages"][1]["content"]
            if "verbatim packaging label transcriber" in sys_prompt:
                return _fake_chat_resp(
                    '{"front_panel": "L\'Oreal Paris Hyaluron Moisture 72H Shampoo", '
                    '"detected_product_type": "cosmetics", "image_quality_ok": true}'
                )
            if "Nykaa" in str(user_prompt):
                return _fake_chat_resp(
                    json_lib.dumps(
                        {
                            "product_type": "cosmetics",
                            "product_name": "Hyaluron Moisture 72H Shampoo",
                            "brand": "L'Oreal Paris",
                            "category": "Shampoo",
                            "ingredients": [
                                "Aqua",
                                "Sodium Laureth Sulfate",
                                "Sodium Hyaluronate",
                                "Salicylic Acid",
                                "Parfum",
                            ],
                            "ingredients_raw": "Aqua, Sodium Laureth Sulfate, Sodium Hyaluronate, Salicylic Acid, Parfum",
                            "active_ingredients": ["Sodium Hyaluronate", "Salicylic Acid"],
                            "fragrance_and_allergens": ["Parfum"],
                            "cosmetic_compliance": {
                                "cdsco_license": "COS-123/2024",
                                "mrp": "₹349.00",
                                "net_quantity": "180 ml",
                            },
                            "match_confidence": "high",
                        }
                    )
                )
            return _fake_chat_resp(
                json_lib.dumps(
                    {
                        "product_name": {"value": "Hyaluron Moisture 72H Shampoo", "confidence": "high"},
                        "brand": {"value": "L'Oreal Paris", "confidence": "high"},
                        "category": {"value": "cosmetic", "confidence": "high"},
                    }
                )
            )

    json_lib = json
    monkeypatch.setattr("safescan_engines.llm_client.httpx.AsyncClient", LorealClient)

    res = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files=[("files", ("loreal_front.jpg", _make_jpeg_bytes(360, 260), "image/jpeg"))],
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["product_type"] == "cosmetics"
    assert "Sodium Hyaluronate" in body["ingredients"]
    assert body["ingredients_raw"] == "Aqua, Sodium Laureth Sulfate, Sodium Hyaluronate, Salicylic Acid, Parfum"
    assert body["cdsco_license"] == "COS-123/2024"
    assert body["legal_metrology"]["mrp"] == "₹349.00"
    assert "Ingredients enriched via Indian product lookup" in body["extraction_notes"]
    assert body["nutrition_per_100g"] is None
    assert body["nutrition_facts"] == {}
    assert body["nutri_score"] is None


def test_empty_cached_postgres_product_not_short_circuited_and_logs_diagnostics(
    client, db_session, monkeypatch, caplog
):
    import logging
    from app.models.product import Product

    clear_product_hot_cache()
    clear_web_lookup_cache()
    get_name_search_cache().clear()
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-test-empty-cache")
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "tvly-test-empty-cache")

    # Pre-seed an incomplete PostgreSQL Product row marked _safescan_web_enriched=True with empty ingredients
    seeded = Product(
        barcode="8901058999999",
        name="Maggi Rich Tomato Ketchup",
        brand="Maggi",
        category="food",
        ingredients_text="",
        off_data=json.dumps(
            {
                "product_name": "Maggi Rich Tomato Ketchup",
                "brands": "Maggi",
                "nutriments": {"energy-kcal_100g": 120.0, "sugars_100g": 24.0},
                "_safescan_web_enriched": True,
            }
        ),
    )
    db_session.add(seeded)
    db_session.commit()

    async def fake_fetch_catalog(barcode: str, category: str = "auto"):
        return None

    monkeypatch.setattr("app.services.product_service.fetch_product", fake_fetch_catalog)

    class KetchupWebClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            req = httpx.Request("POST", str(url))
            if "tavily.com" in str(url):
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "results": [
                            {
                                "title": "Blinkit JS Shell",
                                "url": "https://blinkit.com/prn/maggi-ketchup",
                                "content": "Enable JavaScript to view Blinkit",
                            },
                            {
                                "title": "Maggi Rich Tomato Ketchup 500g - BigBasket",
                                "url": "https://www.bigbasket.com/pd/maggi-tomato-ketchup",
                                "content": "Tomato Ketchup",
                                "raw_content": (
                                    "Ingredients: Water, Tomato Paste (28%), Sugar, Salt, Acetic Acid (INS 260), "
                                    "Stabilizer (INS 415), Spices and Condiments. Per 100g: Energy 120 kcal, Sugars 24g, Sodium 900mg. "
                                    "MRP Rs 110. Net Qty 500 g."
                                ),
                            },
                        ]
                    },
                )
            return _fake_chat_resp(
                json_lib.dumps(
                    {
                        "product_type": "food",
                        "product_name": "Maggi Rich Tomato Ketchup",
                        "brand": "Maggi",
                        "category": "Tomato Ketchup",
                        "ingredients": [
                            "Water",
                            "Tomato Paste (28%)",
                            "Sugar",
                            "Salt",
                            "Acetic Acid (INS 260)",
                        ],
                        "ingredients_raw": "Water, Tomato Paste (28%), Sugar, Salt, Acetic Acid (INS 260)",
                        "nutrition_per_100g": {"energy_kcal": 120.0, "total_sugars_g": 24.0, "sodium_mg": 900.0},
                        "food_compliance": {"mrp": "₹110.00", "net_quantity": "500 g", "veg_non_veg_mark": "veg"},
                        "match_confidence": "high",
                    }
                )
            )

    json_lib = json
    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", KetchupWebClient)

    headers = _auth_headers(client, "empty-cache")
    with caplog.at_level(logging.INFO):
        res_prod = client.get("/api/v1/products/8901058999999")
    assert res_prod.status_code == 200, res_prod.text
    prod_body = res_prod.json()
    assert "Tomato Paste (28%)" in prod_body["ingredients"]
    assert any("[INGREDIENT_LOOKUP] source=web_llm" in rec.message for rec in caplog.records)

    db_session.expire_all()
    refreshed = db_session.query(Product).filter(Product.barcode == "8901058999999").first()
    assert refreshed is not None and "Tomato Paste (28%)" in (refreshed.ingredients_text or "")

    caplog.clear()
    with caplog.at_level(logging.INFO):
        res_an = client.post(
            "/api/v1/analyze/",
            headers=headers,
            json={"barcode": "8901058999999"},
        )
    assert res_an.status_code == 200, res_an.text
    assert "Tomato Paste (28%)" in res_an.json()["ingredients"]
    assert any("[INGREDIENT_LOOKUP]" in rec.message and "ingredients_found=5" in rec.message for rec in caplog.records)


def test_yeast_protein_web_enrichment_computes_nutri_score_and_avoids_false_palm_oil_alert(
    client, db_session, monkeypatch
):
    from app.models.hazard_ingredient import HazardIngredient
    from app.models.user import User

    clear_product_hot_cache()
    clear_web_lookup_cache()
    get_name_search_cache().clear()
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-test-yeast")
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "tvly-test-yeast")

    # Seed Palm Oil in the food hazard catalog + set user preference trigger ["palm oil"]
    if not db_session.query(HazardIngredient).filter(HazardIngredient.name == "Palm Oil").first():
        db_session.add(
            HazardIngredient(
                name="Palm Oil",
                aliases=["palm oil", "palmolein", "edible vegetable oil"],
                category="food",
                hazard_level="moderate",
                regulatory_source="FSSAI",
                reason="Refined vegetable oil",
            )
        )
        db_session.commit()

    headers = _auth_headers(client, "yeast-protein")
    user = db_session.query(User).order_by(User.created_at.desc()).first()
    assert user is not None
    user.ingredient_preferences = ["palm oil"]
    db_session.add(user)
    db_session.commit()

    async def fake_off_name(query: str, *, category: str = "auto", limit: int = 5):
        return []

    monkeypatch.setattr("app.services.name_search_service.search_products_by_name", fake_off_name)

    class YeastProteinWebClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            req = httpx.Request("POST", str(url))
            if "tavily.com" in str(url):
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "results": [
                            {
                                "title": "MuscleBlaze Fermented Yeast Protein Unflavored 1 kg",
                                "url": "https://www.muscleblaze.com/sv/muscleblaze-fermented-yeast-protein",
                                "raw_content": (
                                    "Ingredients: Fermented Yeast Protein Isolate, Silicon Dioxide (INS 551). "
                                    "Also explore our MuscleBlaze Oats & Palm oil free snacks. "
                                    "Nutrition per 100g: Energy 380 kcal, Protein 82 g, Carbohydrates 4 g, Total Fat 1.6 g. "
                                    "Veg. FSSAI 10015064000576. MRP Rs 1999."
                                ),
                            }
                        ]
                    },
                )
            # LLM returns ONLY partial macros (no sugars_g, saturated_fat_g, sodium_mg, fiber_g, fvl_percent)
            return _fake_chat_resp(
                json_lib.dumps(
                    {
                        "resolution_status": "resolved",
                        "match_confidence": "high",
                        "sources": ["https://www.muscleblaze.com/sv/muscleblaze-fermented-yeast-protein"],
                        "extraction": {
                            "product_name": {"value": "MuscleBlaze Fermented Yeast Protein", "confidence": "high", "source": "web_search"},
                            "brand": {"value": "MuscleBlaze", "confidence": "high", "source": "web_search"},
                            "category": {"value": "food", "confidence": "high", "source": "web_search"},
                            "sub_category": {"value": "Protein Powder", "confidence": "high", "source": "web_search"},
                            "ingredients": {
                                "value": ["Fermented Yeast Protein Isolate", "Silicon Dioxide (INS 551)"],
                                "confidence": "high",
                                "source": "web_search",
                            },
                            "nutrition_per_100g": {
                                "value": {
                                    "energy_kcal": 380.0,
                                    "protein_g": 82.0,
                                    "carbohydrates_g": 4.0,
                                    "total_fat_g": 1.6,
                                },
                                "confidence": "high",
                                "source": "web_search",
                            },
                        },
                    }
                )
            )

    json_lib = json
    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", YeastProteinWebClient)

    res = client.post(
        "/api/v1/analyze/",
        headers=headers,
        json={"product_name": "MuscleBlaze Fermented Yeast Protein", "category": "food"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["score_status"] == "ok", f"Expected score_status='ok', got: {body.get('score_reason')} | missing={body.get('missing_score_fields')}"
    assert body["score"] is not None
    assert body["nutri_score"] in {"A", "B", "C", "D", "E"}
    assert body["score_assumptions"]
    assert not any("palm oil" in alert.casefold() for alert in (body.get("personal_alerts") or []))
    assert not any("palm oil" in neg.casefold() for neg in (body.get("negative_points") or []))
