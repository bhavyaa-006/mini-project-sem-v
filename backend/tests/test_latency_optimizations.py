"""Backend latency, hot TTL cache, timeout budget, and stage timing benchmark tests."""

import asyncio
import json
import logging
import uuid

import httpx

from app.core.config import settings
from app.services.product_service import clear_product_hot_cache


def _auth_headers(client, prefix: str = "perf") -> dict[str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"
    pw = "PerfOpt123!"
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Perf Tester", "email": email, "password": pw},
    )
    assert reg.status_code == 201, reg.text
    login = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_hot_ttl_cache_avoids_repeat_catalog_and_web_hops_on_analyze(client, monkeypatch, caplog):
    clear_product_hot_cache()
    caplog.set_level(logging.INFO)
    headers = _auth_headers(client, "hot-cache")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "AIza-test")
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "tvly-test")

    external_calls = {"off": 0, "tavily": 0, "gemini": 0}

    class MockClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None, headers=None):
            if "8906118419991" in str(url):
                external_calls["off"] += 1
            req = httpx.Request("GET", str(url))
            return httpx.Response(200, request=req, json={"status": 0})

        async def post(self, url, headers=None, json=None):
            req = httpx.Request("POST", str(url))
            if "tavily.com" in str(url):
                external_calls["tavily"] += 1
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "results": [
                            {
                                "title": "Plum Green Tea Face Wash 100ml",
                                "url": "https://www.nykaa.com/plum-greentea",
                                "raw_content": "Ingredients: Aqua, Cocamidopropyl Betaine, Glycerin, Camellia Sinensis Leaf Extract. MRP ₹345. Net Qty 100 ml. M-COS/2021/55.",
                            }
                        ]
                    },
                )
            external_calls["gemini"] += 1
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
                                        "product_name": "Plum Green Tea Pore Cleansing Face Wash",
                                        "brand": "Plum",
                                        "category": "Face Wash",
                                        "ingredients": ["Aqua", "Cocamidopropyl Betaine", "Glycerin"],
                                        "cosmetic_compliance": {
                                            "mrp": "₹345",
                                            "net_quantity": "100 ml",
                                            "cdsco_license": "M-COS/2021/55",
                                        },
                                        "match_confidence": "high",
                                    }
                                )
                            }
                        }
                    ]
                },
            )

    import json as json_lib

    monkeypatch.setattr("app.services.off_client.httpx.AsyncClient", MockClient)
    monkeypatch.setattr("safescan_engines.web_lookup.httpx.AsyncClient", MockClient)

    # 1) Cold GET /products/{barcode} populates DB + Hot TTL Cache
    r1 = client.get("/api/v1/products/8906118419991", headers=headers)
    assert r1.status_code == 200, r1.text
    assert external_calls["off"] == 3
    assert external_calls["tavily"] == 1
    assert external_calls["gemini"] == 1

    # 2) Immediate follow-up GET /products/{barcode} and POST /analyze/ hit Hot TTL Cache with 0 external calls
    r2 = client.get("/api/v1/products/8906118419991", headers=headers)
    assert r2.status_code == 200, r2.text
    r3 = client.post(
        "/api/v1/analyze/",
        json={"barcode": "8906118419991", "category": "auto"},
        headers=headers,
    )
    assert r3.status_code == 200, r3.text
    assert external_calls["off"] == 3
    assert external_calls["tavily"] == 1
    assert external_calls["gemini"] == 1
    assert "[TIMING] endpoint=GET /products/8906118419991" in caplog.text
    assert "hot_cache=True" in caplog.text
    assert "[TIMING] endpoint=POST /analyze/" in caplog.text


def test_web_enrichment_budget_timeout_gracefully_returns_catalog_stub(client, monkeypatch):
    clear_product_hot_cache()
    headers = _auth_headers(client, "timeout-guard")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "AIza-test")
    monkeypatch.setattr("app.services.product_service._WEB_ENRICHMENT_BUDGET_SECONDS", 0.05)

    class CatalogStubClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None, headers=None):
            req = httpx.Request("GET", str(url))
            if "openfoodfacts.org" in str(url):
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "status": 1,
                        "product": {
                            "code": "8901491109999",
                            "product_name": "Masala Oats Pouch",
                            "brands": "Saffola",
                            "countries_tags": ["en:india"],
                        },
                    },
                )
            return httpx.Response(200, request=req, json={"status": 0})

    async def slow_web_lookup(**kwargs):
        await asyncio.sleep(0.5)
        return None

    monkeypatch.setattr("app.services.off_client.httpx.AsyncClient", CatalogStubClient)
    monkeypatch.setattr("app.services.product_service.lookup_product_on_web_async", slow_web_lookup)

    res = client.post(
        "/api/v1/analyze/",
        json={"barcode": "8901491109999", "category": "auto"},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    assert res.json()["name"] == "Masala Oats Pouch"
