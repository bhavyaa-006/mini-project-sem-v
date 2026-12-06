from typing import List, Literal, Optional
from pydantic import BaseModel, Field

from safescan_engines.schemas import RetakeReason


class ScanResponse(BaseModel):
    scan_id: str
    status: str = "success"
    message: Optional[str] = None
    ocr_fields: Optional[dict] = None


class RetakePhotoResponse(BaseModel):
    """Structured HTTP 422 payload returned when uploaded packaging photos are unusable."""

    code: Literal["retake_photo"] = "retake_photo"
    status: Literal["retake_photo"] = "retake_photo"
    detail: str
    reason: RetakeReason
    reasons: List[RetakeReason] = Field(default_factory=list)
    guidance: str
    panel_index: Optional[int] = None


class SelectedSearchCandidate(BaseModel):
    """Candidate selected by user from an ambiguous name-search response."""

    barcode: Optional[str] = None
    name: str
    brand: Optional[str] = None
    variant: Optional[str] = None
    size: Optional[str] = None
    category: Optional[str] = None
    source_url: Optional[str] = None


class AnalyzeRequest(BaseModel):
    barcode: Optional[str] = None
    product_name: Optional[str] = None
    category: Optional[str] = "auto"
    ocr_text: Optional[str] = None
    candidate: Optional[SelectedSearchCandidate] = None


class LegalMetrologyFieldConfirmation(BaseModel):
    field: Literal[
        "mrp",
        "net_quantity",
        "manufacture_date",
        "expiry_date",
        "batch_number",
        "manufacturer_name",
        "manufacturer_address",
        "consumer_care_details",
        "country_of_origin",
        "fssai_license_number",
    ]
    value: str = Field(min_length=1, max_length=500)
