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

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/v1/auth/register` | Register new user |
| POST | `/api/v1/auth/login` | Login → JWT token |
| GET  | `/api/v1/products/{barcode}` | Fetch product from OFF/OBF cache |
| POST | `/api/v1/analyze/` | Full product analysis |
| POST | `/api/v1/scan/upload` | Upload label image (OCR + analysis) |
| GET  | `/api/v1/user/profile` | Get user profile |
| PUT  | `/api/v1/user/profile` | Update preferences/allergies |
| GET  | `/api/v1/history/` | Scan history |
| DELETE | `/api/v1/history/{scan_id}` | Delete one scan |
| DELETE | `/api/v1/history/` | Clear scan history |
| GET  | `/api/v1/results/{scan_id}` | Fetch a persisted analysis |
| GET  | `/report/{scan_id}/pdf` | Download PDF audit report |
| GET  | `/api/v1/alternatives/{product_id}` | Get alternative products |

## Vision Extraction, Caching & Rate Limiting

- **Single-worker default:** `VisionExtractionCache` (LRU + TTL keyed by image SHA-256, model ID, and `PROMPT_VERSION`) and `SlidingWindowUserLimiter` (per-user upload quota on `POST /api/v1/scan/upload`) are in-process.
- **Multi-worker scaling:** Behind multiple Uvicorn/Gunicorn workers or horizontal replicas, back both with Redis (or PostgreSQL for extraction cache entries) keyed by `(image_sha256, model, prompt_version)` and `user_id`.
- **LLM Call Budget:** Controlled by `MAX_LLM_CALLS_PER_SCAN` (default `12`). Logs record call counts only — never API keys, raw images, or PII.
