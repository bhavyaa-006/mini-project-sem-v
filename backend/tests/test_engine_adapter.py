import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models import HazardIngredient, Product, Result, Scan, User  # noqa: F401
from app.services.analysis_service import persist_analysis
from app.services.engine_adapter import EngineAdapter, get_alternatives


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _hazard(
    name: str,
    aliases: list[str],
    *,
    category: str,
    severity: str,
    source: str,
    e_number: str | None = None,
    details: str | None = None,
) -> HazardIngredient:
    return HazardIngredient(
        name=name,
        aliases=aliases,
        category=category,
        hazard_level=severity,
        regulatory_source=source,
        reason=f"{source} screening rule for {name}.",
        scientific_details=details or f"Details for {name}.",
        e_number=e_number,
    )


def _product(
    name: str,
    category: str,
    ingredients: str | None,
    off_data: dict | None = None,
) -> Product:
    return Product(
        name=name,
        brand="Test",
        barcode=None,
        category=category,
        ingredients_text=ingredients,
        off_data=json.dumps(off_data) if off_data is not None else None,
    )


def test_food_ins_hazards_and_personal_alerts(db_session):
    db_session.add_all([
        _hazard(
            "Tartrazine",
            ["INS 102"],
            category="food",
            severity="moderate",
            source="FSSAI/JECFA",
            e_number="INS 102",
        ),
        _hazard(
            "Sodium Benzoate",
            ["INS 211"],
            category="food",
            severity="moderate",
            source="FSSAI/JECFA",
        ),
    ])
    product = _product(
        "Test Snack",
        "food",
        "Water, INS 102 (Tartrazine), Sodium Benzoate",
        {
            "nutriments": {
                "energy-kcal_100g": 100,
                "sugars_100g": 0,
                "saturated-fat_100g": 0,
                "sodium_100g": 0,
                "fiber_100g": 5,
                "proteins_100g": 5,
                "fruits-vegetables-nuts_100g": 80,
            }
        },
    )
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session,
        product,
        scan_id="test-scan",
        user_allergies=["Sodium Benzoate"],
        user_ingredient_preferences=["INS 102"],
    )

    flagged = {item.name: item for item in response.flagged_ingredients}
    assert set(flagged) == {"Tartrazine", "Sodium Benzoate"}
    assert flagged["Tartrazine"].e_number == "INS 102"
    assert flagged["Tartrazine"].category == "food"
    assert flagged["Tartrazine"].data_source == "FSSAI/JECFA"
    assert flagged["Tartrazine"].is_verified is True
    assert response.nutri_score == "A"
    assert response.score == 76.0
    assert any("Allergy/Sensitivity Alert" in point for point in response.negative_points)
    assert any("Ingredient Preference Alert" in point for point in response.negative_points)


def test_off_nutrients_are_normalized_and_returned_for_ui(db_session):
    product = _product(
        "Nutrition Facts",
        "food",
        "Oats",
        {
            "nutriments": {
                "energy-kj_100g": 418.4,
                "fat_100g": 8,
                "saturated-fat_100g": 2,
                "trans-fat_100g": 0.1,
                "carbohydrates_100g": 60,
                "sugars_100g": 4,
                "fiber_100g": 9,
                "proteins_100g": 12,
                "sodium_100g": 0.5,
                "calcium-mg_100g": 30,
                "fruits-vegetables-nuts_100g": 120,
            }
        },
    )
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session, product, scan_id="nutrition-facts"
    )

    assert response.nutrition_facts == {
        "energy_kj": 418.4,
        "energy_kcal": 100.0,
        "fat_g": 8,
        "saturated_fat_g": 2,
        "trans_fat_g": 0.1,
        "carbohydrates_g": 60,
        "sugars_g": 4,
        "fiber_g": 9,
        "protein_g": 12,
        "sodium_mg": 500,
        "salt_g": 1.25,
        "calcium_mg": 30,
        "fvl_percent": 100.0,
    }
    assert response.nutri_score is not None
    assert response.ingredients_list == ["Oats"]


def test_stored_neon_nutri_score_is_retained_when_nutrients_are_incomplete(
    db_session,
):
    product = _product("Graded Cereal", "food", "Oats")
    product.nutri_score = "B"
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session, product, scan_id="stored-grade"
    )

    assert response.nutri_score == "B"
    assert response.score is None
    assert response.score_status == "insufficient_data"
    assert response.score_confidence is None
    assert response.rating_tier is None
    assert response.rating_label is None
    assert response.nutrition_facts == {}


def test_response_identity_fields_fall_back_to_off_metadata(db_session):
    product = _product(
        "",
        "",
        "Oats",
        {
            "product_name": "OFF Product Name",
            "brands": "OFF Brand",
            "category": "food",
            "image_front_url": "https://images.example/product.jpg",
        },
    )
    product.brand = ""
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session, product, scan_id="off-metadata-fallback"
    )

    assert response.name == "OFF Product Name"
    assert response.brand == "OFF Brand"
    assert response.category == "food"
    assert response.image_url == "https://images.example/product.jpg"


def test_label_ingredients_and_catalog_declarations_are_combined(db_session):
    product = _product(
        "Oat Mix",
        "food",
        "Stored ingredients should not replace OCR",
        {
            "quantity": "250 g",
            "mrp": "MRP Rs. 120 (Incl. of all taxes)",
            "manufacturer": "ABC Foods Pvt. Ltd.",
            "manufacturer_address": "Bengaluru - 560064",
            "manufacturing_places": ["Bengaluru", "Karnataka"],
            "origins": "India",
            "labels": ["FSSAI licensed"],
            "categories_tags": ["en:breakfasts", "en:cereals"],
            "labels_tags": ["en:vegetarian", "en:green-dot"],
            "nova_group": 2,
            "consumer_care": "1800-123-4567 / care@abcfoods.in",
            "manufacturing_date": "09/2026",
            "expiration_date": "10/2027",
            "batch_number": "AB123",
            "fssai_license_number": "10012011000000",
        },
    )
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session,
        product,
        scan_id="catalog-and-ocr",
        ocr_text="Ingredients: Whole oats, salt",
    )

    assert response.ingredients_text == "Whole oats, salt"
    assert response.ingredients_list == ["Whole oats", "salt"]
    assert response.quantity == "250 g"
    assert response.categories_tags == ["en:breakfasts", "en:cereals"]
    assert response.labels_tags == ["en:vegetarian", "en:green-dot"]
    assert response.nova_group == 2
    legal = response.legal_metrology
    assert legal.net_quantity == "Net quantity: 250 g"
    assert legal.manufacturer_name == "ABC Foods Pvt. Ltd."
    assert legal.manufacturer_address == "Bengaluru - 560064"
    assert legal.country_of_origin == "India"
    assert legal.consumer_care_details == "1800-123-4567 / care@abcfoods.in"
    assert legal.manufacture_date == "09/2026"
    assert legal.expiry_date == "10/2027"
    assert legal.batch_number == "AB123"
    assert legal.fssai_license_number == "10012011000000"
    assert legal.field_statuses["Net quantity"] == "compliant"
    assert "Net quantity" in legal.verified_fields
    assert any(check.source in {"product_metadata", "open_food_facts"} for check in legal.checks)


def test_off_packaging_text_supplies_fssai_and_consumer_care(db_session):
    product = _product(
        "Packaged Food",
        "food",
        None,
        {
            "ingredients_text": "Water, salt",
            "packaging_text": (
                "FSSAI License No 10012011000000. Consumer care 1800-123-4567"
            ),
            "origins": "India",
        },
    )
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session, product, scan_id="off-packaging-details"
    )

    legal = response.legal_metrology
    assert legal.fssai_license_number == "10012011000000"
    assert legal.consumer_care_details == "1800-123-4567"
    assert legal.country_of_origin == "India"
    assert legal.field_statuses["FSSAI license"] == "compliant"


def test_off_ingredients_text_is_used_when_product_column_is_empty(db_session):
    product = _product(
        "Oat Mix",
        "food",
        None,
        {"ingredients_text": "Whole oats, salt"},
    )
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session, product, scan_id="off-ingredients"
    )

    assert response.ingredients_text == "Whole oats, salt"
    assert response.ingredients_list == ["Whole oats", "salt"]


def test_ocr_declarations_take_precedence_over_conflicting_catalog_values(db_session):
    product = _product(
        "Oat Mix",
        "food",
        "Oats",
        {
            "quantity": "250 g",
            "mrp": "MRP Rs. 120 (Incl. of all taxes)",
        },
    )
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session,
        product,
        scan_id="ocr-catalog-conflict",
        ocr_text=(
            "MRP Rs. 99 (Incl. of all taxes)\n"
            "Net Wt: 100 g"
        ),
    )

    legal = response.legal_metrology
    assert legal.mrp == "MRP Rs. 99"
    assert legal.net_quantity == "Net Wt: 100 g"
    assert legal.compliant is False
    assert "Dual-MRP" not in (legal.notes or "")
    mrp_check = next(check for check in legal.checks if check.clause_id == "6(1)(e)")
    assert mrp_check.source == "ocr"


def test_cosmetic_cdsco_hazard_and_safety_score(db_session):
    db_session.add(_hazard(
        "Hexachlorophene — Soaps (Manufactured)",
        ["Hexachlorophene"],
        category="cosmetic",
        severity="high",
        source="CDSCO Extract",
        details="Trigger Ingredient / Condition=Hexachlorophene; Rule 39(4).",
    ))
    product = _product(
        "Test Soap",
        "cosmetic",
        "Aqua, Hexachlorophene (0.5%), Fragrance",
    )
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(db_session, product, scan_id="test-soap")

    assert response.safety_score == 49.0
    assert response.score == response.safety_score
    assert response.nutri_score is None
    assert len(response.flagged_ingredients) == 1
    flagged = response.flagged_ingredients[0]
    assert flagged.name == "Hexachlorophene — Soaps (Manufactured)"
    assert flagged.category == "cosmetic"
    assert flagged.regulatory_status == "CDSCO Extract"
    assert flagged.data_source == "CDSCO Extract"
    assert flagged.is_verified is True


def test_regulatory_limits_are_not_matched_as_ingredient_presence(db_session):
    db_session.add(_hazard(
        "Argemone Oil — Edible Vegetable Oils (All)",
        ["Argemone Oil", "Edible Vegetable Oils (All)"],
        category="food",
        severity="high",
        source="FSSAI Extract",
        details="Product Category=Edible Vegetable Oils (All); Rule 2.2.1.",
    ))
    product = _product("Test Oil", "food", "Edible Vegetable Oil")
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session,
        product,
        scan_id="test-regulatory-limit",
    )

    assert response.flagged_ingredients == []


def test_fssai_prohibited_substances_match_only_when_named(db_session):
    db_session.add_all([
        _hazard(
            "Coumarin",
            ["Coumarin"],
            category="food",
            severity="high",
            source="FSSAI Extract",
            details="FSSAI Regulation 3.3.1 strictly prohibits Coumarin.",
        ),
        _hazard(
            "Alpha-thujone",
            ["Alpha thujone"],
            category="food",
            severity="high",
            source="FSSAI Extract",
            details="FSSAI Regulation 3.3.1 strictly prohibits Alpha-thujone.",
        ),
    ])
    product = _product(
        "Test Seasoning",
        "food",
        "Cinnamon, cumin, natural flavouring substances",
    )
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session,
        product,
        scan_id="test-no-fuzzy-regulatory-hits",
    )

    assert response.flagged_ingredients == []

    product.ingredients_text = "Water, Coumarin"
    response = EngineAdapter().analyze_product(
        db_session,
        product,
        scan_id="test-exact-regulatory-hit",
    )
    assert [item.name for item in response.flagged_ingredients] == ["Coumarin"]


def test_persisted_analysis_uses_profile_ingredient_preferences(db_session):
    user = User(
        name="Preference Test",
        email="preference@example.com",
        hashed_password="not-used",
        role="user",
        allergies=[],
        ingredient_preferences=["Sodium Benzoate"],
    )
    product = _product("Profile Test Food", "food", "Water, Sodium Benzoate")
    db_session.add_all([
        user,
        product,
        _hazard(
            "Sodium Benzoate",
            ["INS 211"],
            category="food",
            severity="moderate",
            source="FSSAI Extract",
        ),
    ])
    db_session.flush()

    response = persist_analysis(db_session, user, product)

    assert any(
        "Ingredient Preference Alert" in point
        for point in response.negative_points
    )


@pytest.mark.parametrize(
    ("category", "ingredients", "off_data", "warning"),
    [
        ("food", None, None, "Nutri-Score unavailable"),
        ("cosmetic", None, None, "Cosmetic safety score unavailable"),
    ],
)
def test_missing_product_data_returns_response_without_error(
    db_session,
    category,
    ingredients,
    off_data,
    warning,
):
    product = _product("Incomplete Product", category, ingredients, off_data)
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session,
        product,
        scan_id="incomplete-scan",
        user_allergies=None,
        user_ingredient_preferences=None,
    )

    assert response.score is None
    assert response.score_status == "insufficient_data"
    assert response.score_confidence is None
    assert response.rating_tier is None
    assert response.rating_label is None
    assert response.flagged_ingredients == []
    assert response.nutri_score is None
    assert response.safety_score is None
    assert response.alternatives == []
    assert response.alternatives_status == "insufficient_data"
    assert response.alternatives_reason
    assert any(warning in point for point in response.negative_points)


def _nutrient_data(
    *,
    energy: int,
    sugars: int,
    saturated_fat: int,
    sodium: int,
    fiber: int,
    protein: int,
    fvl: int,
) -> dict:
    return {
        "nutriments": {
            "energy-kcal_100g": energy,
            "sugars_100g": sugars,
            "saturated-fat_100g": saturated_fat,
            "sodium-mg_100g": sodium,
            "fiber_100g": fiber,
            "proteins_100g": protein,
            "fruits-vegetables-nuts_100g": fvl,
        }
    }


def test_legal_metrology_pass_maps_extracted_fields(db_session):
    product = _product("Masala Oats", "food", "Oats, spices")
    db_session.add(product)
    db_session.flush()
    label = (
        "Mfd. by: ABC Foods Pvt. Ltd., Bengaluru - 560064\n"
        "Consumer Care: 1800-123-4567 / care@abcfoods.in\n"
        "Net Wt.: 250 g\n"
        "MFD: 09/2026\n"
        "BEST BEFORE 9 MONTHS FROM MFD\n"
        "MRP Rs. 120.00 (Incl. of all taxes)\n"
        "Batch No: AB123\n"
        "FSSAI License No. 10012011000000"
    )

    response = EngineAdapter().analyze_product(
        db_session,
        product,
        scan_id="legal-pass",
        ocr_text=label,
    )

    legal = response.legal_metrology
    assert legal.compliant is True
    assert legal.mrp == "MRP Rs. 120.00"
    assert legal.net_quantity == "Net Wt.: 250 g"
    assert legal.expiry_date == "9 MONTHS FROM MFD"
    assert legal.manufacture_date == "09/2026"
    assert legal.batch_number == "AB123"
    assert legal.manufacturer_name == "ABC Foods Pvt. Ltd."
    assert legal.manufacturer_address == "Bengaluru - 560064"
    assert legal.consumer_care_details == (
        "1800-123-4567 / care@abcfoods.in"
    )
    assert legal.fssai_license_number == "10012011000000"
    assert legal.missing_fields == []
    assert "All evaluated mandatory declarations passed" in legal.notes


def test_multiline_label_maps_all_legal_fields_and_preserves_ocr(db_session):
    product = _product("Inkjet Label", "food", "Oats, salt")
    db_session.add(product)
    db_session.flush()
    ocr_text = (
        "MRP\nRs.\n95.00 (Incl. of all taxes)\n"
        "NET WT\n100g\n"
        "PKD\n12.04.28\n"
        "USE BY\n12.10.29\n"
        "B.NO\nAB12-3\n"
        "MFD. BY\nAcme Foods Pvt Ltd\nBengaluru\n560064\n"
        "1800 123 4567\n"
        "FSSAI 10012 02100 0071"
    )

    response = EngineAdapter().analyze_product(
        db_session,
        product,
        scan_id="multiline-legal-label",
        ocr_text=ocr_text,
    )
    legal = response.legal_metrology

    assert legal.raw_ocr_text == ocr_text
    assert legal.mrp == "MRP Rs. 95.00"
    assert "100g" in (legal.net_quantity or "")
    assert legal.manufacture_date == "12.04.28"
    assert legal.expiry_date == "12.10.29"
    assert legal.batch_number == "AB12-3"
    assert legal.manufacturer_name == "Acme Foods Pvt Ltd"
    assert "Bengaluru" in (legal.manufacturer_address or "")
    assert legal.consumer_care_details == "1800 123 4567"
    assert legal.fssai_license_number == "10012021000071"
    assert "Batch number" in legal.verified_declarations
    assert "FSSAI license" in legal.verified_declarations
    assert legal.checks == legal.clause_checks
    assert any(check.field == "batch_number" for check in legal.clause_checks)


def test_barcode_only_legal_fields_use_product_metadata_and_note_label_gap(
    db_session,
):
    product = _product(
        "Oats",
        "food",
        "Oats",
        {
            "quantity": "56.7 g",
            "mrp": "Rs. 20",
            "manufacturing_places": ["Mumbai", "Maharashtra"],
            "origins": "India",
            "expiry_date": "10/2027",
        },
    )
    product.barcode = "8901234567890"
    product.brand = "Acme Foods"
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session, product, scan_id="barcode-only-fields"
    )

    legal = response.legal_metrology
    assert legal.mrp == "MRP: Rs. 20"
    assert legal.net_quantity == "Net quantity: 56.7 g"
    assert legal.manufacturer_name == "Mumbai, Maharashtra"
    assert legal.country_of_origin == "India"
    assert legal.expiry_date == "10/2027"
    assert (
        "Barcode lookup — scan back-of-pack label photo to verify printed MRP, "
        "batch, and expiry date"
    ) in legal.notes


def test_gs1_india_prefix_is_not_treated_as_country_of_origin(db_session):
    product = _product("Oats", "food", "Oats")
    product.barcode = "8901234567890"
    product.brand = "Acme Foods"
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session, product, scan_id="barcode-origin-not-inferred"
    )

    assert response.legal_metrology.country_of_origin is None
    assert response.legal_metrology.manufacturer_name == "Acme Foods"


def test_legal_metrology_fail_and_dual_mrp_notes(db_session):
    product = _product("Partial Snack", "food", "Wheat flour")
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session,
        product,
        scan_id="legal-fail",
        ocr_text="Net Wt: 8 oz; MRP Rs. 85 and MRP Rs. 90",
    )

    legal = response.legal_metrology
    assert legal.compliant is False
    assert {"net_quantity", "mrp"}.issubset(legal.missing_fields)
    assert "Failed clauses:" in legal.notes
    assert "Dual-MRP flag:" in legal.notes


def test_legal_metrology_unknown_is_fail_safe_and_explained(db_session):
    product = _product("Unclear Label", "food", "Oats")
    db_session.add(product)
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session,
        product,
        scan_id="legal-unknown",
        ocr_text="",
    )

    legal = response.legal_metrology
    assert legal.compliant is False
    assert "mrp" in legal.missing_fields
    assert "net_quantity" in legal.missing_fields
    assert "Unverified/unknown fields" in legal.notes


def test_neon_style_food_products_rank_and_explain_alternatives(db_session):
    target = _product(
        "Masala Noodles",
        "food",
        "Wheat flour, palm oil",
        _nutrient_data(
            energy=500,
            sugars=30,
            saturated_fat=12,
            sodium=1500,
            fiber=1,
            protein=2,
            fvl=0,
        ),
    )
    target.barcode = "8900000000001"
    better = _product(
        "Oats & Millet Noodles",
        "food",
        "Oats, millet",
        {
            **_nutrient_data(
                energy=100,
                sugars=1,
                saturated_fat=0,
                sodium=50,
                fiber=8,
                protein=8,
                fvl=80,
            ),
            "mrp": "₹120",
            "quantity": "250 g",
        },
    )
    better.barcode = "8900000000002"
    better.brand = "Indian Harvest"
    db_session.add_all([target, better])
    db_session.flush()

    response = EngineAdapter().analyze_product(
        db_session,
        target,
        scan_id="food-alternatives",
    )

    assert response.alternatives
    alternative = response.alternatives[0]
    assert alternative.id == str(better.id)
    assert alternative.name == "Oats & Millet Noodles"
    assert alternative.brand == "Indian Harvest"
    assert alternative.category == "food"
    assert alternative.score > response.score
    assert alternative.mrp == "₹120"
    assert alternative.net_quantity == "250 g"
    assert "Nutri-Score" in alternative.highlight_reason
    assert "Safer option available" in response.summary
    assert "Nutri-Score" in response.summary
    assert get_alternatives(db_session, target)[0].id == str(better.id)
