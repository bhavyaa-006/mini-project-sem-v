from contextlib import asynccontextmanager
import logging
from pathlib import Path
import sys

_ENGINES_DIR = Path(__file__).resolve().parents[2] / "engines"
if _ENGINES_DIR.is_dir() and str(_ENGINES_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINES_DIR))

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from fastapi.responses import JSONResponse

from app.core.admin_seed import ensure_admin_user
from app.core.config import settings, validate_security_settings
from app.core.rate_limit import limiter
from app.db.base import Base
from app.db.session import SessionLocal, engine
import app.models  # noqa: F401 - ensure all models are registered in SQLAlchemy registry

# Import all route modules
from app.api.routes import (
    health, auth, product, analyze, scan, profile, history, report, alternatives, admin, results
)

logger = logging.getLogger(__name__)
if not logging.getLogger().handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
logging.getLogger("app").setLevel(logging.INFO)
logging.getLogger("safescan_engines").setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Fail fast outside development when unsafe default secrets are configured
    validate_security_settings(settings)

    # Create tables if database is available
    try:
        Base.metadata.create_all(bind=engine)
        db = SessionLocal()
        try:
            ensure_admin_user(db)
        finally:
            db.close()
    except Exception as e:
        print(f"[warning] Could not connect to DB on startup: {e}")
    yield


app = FastAPI(
    title="SafeScan & PackCheck API",
    description="AI-powered food & cosmetic product analysis backend",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# ── Rate Limiting ──────────────────────────────────────────────────────────────
app.state.limiter = limiter
app.add_middleware(SlowAPIMiddleware)


@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(request, exc):
    return JSONResponse(
        status_code=429,
        content={"detail": "Rate limit exceeded. Try again later.", "code": "rate_limit_exceeded"},
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={"detail": "Request validation failed", "code": "validation_error"},
    )


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request, exc: StarletteHTTPException):
    codes = {
        400: "bad_request",
        401: "unauthorized",
        403: "forbidden",
        404: "not_found",
        422: "validation_error",
    }
    detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
    return JSONResponse(
        status_code=exc.status_code,
        headers=exc.headers,
        content={"detail": detail, "code": codes.get(exc.status_code, "http_error")},
    )


@app.exception_handler(Exception)
async def internal_error_handler(request, exc: Exception):
    logger.exception("Unhandled API error")
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "code": "internal_server_error"},
    )


# ── CORS ───────────────────────────────────────────────────────────────────────
_cors_origins = settings.cors_origins_list
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=_cors_origins != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count"],
)

# ── Routers ───────────────────────────────────────────────────────────────────
API_PREFIX = "/api/v1"

app.include_router(health.router, prefix=API_PREFIX)
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(product.router, prefix=API_PREFIX)
app.include_router(analyze.router, prefix=API_PREFIX)
app.include_router(scan.router, prefix=API_PREFIX)
app.include_router(profile.router, prefix=API_PREFIX)
app.include_router(history.router, prefix=API_PREFIX)
app.include_router(results.router, prefix=API_PREFIX)
app.include_router(report.router)             # /report/{scan_id}/pdf (matches React client)
app.include_router(alternatives.router, prefix=API_PREFIX)
app.include_router(admin.router, prefix=API_PREFIX)


@app.get("/")
def root():
    return {"message": "SafeScan Backend is running 🚀", "docs": "/docs"}
