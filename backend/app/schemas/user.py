from typing import Optional, List, Union
from uuid import UUID
from pydantic import BaseModel, EmailStr, ConfigDict


class UserProfileResponse(BaseModel):
    id: Union[UUID, str]
    name: str
    email: EmailStr
    role: str
    is_admin: bool = False
    skin_type: Optional[str] = None
    dietary_preferences: List[str] = []
    allergies: List[str] = []
    ingredient_preferences: List[str] = []
    scans_count: int = 0
    created_at: str

    model_config = ConfigDict(from_attributes=True)


class UpdateProfileRequest(BaseModel):
    name: Optional[str] = None
    skin_type: Optional[str] = None
    dietary_preferences: Optional[List[str]] = None
    allergies: Optional[List[str]] = None
    ingredient_preferences: Optional[List[str]] = None
