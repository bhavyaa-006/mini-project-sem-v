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
    ingredients_need_discovery,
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
    assert "India ingredients nutrition facts fssai" in food_q
    cosmetic_q = build_ingredient_discovery_query(
        brand="L'Oreal", product_name="Hyaluron Shampoo", category_hint="cosmetics"
    )
    assert "India INCI ingredients composition" in cosmetic_q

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
        groq_api_key="gsk-test",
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
        groq_api_key="gsk-test",
    )
    assert second is not None
    assert second.ingredients == ["Pasteurized Toned Milk"]
    assert search_calls == 1
    assert llm_calls == 1
