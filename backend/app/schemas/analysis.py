from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, model_validator

from safescan_engines.classifier import normalize_product_type, to_internal_category
from safescan_engines.health.ingredient_matcher import split_ingredients
from safescan_engines.schemas import (
    ConfidenceLevel,
    ExtractionConflict,
    LegalMetrologyOverallStatus,
    ProductExtractionResult,
    ScoreFactor,
    ScoreStatus,
    SearchCandidate,
    TriStateCheckStatus,
)

_EMPTY_IDENTITY_SENTINELS = {
    "",
    "unknown",
    "unknown product",
    "unidentified",
    "unidentified label",
    "not identified",
    "null",
    "none",
}


def _clean_scalar_text(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if cleaned.casefold() in _EMPTY_IDENTITY_SENTINELS:
        return None
    return cleaned


class FlaggedIngredient(BaseModel):
    name: str
    hazard_level: str                  # "low" | "moderate" | "high" | "info"
    reason: str
    category: Optional[str] = None
    scientific_details: Optional[str] = None
    regulatory_status: Optional[str] = None
    e_number: Optional[str] = None
    data_source: Optional[str] = None
    is_verified: Optional[bool] = None


class LegalMetrologyCheck(BaseModel):
    clause_id: str
    title: str
    status: str                        # Stage 3+: "pass" | "fail" | "insufficient_data"
    check_status: Optional[TriStateCheckStatus] = None
    field: Optional[str] = None
    extracted_value: Optional[str] = None
    note: Optional[str] = None
    reason: Optional[str] = None
    source: Optional[str] = None
    confidence: Optional[ConfidenceLevel] = None


class LegalMetrology(BaseModel):
    compliant: bool = False
    overall_status: LegalMetrologyOverallStatus = "insufficient_data"
    mrp: Optional[str] = None
    net_quantity: Optional[str] = None
    expiry_date: Optional[str] = None
    manufacture_date: Optional[str] = None
    batch_number: Optional[str] = None
    manufacturer_name: Optional[str] = None
    manufacturer_address: Optional[str] = None
    consumer_care_details: Optional[str] = None
    country_of_origin: Optional[str] = None
    fssai_license_number: Optional[str] = None
    isi_bis_number: Optional[str] = None
    cdsco_license_number: Optional[str] = None
    veg_non_veg_mark: Optional[str] = None
    pao_months: Optional[str] = None
    shelf_life: Optional[str] = None
    unit_sale_price: Optional[str] = None
    importer_name: Optional[str] = None
    directions_for_use: Optional[str] = None
    storage_instructions: Optional[str] = None
    product_expired: bool = False
    expiry_warning: Optional[str] = None
    missing_fields: List[str] = Field(default_factory=list)
    missing_required_fields: List[str] = Field(default_factory=list)
    failed_fields: List[str] = Field(default_factory=list)
    compliance_score: Optional[float] = None
    notes: Optional[str] = None
    mandatory_declarations: List[str] = Field(default_factory=list)
    verified_fields: List[str] = Field(default_factory=list)
    field_statuses: Dict[str, str] = Field(default_factory=dict)
    field_confidences: Dict[str, ConfidenceLevel] = Field(default_factory=dict)
    field_sources: Dict[str, str] = Field(default_factory=dict)
    checks: List[LegalMetrologyCheck] = Field(default_factory=list)
    clause_checks: List[LegalMetrologyCheck] = Field(default_factory=list)
    verified_declarations: List[str] = Field(default_factory=list)
    raw_ocr_text: Optional[str] = None

    @model_validator(mode="after")
    def _sync_overall_status_and_compliant(self) -> "LegalMetrology":
        # compliant is ALWAYS derived from overall_status (no legacy compliant=True override).
        if "overall_status" not in self.model_fields_set:
            checks = self.checks or self.clause_checks
            if any(
                (c.check_status or c.status).casefold() in {"fail", "non_compliant", "noncompliant"}
                for c in checks
            ):
                self.overall_status = "non_compliant"
            else:
                self.overall_status = "insufficient_data"
        self.compliant = self.overall_status == "compliant"
        return self


class AlternativeProduct(BaseModel):
    id: str
    name: str
    brand: str
    category: str
    sub_category: Optional[str] = None
    score: Optional[float] = None
    safety_score: Optional[float] = None
    rating_tier: Optional[str] = None
    compliance_status: Optional[LegalMetrologyOverallStatus] = None
    highlight_reason: str
    why_better: List[str] = Field(default_factory=list)
    trade_offs: List[str] = Field(default_factory=list)
    unverified_fields: List[str] = Field(default_factory=list)
    mrp: Optional[str] = None
    net_quantity: Optional[str] = None
    price_per_unit: Optional[float] = None
    price_unit: Optional[str] = None
    image_url: Optional[str] = None
    data_source: Optional[str] = None


class ProductAnalysisResponse(BaseModel):
    scan_id: str
    id: Optional[str] = None
    barcode: Optional[str] = None
    name: Optional[str] = None
    product_name: Optional[str] = None
    brand: Optional[str] = None
    category: Optional[str] = None
    sub_category: Optional[str] = None
    variant: Optional[str] = None
    product_type: Optional[str] = None
    score: Optional[float] = None
    rating_tier: Optional[str] = None
    rating_label: Optional[str] = None
    nutri_score: Optional[str] = None
    safety_score: Optional[float] = None
    score_status: ScoreStatus = "insufficient_data"
    score_source: Optional[str] = None
    score_confidence: Optional[ConfidenceLevel] = None
    score_reason: Optional[str] = None
    missing_score_fields: List[str] = Field(default_factory=list)
    score_factors: List[ScoreFactor] = Field(default_factory=list)
    score_assumptions: List[str] = Field(default_factory=list)
    summary: str
    image_url: Optional[str] = None
    ingredients_text: Optional[str] = None
    ingredients_raw: Optional[str] = None
    ingredients_list: Optional[List[str]] = None
    ingredients: List[str] = Field(default_factory=list)
    allergens: List[str] = Field(default_factory=list)
    claims: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    product_expired: bool = False
    expiry_warning: Optional[str] = None
    flagged_ingredients: List[FlaggedIngredient] = Field(default_factory=list)
    positive_points: List[str] = Field(default_factory=list)
    negative_points: List[str] = Field(default_factory=list)
    legal_metrology: LegalMetrology
    alternatives: List[AlternativeProduct] = Field(default_factory=list)
    alternatives_status: Literal["ok", "insufficient_data", "none_found"] = "insufficient_data"
    alternatives_reason: Optional[str] = None
    scanned_at: Optional[str] = None
    pack_verified: Optional[bool] = None
    nutrition_facts: Dict[str, float] = Field(default_factory=dict)
    nutrition_per_100g: Optional[Dict[str, float]] = None
    nutrition_per_serving: Dict[str, float] = Field(default_factory=dict)
    serving_size: Optional[str] = None
    veg_non_veg_mark: Optional[str] = None
    fssai_license: Optional[str] = None
    cdsco_license: Optional[str] = None
    active_ingredients: List[str] = Field(default_factory=list)
    fragrance_and_allergens: List[str] = Field(default_factory=list)
    skin_or_hair_type: Optional[str] = None
    spf_or_pa_rating: Optional[str] = None
    pao_months: Optional[str] = None
    directions_for_use: Optional[str] = None
    warnings_and_precautions: List[str] = Field(default_factory=list)
    food_compliance: Optional[Dict[str, Any]] = None
    cosmetic_compliance: Optional[Dict[str, Any]] = None
    extraction_notes: List[str] = Field(default_factory=list)
    quantity: Optional[str] = None
    categories_tags: List[str] = Field(default_factory=list)
    labels_tags: List[str] = Field(default_factory=list)
    nova_group: Optional[int] = None
    source: Optional[str] = None
    source_urls: List[str] = Field(default_factory=list)
    extraction: Optional[ProductExtractionResult] = None
    extraction_conflicts: List[ExtractionConflict] = Field(default_factory=list)
    field_sources: Dict[str, str] = Field(default_factory=dict)
    field_confidences: Dict[str, ConfidenceLevel] = Field(default_factory=dict)
    resolution_status: Literal["resolved", "ambiguous"] = "resolved"
    candidates: List[SearchCandidate] = Field(default_factory=list)
    data_source: Optional[str] = None
    sources: List[str] = Field(default_factory=list)
    listed_price: Optional[str] = None
    listed_price_label: Optional[str] = None
    is_unverified_web_result: bool = False
    unverified_banner: Optional[str] = None
    extraction_path: Optional[str] = None
    extraction_note: Optional[str] = None
<<<<<<< HEAD
    is_partial_extraction: bool = False
=======
    partial_extraction: bool = False
    offline_extraction: bool = False
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    missing_panels_hint: List[str] = Field(default_factory=list)
    enrichment_status: Literal["not_needed", "applied", "skipped_low_identity", "no_match", "ambiguous"] = "not_needed"
    enrichment_note: Optional[str] = None
    enrichment_sources: List[str] = Field(default_factory=list)
    is_unverified_web_data: bool = False
    field_provenance: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    enrichment_candidates: List[Dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _sync_additive_statuses(self) -> "ProductAnalysisResponse":
        # Hoist nested extraction / compliance identity and formulation fields to top level cleanly.
        ext = self.extraction
        hoisted_name = (
            _clean_scalar_text(self.product_name)
            or _clean_scalar_text(self.name)
            or (_clean_scalar_text(ext.product_name.value) if ext is not None else None)
            or (_clean_scalar_text(self.food_compliance.get("product_name")) if isinstance(self.food_compliance, dict) else None)
            or (_clean_scalar_text(self.cosmetic_compliance.get("product_name")) if isinstance(self.cosmetic_compliance, dict) else None)
        )
        self.name = hoisted_name
        self.product_name = hoisted_name

        hoisted_brand = (
            _clean_scalar_text(self.brand)
            or (_clean_scalar_text(ext.brand.value) if ext is not None else None)
            or (_clean_scalar_text(self.food_compliance.get("brand")) if isinstance(self.food_compliance, dict) else None)
            or (_clean_scalar_text(self.cosmetic_compliance.get("brand")) if isinstance(self.cosmetic_compliance, dict) else None)
        )
        if hoisted_brand:
            self.brand = hoisted_brand

        norm_type = normalize_product_type(
            self.product_type
            or self.category
            or (ext.category.value if ext is not None else None)
        )
        if not self.category and norm_type:
            self.category = to_internal_category(norm_type)
        if not self.product_type and norm_type:
            self.product_type = norm_type

        if not self.barcode and ext is not None and _clean_scalar_text(ext.barcode.value):
            self.barcode = _clean_scalar_text(ext.barcode.value)

        ing_from_list = [str(item).strip() for item in (self.ingredients_list or []) if str(item).strip()]
        ing_from_top = [str(item).strip() for item in (self.ingredients or []) if str(item).strip()]
        ing_from_ext = (
            [str(item).strip() for item in (ext.ingredients.value or []) if str(item).strip()]
            if ext is not None and ext.ingredients.value
            else []
        )
        resolved_ingredients = (
            ing_from_list
            or ing_from_top
            or ing_from_ext
            or (split_ingredients(self.ingredients_text) if self.ingredients_text else [])
        )
        if resolved_ingredients:
            self.ingredients = list(resolved_ingredients)
            if self.ingredients_list is None or not self.ingredients_list:
                self.ingredients_list = list(resolved_ingredients)
            if not self.ingredients_text:
                self.ingredients_text = ", ".join(resolved_ingredients)
            if not self.ingredients_raw:
                self.ingredients_raw = (
                    _clean_scalar_text(ext.ingredients_raw) if ext is not None else None
                ) or self.ingredients_text
        else:
            self.ingredients = []
            if not self.ingredients_raw and ext is not None:
                self.ingredients_raw = _clean_scalar_text(ext.ingredients_raw)

        if self.product_type != "cosmetics" and self.category != "cosmetic":
            ext_nutr = (
                dict(ext.nutrition_per_100g.value)
                if ext is not None and isinstance(ext.nutrition_per_100g.value, dict) and ext.nutrition_per_100g.value
                else None
            )
            if not self.nutrition_facts and self.nutrition_per_100g:
                self.nutrition_facts = dict(self.nutrition_per_100g)
            elif not self.nutrition_facts and ext_nutr:
                self.nutrition_facts = dict(ext_nutr)
            if self.nutrition_per_100g is None and self.nutrition_facts:
                self.nutrition_per_100g = dict(self.nutrition_facts)
        else:
            self.nutrition_facts = {}
            self.nutrition_per_100g = None

        if "score_status" not in self.model_fields_set and self.resolution_status == "resolved":
            if self.score is not None or self.safety_score is not None:
                self.score_status = "ok"
            else:
                self.score_status = "insufficient_data"
        if "alternatives_status" not in self.model_fields_set and self.alternatives:
            self.alternatives_status = "ok"
        if not self.data_source and self.source:
            self.data_source = self.source
        elif not self.source and self.data_source:
            self.source = self.data_source
        if not self.sources and self.source_urls:
            self.sources = list(self.source_urls)
        elif not self.source_urls and self.sources:
            self.source_urls = list(self.sources)
        if self.listed_price and not self.listed_price_label:
            self.listed_price_label = "listed price (unverified)"
        if self.is_unverified_web_result and not self.unverified_banner:
            self.unverified_banner = "unverified, from web sources"
        return self
