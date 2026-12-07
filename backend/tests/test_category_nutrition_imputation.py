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
