"""Pure unit tests for safe photo-to-web enrichment merging."""

from app.api.routes.scan import _apply_web_gaps
from safescan_engines.schemas import ExtractedField, ProductExtractionResult
from safescan_engines.web_lookup import NameSearchResolution


def _label_extraction(*, ingredients=None):
    return ProductExtractionResult(
        brand=ExtractedField(value="Nandini", confidence="high", source="panel_0:front_panel"),
        product_name=ExtractedField(
            value="Pasteurised Standardised Milk",
            confidence="high",
            source="panel_0:front_panel",
        ),
        variant=ExtractedField(value="Standardised", confidence="high", source="panel_0:front_panel"),
        net_quantity=ExtractedField(value="500 ml", confidence="high", source="panel_0:front_panel"),
        ingredients=ingredients or ExtractedField(),
    )


def _web_product(**updates):
    fields = {
        "brand": "Nandini",
        "product_name": "Pasteurised Standardised Milk",
        "variant": "Standardised",
        "net_quantity": "500 ml",
        "ingredients": ["milk", "vitamin D"],
        "nutrition_per_100g": {"energy_kcal": 60.0},
    }
    fields.update(updates)
    extraction = ProductExtractionResult(
        **{
            key: ExtractedField(
                value=value,
                confidence="high",
                source="web_search",
                source_url="https://example.org/product",
            )
            for key, value in fields.items()
        }
    )
    return NameSearchResolution(
        resolution_status="resolved",
        match_confidence="high",
        extraction=extraction,
        sources=["https://example.org/product"],
    )


def test_label_values_win_and_conflicts_are_recorded():
    label = _label_extraction(
        ingredients=ExtractedField(
            value=["milk"], confidence="high", source="panel_0:ingredients"
        )
    )
    merged, provenance, conflicts = _apply_web_gaps(label, _web_product())

    assert merged.ingredients.value == ["milk"]
    assert conflicts[0].field == "ingredients"
    assert conflicts[0].chosen_source == "panel_0:ingredients"
    assert provenance["nutrition_per_100g"]["source"] == "web_search"


def test_wrong_variant_is_not_used():
    merged, provenance, conflicts = _apply_web_gaps(
        _label_extraction(), _web_product(variant="Chocolate")
    )

    assert merged.ingredients.value is None
    assert provenance == {}
    assert conflicts == []


def test_exact_variant_and_size_fill_only_missing_fields():
    merged, provenance, conflicts = _apply_web_gaps(
        _label_extraction(), _web_product()
    )

    assert merged.ingredients.value == ["milk", "vitamin D"]
    assert merged.ingredients.source == "web_search"
    assert merged.nutrition_per_100g.value == {"energy_kcal": 60.0}
    assert provenance["ingredients"]["source_url"] == "https://example.org/product"
    assert conflicts == []
