from enum import Enum
from typing import Any, Generic, Literal, Optional, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")

ConfidenceLevel = Literal["high", "medium", "low"]
TriStateCheckStatus = Literal["pass", "fail", "insufficient_data"]
LegalMetrologyOverallStatus = Literal["compliant", "non_compliant", "insufficient_data"]
ScoreStatus = Literal["ok", "insufficient_data"]
RetakeReason = Literal[
    "blurry",
    "glare",
    "cut_off",
    "label_not_visible",
    "too_dark",
    "unreadable",
]
VegMark = Literal["veg", "non_veg", "egg", "vegan"]


class ProductDomain(str, Enum):
    FOOD = "food"
    COSMETIC = "cosmetic"


class NutriGrade(str, Enum):
    A = "A"
    B = "B"
    C = "C"
    D = "D"
    E = "E"


class CosmeticBand(str, Enum):
    GOOD = "Good"
    FAIR = "Fair"
    CAUTION = "Caution"
    AVOID = "Avoid"


class SeverityTier(str, Enum):
    HIGH = "high"
    MODERATE = "moderate"
    LOW = "low"


class ComplianceStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"


class DataStatus(str, Enum):
    OK = "OK"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    NOT_FOUND = "NOT_FOUND"


class NutrientProfile(BaseModel):
    energy_kcal: float | None = Field(default=None, ge=0)
    sugars_g: float | None = Field(default=None, ge=0)
    saturated_fat_g: float | None = Field(default=None, ge=0)
    sodium_mg: float | None = Field(default=None, ge=0)
    fiber_g: float | None = Field(default=None, ge=0)
    protein_g: float | None = Field(default=None, ge=0)
    fvl_percent: float | None = Field(default=None, ge=0, le=100)


class NormalizedProduct(BaseModel):
    barcode: str | None = None
    name: str | None = None
    brand: str | None = None
    domain: ProductDomain
    category: str | None = None
    ingredients_raw: str | None = None
    ingredients_list: list[str] = Field(default_factory=list)
    nutrients: NutrientProfile | None = None
    source: Literal["off", "obf", "opf", "web_search", "ocr", "manual"] = "off"


class IngredientHit(BaseModel):
    raw_token: str
    matched_canonical: str
    match_type: Literal["exact", "fuzzy"]
    match_score: float = Field(ge=0, le=100)
    severity: SeverityTier
    position: int = Field(ge=1)
    position_factor: float
    points_deducted: float = Field(ge=0)
    reason: str
    source_url: str | None = None


class HealthResult(BaseModel):
    status: DataStatus
    domain: ProductDomain
    nutri_raw_score: int | None = None
    nutri_grade: NutriGrade | None = None
    cosmetic_score: int | None = Field(default=None, ge=0, le=100)
    cosmetic_band: CosmeticBand | None = None
    capped_by_high_severity: bool = False
    deductions: list[IngredientHit] = Field(default_factory=list)
    personal_alerts: list[str] = Field(default_factory=list)


class ClauseCheck(BaseModel):
    clause_id: str
    title: str
    status: ComplianceStatus
    field: str | None = None
    extracted_value: str | None = None
    note: str = ""
    confidence: Optional[ConfidenceLevel] = None
    source: Optional[str] = None


class ComplianceResult(BaseModel):
    overall_status: ComplianceStatus
    checks: list[ClauseCheck] = Field(default_factory=list)
    dual_mrp_detected: bool = False
    product_expired: bool = False
    expiry_warning: Optional[str] = None
    declarations: dict[str, str] = Field(default_factory=dict)


class AuditReportPayload(BaseModel):
    product: NormalizedProduct
    health: HealthResult
    compliance: ComplianceResult
    alternatives: list[NormalizedProduct] = Field(default_factory=list)
    summary_highlights: list[str] = Field(default_factory=list)


class ExtractedField(BaseModel, Generic[T]):
    """Single extracted label field with value (null if missing), confidence, and provenance."""

    value: Optional[T] = None
    confidence: Optional[ConfidenceLevel] = None
    source: Optional[str] = None
    source_url: Optional[str] = None
    image_index: Optional[int] = None
    region: Optional[str] = None
    validation_note: Optional[str] = None


class SearchCandidate(BaseModel):
    """Ambiguous product search candidate presented for user selection."""

    name: str
    brand: Optional[str] = None
    variant: Optional[str] = None
    size: Optional[str] = None
    barcode: Optional[str] = None
    category: Optional[Literal["food", "cosmetic"]] = None
    source_url: Optional[str] = None
    data_source: Optional[str] = None


class LabelRegionTranscription(BaseModel):
    """Pass 1 verbatim transcription grouped by packaging region."""

    front_panel: Optional[str] = None
    ingredients: Optional[str] = None
    nutrition_facts: Optional[str] = None
    legal_block: Optional[str] = None
    barcode_area: Optional[str] = None
    other: Optional[str] = None
    detected_product_type: Optional[Literal["food", "cosmetics"]] = None
    image_quality_ok: bool = True
    unusable_reasons: list[RetakeReason] = Field(default_factory=list)
    quality_notes: Optional[str] = None


class CertificationMark(BaseModel):
    """Licence or certification mark/number found on the package."""

    scheme: str
    number: Optional[str] = None
    confidence: Optional[ConfidenceLevel] = None
    source: Optional[str] = None
    is_valid_format: Optional[bool] = None


class ExtractionConflict(BaseModel):
    """Records disagreement between multiple panels/sources for the same field."""

    field: str
    values: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    chosen_value: Optional[str] = None
    chosen_source: Optional[str] = None
    reason: Optional[str] = None


class ProductExtractionResult(BaseModel):
    """Full structured product extraction with per-field confidence and source."""

    product_name: ExtractedField[str] = Field(default_factory=ExtractedField)
    brand: ExtractedField[str] = Field(default_factory=ExtractedField)
    category: ExtractedField[Literal["food", "cosmetic"]] = Field(
        default_factory=ExtractedField
    )
    sub_category: ExtractedField[str] = Field(default_factory=ExtractedField)
    variant: ExtractedField[str] = Field(default_factory=ExtractedField)
    ingredients_raw: Optional[str] = None
    ingredients: ExtractedField[list[str]] = Field(default_factory=ExtractedField)
    active_ingredients: ExtractedField[list[str]] = Field(default_factory=ExtractedField)
    fragrance_and_allergens: ExtractedField[list[str]] = Field(default_factory=ExtractedField)
    skin_or_hair_type: ExtractedField[str] = Field(default_factory=ExtractedField)
    spf_or_pa_rating: ExtractedField[str] = Field(default_factory=ExtractedField)
    nutrition_per_100g: ExtractedField[dict[str, float]] = Field(
        default_factory=ExtractedField
    )
    nutrition_per_serving: ExtractedField[dict[str, float]] = Field(
        default_factory=ExtractedField
    )
    serving_size: ExtractedField[str] = Field(default_factory=ExtractedField)
    servings_per_pack: ExtractedField[float] = Field(default_factory=ExtractedField)
    allergens: ExtractedField[list[str]] = Field(default_factory=ExtractedField)
    claims: ExtractedField[list[str]] = Field(default_factory=ExtractedField)
    warnings: ExtractedField[list[str]] = Field(default_factory=ExtractedField)
    net_quantity: ExtractedField[str] = Field(default_factory=ExtractedField)
    mrp: ExtractedField[str] = Field(default_factory=ExtractedField)
    mrp_value: ExtractedField[float] = Field(default_factory=ExtractedField)
    unit_sale_price: ExtractedField[str] = Field(default_factory=ExtractedField)
    batch_number: ExtractedField[str] = Field(default_factory=ExtractedField)
    manufacture_date: ExtractedField[str] = Field(default_factory=ExtractedField)
    expiry_date: ExtractedField[str] = Field(default_factory=ExtractedField)
    pao_months: ExtractedField[str] = Field(default_factory=ExtractedField)
    shelf_life: ExtractedField[str] = Field(default_factory=ExtractedField)
    manufacturer_name: ExtractedField[str] = Field(default_factory=ExtractedField)
    importer_name: ExtractedField[str] = Field(default_factory=ExtractedField)
    manufacturer_address: ExtractedField[str] = Field(default_factory=ExtractedField)
    country_of_origin: ExtractedField[str] = Field(default_factory=ExtractedField)
    storage_instructions: ExtractedField[str] = Field(default_factory=ExtractedField)
    directions_for_use: ExtractedField[str] = Field(default_factory=ExtractedField)
    fssai_license_number: ExtractedField[str] = Field(default_factory=ExtractedField)
    isi_bis_number: ExtractedField[str] = Field(default_factory=ExtractedField)
    cdsco_license_number: ExtractedField[str] = Field(default_factory=ExtractedField)
    other_certifications: list[CertificationMark] = Field(default_factory=list)
    barcode: ExtractedField[str] = Field(default_factory=ExtractedField)
    consumer_care_details: ExtractedField[str] = Field(default_factory=ExtractedField)
    veg_non_veg_mark: ExtractedField[VegMark] = Field(default_factory=ExtractedField)
    food_compliance: Optional[dict[str, Any]] = None
    cosmetic_compliance: Optional[dict[str, Any]] = None
    extraction_notes: list[str] = Field(default_factory=list)
    score_assumptions: list[str] = Field(default_factory=list)
    raw_transcription: Optional[LabelRegionTranscription] = None
    raw_ocr_text: Optional[str] = None
    conflicts: list[ExtractionConflict] = Field(default_factory=list)
    field_sources: dict[str, str] = Field(default_factory=dict)
    image_hashes: list[str] = Field(default_factory=list)
    model_used: Optional[str] = None


class ScoreFactor(BaseModel):
    """Single deterministic factor contributing to the safety/health score."""

    factor: str
    impact: Literal["positive", "negative", "neutral", "cap"]
    detail: str
    points: Optional[float] = None
    source: Optional[str] = None

