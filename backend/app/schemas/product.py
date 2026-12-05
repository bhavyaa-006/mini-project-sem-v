from typing import Optional, Union
from uuid import UUID
from pydantic import BaseModel, ConfigDict, computed_field


class ProductResponse(BaseModel):
    id: Union[UUID, str]
    barcode: Optional[str] = None
    name: str
    brand: Optional[str] = None
    category: str
    health_score: Optional[float] = None
    nutri_score: Optional[str] = None
    safety_score: Optional[float] = None
    ingredients_text: Optional[str] = None
    image_url: Optional[str] = None

    @computed_field
    @property
    def product_type(self) -> str:
        low = (self.category or "").strip().casefold()
        return "cosmetics" if low in {"cosmetic", "cosmetics"} else "food"

    model_config = ConfigDict(from_attributes=True)
