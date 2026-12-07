from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List, Optional

_DEFAULT_SECRET_KEY = "dev_secret_key_change_in_production"
_DEFAULT_ADMIN_PASSWORD = "admin123"
_DEV_APP_ENVS = {"development", "dev", "local", "test", "testing"}


def validate_security_settings(settings_obj: "Settings") -> None:
    """Fail fast outside development if unsafe default JWT or admin credentials are configured."""
    app_env = (settings_obj.APP_ENV or "").strip().lower()
    if app_env in _DEV_APP_ENVS:
        return

    secret = (settings_obj.SECRET_KEY or "").strip()
    if not secret or secret == _DEFAULT_SECRET_KEY or len(secret) < 16:
        raise ValueError(
            "Unsafe SECRET_KEY configured for non-development APP_ENV. "
            "Set a strong random SECRET_KEY (>= 16 chars)."
        )

    admin_pw = (settings_obj.ADMIN_PASSWORD or "").strip()
    if not admin_pw or admin_pw == _DEFAULT_ADMIN_PASSWORD or len(admin_pw) < 8:
        raise ValueError(
            "Unsafe ADMIN_PASSWORD configured for non-development APP_ENV. "
            "Set a strong ADMIN_PASSWORD (>= 8 chars) before booting."
        )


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

<<<<<<< HEAD
    # Optional Gemini API (deterministic engines remain available without a key)
=======
    # Primary LLM & Vision provider (Google Gemini OpenAI-compatible API)
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    GEMINI_API_KEY: str = ""
    GEMINI_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    GEMINI_PRIMARY_MODEL: str = "gemini-2.5-flash"
    GEMINI_FALLBACK_MODEL: str = "gemini-2.0-flash"

<<<<<<< HEAD
    # Shared LLM / Vision timeouts & retry budget
=======
    # Optional legacy provider fields (kept optional so server boots with only GEMINI_API_KEY)
    GROQ_API_KEY: Optional[str] = None
    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"
    GROQ_MODEL: str = "qwen/qwen3.8-27b"
    CLOUDFLARE_ACCOUNT_ID: Optional[str] = None
    CLOUDFLARE_API_TOKEN: Optional[str] = None
    CLOUDFLARE_MODEL: str = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    CLOUDFLARE_VISION_MODEL: str = "@cf/meta/llama-3.2-11b-vision-instruct"

    # Shared LLM / Vision timeouts & retry budget (0 automatic retries, fast failover)
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    LLM_PRIMARY_TIMEOUT_SECONDS: float = 12.0
    LLM_FALLBACK_TIMEOUT_SECONDS: float = 10.0
    LLM_MAX_RETRIES: int = 0
    LLM_BACKOFF_BASE_SECONDS: float = 0.0
<<<<<<< HEAD
    LLM_ENRICHMENT_TIMEOUT_SECONDS: float = 28.0
=======
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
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
    NAME_SEARCH_CACHE_TTL_SECONDS: int = 1800
    NAME_SEARCH_NEGATIVE_CACHE_TTL_SECONDS: int = 300
    NAME_SEARCH_CACHE_MAX_SIZE: int = 256
    NAME_SEARCH_USER_RATE_LIMIT_PER_MINUTE: int = 20
    NAME_SEARCH_MAX_TAVILY_QUERIES: int = 1
    NAME_SEARCH_LLM_TIMEOUT_SECONDS: float = 12.0

    # Optional Web Search Providers (Tier 2 fallback before zero-key ddgs)
    TAVILY_API_KEY: Optional[str] = None
    SERPER_API_KEY: Optional[str] = None

    @property
<<<<<<< HEAD
    def has_gemini_configured(self) -> bool:
        return bool(self.GEMINI_API_KEY.strip())
=======
    def CLOUDFLARE_AI_BASE_URL(self) -> Optional[str]:
        account_id = (self.CLOUDFLARE_ACCOUNT_ID or "").strip()
        if not account_id:
            return None
        return f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1"

    @property
    def has_gemini_configured(self) -> bool:
        return bool((self.GEMINI_API_KEY or "").strip())

    @property
    def has_groq_configured(self) -> bool:
        return bool((self.GROQ_API_KEY or "").strip())

    @property
    def has_cloudflare_configured(self) -> bool:
        return bool(
            (self.CLOUDFLARE_ACCOUNT_ID or "").strip()
            and (self.CLOUDFLARE_API_TOKEN or "").strip()
        )
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9

    @property
    def has_llm_configured(self) -> bool:
        return self.has_gemini_configured

    @property
    def cors_origins_list(self) -> List[str]:
        raw = self.ALLOWED_ORIGINS if self.ALLOWED_ORIGINS is not None else self.CORS_ORIGINS
        return [o.strip() for o in raw.split(",") if o.strip()]

    @model_validator(mode="after")
    def _validate_non_dev_security(self) -> "Settings":
        validate_security_settings(self)
        return self

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
