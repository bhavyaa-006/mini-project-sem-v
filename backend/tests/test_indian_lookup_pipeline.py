"""Backend integration tests for Indian 890 food & cosmetic lookup, concurrent catalog, and stale cache refresh."""

from datetime import datetime, timezone
import json
import uuid

import httpx
import pytest

from app.core.config import settings
from app.models.product import Product
from safescan_engines.extraction_schema import (
    INDIAN_COSMETIC_LOOKUP_PROMPT,
    INDIAN_FOOD_LOOKUP_PROMPT,
)


def _auth_headers(client, prefix: str = "in") -> dict[str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"
    pw = "IndianLookup123!"
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": "India Tester", "email": email, "password": pw},
    )
    assert reg.status_code == 201, reg.text
    login = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_indian_890_shampoo_barcode_concurrent_catalog_and_cosmetic_web_enrichment(
    client, db_session, monkeypatch
):
    headers = _auth_headers(client, "in-cosmetic")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "AIza-test")
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "tvly-test")

    seen_prompts: list[str] = []
    seen_tavily: list[dict] = []

    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None, headers=None):
            req = httpx.Request("GET", str(url))
            u = str(url)
            if "openfoodfacts.org/api/v2/product/8901030999888" in u:
                # Incomplete stub in OFF missing ingredients
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "status": 1,
                        "product": {
                            "code": "8901030999888",
                            "product_name": "Clinic Plus Strong & Long Shampoo",
                            "brands": "Clinic Plus",
                            "countries_tags": ["en:india"],
                        },
                    },
                )
            if "openbeautyfacts.org/api/v2/product/8901030999888" in u:
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "status": 1,
                        "product": {
                            "code": "8901030999888",
                            "product_name": "Clinic Plus Strong & Long Shampoo",
                            "brands": "Clinic Plus",
                            "categories_tags": ["en:shampoos"],
                            "countries_tags": ["en:india"],
                        },
                    },
                )
            return httpx.Response(200, request=req, json={"status": 0})

        async def post(self, url, headers=None, json=None):
            req = httpx.Request("POST", str(url))
            if "tavily.com" in str(url):
                seen_tavily.append(dict(json or {}))
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "results": [
                            {
                                "title": "Clinic Plus Strong & Long Health Shampoo 340ml - Nykaa",
                                "url": "https://www.nykaa.com/clinic-plus-shampoo",
                                "content": "Ingredients: Aqua, Sodium Laureth Sulfate, Dimethiconol, Cocamidopropyl Betaine, Milk Protein, Parfum. MRP ₹240. 340 ml. M-COS/2021/88.",
                            }
                        ]
                    },
                )
            sys_prompt = json["messages"][0]["content"]
            seen_prompts.append(sys_prompt)
            return httpx.Response(
                200,
                request=req,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json_lib.dumps(
                                    {
                                        "product_type": "cosmetics",
                                        "product_name": "Clinic Plus Strong & Long Shampoo",
                                        "brand": "Clinic Plus",
                                        "category": "Shampoo",
                                        "barcode": "8901030999888",
                                        "match_confidence": "high",
                                        "ingredients": [
                                            "Aqua",
                                            "Sodium Laureth Sulfate",
                                            "Dimethiconol",
                                            "Cocamidopropyl Betaine",
                                            "Parfum",
                                        ],
                                        "active_ingredients": ["Milk Protein"],
                                        "fragrance_and_allergens": ["Parfum"],
                                        "cosmetic_compliance": {
                                            "cdsco_license": "M-COS/2021/88",
                                            "mrp": "₹240.00",
                                            "net_quantity": "340 ml",
                                            "country_of_origin": "India",
                                            "warnings_and_precautions": ["For external use only"],
                                        },
                                        "source_urls": ["https://www.nykaa.com/clinic-plus-shampoo"],
                                    }
                                )
                            }
                        }
                    ]
                },
            )

    json_lib = json
    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", MockAsyncClient)
    monkeypatch.setattr("app.services.off_client.httpx.AsyncClient", MockAsyncClient)

    res = client.post(
        "/api/v1/analyze/",
        json={"barcode": "8901030999888", "category": "auto"},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert len(seen_tavily) == 1
    assert seen_tavily[0]["country"] == "india"
    assert seen_prompts == [INDIAN_COSMETIC_LOOKUP_PROMPT]
    assert body["product_type"] == "cosmetics"
    assert body["category"] == "cosmetic"
    assert body["nutrition_per_100g"] is None
    assert body["nutri_score"] is None
    assert "Sodium Laureth Sulfate" in body["ingredients_list"]
    assert body["cdsco_license"] == "M-COS/2021/88"
    assert body["quantity"] == "340 ml"
    assert body["listed_price"] == "₹240.00"


def test_stale_cached_indian_shampoo_refreshes_even_within_daily_ttl(client, db_session, monkeypatch):
    headers = _auth_headers(client, "in-stale")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "AIza-test")
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "tvly-test")

    stale = Product(
        barcode="8901030777666",
        name="Tresemme Keratin Smooth Shampoo",
        brand="Tresemme",
        category="food",
        nutri_score="D",
        ingredients_text="",
        off_data=json.dumps(
            {
                "_safescan_source": "off",
                "_safescan_last_live_check": datetime.now(timezone.utc).isoformat(),
                "product_name": "Tresemme Keratin Smooth Shampoo",
                "brands": "Tresemme",
                "nutriments": {},
            }
        ),
    )
    db_session.add(stale)
    db_session.commit()

    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None, headers=None):
            req = httpx.Request("GET", str(url))
            if "openbeautyfacts.org" in str(url):
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "status": 1,
                        "product": {
                            "code": "8901030777666",
                            "product_name": "Tresemme Keratin Smooth Shampoo",
                            "brands": "Tresemme",
                            "categories_tags": ["en:shampoos"],
                            "countries_tags": ["en:india"],
                            "ingredients_text": "Aqua, Sodium Laureth Sulfate, Dimethiconol, Hydrolyzed Keratin, Parfum",
                            "quantity": "580 ml",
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
                                "title": "Tresemme Keratin Smooth Shampoo 580ml",
                                "url": "https://www.amazon.in/dp/tresemme-580ml",
                                "content": "MRP ₹540. 580 ml. Ingredients: Aqua, Sodium Laureth Sulfate.",
                            }
                        ]
                    },
                )
            assert json["messages"][0]["content"] == INDIAN_COSMETIC_LOOKUP_PROMPT
            return httpx.Response(
                200,
                request=req,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json_lib.dumps(
                                    {
                                        "product_type": "cosmetics",
                                        "product_name": "Tresemme Keratin Smooth Shampoo",
                                        "brand": "Tresemme",
                                        "category": "Shampoo",
                                        "ingredients": ["Aqua", "Sodium Laureth Sulfate", "Dimethiconol", "Hydrolyzed Keratin", "Parfum"],
                                        "cosmetic_compliance": {
                                            "mrp": "₹540.00",
                                            "net_quantity": "580 ml",
                                            "cdsco_license": "M-COS/1999/01",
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
    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", MockAsyncClient)
    monkeypatch.setattr("app.services.off_client.httpx.AsyncClient", MockAsyncClient)

    prod_resp = client.get("/api/v1/products/8901030777666", headers=headers)
    assert prod_resp.status_code == 200, prod_resp.text
    pdata = prod_resp.json()
    assert pdata["category"] == "cosmetic"
    assert pdata["nutri_score"] is None
    assert "Sodium Laureth Sulfate" in pdata["ingredients_text"]


def test_indian_890_food_barcode_routes_to_food_prompt_and_populates_fssai(client, monkeypatch):
    headers = _auth_headers(client, "in-food")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "AIza-test")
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
                                "title": "Britannia NutriChoice Digestive Biscuits 100g - Blinkit",
                                "url": "https://blinkit.com/prn/britannia-nutrichoice",
                                "content": "Ingredients: Whole Wheat Flour, Edible Vegetable Oil, Sugar, Malt Extract, INS 500, INS 322. Energy 484 kcal, Protein 7.9g, Carbs 67g, Sugars 16g, Fat 20.5g, Sodium 320mg. Veg. FSSAI 10015043001129. MRP ₹25. 100 g.",
                            }
                        ]
                    },
                )
            seen_prompts.append(json["messages"][0]["content"])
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
                                        "product_name": "Britannia NutriChoice Digestive Biscuits",
                                        "brand": "Britannia",
                                        "category": "Biscuits",
                                        "barcode": "8901063092129",
                                        "match_confidence": "high",
                                        "ingredients": [
                                            "Whole Wheat Flour",
                                            "Edible Vegetable Oil",
                                            "Sugar",
                                            "INS 500",
                                            "INS 322",
                                        ],
                                        "allergens": ["Contains Wheat (Gluten)"],
                                        "nutrition_per_100g": {
                                            "energy_kcal": 484.0,
                                            "protein_g": 7.9,
                                            "carbohydrates_g": 67.0,
                                            "total_sugars_g": 16.0,
                                            "total_fat_g": 20.5,
                                            "saturated_fat_g": 9.5,
                                            "sodium_mg": 320.0,
                                            "fiber_g": 6.0,
                                        },
                                        "food_compliance": {
                                            "fssai_license": "10015043001129",
                                            "veg_non_veg_mark": "veg",
                                            "mrp": "₹25.00",
                                            "net_quantity": "100 g",
                                            "country_of_origin": "India",
                                        },
                                        "source_urls": ["https://blinkit.com/prn/britannia-nutrichoice"],
                                    }
                                )
                            }
                        }
                    ]
                },
            )

    json_lib = json
    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", MockAsyncClient)
    monkeypatch.setattr("app.services.off_client.httpx.AsyncClient", MockAsyncClient)

    res = client.post(
        "/api/v1/analyze/",
        json={"barcode": "8901063092129", "category": "auto"},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert seen_prompts == [INDIAN_FOOD_LOOKUP_PROMPT]
    assert body["product_type"] == "food"
    assert body["category"] == "food"
    assert "Whole Wheat Flour" in body["ingredients_list"]
    assert body["nutrition_per_100g"]["energy_kcal"] == pytest.approx(484.0)
    assert body["fssai_license"] == "10015043001129"
    assert body["veg_non_veg_mark"] == "veg"
    assert body["listed_price"] == "₹25.00"
    assert body["quantity"] == "100 g"
