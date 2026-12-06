from typing import List, Optional
from pydantic import BaseModel, model_validator

from safescan_engines.schemas import (
    ConfidenceLevel,
    LegalMetrologyOverallStatus,
    ScoreStatus,
)


class ScanHistoryItem(BaseModel):
    id: str
    product_id: Optional[str] = None
    product_name: Optional[str] = None
    brand: Optional[str] = None
    category: Optional[str] = None
    sub_category: Optional[str] = None
    variant: Optional[str] = None
    barcode: Optional[str] = None
    score: Optional[float] = None
    safety_score: Optional[float] = None
    score_status: ScoreStatus = "insufficient_data"
    score_confidence: Optional[ConfidenceLevel] = None
    nutri_score: Optional[str] = None
    rating_tier: Optional[str] = None
    rating_label: Optional[str] = None
    is_compliant: bool
    compliance_status: LegalMetrologyOverallStatus = "insufficient_data"
    compliance_score: Optional[float] = None
    flagged_count: int
    alternatives_count: int = 0
    timestamp: str
    thumbnail_url: Optional[str] = None
    source: Optional[str] = None

    @model_validator(mode="after")
    def _sync_legacy_fields(self) -> "ScanHistoryItem":
        if "compliance_status" in self.model_fields_set:
            self.is_compliant = self.compliance_status == "compliant"
        elif self.is_compliant:
            self.compliance_status = "compliant"
        if "score_status" not in self.model_fields_set:
            if self.score is not None or self.safety_score is not None:
                self.score_status = "ok"
            else:
                self.score_status = "insufficient_data"
        return self


class ScanHistoryResponse(BaseModel):
    items: List[ScanHistoryItem]
    total: int
