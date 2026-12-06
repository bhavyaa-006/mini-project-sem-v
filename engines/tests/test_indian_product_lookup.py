"""Tests for India-first catalog lookup, concurrent OFF/OBF/OPF coalescing, and Indian Food vs Cosmetics web lookup prompts."""

import asyncio
import json as json_lib

import httpx
import pytest

from safescan_engines.data_sources.normalizer import is_indian_market_product
from safescan_engines.data_sources.off_client import fetch_catalog_concurrent
from safescan_engines.extraction_schema import (
    INDIAN_COSMETIC_LOOKUP_PROMPT,
    INDIAN_FOOD_LOOKUP_PROMPT,
)
from safescan_engines.schemas import ProductDomain
from safescan_engines.web_lookup import lookup_product_on_web_async


def test_is_indian_market_product_signals():
    assert is_indian_market_product(barcode="8901030888001") is True
    assert is_indian_market_product(countries_tags=["en:india"]) is True
    assert is_indian_market_product(brand="Mamaearth") is True
    assert is_indian_market_product(barcode="3017620422003", brand="ForeignBrand", countries_tags=["en:france"]) is False


def test_fetch_catalog_concurrent_merges_stubs_and_prefers_indian_records():
    requested_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested_urls.append(url)
        if "openfoodfacts.org" in url:
            # Incomplete OFF stub claiming food without ingredients
            return httpx.Response(
                200,
                json={
                    "status": 1,
                    "product": {
                        "code": "8901030888111",
                        "product_name": "KeshCare Anti-Hairfall Shampoo",
                        "brands": "Dabur",
                        "countries_tags": ["en:india"],
                    },
                },
            )
        if "openbeautyfacts.org" in url:
            return httpx.Response(
                200,
                json={
                    "status": 1,
                    "product": {
                        "code": "8901030888111",
                        "product_name": "KeshCare Anti-Hairfall Shampoo",
                        "brands": "Dabur",
                        "categories_tags": ["en:shampoos", "en:hair-care"],
                        "countries_tags": ["en:india"],
                        "ingredients_text": "Aqua, Sodium Laureth Sulfate, Cocamidopropyl Betaine, Parfum",
                    },
                },
            )
        if "openproductsfacts.org" in url:
            return httpx.Response(200, json={"status": 0})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)

    async def _run():
        async with httpx.AsyncClient(transport=transport) as client:
            return await fetch_catalog_concurrent("8901030888111", client=client)

    prod = asyncio.run(_run())
    assert prod is not None
    assert len(requested_urls) == 3
    assert prod.domain == ProductDomain.COSMETIC
    assert prod.source == "obf"
    assert prod.nutrients is None
    assert "Sodium Laureth Sulfate" in prod.ingredients_list


def test_indian_cosmetic_890_lookup_uses_cosmetic_prompt_and_tavily_india(monkeypatch):
    seen_tavily: list[dict] = []
    seen_llm_prompts: list[str] = []

    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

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
                                "title": "Plum Onion & Biotin Anti-Hairfall Shampoo 250ml",
                                "url": "https://www.nykaa.com/plum-onion-shampoo",
                                "content": "Ingredients: Aqua, Cocamidopropyl Betaine, Glycerin, Niacinamide, Parfum. MRP ₹399. 250 ml. M-COS/2023/112.",
                            }
                        ]
                    },
                )
            sys_prompt = json["messages"][0]["content"]
            seen_llm_prompts.append(sys_prompt)
            assert json["reasoning_effort"] == "none"
            assert json["response_format"] == {"type": "json_object"}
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
                                        "product_name": "Onion & Biotin Anti-Hairfall Shampoo",
                                        "brand": "Plum",
                                        "category": "Shampoo",
                                        "barcode": "8906118412345",
                                        "match_confidence": "high",
                                        "ingredients": [
                                            "Aqua",
                                            "Cocamidopropyl Betaine",
                                            "Glycerin",
                                            "Niacinamide",
                                            "Parfum",
                                        ],
                                        "active_ingredients": ["Niacinamide", "Biotin"],
                                        "fragrance_and_allergens": ["Parfum"],
                                        "skin_or_hair_type": "Thinning Hair",
                                        "nutrition_per_100g": {"energy_kcal": 99},
                                        "cosmetic_compliance": {
                                            "cdsco_license": "M-COS/2023/112",
                                            "mrp": "₹399.00",
                                            "net_quantity": "250 ml",
                                            "country_of_origin": "India",
                                            "warnings_and_precautions": ["For external use only"],
                                        },
                                        "source_urls": ["https://www.nykaa.com/plum-onion-shampoo"],
                                    }
                                )
                            }
                        }
                    ]
                },
            )

    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", MockAsyncClient)

    res = asyncio.run(
        lookup_product_on_web_async(
            barcode="8906118412345",
            brand="Plum",
            product_name="Onion & Biotin Anti-Hairfall Shampoo",
            tavily_api_key="tvly-test",
            groq_api_key="gsk-test",
        )
    )
    assert len(seen_tavily) == 1
    assert seen_tavily[0]["country"] == "india"
    assert seen_tavily[0]["search_depth"] == "basic"
    assert "INCI" in seen_tavily[0]["query"]
    assert seen_llm_prompts == [INDIAN_COSMETIC_LOOKUP_PROMPT]

    assert res is not None
    assert res.product_type == "cosmetics"
    assert res.nutrition_per_100g == {}
    assert res.fssai_license is None
    assert res.veg_non_veg_mark is None
    assert res.cdsco_license == "M-COS/2023/112"
    assert res.mrp == "₹399.00"
    assert res.net_quantity == "250 ml"
    assert "Cocamidopropyl Betaine" in res.ingredients


def test_indian_food_890_lookup_uses_food_prompt_and_populates_fssai_nutrition(monkeypatch):
    seen_tavily: list[dict] = []
    seen_llm_prompts: list[str] = []

    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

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
                                "title": "Amul Taaza Toned Milk 1 L - BigBasket",
                                "url": "https://www.bigbasket.com/pd/amul-taaza-1l",
                                "content": "Ingredients: Pasteurized Toned Milk. Per 100ml: Energy 243 kJ, Protein 3.0g, Fat 3.0g, Carbs 4.7g, Sodium 50mg. Veg. FSSAI 10012021000071. MRP Rs 74.",
                            }
                        ]
                    },
                )
            sys_prompt = json["messages"][0]["content"]
            seen_llm_prompts.append(sys_prompt)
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
                                        "product_name": "Amul Taaza Toned Milk",
                                        "brand": "Amul",
                                        "category": "Dairy Milk",
                                        "barcode": "8901262010016",
                                        "match_confidence": "high",
                                        "ingredients": ["Pasteurized Toned Milk"],
                                        "allergens": ["Contains Milk"],
                                        "nutrition_per_100g": {
                                            "energy_kj": 243.0,
                                            "protein_g": 3.0,
                                            "total_fat_g": 3.0,
                                            "carbohydrates_g": 4.7,
                                            "sodium_mg": 50.0,
                                        },
                                        "food_compliance": {
                                            "fssai_license": "10012021000071",
                                            "veg_non_veg_mark": "veg",
                                            "mrp": "₹74.00",
                                            "net_quantity": "1 L",
                                            "country_of_origin": "India",
                                        },
                                        "source_urls": ["https://www.bigbasket.com/pd/amul-taaza-1l"],
                                    }
                                )
                            }
                        }
                    ]
                },
            )

    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", MockAsyncClient)

    res = asyncio.run(
        lookup_product_on_web_async(
            barcode="8901262010016",
            brand="Amul",
            product_name="Amul Taaza Toned Milk",
            tavily_api_key="tvly-test",
            groq_api_key="gsk-test",
        )
    )
    assert len(seen_tavily) == 1
    assert seen_tavily[0]["country"] == "india"
    assert seen_llm_prompts == [INDIAN_FOOD_LOOKUP_PROMPT]

    assert res is not None
    assert res.product_type == "food"
    assert res.ingredients == ["Pasteurized Toned Milk"]
    assert res.nutrition_per_100g["energy_kcal"] == pytest.approx(243.0 / 4.184, rel=1e-2)
    assert res.fssai_license == "10012021000071"
    assert res.veg_non_veg_mark == "veg"
    assert res.mrp == "₹74.00"
    assert res.net_quantity == "1 L"
