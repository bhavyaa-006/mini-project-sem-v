import json
from typing import Any, Dict, List, Optional, Union
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, model_validator

from safescan_engines.classifier import normalize_product_type
from safescan_engines.data_sources.normalizer import normalize_nutrition_units
from safescan_engines.health.ingredient_matcher import split_ingredients

_SENTINEL_NAMES = {"", "unknown", "unknown product", "unidentified", "unidentified label", "not identified", "null", "none"}


def _clean_text(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    if stripped.casefold() in _SENTINEL_NAMES:
        return None
    return stripped


class ProductResponse(BaseModel):
    id: Union[UUID, str]
    barcode: Optional[str] = None
    name: str
    product_name: Optional[str] = None
    brand: Optional[str] = None
    category: str
    product_type: Optional[str] = None
    health_score: Optional[float] = None
    nutri_score: Optional[str] = None
    safety_score: Optional[float] = None
    ingredients_text: Optional[str] = None
    ingredients: List[str] = Field(default_factory=list)
    nutrition_per_100g: Optional[Dict[str, float]] = None
    legal_metrology: Optional[Dict[str, Any]] = None
    image_url: Optional[str] = None

    @model_validator(mode="after")
    def _sync_product_fields(self) -> "ProductResponse":
        norm_type = normalize_product_type(self.product_type or self.category)
        if not self.product_type:
            self.product_type = norm_type or (
                "cosmetics" if (self.category or "").strip().casefold() in {"cosmetic", "cosmetics"} else "food"
            )
        clean_name = _clean_text(self.product_name) or _clean_text(self.name)
        if clean_name:
            self.product_name = clean_name
            if not _clean_text(self.name):
                self.name = clean_name
        if not self.ingredients and self.ingredients_text:
            self.ingredients = split_ingredients(self.ingredients_text)
        if self.product_type == "cosmetics":
            self.nutrition_per_100g = None
        return self

    model_config = ConfigDict(from_attributes=True)


def product_to_response(product: Any) -> ProductResponse:
    """Hydrate ProductResponse from ORM Product + off_data with top-level ingredients & nutrition."""
    off_raw = getattr(product, "off_data", None)
    off_map: Dict[str, Any] = {}
    if isinstance(off_raw, dict):
        off_map = off_raw
    elif isinstance(off_raw, str) and off_raw.strip():
        try:
            parsed = json.loads(off_raw)
            if isinstance(parsed, dict):
                off_map = parsed
        except (TypeError, ValueError):
            off_map = {}

    raw_name = (
        _clean_text(getattr(product, "name", None))
        or _clean_text(off_map.get("product_name"))
        or _clean_text(off_map.get("product_name_en"))
        or _clean_text(off_map.get("name"))
        or _clean_text(off_map.get("generic_name"))
    )
    brand = (
        _clean_text(getattr(product, "brand", None))
        or _clean_text(off_map.get("brands"))
        or _clean_text(off_map.get("brand"))
    )
    category = getattr(product, "category", None) or "food"
    product_type = normalize_product_type(off_map.get("product_type") or category) or (
        "cosmetics" if str(category).strip().casefold() in {"cosmetic", "cosmetics"} else "food"
    )
    ing_text = (
        getattr(product, "ingredients_text", None)
        or _clean_text(off_map.get("ingredients_text"))
        or _clean_text(off_map.get("ingredients_text_en"))
    )
    ingredients = split_ingredients(ing_text) if ing_text else []
    if not ingredients and isinstance(off_map.get("ingredients"), list):
        ingredients = [str(item).strip() for item in off_map["ingredients"] if str(item).strip()]

    nutrition_per_100g: Optional[Dict[str, float]] = None
    if product_type != "cosmetics":
        nutriments = off_map.get("nutriments") or off_map.get("nutrition_per_100g")
        if isinstance(nutriments, dict) and nutriments:
            normalized = normalize_nutrition_units(nutriments)
            nutrition_per_100g = normalized or None

    legal_meta = {
        k: v
        for k, v in {
            "mrp": _clean_text(off_map.get("mrp") or off_map.get("listed_price")),
            "net_quantity": _clean_text(off_map.get("quantity") or off_map.get("product_quantity")),
            "manufacturer_name": _clean_text(
                off_map.get("manufacturer")
                or off_map.get("manufacturer_name")
                or off_map.get("manufacturing_places")
            ),
            "fssai_license_number": _clean_text(off_map.get("_safescan_fssai_license"))
            if product_type != "cosmetics"
            else None,
            "cdsco_license_number": _clean_text(off_map.get("_safescan_cdsco_license"))
            if product_type == "cosmetics"
            else None,
        }.items()
        if v is not None
    }

    return ProductResponse(
        id=getattr(product, "id"),
        barcode=getattr(product, "barcode", None),
        name=raw_name or "Unknown",
        product_name=raw_name,
        brand=brand,
        category=category,
        product_type=product_type,
        health_score=getattr(product, "health_score", None),
        nutri_score=None if product_type == "cosmetics" else getattr(product, "nutri_score", None),
        safety_score=getattr(product, "safety_score", None),
        ingredients_text=ing_text,
        ingredients=ingredients,
        nutrition_per_100g=nutrition_per_100g,
        legal_metrology=legal_meta or None,
        image_url=getattr(product, "image_url", None) or _clean_text(off_map.get("image_url")),
    )
