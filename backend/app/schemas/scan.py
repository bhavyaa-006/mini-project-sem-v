from typing import Literal, Optional, List
from pydantic import BaseModel, Field


class ScanResponse(BaseModel):
    scan_id: str
    status: str = "success"
    message: Optional[str] = None
    ocr_fields: Optional[dict] = None


class AnalyzeRequest(BaseModel):
    barcode: Optional[str] = None
    product_name: Optional[str] = None
    category: Optional[str] = "auto"
    ocr_text: Optional[str] = None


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
