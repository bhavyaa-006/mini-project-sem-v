"""Unit tests for deterministic category-based food nutrition default imputation."""

import pytest

from safescan_engines.extraction_schema import (
    INDIAN_COSMETIC_LOOKUP_PROMPT,
    INDIAN_FOOD_LOOKUP_PROMPT,
    FoodExtractionSchema,
    schema_to_product_extraction_result,
)
from safescan_engines.llm_client import LLMCallResult
from safescan_engines.nutrition_defaults import apply_category_nutrition_defaults
from safescan_engines.web_lookup import (
    build_ingredient_discovery_query,
    clear_web_lookup_cache,
    discover_missing_ingredients_async,
    filter_ingredient_search_results,
    ingredients_need_discovery,
    lookup_product_on_web_async,
)


def test_plain_milk_curd_paneer_imputes_fiber_and_salt_without_overwriting_printed_sodium():
    # 1) Amul Taaza Toned Milk omitting fiber and salt/sodium
    milk = {
        "product_type": "food",
        "product_name": "Amul Taaza Toned Milk",
        "brand": "Amul",
        "category": "Toned Milk",
        "ingredients": ["Pasteurized Toned Milk"],
        "nutrition_per_100g": {
            "energy_kcal": 58.0,
            "protein_g": 3.0,
            "carbohydrates_g": 4.7,
            "sugars_g": 4.7,
            "fat_g": 3.0,
            "saturated_fat_g": 2.0,
        },
    }
    res_milk = apply_category_nutrition_defaults(milk)
    assert res_milk.matched_category == "dairy_plain"
    assert milk["nutrition_per_100g"]["fiber_g"] == 0.0
    assert milk["nutrition_per_100g"]["salt_g"] == 0.0
    assert milk["nutrition_per_100g"]["sodium_mg"] == 0.0
    assert milk["nutrition_per_100g"]["trans_fat_g"] == 0.0
    assert milk["nutrition_per_100g"]["added_sugars_g"] == 0.0
    assert any("fiber = 0g" in note for note in milk["score_assumptions"])
    assert any("salt/sodium = 0" in note for note in milk["score_assumptions"])

    # 2) Plain Curd / Dahi with printed natural sodium_mg=45.0 must keep sodium_mg and derive salt_g
    curd = {
        "product_type": "food",
        "product_name": "Mother Dairy Classic Dahi",
        "category": "Curd",
        "ingredients": ["Pasteurized Milk", "Active Culture"],
        "nutrition_per_100g": {
            "energy_kcal": 62.0,
            "protein_g": 3.5,
            "carbohydrates_g": 4.5,
            "sugars_g": 4.5,
            "fat_g": 3.2,
            "saturated_fat_g": 2.1,
            "sodium_mg": 45.0,
        },
    }
    apply_category_nutrition_defaults(curd)
    assert curd["nutrition_per_100g"]["fiber_g"] == 0.0
    assert curd["nutrition_per_100g"]["sodium_mg"] == 45.0
    assert curd["nutrition_per_100g"]["salt_g"] == pytest.approx(0.1125, rel=1e-4)
    assert not any("salt/sodium = 0" in note for note in curd["score_assumptions"])

    # 3) Paneer via FoodExtractionSchema -> ProductExtractionResult
    paneer_schema = FoodExtractionSchema.model_validate(
        {
            "product_type": "food",
            "product_name": "Amul Malai Paneer",
            "brand": "Amul",
            "category": "Paneer",
            "ingredients": ["Milk", "Citric Acid"],
            "nutrition_per_100g": {
                "energy_kcal": 296.0,
                "protein_g": 20.0,
                "carbohydrates_g": 4.5,
                "total_sugars_g": 2.0,
                "total_fat_g": 22.0,
                "saturated_fat_g": 14.0,
            },
        }
    )
    paneer_res = schema_to_product_extraction_result(paneer_schema)
    assert paneer_res.nutrition_per_100g.value is not None
    assert paneer_res.nutrition_per_100g.value["fiber_g"] == 0.0
    assert paneer_res.nutrition_per_100g.value["salt_g"] == 0.0
    assert paneer_res.nutrition_per_100g.value["sodium_mg"] == 0.0
    assert paneer_res.score_assumptions


def test_salted_butter_cheese_and_masala_chaas_retain_sodium_while_setting_fiber_zero():
    salted_butter = {
        "product_type": "food",
        "product_name": "Amul Pasteurised Butter",
        "ingredients": ["Milk Fat", "Common Salt"],
        "nutrition_per_100g": {
            "energy_kcal": 722.0,
            "fat_g": 80.0,
            "saturated_fat_g": 51.0,
            "sodium_mg": 800.0,
        },
    }
    apply_category_nutrition_defaults(salted_butter)
    assert salted_butter["nutrition_per_100g"]["fiber_g"] == 0.0
    assert salted_butter["nutrition_per_100g"]["sodium_mg"] == 800.0
    assert salted_butter["nutrition_per_100g"]["salt_g"] == pytest.approx(2.0, rel=1e-4)

    cheese = {
        "product_type": "food",
        "product_name": "Amul Processed Cheese Slices",
        "ingredients": ["Cheddar Cheese", "Emulsifying Salts", "Common Salt"],
        "nutrition_per_100g": {
            "energy_kcal": 311.0,
            "protein_g": 20.0,
            "fat_g": 25.0,
            "saturated_fat_g": 16.0,
            "carbohydrates_g": 1.5,
            "sugars_g": 0.5,
            "salt_g": 3.0,
        },
    }
    apply_category_nutrition_defaults(cheese)
    assert cheese["nutrition_per_100g"]["fiber_g"] == 0.0
    assert cheese["nutrition_per_100g"]["salt_g"] == 3.0
    assert cheese["nutrition_per_100g"]["sodium_mg"] == pytest.approx(1200.0, rel=1e-4)

    masala_chaas = {
        "product_type": "food",
        "product_name": "Amul Masti Spiced Buttermilk Masala Chaas",
        "ingredients": ["Curd", "Water", "Common Salt", "Spices"],
        "nutrition_per_100g": {
            "energy_kcal": 24.0,
            "protein_g": 1.1,
            "carbohydrates_g": 1.8,
            "sugars_g": 1.5,
            "fat_g": 1.2,
            "saturated_fat_g": 0.8,
            "sodium_mg": 320.0,
        },
    }
    apply_category_nutrition_defaults(masala_chaas)
    assert masala_chaas["nutrition_per_100g"]["fiber_g"] == 0.0
    assert masala_chaas["nutrition_per_100g"]["sodium_mg"] == 320.0
    assert masala_chaas["nutrition_per_100g"]["salt_g"] == pytest.approx(0.8, rel=1e-4)


def test_ghee_oils_honey_water_tea_juice_eggs_and_exclusions():
    ghee = {
        "product_type": "food",
        "product_name": "Amul Pure Ghee",
        "nutrition_per_100g": {"energy_kcal": 897.0, "fat_g": 99.7, "saturated_fat_g": 62.0},
    }
    apply_category_nutrition_defaults(ghee)
    for k in ("fiber_g", "carbohydrates_g", "sugars_g", "added_sugars_g", "protein_g", "sodium_mg", "salt_g"):
        assert ghee["nutrition_per_100g"][k] == 0.0

    honey = {
        "product_type": "food",
        "product_name": "Dabur Pure Honey",
        "nutrition_per_100g": {"energy_kcal": 320.0, "carbohydrates_g": 80.0, "sugars_g": 80.0},
    }
    apply_category_nutrition_defaults(honey)
    for k in ("fiber_g", "fat_g", "saturated_fat_g", "trans_fat_g", "protein_g", "sodium_mg", "salt_g"):
        assert honey["nutrition_per_100g"][k] == 0.0

    water = {
        "product_type": "food",
        "product_name": "Bisleri Packaged Drinking Water",
    }
    apply_category_nutrition_defaults(water)
    for k in ("energy_kcal", "protein_g", "carbohydrates_g", "sugars_g", "fat_g", "saturated_fat_g", "fiber_g", "sodium_mg", "salt_g"):
        assert water["nutrition_per_100g"][k] == 0.0

    tea = {
        "product_type": "food",
        "product_name": "Tata Tea Gold Black Tea Leaves",
        "nutrition_per_100g": {"energy_kcal": 100.0, "protein_g": 15.0, "carbohydrates_g": 10.0},
    }
    apply_category_nutrition_defaults(tea)
    for k in ("fat_g", "saturated_fat_g", "trans_fat_g", "sugars_g", "added_sugars_g", "sodium_mg", "salt_g"):
        assert tea["nutrition_per_100g"][k] == 0.0

    clear_juice = {
        "product_type": "food",
        "product_name": "Real Apple Fruit Juice",
        "nutrition_per_100g": {"energy_kcal": 48.0, "carbohydrates_g": 12.0, "sugars_g": 11.0, "protein_g": 0.1, "sodium_mg": 10.0},
    }
    apply_category_nutrition_defaults(clear_juice)
    assert clear_juice["nutrition_per_100g"]["fiber_g"] == 0.0
    assert clear_juice["nutrition_per_100g"]["fat_g"] == 0.0

    pulpy_juice = {
        "product_type": "food",
        "product_name": "Minute Maid Pulpy Orange Juice",
        "nutrition_per_100g": {"energy_kcal": 45.0, "carbohydrates_g": 11.0},
    }
    res_pulpy = apply_category_nutrition_defaults(pulpy_juice)
    assert res_pulpy.matched_category is None
    assert "fiber_g" not in pulpy_juice["nutrition_per_100g"]

    eggs = {
        "product_type": "food",
        "product_name": "Fresh Farm Eggs",
        "nutrition_per_100g": {"energy_kcal": 143.0, "protein_g": 12.6, "fat_g": 9.5, "saturated_fat_g": 3.1, "sodium_mg": 142.0},
    }
    apply_category_nutrition_defaults(eggs)
    for k in ("fiber_g", "carbohydrates_g", "sugars_g", "added_sugars_g"):
        assert eggs["nutrition_per_100g"][k] == 0.0

    # Compound milk biscuit must NOT impute dairy 0.0 fiber
    milk_biscuit = {
        "product_type": "food",
        "product_name": "Britannia Milk Bikis Biscuits",
        "nutrition_per_100g": {"energy_kcal": 460.0, "protein_g": 7.0},
    }
    res_biscuit = apply_category_nutrition_defaults(milk_biscuit)
    assert res_biscuit.matched_category is None
    assert "fiber_g" not in milk_biscuit["nutrition_per_100g"]


def test_cosmetic_never_runs_food_nutrition_defaults_and_prompts_updated():
    shampoo = {
        "product_type": "cosmetics",
        "product_name": "Clinic Plus Milk Protein Shampoo",
        "ingredients": ["Aqua", "Sodium Laureth Sulfate", "Milk Protein"],
    }
    res = apply_category_nutrition_defaults(shampoo)
    assert res.matched_category is None
    assert shampoo.get("nutrition_per_100g") is None

    assert "Category-Based Nutrient Imputation" in INDIAN_FOOD_LOOKUP_PROMPT
    assert "score_assumptions" in INDIAN_FOOD_LOOKUP_PROMPT
    assert "Strictly exclude food-only fields" in INDIAN_COSMETIC_LOOKUP_PROMPT


@pytest.mark.asyncio
async def test_ingredient_discovery_triggers_queries_and_caches(monkeypatch):
    clear_web_lookup_cache()
    assert ingredients_need_discovery([], product_name="Maggi Masala Noodles", category="food")
    assert ingredients_need_discovery(["Wheat Flour"], product_name="Britannia Good Day Biscuits", category="food")
    assert not ingredients_need_discovery(["Pasteurized Toned Milk"], product_name="Amul Taaza Toned Milk", category="food")
    assert not ingredients_need_discovery(["Wheat Flour", "Sugar", "Salt"], product_name="Marie Gold", category="food")

    food_q = build_ingredient_discovery_query(
        brand="Maggi", product_name="Masala Noodles", barcode="8901058000290", category_hint="food"
    )
    assert food_q == "Maggi Masala Noodles ingredients nutrition India"
    assert "8901058000290" not in food_q
    cosmetic_q = build_ingredient_discovery_query(
        brand="L'Oreal", product_name="Hyaluron Shampoo", category_hint="cosmetics"
    )
    assert cosmetic_q == "L'Oreal Hyaluron Shampoo ingredients INCI"
    barcode_only_q = build_ingredient_discovery_query(barcode="8901058000290")
    assert barcode_only_q == '"8901058000290"'

    search_calls = 0

    async def fake_search_web_snippets(queries, **kwargs):
        nonlocal search_calls
        search_calls += 1
        return [
            {
                "title": "Amul Taaza Toned Milk Ingredients",
                "url": "https://www.bigbasket.com/pd/amul-taaza-milk",
                "snippet": "Ingredients: Pasteurized Toned Milk. Nutrition per 100ml: Energy 58 kcal, Protein 3g, Fat 3g.",
            }
        ]

    async def fake_enrich_snippets(snippets, **kwargs):
        return snippets

    llm_calls = 0

    async def fake_post_chat_json_async(*args, **kwargs):
        nonlocal llm_calls
        llm_calls += 1
        raw_obj = {
            "product_type": "food",
            "product_name": "Amul Taaza Toned Milk",
            "brand": "Amul",
            "category": "Toned Milk",
            "ingredients": ["Pasteurized Toned Milk"],
            "ingredients_raw": "Pasteurized Toned Milk",
            "nutrition_per_100g": {"energy_kcal": 58.0, "protein_g": 3.0, "total_fat_g": 3.0},
            "match_confidence": "high",
        }
        repair_fn = kwargs.get("repair_validator")
        parsed = repair_fn(raw_obj) if callable(repair_fn) else raw_obj
        return LLMCallResult(
            parsed=parsed,
            provider_used="groq",
            model_used="qwen/qwen3.8-27b",
        )

    monkeypatch.setattr("safescan_engines.web_lookup.search_web_snippets", fake_search_web_snippets)
    monkeypatch.setattr("safescan_engines.web_lookup.enrich_snippets_with_full_pages", fake_enrich_snippets)
    monkeypatch.setattr("safescan_engines.web_lookup.post_chat_json_async", fake_post_chat_json_async)

    first = await discover_missing_ingredients_async(
        brand="Amul",
        product_name="Amul Taaza Toned Milk",
        category_hint="food",
        gemini_api_key="gem-test",
    )
    assert first is not None
    assert first.ingredients == ["Pasteurized Toned Milk"]
    assert first.nutrition_per_100g["fiber_g"] == 0.0
    assert first.nutrition_per_100g["salt_g"] == 0.0
    assert "Ingredients enriched via Indian product lookup" in first.extraction_notes
    assert search_calls == 1
    assert llm_calls == 1

    # Second call with identical identity hits TTL cache
    second = await discover_missing_ingredients_async(
        brand="Amul",
        product_name="Amul Taaza Toned Milk",
        category_hint="food",
        gemini_api_key="gem-test",
    )
    assert second is not None
    assert second.ingredients == ["Pasteurized Toned Milk"]
    assert search_calls == 1
    assert llm_calls == 1


@pytest.mark.asyncio
async def test_two_stage_barcode_search_and_blocked_shell_filtering(monkeypatch):
    import json as json_lib
    import httpx

    clear_web_lookup_cache()
    tavily_calls: list[dict] = []
    llm_payloads: list[str] = []

    # Direct filter unit checks: blocked + <150 char non-ingredient results dropped
    all_block_cases = [
        {"title": "Blinkit", "url": "https://blinkit.com/p/1", "content": "Please Enable JavaScript to continue on Blinkit"},
        {"title": "Cloudflare", "url": "https://shop.in/p/2", "content": "Just a moment... Checking your browser"},
        {"title": "Blocked", "url": "https://site.in/p/3", "content": "Access Denied by WAF"},
        {"title": "Zepto", "url": "https://zeptonow.com/p/4", "content": "Buy L'Oreal Shampoo in 10 mins"},
        {
            "title": "INCIDecoder - L'Oreal Paris Hyaluron Shampoo",
            "url": "https://incidecoder.com/products/loreal-hyaluron-shampoo",
            "content": "Full INCI list on INCIDecoder",
            "raw_content": (
                "Ingredients: Aqua / Water, Sodium Laureth Sulfate, Glycol Distearate, "
                "Sodium Hyaluronate, Salicylic Acid, Cocamidopropyl Betaine, Parfum / Fragrance. "
                "MRP Rs 349. Net Qty 180 ml."
            ),
        },
    ]
    filtered = filter_ingredient_search_results(all_block_cases, min_chars=150)
    assert len(filtered) == 1
    assert filtered[0]["url"] == "https://incidecoder.com/products/loreal-hyaluron-shampoo"
    raw_hits = [all_block_cases[0], all_block_cases[1], all_block_cases[3], all_block_cases[4]]

    class TwoStageClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            req = httpx.Request("POST", str(url))
            if "tavily.com" in str(url):
                tavily_calls.append(dict(json or {}))
                if len(tavily_calls) == 1:
                    # Stage 1: barcode -> product name resolution
                    assert json["max_results"] == 3
                    assert json["include_raw_content"] is False
                    assert "8901526200010" in json["query"]
                    return httpx.Response(
                        200,
                        request=req,
                        json={
                            "results": [
                                {
                                    "title": "Buy L'Oreal Paris Hyaluron Moisture Shampoo 180ml Online | Nykaa",
                                    "url": "https://www.nykaa.com/loreal-hyaluron",
                                    "content": "Shop L'Oreal Paris Hyaluron Moisture Shampoo 180ml",
                                }
                            ]
                        },
                    )
                # Stage 2: name -> ingredients with markdown, without barcode constraint
                assert json["include_raw_content"] == "markdown"
                assert "8901526200010" not in json["query"]
                assert "ingredients" in json["query"].casefold()
                return httpx.Response(200, request=req, json={"results": raw_hits})

            user_msg = json["messages"][1]["content"]
            llm_payloads.append(user_msg)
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
                                        "product_name": "L'Oreal Paris Hyaluron Moisture Shampoo",
                                        "brand": "L'Oreal Paris",
                                        "category": "Shampoo",
                                        "ingredients": [
                                            "Aqua / Water",
                                            "Sodium Laureth Sulfate",
                                            "Sodium Hyaluronate",
                                            "Salicylic Acid",
                                            "Parfum / Fragrance",
                                        ],
                                        "cosmetic_compliance": {"mrp": "₹349.00", "net_quantity": "180 ml"},
                                        "match_confidence": "high",
                                    }
                                )
                            }
                        }
                    ]
                },
            )

    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", TwoStageClient)

    res = await lookup_product_on_web_async(
        barcode="8901526200010",
        tavily_api_key="tvly-test",
        gemini_api_key="gem-test",
    )
    assert res is not None
    assert len(tavily_calls) == 2
    assert len(llm_payloads) == 1
    assert "Access Denied" not in llm_payloads[0]
    assert "Enable JavaScript" not in llm_payloads[0]
    assert "Just a moment" not in llm_payloads[0]
    assert "zeptonow.com" not in llm_payloads[0]
    assert "Sodium Hyaluronate" in res.ingredients


def test_protein_supplement_defaults_and_no_false_palm_oil_alert():
    from safescan_engines.health.ingredient_matcher import HazardEntry
    from safescan_engines.health.personal_flags import check_personal_flags
    from safescan_engines.schemas import ProductDomain, SeverityTier

    # Unflavored yeast protein with only core macros -> zero sugar, zero fiber, 0.5*fat sat fat, 100mg sodium, 0% fvl
    yeast = {
        "product_type": "food",
        "product_name": "Naturaltein Unflavored Fermented Yeast Protein",
        "brand": "Naturaltein",
        "category": "Protein Powder",
        "ingredients": ["Fermented Yeast Protein", "Natural Identical Flavoring"],
        "nutrition_per_100g": {
            "energy_kcal": 380.0,
            "protein_g": 82.0,
            "carbohydrates_g": 4.0,
            "total_fat_g": 1.6,
        },
    }
    res_yeast = apply_category_nutrition_defaults(yeast)
    assert res_yeast.matched_category == "protein_supplement"
    nutr = yeast["nutrition_per_100g"]
    assert nutr["fvl_percent"] == 0.0
    assert nutr["fiber_g"] == 0.0
    assert nutr["saturated_fat_g"] == pytest.approx(0.8, rel=1e-4)
    assert nutr["sugars_g"] == 0.0
    assert nutr["sodium_mg"] == 100.0
    assert any("fruit/veg/legume = 0%" in note for note in yeast["score_assumptions"])
    assert any("sodium_mg = 100.0" in note for note in yeast["score_assumptions"])

    # Flavored whey with carbs > 0 derives sugars = round(carbs * 0.3, 2), skips fiber=0 when inulin present
    whey_inulin = {
        "product_type": "food",
        "product_name": "MuscleBlaze Biozyme Whey Protein Chocolate",
        "ingredients": ["Whey Protein Concentrate", "Cocoa Powder", "Inulin Fiber"],
        "nutrition_per_100g": {
            "energy_kcal": 395.0,
            "protein_g": 75.0,
            "carbohydrates_g": 10.0,
            "total_fat_g": 5.0,
        },
    }
    apply_category_nutrition_defaults(whey_inulin)
    assert whey_inulin["nutrition_per_100g"]["sugars_g"] == pytest.approx(3.0, rel=1e-4)
    assert "fiber_g" not in whey_inulin["nutrition_per_100g"]

    # Catalog containing Palm Oil must NOT trigger alert when Palm Oil is absent from ingredients
    catalog = [
        HazardEntry(
            canonical_name="Palm Oil",
            aliases=["palm oil", "palmolein", "refined palm oil"],
            severity=SeverityTier.MODERATE,
            domain=ProductDomain.FOOD,
            reason="High saturated fat vegetable oil",
        )
    ]
    alerts = check_personal_flags(
        ["Fermented Yeast Protein", "Natural Identical Flavoring"],
        [],
        ["palm oil"],
        catalog,
    )
    assert alerts == []
