"""Unit tests for domain-isolated Food (FSSAI) & Cosmetics (CDSCO) schemas, prompts, and routing."""

import asyncio
import io

import httpx
import pytest
from PIL import Image

from safescan_engines.extraction_schema import (
    COSMETIC_EXTRACTION_PROMPT,
    DOMAIN_CLASSIFICATION_PROMPT,
    FOOD_EXTRACTION_PROMPT,
    CosmeticExtractionSchema,
    FoodExtractionSchema,
    detect_domain_from_inputs,
    parse_domain_extraction_dict,
    schema_to_product_extraction_result,
    select_domain_prompt_and_schema,
)
from safescan_engines.legal_metrology.ai_parser import (
    extract_label_with_vision_async,
    parse_ocr_text_with_llm_async,
)
from safescan_engines.web_lookup import (
    extract_web_product_with_llm,
    resolve_product_by_name_with_llm,
)


def _make_jpeg_bytes(width: int = 320, height: int = 240) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (240, 240, 240)).save(buf, format="JPEG")
    return buf.getvalue()


def _fake_chat_resp(content: str, *, url: str = "https://api.groq.com/openai/v1/chat/completions") -> httpx.Response:
    req = httpx.Request("POST", url)
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": content}}]},
        request=req,
    )


def test_cosmetic_schema_has_zero_food_fields_and_strips_leaks():
    # CosmeticExtractionSchema must never define nutrition, FSSAI, or veg/non-veg fields.
    assert "nutrition_per_100g" not in CosmeticExtractionSchema.model_fields
    assert "fssai_license" not in CosmeticExtractionSchema.model_fields
    assert "veg_non_veg_mark" not in CosmeticExtractionSchema.model_fields
    assert "fssai_license" not in CosmeticExtractionSchema.model_fields["cosmetic_compliance"].annotation.model_fields  # type: ignore[union-attr]

    parsed = parse_domain_extraction_dict(
        {
            "product_type": "cosmetics",
            "product_name": "ScalpCare Anti-Dandruff Shampoo",
            "brand": "DermaLeaf",
            "category": "Anti-Dandruff Shampoo",
            "ingredients_raw": "Aqua, Sodium Laureth Sulfate, Zinc Pyrithione, Parfum, Linalool",
            "ingredients": ["Aqua", "Sodium Laureth Sulfate", "Zinc Pyrithione", "Parfum", "Linalool"],
            "active_ingredients": ["Zinc Pyrithione 1%"],
            "fragrance_and_allergens": ["Parfum", "Linalool"],
            "skin_or_hair_type": "Dandruff-Prone Scalp",
            "spf_or_pa_rating": None,
            "nutrition_per_100g": {"energy_kcal": 120},
            "fssai_license": "10012011000168",
            "veg_non_veg_mark": "veg",
            "cosmetic_compliance": {
                "cdsco_license": "M-COS/2021/104",
                "mrp": "₹299.00",
                "net_quantity": "200 ml",
                "pao_months": "12M",
                "directions_for_use": "Massage into wet hair, lather, and rinse thoroughly.",
                "warnings_and_precautions": ["For external use only", "Avoid contact with eyes"],
            },
            "match_confidence": "high",
        },
        "cosmetics",
    )
    assert isinstance(parsed, CosmeticExtractionSchema)
    assert parsed.product_name == "ScalpCare Anti-Dandruff Shampoo"
    assert parsed.active_ingredients == ["Zinc Pyrithione 1%"]
    assert parsed.fragrance_and_allergens == ["Parfum", "Linalool"]
    assert parsed.cosmetic_compliance.cdsco_license == "M-COS/2021/104"
    assert parsed.cosmetic_compliance.pao_months == "12M"

    res = schema_to_product_extraction_result(parsed)
    assert res.category.value == "cosmetic"
    assert res.nutrition_per_100g.value is None
    assert res.fssai_license_number.value is None
    assert res.veg_non_veg_mark.value is None
    assert res.cdsco_license_number.value == "M-COS/2021/104"
    assert res.active_ingredients.value == ["Zinc Pyrithione 1%"]
    assert res.fragrance_and_allergens.value == ["Parfum", "Linalool"]


def test_food_schema_unit_conversions_and_compliance_mapping():
    food = FoodExtractionSchema.model_validate(
        {
            "product_type": "food",
            "product_name": "CrunchBite Choco Biscuits",
            "brand": "CrunchBite",
            "category": "Biscuits",
            "ingredients_raw": "Refined Wheat Flour, Sugar, Vegetable Oil, INS 322, Cocoa Solids",
            "ingredients": ["Refined Wheat Flour", "Sugar", "Vegetable Oil", "INS 322", "Cocoa Solids"],
            "allergens": ["Contains Wheat (Gluten)", "Contains Soy"],
            "nutrition_per_100g": {
                "serving_size": "25g",
                "servings_per_pack": 4,
                "energy_kj": 2092.0,
                "protein_g": 6.4,
                "carbohydrates_g": 68.0,
                "total_sugars_g": 24.0,
                "added_sugars_g": 22.0,
                "total_fat_g": 21.0,
                "saturated_fat_g": 9.5,
                "trans_fat_g": 0.0,
                "fiber_g": 2.4,
                "salt_g": 0.5,
            },
            "food_compliance": {
                "fssai_license": "10012011000999",
                "veg_non_veg_mark": "veg",
                "mrp": "₹40.00",
                "net_quantity": "100 g",
            },
            "extraction_notes": ["Normalized 25g serve nutrition table by 4x to per 100g."],
            "match_confidence": "high",
        }
    )
    assert food.nutrition_per_100g is not None
    assert food.nutrition_per_100g.energy_kcal == pytest.approx(500.0, rel=1e-2)
    assert food.nutrition_per_100g.sodium_mg == pytest.approx(200.0, rel=1e-2)
    flat = food.nutrition_per_100g.to_flat_dict()
    assert flat["fat_g"] == 21.0
    assert flat["sugars_g"] == 24.0
    assert food.food_compliance.fssai_license == "10012011000999"
    assert food.food_compliance.veg_non_veg_mark == "veg"

    # Reverse salt derivation from sodium_mg
    sodium_only = FoodExtractionSchema.model_validate(
        {
            "product_type": "food",
            "product_name": "Salted Crackers",
            "nutrition_per_100g": {"sodium_mg": 400.0},
        }
    )
    assert sodium_only.nutrition_per_100g is not None
    assert sodium_only.nutrition_per_100g.salt_g == pytest.approx(1.0, rel=1e-3)


def test_select_domain_prompt_and_schema_and_keyword_detection():
    food_prompt, food_cls = select_domain_prompt_and_schema("food")
    cosm_prompt, cosm_cls = select_domain_prompt_and_schema("cosmetics")
    assert food_prompt is FOOD_EXTRACTION_PROMPT
    assert food_cls is FoodExtractionSchema
    assert cosm_prompt is COSMETIC_EXTRACTION_PROMPT
    assert cosm_cls is CosmeticExtractionSchema

    assert detect_domain_from_inputs(query="Anti-Dandruff Shampoo 200ml") == "cosmetics"
    assert detect_domain_from_inputs(query="Classic Salted Potato Chips") == "food"
    assert detect_domain_from_inputs(category_hint="cosmetic", product_name="Bar") == "cosmetics"
    assert detect_domain_from_inputs(category_hint="food", product_name="Item") == "food"


def test_vision_two_step_domain_flip_reextracts_under_cosmetic_schema(monkeypatch):
    seen_system_prompts: list[str] = []

    class FlipAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            sys_prompt = json["messages"][0]["content"]
            seen_system_prompts.append(sys_prompt)
            # Pass 1 transcription intentionally has a neutral/ambiguous front panel without keywords
            if "verbatim packaging label transcriber" in sys_prompt:
                return _fake_chat_resp(
                    '{"front_panel": "LuxeGlow Botanicals Elixir 150 ml", "ingredients": null, '
                    '"legal_block": "MRP Rs 450.00 Net Qty 150 ml", "image_quality_ok": true}'
                )
            # Initial Pass 2 (FOOD prompt assumed because no keywords) reveals Aqua + Shampoo -> flip!
            if sys_prompt is FOOD_EXTRACTION_PROMPT:
                return _fake_chat_resp(
                    '{"product_type": "food", "product_name": "LuxeGlow Silk Conditioner", '
                    '"category": "Hair Conditioner", "ingredients": ["Aqua", "Cetearyl Alcohol", "Behentrimonium Chloride", "Dimethicone"], '
                    '"match_confidence": "high"}'
                )
            # Re-extraction must immediately use COSMETIC_EXTRACTION_PROMPT
            assert sys_prompt is COSMETIC_EXTRACTION_PROMPT
            return _fake_chat_resp(
                '{"product_type": "cosmetics", "product_name": "LuxeGlow Silk Conditioner", '
                '"brand": "LuxeGlow", "category": "Hair Conditioner", '
                '"ingredients": ["Aqua", "Cetearyl Alcohol", "Behentrimonium Chloride", "Dimethicone", "Parfum"], '
                '"active_ingredients": ["Hydrolyzed Silk Protein 1%"], '
                '"fragrance_and_allergens": ["Parfum"], '
                '"cosmetic_compliance": {"cdsco_license": "M-COS/991", "mrp": "₹450.00", "net_quantity": "150 ml", "pao_months": "12M"}, '
                '"match_confidence": "high"}'
            )

    monkeypatch.setattr(httpx, "AsyncClient", FlipAsyncClient)

    outcome = asyncio.run(
        extract_label_with_vision_async(
            _make_jpeg_bytes(350, 260),
            groq_api_key="gsk-test",
            use_cache=False,
        )
    )
    assert COSMETIC_EXTRACTION_PROMPT in seen_system_prompts
    assert outcome.structured_extraction is not None
    assert outcome.structured_extraction.category.value == "cosmetic"
    assert outcome.structured_extraction.active_ingredients.value == ["Hydrolyzed Silk Protein 1%"]
    assert outcome.structured_extraction.cdsco_license_number.value == "M-COS/991"
    assert outcome.structured_extraction.pao_months.value == "12M"
    assert outcome.structured_extraction.nutrition_per_100g.value is None
    assert outcome.structured_extraction.veg_non_veg_mark.value is None


def test_text_web_and_ocr_classify_then_extract_domain_specific(monkeypatch):
    calls: list[str] = []

    class TextRouterAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            sys_prompt = json["messages"][0]["content"]
            calls.append(sys_prompt)
            if sys_prompt is DOMAIN_CLASSIFICATION_PROMPT:
                return _fake_chat_resp('{"product_type": "cosmetics"}')
            if sys_prompt is COSMETIC_EXTRACTION_PROMPT:
                return _fake_chat_resp(
                    '{"product_type": "cosmetics", "product_name": "HydraBarrier Dew", '
                    '"category": "Face Serum", "ingredients": ["Aqua", "Niacinamide", "Glycerin"], '
                    '"active_ingredients": ["Niacinamide 5%"], '
                    '"cosmetic_compliance": {"cdsco_license": "RC/COS-55", "mrp": "₹599.00", "net_quantity": "30 ml", "pao_months": "6M"}, '
                    '"match_confidence": "high"}'
                )
            if "COSMETICS - CDSCO" in sys_prompt:
                return _fake_chat_resp(
                    '{"resolution_status": "resolved", "match_confidence": "high", '
                    '"sources": ["https://example.com/serum"], '
                    '"extraction": {"product_name": "HydraBarrier Dew", "category": "Face Serum", '
                    '"ingredients": ["Aqua", "Niacinamide"], "active_ingredients": ["Niacinamide 5%"], '
                    '"cosmetic_compliance": {"cdsco_license": "RC/COS-55", "pao_months": "6M"}}}'
                )
            raise AssertionError(f"Unexpected prompt: {sys_prompt[:80]}")

    monkeypatch.setattr(httpx, "AsyncClient", TextRouterAsyncClient)

    # 1) Bare unknown web text runs classification step -> selects COSMETIC_EXTRACTION_PROMPT
    web_res = asyncio.run(
        extract_web_product_with_llm(
            barcode="8909998887776",
            brand="GlowLab",
            product_name="HydraBarrier Dew",
            snippets=[{"title": "GlowLab HydraBarrier", "url": "https://example.com/dew", "snippet": "30 ml bottle"}],
            groq_api_key="gsk-test",
        )
    )
    assert calls[0] is DOMAIN_CLASSIFICATION_PROMPT
    assert calls[1] is COSMETIC_EXTRACTION_PROMPT
    assert web_res is not None
    assert web_res.product_type == "cosmetics"
    assert web_res.active_ingredients == ["Niacinamide 5%"]
    assert web_res.nutrition_per_100g == {}

    # 2) Bare OCR text with unknown keywords classifies -> COSMETIC_EXTRACTION_PROMPT
    calls.clear()
    ocr_res = asyncio.run(
        parse_ocr_text_with_llm_async(
            "GlowLab HydraBarrier Dew Net Vol 30 ml MRP Rs 599 M-COS/55",
            groq_api_key="gsk-test",
        )
    )
    assert calls[0] is DOMAIN_CLASSIFICATION_PROMPT
    assert calls[1] is COSMETIC_EXTRACTION_PROMPT
    assert ocr_res is not None
    assert ocr_res._structured_extraction is not None
    assert ocr_res._structured_extraction.category.value == "cosmetic"
    assert ocr_res._structured_extraction.active_ingredients.value == ["Niacinamide 5%"]

    # 3) Known cosmetic keyword in name search immediately routes to COSMETICS prompt (1 call, no classifier)
    calls.clear()
    name_res = asyncio.run(
        resolve_product_by_name_with_llm(
            query="GlowLab Face Serum 30ml",
            category_hint="auto",
            catalog_records=[],
            web_snippets=[{"title": "GlowLab Serum", "url": "https://example.com/serum", "snippet": "Niacinamide 5%"}],
            groq_api_key="gsk-test",
        )
    )
    assert len(calls) == 1
    assert "COSMETICS - CDSCO" in calls[0]
    assert name_res is not None and name_res.extraction is not None
    assert name_res.extraction.category.value == "cosmetic"
    assert name_res.extraction.active_ingredients.value == ["Niacinamide 5%"]
    assert name_res.extraction.nutrition_per_100g.value is None
