import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models import HazardIngredient, Product, Result, Scan, User  # noqa: F401
from app.services.analysis_service import persist_analysis
from app.services.engine_adapter import EngineAdapter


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

    assert response.score == 50.0
    assert response.flagged_ingredients == []
    assert response.nutri_score is None
    assert response.safety_score is None
    assert any(warning in point for point in response.negative_points)
