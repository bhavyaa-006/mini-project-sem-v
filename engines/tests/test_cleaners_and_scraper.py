"""Unit tests for full-page Markdown/HTML/JSON-LD extraction and deterministic cleaners post-processor."""

import asyncio
import json as json_lib

import httpx

from safescan_engines.cleaners import (
    clean_lookup_record,
    clean_nullable_scalar,
    clean_product_title_and_brand,
    format_mrp_rupees,
    format_net_quantity,
    sanitize_ingredients_list,
)
from safescan_engines.extraction_schema import (
    INDIAN_COSMETIC_LOOKUP_PROMPT,
    INDIAN_FOOD_LOOKUP_PROMPT,
)
from safescan_engines.web_lookup import (
    WebProductExtraction,
    build_web_search_queries,
    enrich_snippets_with_full_pages,
    extract_clean_html_body,
    extract_json_ld_products,
    lookup_product_on_web_async,
    web_extraction_to_off_payload,
)


def test_cleaners_strip_seo_noise_non_ingredients_and_null_sentinels():
    title, brand = clean_product_title_and_brand(
        "Buy Minimalist 10% Niacinamide Face Serum Online at Best Price in India | Nykaa - Pack of 1",
        "Minimalist | Amazon.in",
    )
    assert title == "Minimalist 10% Niacinamide Face Serum"
    assert brand == "Minimalist"

    cleaned_ings = sanitize_ingredients_list(
        [
            "Key Ingredients: Aqua",
            "Niacinamide.",
            "niacinamide",
            "Glycerin;",
            "MRP: ₹599",
            "Rs. 599",
            "FSSAI Lic No 10012011000168",
            "Batch No B12",
            "https://www.nykaa.com",
            "www.minimalist.in",
        ]
    )
    assert cleaned_ings == ["Aqua", "Niacinamide", "Glycerin"]

    assert format_mrp_rupees("Rs. 349.00") == "₹349"
    assert format_mrp_rupees("INR 599") == "₹599"
    assert format_mrp_rupees("N/A") is None
    assert format_net_quantity("180ml") == "180 ml"
    assert format_net_quantity("250gms") == "250 g"
    assert clean_nullable_scalar("See pack") is None
    assert clean_nullable_scalar("Not Available") is None

    rec = clean_lookup_record(
        {
            "product_name": "Buy Dove Cream Beauty Bar Soap Online | BigBasket",
            "brand": "Dove - Pack of 1",
            "ingredients": ["Ingredients: Sodium Lauroyl Isethionate.", "Aqua", "aqua", "MRP ₹75"],
            "mrp": "Rs. 75.00",
            "net_quantity": "100gm",
            "cdsco_license": "N/A",
            "manufacturer_address": "See pack",
            "source_urls": ["https://www.bigbasket.com/pd/dove-bar"],
        },
        sources=["openbeautyfacts"],
    )
    assert rec["product_name"] == "Dove Cream Beauty Bar Soap"
    assert rec["brand"] == "Dove"
    assert rec["ingredients"] == ["Sodium Lauroyl Isethionate", "Aqua"]
    assert rec["mrp"] == "₹75"
    assert rec["net_quantity"] == "100 g"
    assert rec["cdsco_license"] is None
    assert rec["manufacturer_address"] is None
    assert rec["sources"] == ["openbeautyfacts", "https://www.bigbasket.com/pd/dove-bar"]


def test_site_scoped_indian_queries_and_html_json_ld_extraction():
    cosm_q = build_web_search_queries(
        barcode="8901030888999",
        brand="Mamaearth",
        product_name="Onion Shampoo",
        domain="cosmetics",
        is_indian=True,
        include_site_scope=True,
    )
    assert "site:nykaa.com OR site:purplle.com OR site:tirabeauty.com OR site:amazon.in OR site:1mg.com" in cosm_q[0]
    assert "India ingredients mrp" in cosm_q[1]

    food_q = build_web_search_queries(
        barcode="8901491101837",
        brand="Lay's",
        product_name="Magic Masala",
        domain="food",
        is_indian=True,
        include_site_scope=True,
    )
    assert "site:bigbasket.com OR site:blinkit.com OR site:zeptonow.com OR site:amazon.in OR site:jiomart.com" in food_q[0]
    assert "India ingredients nutrition fssai mrp" in food_q[1]

    sample_html = """
    <html>
      <head>
        <script type="application/ld+json">
          {
            "@context": "https://schema.org",
            "@type": "Product",
            "name": "Buy Mamaearth Onion Hair Fall Shampoo Online | Nykaa",
            "brand": {"@type": "Brand", "name": "Mamaearth"},
            "gtin13": "8901030888999",
            "description": "Reduces hair fall cleanly.",
            "offers": {"@type": "Offer", "priceCurrency": "INR", "price": "349"}
          }
        </script>
        <style>.hidden { display: none; }</style>
      </head>
      <body>
        <nav>Menu Home Categories</nav>
        <main>
          <h1>Mamaearth Onion Shampoo 250ml</h1>
          <p>Ingredients: Aqua, Cocamidopropyl Betaine, Glycerin, Onion Seed Oil, Biotin, Parfum.</p>
          <p>Net Quantity: 250ml. CDSCO Mfg Lic No: M-COS/2020/412. For external use only.</p>
        </main>
        <section class="customer-reviews">Great product 5 stars!</section>
        <footer>Copyright Nykaa</footer>
      </body>
    </html>
    """
    ld = extract_json_ld_products(sample_html)
    assert len(ld) == 1
    assert ld[0]["gtin13"] == "8901030888999"
    assert ld[0]["price_inr"] == "₹349"
    body = extract_clean_html_body(sample_html)
    assert "Cocamidopropyl Betaine" in body
    assert "Copyright Nykaa" not in body
    assert "Great product 5 stars" not in body
    assert "Menu Home Categories" not in body


def test_full_page_html_and_markdown_enrichment_from_mocked_nykaa_and_bigbasket(monkeypatch):
    nykaa_html = """
    <html><body>
      <script type="application/ld+json">
        {"@type": "Product", "name": "ScalpPure Onion Shampoo", "brand": {"@type": "Brand", "name": "ScalpPure"}, "offers": {"priceCurrency": "INR", "price": "399"}}
      </script>
      <div class="product-details">
        <p>Ingredients: Aqua, Sodium Lauroyl Methyl Isethionate, Cocamidopropyl Betaine, Niacinamide, Onion Extract, Parfum.</p>
        <p>Net Qty: 250ml | Mfg Lic: M-COS/2022/908 | For external use only.</p>
      </div>
    </body></html>
    """

    seen_llm_contents: list[str] = []

    class MockClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, headers=None, timeout=None):
            req = httpx.Request("GET", str(url))
            return httpx.Response(200, request=req, headers={"content-type": "text/html"}, text=nykaa_html)

        async def post(self, url, headers=None, json=None):
            req = httpx.Request("POST", str(url))
            if "tavily.com" in str(url):
                assert json["include_raw_content"] == "markdown"
                assert json["search_depth"] == "basic"
                assert json["country"] == "india"
                # Return empty raw_content to force concurrent direct HTML + JSON-LD fetch fallback
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "results": [
                            {
                                "title": "Buy ScalpPure Onion Shampoo Online | Nykaa",
                                "url": "https://www.nykaa.com/scalppure-onion-shampoo",
                                "content": "Short snippet without full INCI list",
                            }
                        ]
                    },
                )
            assert json["messages"][0]["content"] == INDIAN_COSMETIC_LOOKUP_PROMPT
            seen_llm_contents.append(json["messages"][1]["content"])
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
                                        "product_name": "Buy ScalpPure Onion Shampoo Online at Best Price in India | Nykaa",
                                        "brand": "ScalpPure - Pack of 1",
                                        "category": "Shampoo",
                                        "match_confidence": "high",
                                        "ingredients": [
                                            "Key Ingredients: Aqua",
                                            "Sodium Lauroyl Methyl Isethionate.",
                                            "Cocamidopropyl Betaine",
                                            "Niacinamide",
                                            "Onion Extract",
                                            "Parfum",
                                            "MRP ₹399",
                                        ],
                                        "active_ingredients": ["Niacinamide"],
                                        "cosmetic_compliance": {
                                            "cdsco_license": "M-COS/2022/908",
                                            "mrp": "Rs. 399.00",
                                            "net_quantity": "250ml",
                                            "consumer_care": "See pack",
                                        },
                                        "source_urls": ["https://www.nykaa.com/scalppure-onion-shampoo"],
                                    }
                                )
                            }
                        }
                    ]
                },
            )

    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", MockClient)

    res = asyncio.run(
        lookup_product_on_web_async(
            barcode="8901030111222",
            brand="ScalpPure",
            product_name="ScalpPure Onion Shampoo",
            tavily_api_key="tvly-test",
            groq_api_key="gsk-test",
        )
    )
    assert len(seen_llm_contents) == 1
    # Full HTML/JSON-LD content was forwarded to Groq
    assert "Sodium Lauroyl Methyl Isethionate" in seen_llm_contents[0]
    assert "M-COS/2022/908" in seen_llm_contents[0]

    assert res is not None
    assert res.product_name == "ScalpPure Onion Shampoo"
    assert res.brand == "ScalpPure"
    assert res.mrp == "₹399"
    assert res.net_quantity == "250 ml"
    assert res.cdsco_license == "M-COS/2022/908"
    assert "MRP ₹399" not in res.ingredients
    assert res.sources == ["https://www.nykaa.com/scalppure-onion-shampoo"]

    payload = web_extraction_to_off_payload(res, barcode="8901030111222")
    assert payload["sources"] == ["https://www.nykaa.com/scalppure-onion-shampoo"]
    assert payload["_safescan_cosmetic_compliance"].get("consumer_care") is None


def test_tavily_markdown_full_page_populates_indian_food_bigbasket_record(monkeypatch):
    seen_llm_contents: list[str] = []

    class MarkdownFoodClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            req = httpx.Request("POST", str(url))
            if "tavily.com" in str(url):
                assert json["include_raw_content"] == "markdown"
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "results": [
                            {
                                "title": "Buy Britannia Marie Gold Biscuits Online at Best Price | BigBasket",
                                "url": "https://www.bigbasket.com/pd/britannia-marie-gold-250g",
                                "content": "Marie Gold Biscuits",
                                "raw_content": (
                                    "# Britannia Marie Gold\n"
                                    "Ingredients: Refined Wheat Flour (Maida), Sugar, Edible Vegetable Oil, Invert Sugar Syrup, Milk Solids, INS 500(ii), INS 322.\n"
                                    "Nutrition per 100g: Energy 442 kcal, Protein 8.0g, Carbohydrates 78.5g, Total Sugars 21.0g, Total Fat 10.6g, Sodium 340mg.\n"
                                    "FSSAI Lic No: 10015043001129. MRP Rs 40.00. Net Weight: 250gms."
                                ),
                            }
                        ]
                    },
                )
            assert json["messages"][0]["content"] == INDIAN_FOOD_LOOKUP_PROMPT
            seen_llm_contents.append(json["messages"][1]["content"])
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
                                        "product_name": "Buy Britannia Marie Gold Biscuits Online at Best Price | BigBasket",
                                        "brand": "Britannia",
                                        "category": "Biscuits",
                                        "ingredients": [
                                            "Ingredients: Refined Wheat Flour (Maida)",
                                            "Sugar.",
                                            "Edible Vegetable Oil",
                                            "INS 500(ii)",
                                            "INS 322",
                                            "FSSAI Lic No 10015043001129",
                                        ],
                                        "nutrition_per_100g": {"energy_kcal": 442.0, "protein_g": 8.0, "total_fat_g": 10.6},
                                        "food_compliance": {
                                            "fssai_license": "10015043001129",
                                            "veg_non_veg_mark": "veg",
                                            "mrp": "Rs. 40.00",
                                            "net_quantity": "250gms",
                                            "batch_number": "Not Available",
                                        },
                                        "source_urls": ["https://www.bigbasket.com/pd/britannia-marie-gold-250g"],
                                        "match_confidence": "high",
                                    }
                                )
                            }
                        }
                    ]
                },
            )

    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", MarkdownFoodClient)

    res = asyncio.run(
        lookup_product_on_web_async(
            barcode="8901063010017",
            brand="Britannia",
            product_name="Marie Gold Biscuits",
            tavily_api_key="tvly-test",
            groq_api_key="gsk-test",
        )
    )
    assert len(seen_llm_contents) == 1
    assert "INS 500(ii)" in seen_llm_contents[0]
    assert "442 kcal" in seen_llm_contents[0]
    assert res is not None
    assert res.product_name == "Britannia Marie Gold Biscuits"
    assert res.mrp == "₹40"
    assert res.net_quantity == "250 g"
    assert res.fssai_license == "10015043001129"
    assert "INS 322" in res.ingredients
    assert "FSSAI Lic No 10015043001129" not in res.ingredients
    assert res.food_compliance.get("batch_number") is None
    assert res.sources == ["https://www.bigbasket.com/pd/britannia-marie-gold-250g"]
