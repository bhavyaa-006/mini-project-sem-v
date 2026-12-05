from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List, Optional


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str = "postgresql://safescan:safescan@localhost:5432/safescan_db"

    # JWT
    SECRET_KEY: str = "dev_secret_key_change_in_production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    # Admin account seed
    ADMIN_EMAIL: str = "safescan@admin.com"
    ADMIN_PASSWORD: str = "admin123"

    # App
    APP_ENV: str = "development"
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000"
    ALLOWED_ORIGINS: Optional[str] = None

    # Optional Gemini API
    GEMINI_API_KEY: str = ""

    # Optional OpenRouter API (for Vision-Direct & Legal Metrology OCR structuring)
    OPENROUTER_API_KEY: Optional[str] = None
    OPENROUTER_MODEL: str = "google/gemma-4-26b-a4b-it:free"
    OPENROUTER_FALLBACK_MODEL: str = "openrouter/free"
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"

    # Optional Web Search Providers (Tier 2 fallback before zero-key ddgs)
    TAVILY_API_KEY: Optional[str] = None
    SERPER_API_KEY: Optional[str] = None

    @property
    def cors_origins_list(self) -> List[str]:
        raw = self.ALLOWED_ORIGINS if self.ALLOWED_ORIGINS is not None else self.CORS_ORIGINS
        return [o.strip() for o in raw.split(",") if o.strip()]

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
