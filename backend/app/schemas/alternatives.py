from typing import List, Literal, Optional
from pydantic import BaseModel, Field

from app.schemas.analysis import AlternativeProduct


class AlternativesResponse(BaseModel):
    alternatives: List[AlternativeProduct] = Field(default_factory=list)
    total: int = 0
    status: Literal["ok", "insufficient_data", "none_found"] = "ok"
    reason: Optional[str] = None
