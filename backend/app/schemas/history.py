from typing import Optional, List
from pydantic import BaseModel
from uuid import UUID


class ScanHistoryItem(BaseModel):
    id: str
    product_id: Optional[str] = None
    product_name: Optional[str] = None
    brand: Optional[str] = None
    category: Optional[str] = None
    score: Optional[float] = None
    rating_tier: Optional[str] = None
    rating_label: Optional[str] = None
    is_compliant: bool
    flagged_count: int
    timestamp: str
    thumbnail_url: Optional[str] = None


class ScanHistoryResponse(BaseModel):
    items: List[ScanHistoryItem]
    total: int
