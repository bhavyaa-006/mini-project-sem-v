# SafeScan Backend

FastAPI + PostgreSQL backend for the SafeScan & PackCheck AI project.

## Quick Start

```bash
# 1. Copy and edit env
cp .env.example .env

# 2. Start services
docker compose up -d

# 3. Apply database migrations
docker compose exec api alembic upgrade head

# 4. Seed hazard ingredients database
docker compose exec api python -m scripts.seed_hazard_ingredients

# 5. Access API docs
open http://localhost:8000/docs
```

## Running Locally (without Docker)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Make sure PostgreSQL is running and DATABASE_URL in .env is correct
uvicorn app.main:app --reload
```

## Running Tests

```bash
pip install -r requirements-dev.txt
pytest tests/ -v
```

## API Endpoints

See [`../DEPLOY.md`](../DEPLOY.md) for Render + Neon deployment, migrations, and environment variables.

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/api/v1/auth/register` | Public | Register new user |
| POST | `/api/v1/auth/login` | Public | Login → JWT token |
| GET  | `/api/v1/products/{barcode}` | Public | Fetch product from OFF/OBF cache |
| POST | `/api/v1/analyze/` | Bearer | Full product analysis (snapshot-backed) |
| POST | `/api/v1/scan/upload` | Bearer | Upload 1–4 label images (`422 retake_photo` on unreadable frames) |
| PATCH | `/api/v1/scan/{scan_id}/legal-metrology` | Bearer | Confirm Legal Metrology field |
| GET  | `/api/v1/user/profile` | Bearer | Get user profile |
| PUT  | `/api/v1/user/profile` | Bearer | Update preferences/allergies |
| GET  | `/api/v1/history/` | Bearer | Paginated scan history (`?page=1&limit=20`, `X-Total-Count` header) |
| GET  | `/api/v1/history/{scan_id}` | Bearer | Get single owned scan history summary |
| DELETE | `/api/v1/history/{scan_id}` | Bearer | Delete one scan + uploaded images + PDF |
| DELETE | `/api/v1/history/` | Bearer | Clear scan history + uploaded images + PDFs |
| GET  | `/api/v1/results/{scan_id}` | Bearer | Fetch persisted analysis snapshot |
| GET  | `/report/{scan_id}/pdf` | Bearer | Download PDF audit report |
| GET  | `/api/v1/alternatives/{product_id}` | Bearer | Rate-limited alternatives (`?limit=3`, `?detailed=true` envelope) |

## Vision Extraction, Caching, Rate Limiting & Security

- **Fail-Fast Production Defaults:** Outside development (`APP_ENV != development`), startup aborts immediately if `SECRET_KEY` is left as the dev default (`< 16` chars) or `ADMIN_PASSWORD` is `admin123` (`< 8` chars). Existing admin passwords are never reset on startup or login.
- **Network-free startup:** App lifespan validates settings but does not connect to the database or external providers. Apply Alembic migrations before serving requests; the admin is created on first admin login when absent.
- **Single-worker default:** `VisionExtractionCache` (LRU + TTL keyed by image SHA-256, `provider:model`, and `PROMPT_VERSION`), OFF search TTL cache (`ALTERNATIVES_SEARCH_CACHE_TTL_SECONDS=300`), `scan_user_limiter`, and `alternatives_user_limiter` are in-process and reset on worker restarts/sleeps.
- **Multi-worker scaling:** Behind multiple Uvicorn/Gunicorn workers or horizontal replicas, back both caches and limiters with Redis keyed by `(image_sha256, provider, model, prompt_version)` / `(domain, sub_category)` and `user_id`.
- **LLM Call Budget:** Controlled by `MAX_LLM_CALLS_PER_SCAN` (default `12`). Logs record call counts only — never API keys, raw images, or PII.
- **Known Limitations / Follow-ups:**
  - Use the repo root `Dockerfile` (which bundles `engines/`, `backend/`, and `tesseract-ocr`); `backend/Dockerfile` is legacy and omits `engines/` and system OCR deps.
  - Legacy `backend/app/engines/` remains on disk only because legacy unit tests (`test_nutri_score.py`, `test_legal_metrology.py`, `test_ingredient_matcher.py`) still import it.
  - `backend/uploads/` and `backend/reports/` are local disk unless mounted to persistent/object storage.
