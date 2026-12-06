# SafeScan & PackCheck AI — Deployment Guide (Render + Neon)

## 1. Which Dockerfile to Use

- **Use the repository root [`Dockerfile`](Dockerfile)** (Docker Build Context = `.`, Dockerfile Path = `./Dockerfile`).
  - Uses `python:3.11-slim`, installs `tesseract-ocr`, `tesseract-ocr-eng`, `libgl1`, and `libglib2.0-0`, copies both `engines/` and `backend/`, sets `PYTHONPATH=/app/engines:/app/backend`, and binds `uvicorn` to `${PORT:-8000}` with `--proxy-headers --forwarded-allow-ips='*'`.
- **Do not use `backend/Dockerfile`** for production Render builds: it uses `python:3.12-slim`, does not copy `engines/` (`safescan-engines`), omits `tesseract-ocr` / `libgl1`, and hardcodes `--port 8000`.

---

## 2. Database Backup & Idempotent Migration (Neon)

All schema changes in Stage 6 (`20261206_01`) add only nullable columns (plus defaulted `users.ingredient_preferences` if absent) and drop/rename nothing, so the **previous backend version continues working cleanly** against the migrated database during a deploy window.

1. **Create a Neon backup branch** (via Neon Console → **Branches → Create Branch**, or CLI):
   ```bash
   neon branches create --project-id <NEON_PROJECT_ID> --name backup-pre-deploy-$(date +%Y%m%d)
   ```
2. **Dry-run the migration SQL** (no writes):
   ```bash
   cd backend
   DATABASE_URL="postgresql://<user>:<pw>@<neon-host>/<db>?sslmode=require" \
     .venv/bin/alembic upgrade head --sql
   ```
3. **Run the migration before deploying the new backend code**:
   ```bash
   cd backend
   DATABASE_URL="postgresql://<user>:<pw>@<neon-host>/<db>?sslmode=require" \
     .venv/bin/alembic upgrade head
   ```

---

## 3. Automatic Migration on Render (Options & Trade-offs)

- **Option A — Render Pre-Deploy Command (Recommended on paid plans):**
  - Pre-Deploy Command: `cd /app/backend && alembic upgrade head`
  - **Trade-offs:** Runs before traffic cuts over to the new container, aborts the deployment cleanly if migration fails, does not count toward Render's HTTP port-binding timeout, and avoids multi-worker migration races.
- **Option B — Docker Start Command (Render Free tier fallback):**
  - Start Command:
    ```sh
    sh -c "cd /app/backend && alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"
    ```
  - **Trade-offs:** Works without paid Pre-Deploy support, but slow data backfills share Render's startup port-bind window, failed migrations cause container crash-loops, and running >1 worker would race `alembic` (keep 1 worker on single-instance free/starter plans).

---

## 4. Environment Variables

When `APP_ENV` is anything outside development (`production`, `staging`, etc.), the backend **fails fast on startup** if `SECRET_KEY` is the default dev key (`< 16` chars) or if `ADMIN_PASSWORD` is `admin123` (`< 8` chars).

| Variable | Default | Required in Prod | Notes |
| --- | --- | --- | --- |
| `DATABASE_URL` | `postgresql://safescan:safescan@localhost:5432/safescan_db` | Yes | Neon PostgreSQL URI with `?sslmode=require` |
| `APP_ENV` | `development` | Yes (`production`) | Enforces fail-fast security validation outside dev |
| `SECRET_KEY` | `dev_secret_key_change_in_production` | Yes | Random secret >= 16 chars (`openssl rand -hex 32`) |
| `ADMIN_EMAIL` | `safescan@admin.com` | Set once | Seeded admin login email (only seeded if missing) |
| `ADMIN_PASSWORD` | `admin123` | Yes | Must differ from `admin123` and be >= 8 chars |
| `CORS_ORIGINS` | `http://localhost:5173,http://localhost:3000` | Yes | Comma-separated allowed web origins (`X-Total-Count` is exposed automatically) |
| `ALLOWED_ORIGINS` | `None` | Optional | Overrides `CORS_ORIGINS` when set |
| `ALGORITHM` | `HS256` | Optional | JWT signing algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | Optional | JWT expiry window |
| `GROQ_API_KEY` | `None` | Recommended | Primary Groq API key for Vision-Direct extraction & LLM JSON structuring |
| `GROQ_BASE_URL` | `https://api.groq.com/openai/v1` | Optional | Groq OpenAI-compatible API base URL |
| `GROQ_MODEL` | `qwen/qwen3.8-27b` | Optional | Primary Groq Vision/LLM model (`reasoning_effort="none"`) |
| `CLOUDFLARE_ACCOUNT_ID` | `None` | Recommended | Cloudflare account ID (auto-derives `CLOUDFLARE_AI_BASE_URL`) |
| `CLOUDFLARE_API_TOKEN` | `None` | Recommended | Cloudflare Workers AI token for automatic failover |
| `CLOUDFLARE_MODEL` | `@cf/qwen/qwen3.8-27b` | Optional | Automatic fallback Cloudflare Workers AI model |
| `LLM_PRIMARY_TIMEOUT_SECONDS` | `18.0` | Optional | Primary Groq HTTP timeout |
| `LLM_FALLBACK_TIMEOUT_SECONDS` | `15.0` | Optional | Fallback Cloudflare HTTP timeout |
| `LLM_MAX_RETRIES` | `2` | Optional | Retry attempts on 429/timeout before failing over |
| `LLM_BACKOFF_BASE_SECONDS` | `0.75` | Optional | Exponential backoff base delay |
| `MAX_LLM_CALLS_PER_SCAN` | `12` | Optional | Per-scan LLM call budget cap |
| `VISION_CACHE_TTL_SECONDS` | `3600` | Optional | In-process vision extraction cache TTL |
| `VISION_CACHE_MAX_SIZE` | `256` | Optional | In-process vision cache LRU capacity |
| `SCAN_USER_RATE_LIMIT_PER_MINUTE` | `12` | Optional | Per-user `POST /api/v1/scan/upload` limit |
| `SCAN_MAX_UPLOAD_BYTES` | `10485760` | Optional | Max image upload bytes per panel (10 MiB) |
| `ALTERNATIVES_MIN_SCORE_MARGIN` | `5.0` | Optional | Minimum score improvement over scanned product |
| `ALTERNATIVES_OFF_SEARCH_LIMIT` | `12` | Optional | Candidate pool size requested from OFF/OBF/OPF |
| `ALTERNATIVES_USER_RATE_LIMIT_PER_MINUTE` | `30` | Optional | Per-user `GET /api/v1/alternatives/{product_id}` limit |
| `ALTERNATIVES_REQUEST_TIMEOUT_SECONDS` | `10.0` | Optional | Endpoint timeout for alternatives lookup |
| `ALTERNATIVES_SEARCH_TIMEOUT_SECONDS` | `2.5` | Optional | HTTP timeout per external OFF/OBF/OPF search call |
| `ALTERNATIVES_SEARCH_CACHE_TTL_SECONDS` | `300` | Optional | In-process OFF search TTL cache keyed by domain + sub-category |
| `ALTERNATIVES_MAX_RESULTS` | `3` | Optional | Default `GET /api/v1/alternatives/{product_id}` result count |
| `HISTORY_DEFAULT_LIMIT` | `20` | Optional | Default page size on `GET /api/v1/history/` |
| `HISTORY_MAX_LIMIT` | `100` | Optional | Max page size allowed on `GET /api/v1/history/` |
| `TAVILY_API_KEY` | `None` | Optional | Tier 2 web search key for unknown barcodes |
| `SERPER_API_KEY` | `None` | Optional | Tier 2 web search fallback key |

---

## 5. Rotating an Existing Admin Password Without Lockout

The app does not connect to the database during startup. Migrations run as a
deployment step; the configured admin account is created lazily on its first
login if it does not exist. `ensure_admin_user` never overwrites an existing
admin's password on login.

To rotate an existing production admin password safely:
1. Run one-off rotation against Neon Postgres (from local shell or Render Shell) **with your new strong password**:
   ```bash
   cd /app/backend && python -c "
   from app.db.session import SessionLocal
   from app.core.admin_seed import rotate_admin_password
   db = SessionLocal()
   try:
       rotate_admin_password(db, 'YOUR_NEW_STRONG_PASSWORD')
   finally:
       db.close()
   "
   ```
2. Update `ADMIN_PASSWORD` in Render Environment Variables to the same new strong password (required so the next startup passes non-development security validation) and restart/redeploy.

---

## 6. Runtime Behavior on Render Restarts & Free-Tier Sleep

- **In-Process Cache & Rate Limiters:** `VisionExtractionCache`, OFF category search TTL cache, `scan_user_limiter`, `alternatives_user_limiter`, and SlowAPI's default memory limiter are process-local. When Render deploys, restarts, or sleeps (Free tier idle timeout), all in-memory caches and sliding-window counters reset cleanly. For multi-worker or multi-instance scaling, back caches and limiters with Redis.
- **Uploaded Images & Generated PDFs:** Unless mounted on a Render Persistent Disk or object storage, files saved under `backend/uploads/` and `backend/reports/` are ephemeral across container restarts/redeploys (`Result` analysis JSON and snapshots in Neon remain intact).
