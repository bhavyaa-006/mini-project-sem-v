"""Stage 5 tests for deterministic, real-record, profile-aware alternatives reasoning."""

import asyncio
from io import BytesIO
import json
import uuid

from PIL import Image

from app.core.config import settings
from app.core.rate_limit import alternatives_user_limiter, scan_user_limiter
from app.models.hazard_ingredient import HazardIngredient
from app.models.product import Product
from app.services.engine_adapter import EngineAdapter
from app.services.off_client import clear_search_cache, search_products_by_category
from safescan_engines.alternatives.reasoning import candidate_conflicts_with_user
from safescan_engines.schemas import ExtractedField, ProductExtractionResult


def _food_off_data(
    *,
    energy: float,
    sugars: float,
    saturated_fat: float,
    sodium_mg: float,
    fiber: float,
    protein: float,
    fvl: float = 0.0,
    mrp: str | None = None,
    quantity: str | None = None,
    tags: list[str] | None = None,
    sub_category: str | None = None,
    raw_ocr_text: str | None = None,
) -> dict:
    payload: dict = {
        "nutriments": {
            "energy-kcal_100g": energy,
            "sugars_100g": sugars,
            "saturated-fat_100g": saturated_fat,
            "sodium-mg_100g": sodium_mg,
            "fiber_100g": fiber,
            "proteins_100g": protein,
            "fruits-vegetables-nuts_100g": fvl,
        },
        "categories_tags": tags or [],
    }
    if mrp is not None:
        payload["mrp"] = mrp
    if quantity is not None:
        payload["quantity"] = quantity
    if sub_category is not None:
        payload["sub_category"] = sub_category
    if raw_ocr_text is not None:
        payload["raw_ocr_text"] = raw_ocr_text
    return payload


def _make_food(
    name: str,
    ingredients: str,
    off_data: dict,
    *,
    brand: str = "Brand",
) -> Product:
    return Product(
        id=uuid.uuid4(),
        barcode=f"890{uuid.uuid4().hex[:10]}",
        name=name,
        brand=brand,
        category="food",
        ingredients_text=ingredients,
        off_data=json.dumps(off_data),
    )


def _add_hazard(db_session, name: str = "Tartrazine", severity: str = "high") -> None:
    db_session.add(
        HazardIngredient(
            id=uuid.uuid4(),
            name=name,
            aliases=json.dumps([name.lower()]),
            category="food",
            hazard_level=severity,
            reason="Test hazard",
            regulatory_source="FSSAI",
        )
    )
    db_session.flush()


def _register_and_login(client, prefix: str = "s5") -> dict[str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"
    pw = "Password123!"
    assert (
        client.post(
            "/api/v1/auth/register",
            json={"name": "Stage5 User", "email": email, "password": pw},
        ).status_code
        == 201
    )
    tok = client.post("/api/v1/auth/login", json={"email": email, "password": pw}).json()[
        "access_token"
    ]
    return {"Authorization": f"Bearer {tok}"}


def test_alternatives_ranking_margin_unit_price_why_better_and_trade_offs(
    db_session, monkeypatch
):
    monkeypatch.setattr(
        "app.services.off_client.search_products_by_category",
        lambda *a, **k: [],
    )
    _add_hazard(db_session, name="Red 40", severity="high")

    # Target: unhealthy chips (Grade E/D, 1 high hazard -> low score), ₹20 / 50g = ₹40/100g
    target = _make_food(
        "Spicy Potato Chips",
        "Potato, Red 40, Salt",
        _food_off_data(
            energy=540,
            sugars=6,
            saturated_fat=12,
            sodium_mg=900,
            fiber=1,
            protein=4,
            fvl=45,
            mrp="₹20.00",
            quantity="50 g",
            tags=["en:potato-chips"],
        ),
    )
    # Candidate #1 (best score, clean, higher unit price ₹50/100g -> trade_off noted)
    best = _make_food(
        "Baked Sweet Potato Chips",
        "Potato, Olive oil, Rosemary",
        _food_off_data(
            energy=340,
            sugars=1,
            saturated_fat=0.5,
            sodium_mg=100,
            fiber=7,
            protein=7,
            fvl=85,
            mrp="₹50.00",
            quantity="100 g",
            tags=["en:potato-chips"],
        ),
    )
    # Candidate #2 (Grade B, clean, cheaper ₹30/100g -> ranked #2)
    second = _make_food(
        "Classic Baked Crisps",
        "Potato, Sunflower oil, Sea salt",
        _food_off_data(
            energy=420,
            sugars=5,
            saturated_fat=3.5,
            sodium_mg=450,
            fiber=3,
            protein=5,
            fvl=45,
            mrp="₹30.00",
            quantity="100 g",
            tags=["en:potato-chips"],
        ),
    )
    # Candidate #3: nearly identical score to target (below min margin 5.0 if equal/small gap) -> excluded
    too_close = _make_food(
        "Salty Chips Light",
        "Potato, Salt",
        _food_off_data(
            energy=540,
            sugars=6,
            saturated_fat=12,
            sodium_mg=900,
            fiber=1,
            protein=4,
            fvl=45,
            tags=["en:potato-chips"],
        ),
    )
    # Note: too_close avoids Red 40 so +15 pts cleanly if Grade E vs Grade E-15; let's make an unhealthy Grade E
    # Candidate whose margin is < 5.0 against target WITHOUT hazard difference: add Red 40 to too_close so both score same!
    too_close.ingredients_text = "Potato, Red 40, Salt"

    db_session.add_all([target, best, second, too_close])
    db_session.flush()

    resp = EngineAdapter().analyze_product(db_session, target, scan_id="s5-rank")
    assert resp.alternatives_status == "ok"
    assert resp.alternatives_reason is None
    assert len(resp.alternatives) == 2
    assert [a.name for a in resp.alternatives] == [
        "Baked Sweet Potato Chips",
        "Classic Baked Crisps",
    ]
    top_alt = resp.alternatives[0]
    assert top_alt.price_per_unit == 50.0
    assert top_alt.price_unit == "100g"
    assert any("no flagged hazard" in w.lower() for w in top_alt.why_better)
    assert any("sodium" in w.lower() for w in top_alt.why_better)
    assert any("price per 100g higher by" in t.lower() for t in top_alt.trade_offs)

    second_alt = resp.alternatives[1]
    assert second_alt.price_per_unit == 30.0
    assert any("price per 100g lower by" in w.lower() for w in second_alt.why_better)


def test_wrong_subcategory_none_better_and_missing_score(db_session, monkeypatch):
    monkeypatch.setattr(
        "app.services.off_client.search_products_by_category",
        lambda *a, **k: [],
    )

    chips_target = _make_food(
        "Masala Potato Chips",
        "Potato, Salt",
        _food_off_data(
            energy=530,
            sugars=5,
            saturated_fat=12,
            sodium_mg=900,
            fiber=1,
            protein=4,
            fvl=45,
            tags=["en:potato-chips"],
        ),
    )
    # Wrong sub-category (biscuits_cookies, even though Grade A!) -> MUST be excluded
    wrong_sub = _make_food(
        "Oatmeal Biscuits",
        "Oats, Whole wheat",
        _food_off_data(
            energy=120,
            sugars=1,
            saturated_fat=0.5,
            sodium_mg=50,
            fiber=9,
            protein=10,
            fvl=80,
            tags=["en:biscuits"],
        ),
    )
    # Sparse/unscored target -> insufficient_data
    unscored = _make_food(
        "Sparse Chips",
        None,
        {"nutriments": {"energy-kcal_100g": 450}, "categories_tags": ["en:potato-chips"]},
    )
    db_session.add_all([chips_target, wrong_sub, unscored])
    db_session.flush()

    r_wrong = EngineAdapter().analyze_product(db_session, chips_target, scan_id="s5-wrongsub")
    assert r_wrong.alternatives == []
    assert r_wrong.alternatives_status == "none_found"
    assert "potato_chips" in (r_wrong.alternatives_reason or "")

    r_unscored = EngineAdapter().analyze_product(db_session, unscored, scan_id="s5-unscored")
    assert r_unscored.alternatives == []
    assert r_unscored.alternatives_status == "insufficient_data"
    assert "no safety/health score" in (r_unscored.alternatives_reason or "").lower()


def test_missing_price_not_excluded_and_non_compliant_excluded(db_session, monkeypatch):
    monkeypatch.setattr(
        "app.services.off_client.search_products_by_category",
        lambda *a, **k: [],
    )
    target = _make_food(
        "Choco Hazelnut Spread",
        "Sugar, Palm oil, Cocoa",
        _food_off_data(
            energy=540,
            sugars=52,
            saturated_fat=12,
            sodium_mg=150,
            fiber=1,
            protein=4,
            fvl=0,
            tags=["en:nut-butter"],
            sub_category="nut_butter",
        ),
    )
    no_price_good = _make_food(
        "Clean Unsweetened Nut Butter",
        "Roasted Almonds",
        _food_off_data(
            energy=220,
            sugars=2,
            saturated_fat=0.8,
            sodium_mg=10,
            fiber=9,
            protein=18,
            fvl=90,
            tags=["en:nut-butter"],
            sub_category="nut_butter",
        ),
    )
    non_compliant_spread = _make_food(
        "Non-SI Nut Butter",
        "Roasted Almonds",
        _food_off_data(
            energy=200,
            sugars=1,
            saturated_fat=0.5,
            sodium_mg=10,
            fiber=10,
            protein=20,
            fvl=90,
            quantity="8 oz",
            raw_ocr_text="Net Wt: 8 oz",
            tags=["en:nut-butter"],
            sub_category="nut_butter",
        ),
    )
    db_session.add_all([target, no_price_good, non_compliant_spread])
    db_session.flush()

    resp = EngineAdapter().analyze_product(db_session, target, scan_id="s5-noprice")
    assert [a.name for a in resp.alternatives] == ["Clean Unsweetened Nut Butter"]
    alt = resp.alternatives[0]
    assert "unit_price" in alt.unverified_fields
    assert "mrp" in alt.unverified_fields
    assert "net_quantity" in alt.unverified_fields


def test_user_profile_exclusions_and_get_alternatives_endpoint(
    client, db_session, monkeypatch
):
    monkeypatch.setattr(
        "app.services.off_client.search_products_by_category",
        lambda *a, **k: [],
    )
    target = _make_food(
        "Butter Cookies",
        "Refined wheat flour, Sugar, Butter",
        _food_off_data(
            energy=490,
            sugars=28,
            saturated_fat=12,
            sodium_mg=550,
            fiber=1,
            protein=5,
            fvl=0,
            tags=["en:biscuits"],
        ),
    )
    peanut_cookie = _make_food(
        "Peanut Protein Cookies",
        "Roasted Peanuts, Oats",
        _food_off_data(
            energy=180, sugars=3, saturated_fat=1, sodium_mg=60, fiber=8, protein=14, fvl=50,
            tags=["en:biscuits"],
        ),
    )
    dairy_cookie = _make_food(
        "Milk Whey Biscuits",
        "Oats, Skimmed milk powder",
        _food_off_data(
            energy=170, sugars=2, saturated_fat=1, sodium_mg=50, fiber=8, protein=12, fvl=0,
            tags=["en:biscuits"],
        ),
    )
    palm_cookie = _make_food(
        "Palm Crunch Biscuits",
        "Oats, Palm oil",
        _food_off_data(
            energy=170, sugars=2, saturated_fat=1, sodium_mg=50, fiber=8, protein=10, fvl=0,
            tags=["en:biscuits"],
        ),
    )
    safe_cookie = _make_food(
        "Olive Oat Biscuits",
        "Rolled oats, Olive oil",
        _food_off_data(
            energy=160, sugars=2, saturated_fat=0.5, sodium_mg=40, fiber=9, protein=11, fvl=0,
            tags=["en:biscuits"],
        ),
    )
    db_session.add_all([target, peanut_cookie, dairy_cookie, palm_cookie, safe_cookie])
    db_session.commit()

    resp = EngineAdapter().analyze_product(
        db_session,
        target,
        scan_id="s5-profile",
        user_allergies=["peanuts"],
        user_dietary_preferences=["vegan"],
        user_ingredient_preferences=["palm oil"],
    )
    assert [a.name for a in resp.alternatives] == ["Olive Oat Biscuits"]

    # Authenticated call returns a raw list by default (backward compatible with Flutter)
    # and returns {alternatives, total, status, reason} only when ?detailed=true.
    alternatives_user_limiter.reset()
    headers = _register_and_login(client, "s5alt")
    assert (
        client.put(
            "/api/v1/user/profile",
            headers=headers,
            json={
                "allergies": ["peanuts"],
                "dietary_preferences": ["vegan"],
                "ingredient_preferences": ["palm oil"],
            },
        ).status_code
        == 200
    )

    unauth_resp = client.get(f"/api/v1/alternatives/{target.id}")
    assert unauth_resp.status_code == 401

    raw_alt_resp = client.get(f"/api/v1/alternatives/{target.id}", headers=headers)
    assert raw_alt_resp.status_code == 200, raw_alt_resp.text
    raw_body = raw_alt_resp.json()
    assert isinstance(raw_body, list)
    assert [a["name"] for a in raw_body] == ["Olive Oat Biscuits"]

    detailed_resp = client.get(f"/api/v1/alternatives/{target.id}?detailed=true", headers=headers)
    assert detailed_resp.status_code == 200, detailed_resp.text
    detailed_body = detailed_resp.json()
    assert detailed_body["status"] == "ok"
    assert detailed_body["total"] == 1
    assert [a["name"] for a in detailed_body["alternatives"]] == ["Olive Oat Biscuits"]


def test_unidentified_photo_scan_runs_alternatives_and_off_search_fallback(
    client, monkeypatch, tmp_path
):
    scan_user_limiter.reset()
    monkeypatch.setattr("app.api.routes.scan.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(settings, "SCAN_USER_RATE_LIMIT_PER_MINUTE", 20)

    structured = ProductExtractionResult(
        product_name=ExtractedField(value="Loaded Potato Chips", confidence="high"),
        category=ExtractedField(value="food", confidence="high"),
        sub_category=ExtractedField(value="potato_chips", confidence="high"),
        ingredients=ExtractedField(
            value=["Potato", "Palm oil", "Salt", "Sugar"],
            confidence="high",
        ),
        nutrition_per_100g=ExtractedField(
            value={
                "energy_kcal": 545.0,
                "sugars_g": 8.0,
                "saturated_fat_g": 14.0,
                "sodium_mg": 950.0,
                "fiber_g": 1.0,
                "protein_g": 4.0,
            },
            confidence="high",
        ),
        mrp=ExtractedField(value="MRP ₹20.00", confidence="high"),
        net_quantity=ExtractedField(value="50 g", confidence="high"),
    )

    from safescan_engines.legal_metrology.ai_parser import (
        VisionExtractionOutcome,
        product_extraction_to_vision_extraction,
    )

    async def fake_vision(*args, **kwargs):
        return VisionExtractionOutcome(
            extraction=product_extraction_to_vision_extraction(structured),
            structured_extraction=structured,
            model_used="google/gemma-4-26b-a4b-it:free",
        )

    async def fake_off_search(domain: str, *, sub_category=None, category_tags=(), limit=12):
        assert domain == "food"
        assert sub_category == "potato_chips"
        return [
            {
                "code": "8909991112223",
                "product_name": "OFF Baked Beet & Potato Crisps",
                "brands": "CleanCrunch",
                "categories_tags": ["en:potato-chips"],
                "ingredients_text": "Potato, Beetroot, Olive oil, Sea salt",
                "nutriments": {
                    "energy-kcal_100g": 160,
                    "sugars_g": 2,
                    "saturated-fat_100g": 0.4,
                    "sodium-mg_100g": 80,
                    "fiber_100g": 7,
                    "proteins_100g": 6,
                    "fruits-vegetables-nuts_100g": 85,
                },
                "quantity": "100 g",
                "_safescan_source": "off",
            }
        ]

    monkeypatch.setattr(
        "app.api.routes.scan.extract_label_with_openrouter_vision_async",
        fake_vision,
    )
    monkeypatch.setattr("app.services.off_client.search_products_by_category", fake_off_search)

    headers = _register_and_login(client, "s5photo")
    buf = BytesIO()
    Image.new("RGB", (300, 200), "white").save(buf, format="JPEG")
    resp = client.post(
        "/api/v1/scan/upload",
        headers=headers,
        files={"file": ("chips.jpg", buf.getvalue(), "image/jpeg")},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["sub_category"] == "potato_chips"
    assert body["alternatives_status"] == "ok"
    assert len(body["alternatives"]) == 1
    alt = body["alternatives"][0]
    assert alt["name"] == "OFF Baked Beet & Potato Crisps"
    assert alt["data_source"] == "open_food_facts"
    assert alt["sub_category"] == "potato_chips"
    assert alt["why_better"]
    assert "unit_price" in alt["unverified_fields"]


def test_allergen_phrase_exclusions_off_tags_and_missing_ingredients():
    # Plant milks & seed/plant butters must not trigger dairy/milk or vegan exclusions
    assert (
        candidate_conflicts_with_user(
            candidate_name="Dark Oat Chocolate",
            ingredients_list=["Oat milk", "Cocoa butter", "Coconut milk", "Shea butter"],
            allergies=["dairy", "milk"],
            dietary_preferences=["vegan", "dairy-free"],
        )
        == []
    )
    # Nutmeg and coconut must not trigger tree nuts unless the user asked to exclude them
    assert (
        candidate_conflicts_with_user(
            candidate_name="Spiced Coconut Bar",
            ingredients_list=["Coconut", "Nutmeg", "Butternut squash"],
            allergies=["tree nuts"],
        )
        == []
    )
    assert candidate_conflicts_with_user(
        candidate_name="Spiced Coconut Bar",
        ingredients_list=["Coconut", "Nutmeg"],
        allergies=["coconut"],
    ) == ["allergy:coconut"]
    assert candidate_conflicts_with_user(
        candidate_name="Almond Oat Bar",
        ingredients_list=["Almond milk", "Oats"],
        allergies=["tree nuts"],
    ) == ["allergy:tree nuts"]
    # Real dairy triggers milk/vegan even alongside oat milk
    assert candidate_conflicts_with_user(
        candidate_name="Mixed Cream Bar",
        ingredients_list=["Oat milk", "Whey protein"],
        allergies=["dairy"],
    ) == ["allergy:dairy"]

    # Missing or low-confidence ingredients are excluded when user has allergies or diets
    assert candidate_conflicts_with_user(
        candidate_name="Mystery Snack",
        ingredients_list=[],
        allergies=["peanuts"],
    ) == ["unverified_ingredients:missing_ingredients"]
    assert candidate_conflicts_with_user(
        candidate_name="Blurry Snack",
        ingredients_list=["Oats", "Sugar"],
        ingredients_confidence="low",
        dietary_preferences=["vegan"],
    ) == ["unverified_ingredients:low_confidence_ingredients"]
    # User with no allergies/diet preferences can still see low-confidence items
    assert (
        candidate_conflicts_with_user(
            candidate_name="Blurry Snack",
            ingredients_list=["Oats", "Sugar"],
            ingredients_confidence="low",
        )
        == []
    )

    # OFF allergens_tags catch hidden allergens
    assert candidate_conflicts_with_user(
        candidate_name="Crisps",
        ingredients_list=["Potato", "Spices"],
        allergens_tags=["en:milk"],
        allergies=["dairy"],
    ) == ["allergy:dairy"]


def test_alternatives_rate_limit_cors_expose_headers_and_off_search_ttl_cache(
    client, db_session, monkeypatch
):
    alternatives_user_limiter.reset()
    clear_search_cache()
    monkeypatch.setattr(settings, "ALTERNATIVES_USER_RATE_LIMIT_PER_MINUTE", 2)
    monkeypatch.setattr(settings, "ALTERNATIVES_SEARCH_CACHE_TTL_SECONDS", 300)

    target = _make_food(
        "Plain Salted Chips",
        "Potato, Palm oil, Salt",
        _food_off_data(
            energy=530, sugars=2, saturated_fat=12, sodium_mg=800, fiber=2, protein=4,
            tags=["en:potato-chips"],
        ),
    )
    db_session.add(target)
    db_session.commit()

    headers = _register_and_login(client, "s5limit")
    headers["Origin"] = "http://localhost:5173"

    # Rate limit allows 2 calls, 3rd returns 429
    monkeypatch.setattr("app.services.off_client.search_products_by_category", lambda *a, **k: [])
    r1 = client.get(f"/api/v1/alternatives/{target.id}", headers=headers)
    r2 = client.get(f"/api/v1/alternatives/{target.id}?limit=2", headers=headers)
    r3 = client.get(f"/api/v1/alternatives/{target.id}", headers=headers)
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r3.status_code == 429
    assert r1.headers.get("access-control-expose-headers") == "X-Total-Count"

    # TTL cache test on real search_products_by_category with mocked httpx.AsyncClient
    monkeypatch.undo()
    clear_search_cache()
    calls = {"count": 0}

    class FakeResp:
        status_code = 200

        def json(self):
            return {
                "products": [
                    {
                        "code": f"10000000000{i}",
                        "product_name": f"Alt Chips {i}",
                        "categories_tags": ["en:potato-chips"],
                        "ingredients_text": "Potato, Olive oil",
                    }
                    for i in range(15)
                ]
            }

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, *args, **kwargs):
            calls["count"] += 1
            return FakeResp()

    monkeypatch.setattr("app.services.off_client.httpx.AsyncClient", FakeAsyncClient)
    first = asyncio.run(
        search_products_by_category(
            "food",
            sub_category="potato_chips",
            category_tags=["en:potato-chips"],
            limit=5,
        )
    )
    second = asyncio.run(
        search_products_by_category(
            "food",
            sub_category="potato_chips",
            category_tags=["en:potato-chips"],
            limit=3,
        )
    )
    assert len(first) == 5
    assert len(second) == 3
    assert calls["count"] == 1
