"""Contract tests verifying backend payloads match Flutter DTO top-level keys."""

import io
import json
import uuid

import httpx
from PIL import Image

from app.core.config import settings
from safescan_engines.legal_metrology.ai_parser import get_vision_cache


def _auth_headers(client, prefix: str = "fc") -> dict[str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"
    pw = "ContractPass123!"
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Contract Tester", "email": email, "password": pw},
    )
    assert reg.status_code == 201, reg.text
    login = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _make_jpeg_bytes(width: int = 320, height: int = 240) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (240, 240, 240)).save(buf, format="JPEG")
    return buf.getvalue()


def test_products_analyze_and_scan_upload_expose_top_level_flutter_dto_fields(
    client, db_session, monkeypatch, tmp_path
):
    get_vision_cache().clear()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-contract")
    headers = _auth_headers(client, "dto")

    async def fake_fetch_product(barcode: str, category: str = "auto"):
        return {
            "code": barcode,
            "product_name": "Intense Repair Shampoo",
            "brands": "Dove",
            "categories_tags": ["en:shampoos"],
            "ingredients_text": "Aqua, Sodium Laureth Sulfate, Dimethicone",
            "quantity": "340 ml",
            "mrp": "₹340.00",
            "_safescan_source": "obf",
        }

    # Even when web/LLM search rejects with match_confidence='none' or fails, catalog identity persists.
    async def none_web_lookup(*args, **kwargs):
        return None

    monkeypatch.setattr("app.services.product_service.fetch_product", fake_fetch_product)
    monkeypatch.setattr("app.services.product_service.lookup_product_on_web_async", none_web_lookup)

    barcode = "8901030801234"
    prod_resp = client.get(f"/api/v1/products/{barcode}", headers=headers)
    assert prod_resp.status_code == 200, prod_resp.text
    prod_json = prod_resp.json()
    assert prod_json["product_name"] == "Intense Repair Shampoo"
    assert prod_json["name"] == "Intense Repair Shampoo"
    assert prod_json["brand"] == "Dove"
    assert prod_json["product_type"] == "cosmetics"
    assert prod_json["category"] == "cosmetic"
    assert prod_json["ingredients"] == ["Aqua", "Sodium Laureth Sulfate", "Dimethicone"]
    assert prod_json["nutrition_per_100g"] is None

    analyze_resp = client.post(
        "/api/v1/analyze/",
        headers=headers,
        json={"barcode": barcode, "category": "auto"},
    )
    assert analyze_resp.status_code == 200, analyze_resp.text
    analyze_json = analyze_resp.json()
    assert analyze_json["product_name"] == "Intense Repair Shampoo"
    assert analyze_json["name"] == "Intense Repair Shampoo"
    assert analyze_json["brand"] == "Dove"
    assert analyze_json["product_type"] == "cosmetics"
    assert analyze_json["category"] == "cosmetic"
    assert analyze_json["ingredients"] == ["Aqua", "Sodium Laureth Sulfate", "Dimethicone"]
    assert analyze_json["ingredients_list"] == ["Aqua", "Sodium Laureth Sulfate", "Dimethicone"]
    assert analyze_json["legal_metrology"]["overall_status"] == "insufficient_data"

    # GET /results/{scan_id} matches what Flutter ScanProcessingNotifier fetches after /analyze/
    result_resp = client.get(f"/api/v1/results/{analyze_json['scan_id']}", headers=headers)
    assert result_resp.status_code == 200, result_resp.text
    result_json = result_resp.json()
    assert result_json["product_name"] == "Intense Repair Shampoo"
    assert result_json["brand"] == "Dove"
    assert result_json["product_type"] == "cosmetics"
    assert result_json["ingredients"] == ["Aqua", "Sodium Laureth Sulfate", "Dimethicone"]

    # POST /scan/upload exposes top-level product_name, brand, product_type, ingredients, nutrition_per_100g
    class FoodVisionClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url: str, headers=None, json=None):
            req = httpx.Request("POST", url)
            sys_prompt = json["messages"][0]["content"]
            if "verbatim packaging label transcriber" in sys_prompt:
                payload = {
                    "product_type": "food",
                    "front_panel": "Masala Oats",
                    "ingredients": "Ingredients: Wholegrain Oats, Salt, Spices.",
                    "nutrition_facts": "Nutrition Facts: Per 100g - Energy 380 kcal, Protein 12g, Carbohydrates 65g, Sugars 2g, Fat 7g, Saturated Fat 1.5g, Sodium 400mg",
                    "legal_block": "MRP Rs 99.00 Net Wt 400 g FSSAI Lic. No. 10012011000111",
                    "image_quality_ok": True,
                }
            else:
                payload = {
                    "product_type": "food",
                    "product_name": "Masala Oats",
                    "brand": "Saffola",
                    "category": "Oats",
                    "ingredients": ["Wholegrain Oats", "Salt", "Spices"],
                    "allergens": ["Oats"],
                    "nutrition_per_100g": {
                        "energy_kcal": 380.0,
                        "protein_g": 12.0,
                        "carbohydrates_g": 65.0,
                        "sugars_g": 2.0,
                        "fat_g": 7.0,
                        "saturated_fat_g": 1.5,
                        "sodium_mg": 400.0,
                    },
                    "food_compliance": {
                        "fssai_license": "10012011000111",
                        "mrp": "₹99.00",
                        "net_quantity": "400 g",
                    },
                }
            return httpx.Response(
                200,
                request=req,
                json={"choices": [{"message": {"content": __import__("json").dumps(payload)}}]},
            )

    monkeypatch.setattr("safescan_engines.llm_client.httpx.AsyncClient", FoodVisionClient)
    upload_resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("oats.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )
    assert upload_resp.status_code == 200, upload_resp.text
    up_json = upload_resp.json()
    assert up_json["product_name"] == "Masala Oats"
    assert up_json["name"] == "Masala Oats"
    assert up_json["brand"] == "Saffola"
    assert up_json["product_type"] == "food"
    assert up_json["category"] == "food"
    assert all(ing in up_json["ingredients"] for ing in ("Wholegrain Oats", "Salt", "Spices"))
    assert all(ing in up_json["ingredients_list"] for ing in ("Wholegrain Oats", "Salt", "Spices"))
    assert up_json["nutrition_per_100g"]["energy_kcal"] == 380.0
    assert "99.00" in up_json["legal_metrology"]["mrp"]


def test_pass2_failure_preserves_pass1_transcription_name_and_ingredients(
    client, monkeypatch, tmp_path
):
    get_vision_cache().clear()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-p1-fallback")
    headers = _auth_headers(client, "p1fb")

    class Pass1OnlyClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url: str, headers=None, json=None):
            req = httpx.Request("POST", url)
            sys_prompt = json["messages"][0]["content"]
            if "verbatim packaging label transcriber" in sys_prompt:
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "choices": [
                            {
                                "message": {
                                    "content": __import__("json").dumps(
                                        {
                                            "product_type": "food",
                                            "front_panel": "Parle-G Gold Biscuits",
                                            "ingredients": "Wheat Flour, Sugar, Edible Vegetable Oil",
                                            "legal_block": "MRP Rs 20.00 Net Wt 100 g",
                                            "image_quality_ok": True,
                                        }
                                    )
                                }
                            }
                        ]
                    },
                )
            raise httpx.ReadTimeout("pass2 timed out")

    monkeypatch.setattr("safescan_engines.llm_client.httpx.AsyncClient", Pass1OnlyClient)
    resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("parleg.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["product_name"] == "Parle-G Gold Biscuits"
    assert body["product_type"] == "food"
    assert "Wheat Flour" in body["ingredients"]


def test_multipanel_upload_accepts_octet_stream_and_populates_flutter_keys(
    client, monkeypatch, tmp_path
):
    get_vision_cache().clear()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk-multipanel")
    headers = _auth_headers(client, "mp")

    seen_panel_counts: list[int] = []

    class MultiPanelGroqClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url: str, headers=None, json=None):
            req = httpx.Request("POST", url)
            msgs = json["messages"]
            sys_prompt = msgs[0]["content"]
            user_content = msgs[1]["content"]
            if "verbatim packaging label transcriber" in sys_prompt:
                img_count = sum(
                    1
                    for part in (user_content if isinstance(user_content, list) else [])
                    if isinstance(part, dict) and part.get("type") == "image_url"
                )
                seen_panel_counts.append(img_count)
                payload = {
                    "product_type": "cosmetics",
                    "front_panel": "Cetaphil Gentle Skin Cleanser",
                    "ingredients": "Ingredients: Aqua, Cetyl Alcohol, Propylene Glycol",
                    "legal_block": "MRP Rs 399.00 Net Qty 125 ml",
                    "image_quality_ok": True,
                }
            else:
                payload = {
                    "product_type": "cosmetics",
                    "product_name": "Cetaphil Gentle Skin Cleanser",
                    "brand": "Cetaphil",
                    "category": "Cleanser",
                    "ingredients": ["Aqua", "Cetyl Alcohol", "Propylene Glycol"],
                    "cosmetic_compliance": {
                        "mrp": "₹399.00",
                        "net_quantity": "125 ml",
                    },
                }
            return httpx.Response(
                200,
                request=req,
                json={"choices": [{"message": {"content": __import__("json").dumps(payload)}}]},
            )

    monkeypatch.setattr("safescan_engines.llm_client.httpx.AsyncClient", MultiPanelGroqClient)

    p1 = _make_jpeg_bytes(320, 240)
    p2 = _make_jpeg_bytes(300, 260)
    resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files=[
            ("files", ("panel_front.jpg", p1, "image/jpeg")),
            ("files", ("panel_back.bin", p2, "application/octet-stream")),
        ],
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert seen_panel_counts == [2]
    assert body["product_name"] == "Cetaphil Gentle Skin Cleanser"
    assert body["name"] == "Cetaphil Gentle Skin Cleanser"
    assert body["brand"] == "Cetaphil"
    assert body["product_type"] == "cosmetics"
    assert body["category"] == "cosmetic"
    assert all(ing in body["ingredients"] for ing in ("Aqua", "Cetyl Alcohol", "Propylene Glycol"))
    assert "399.00" in body["legal_metrology"]["mrp"]
