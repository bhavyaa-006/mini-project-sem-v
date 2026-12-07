"""Unit tests for connection pooling, Tavily skip-scrape fast path, 6k context focusing, and image compression."""

import asyncio
import base64
from io import BytesIO

import httpx
from PIL import Image

from safescan_engines.http_pool import borrow_async_client, close_shared_async_clients
from safescan_engines.ocr.preprocess import prepare_vision_images
from safescan_engines.web_lookup import (
    enrich_snippets_with_full_pages,
    extract_focused_product_context,
    sanitize_web_snippets,
)


def test_pooled_async_client_reuses_instance_and_closes():
    async def _run():
        async with borrow_async_client() as c1:
            async with borrow_async_client() as c2:
                assert c1 is c2
                assert not c1.is_closed
        await close_shared_async_clients()
        assert c1.is_closed

    asyncio.run(_run())


def test_skip_html_scrape_when_tavily_returned_raw_content(monkeypatch):
    get_called = False

    class ForbidGetClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, *args, **kwargs):
            nonlocal get_called
            get_called = True
            raise AssertionError("Should not scrape HTML when Tavily raw_content is present")

    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", ForbidGetClient)

    snippets = [
        {
            "title": "Mamaearth Onion Shampoo",
            "url": "https://www.nykaa.com/onion-shampoo",
            "snippet": "Short snippet",
            "raw_content": "Ingredients: Aqua, Cocamidopropyl Betaine, Onion Extract. MRP ₹349. Net Qty 250 ml.",
        }
    ]
    enriched = asyncio.run(enrich_snippets_with_full_pages(snippets))
    assert get_called is False
    assert "Onion Extract" in enriched[0]["raw_content"]


def test_focused_product_context_and_6000_char_cap():
    noisy_filler = "Review super product delivery fast! " * 300
    full_page = (
        noisy_filler
        + "\nIngredients: Whole Wheat Flour, Sugar, Palm Oil, INS 322.\n"
        + noisy_filler
        + "\nNutrition per 100g: Energy 450 kcal, Protein 7g. MRP Rs 40. FSSAI 10012011000168.\n"
        + noisy_filler
    )
    focused = extract_focused_product_context(full_page, max_chars=2500)
    assert len(focused) <= 2500
    assert "Whole Wheat Flour" in focused
    assert "450 kcal" in focused

    many_pages = [
        {"title": f"Page {i}", "url": f"https://example.com/{i}", "raw_content": full_page}
        for i in range(4)
    ]
    safe = sanitize_web_snippets(
        many_pages,
        max_snippets=4,
        max_body_chars=2500,
        max_total_chars=6000,
    )
    total_chars = sum(len(s["title"]) + len(s["snippet"]) for s in safe)
    assert total_chars <= 6000
    assert len(safe) >= 2


def test_prepare_vision_images_downscales_to_1400px():
    buf = BytesIO()
    Image.new("RGB", (2400, 1600), (235, 235, 235)).save(buf, format="JPEG", quality=95)
    urls = prepare_vision_images(buf.getvalue(), tile_threshold=10**9)
    assert len(urls) == 1
    b64 = urls[0].split(",", 1)[1]
    with Image.open(BytesIO(base64.b64decode(b64))) as out_img:
        assert max(out_img.size) == 1400
