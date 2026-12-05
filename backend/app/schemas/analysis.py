from typing import Dict, List, Optional
from pydantic import BaseModel, Field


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
    status: str
    field: Optional[str] = None
    extracted_value: Optional[str] = None
    note: Optional[str] = None
    source: Optional[str] = None


class LegalMetrology(BaseModel):
    compliant: bool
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
    missing_fields: List[str] = Field(default_factory=list)
    compliance_score: Optional[float] = None
    notes: Optional[str] = None
    mandatory_declarations: List[str] = Field(default_factory=list)
    verified_fields: List[str] = Field(default_factory=list)
    field_statuses: Dict[str, str] = Field(default_factory=dict)
    checks: List[LegalMetrologyCheck] = Field(default_factory=list)
    clause_checks: List[LegalMetrologyCheck] = Field(default_factory=list)
    verified_declarations: List[str] = Field(default_factory=list)
    raw_ocr_text: Optional[str] = None


class AlternativeProduct(BaseModel):
    id: str
    name: str
    brand: str
    category: str
    score: float
    rating_tier: str
    highlight_reason: str
    mrp: Optional[str] = None
    net_quantity: Optional[str] = None
    image_url: Optional[str] = None


class ProductAnalysisResponse(BaseModel):
    scan_id: str
    id: Optional[str] = None
    barcode: Optional[str] = None
    name: Optional[str] = None
    brand: Optional[str] = None
    category: Optional[str] = None
    product_type: Optional[str] = None
    score: Optional[float] = None
    rating_tier: Optional[str] = None
    rating_label: Optional[str] = None
    nutri_score: Optional[str] = None
    safety_score: Optional[float] = None
    summary: str
    image_url: Optional[str] = None
    ingredients_text: Optional[str] = None
    ingredients_list: Optional[List[str]] = None
    flagged_ingredients: List[FlaggedIngredient] = Field(default_factory=list)
    positive_points: List[str] = Field(default_factory=list)
    negative_points: List[str] = Field(default_factory=list)
    legal_metrology: LegalMetrology
    alternatives: List[AlternativeProduct] = Field(default_factory=list)
    scanned_at: Optional[str] = None
    pack_verified: Optional[bool] = None
    nutrition_facts: Dict[str, float] = Field(default_factory=dict)
    quantity: Optional[str] = None
    categories_tags: List[str] = Field(default_factory=list)
    labels_tags: List[str] = Field(default_factory=list)
    nova_group: Optional[int] = None
    source: Optional[str] = None
    source_urls: List[str] = Field(default_factory=list)
