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
    OPENROUTER_FALLBACK_MODEL: Optional[str] = "google/gemma-4-31b-it:free"
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
    OPENROUTER_PRIMARY_TIMEOUT_SECONDS: float = 18.0
    OPENROUTER_FALLBACK_TIMEOUT_SECONDS: float = 15.0
    OPENROUTER_MAX_RETRIES: int = 2
    OPENROUTER_BACKOFF_BASE_SECONDS: float = 0.75
    OPENROUTER_REQUIRE_PROVIDER_PARAMS: bool = True
    MAX_LLM_CALLS_PER_SCAN: int = 12

    # Vision cache & scan upload guardrails
    VISION_CACHE_TTL_SECONDS: int = 3600
    VISION_CACHE_MAX_SIZE: int = 256
    SCAN_USER_RATE_LIMIT_PER_MINUTE: int = 12
    SCAN_MAX_UPLOAD_BYTES: int = 10 * 1024 * 1024
    ALTERNATIVES_MIN_SCORE_MARGIN: float = 5.0
    ALTERNATIVES_OFF_SEARCH_LIMIT: int = 12
    ALTERNATIVES_USER_RATE_LIMIT_PER_MINUTE: int = 30
    ALTERNATIVES_REQUEST_TIMEOUT_SECONDS: float = 10.0
    ALTERNATIVES_SEARCH_TIMEOUT_SECONDS: float = 2.5
    ALTERNATIVES_SEARCH_CACHE_TTL_SECONDS: int = 300
    ALTERNATIVES_MAX_RESULTS: int = 3
    HISTORY_DEFAULT_LIMIT: int = 20
    HISTORY_MAX_LIMIT: int = 100

    # Optional Web Search Providers (Tier 2 fallback before zero-key ddgs)
    TAVILY_API_KEY: Optional[str] = None
    SERPER_API_KEY: Optional[str] = None

    @property
    def cors_origins_list(self) -> List[str]:
        raw = self.ALLOWED_ORIGINS if self.ALLOWED_ORIGINS is not None else self.CORS_ORIGINS
        return [o.strip() for o in raw.split(",") if o.strip()]

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
