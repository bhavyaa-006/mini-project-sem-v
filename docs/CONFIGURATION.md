# Configuration reference

Backend settings are defined in `backend/app/core/config.py` and loaded from environment / `backend/.env`. Engine package settings are separate and loaded from `engines/.env` when used standalone. The checked-in `.env.example` files contain placeholders and development defaults, not production secrets.

## Backend variables

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | local PostgreSQL URL | SQLAlchemy connection string |
| `SECRET_KEY` | `dev_secret_key_change_in_production` | JWT signing secret; replace outside development |
| `ALGORITHM` | `HS256` | JWT signing algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | Access-token lifetime |
| `ADMIN_EMAIL` | `safescan@admin.com` | Admin seed/login identity |
| `ADMIN_PASSWORD` | `admin123` | Development seed password; replace outside development |
| `APP_ENV` | `development` | Non-development security validation mode |
| `CORS_ORIGINS` | `http://localhost:5173,http://localhost:3000` | Comma-separated allowed origins |
| `ALLOWED_ORIGINS` | unset | Optional override for `CORS_ORIGINS` |
| `GEMINI_API_KEY` | empty | Optional Gemini integration setting |
| `GROQ_API_KEY` | unset | Primary Groq credential |
| `GROQ_BASE_URL` | `https://api.groq.com/openai/v1` | Groq-compatible API base |
| `GROQ_MODEL` | `qwen/qwen3.8-27b` | Primary LLM/vision model setting |
| `CLOUDFLARE_ACCOUNT_ID` | unset | Cloudflare Workers AI account |
| `CLOUDFLARE_API_TOKEN` | unset | Cloudflare Workers AI token |
| `CLOUDFLARE_MODEL` | `@cf/meta/llama-3.3-70b-instruct-fp8-fast` | Fallback text model |
| `CLOUDFLARE_VISION_MODEL` | `@cf/meta/llama-3.2-11b-vision-instruct` | Fallback vision model |
| `LLM_PRIMARY_TIMEOUT_SECONDS` | `18.0` | Primary request timeout |
| `LLM_FALLBACK_TIMEOUT_SECONDS` | `10.0` | Fallback request timeout |
| `LLM_MAX_RETRIES` | `2` | Retry count |
| `LLM_BACKOFF_BASE_SECONDS` | `0.75` | Backoff base |
| `MAX_LLM_CALLS_PER_SCAN` | `12` | Per-scan model call budget |
| `VISION_CACHE_TTL_SECONDS` | `3600` | In-process vision cache TTL |
| `VISION_CACHE_MAX_SIZE` | `256` | In-process vision cache capacity |
| `SCAN_USER_RATE_LIMIT_PER_MINUTE` | `12` | Per-user upload quota |
| `SCAN_MAX_UPLOAD_BYTES` | `10485760` | Per-file upload byte limit (10 MiB) |
| `ALTERNATIVES_MIN_SCORE_MARGIN` | `5.0` | Comparison threshold setting |
| `ALTERNATIVES_OFF_SEARCH_LIMIT` | `12` | Candidate search pool size |
| `ALTERNATIVES_USER_RATE_LIMIT_PER_MINUTE` | `30` | Per-user alternatives quota |
| `ALTERNATIVES_REQUEST_TIMEOUT_SECONDS` | `10.0` | Alternatives route timeout |
| `ALTERNATIVES_SEARCH_TIMEOUT_SECONDS` | `2.5` | External search timeout |
| `ALTERNATIVES_SEARCH_CACHE_TTL_SECONDS` | `300` | In-process search cache TTL |
| `ALTERNATIVES_MAX_RESULTS` | `3` | Default number of returned alternatives |
| `HISTORY_DEFAULT_LIMIT` | `20` | Default history page size |
| `HISTORY_MAX_LIMIT` | `100` | Maximum history page size |
| `NAME_SEARCH_CACHE_TTL_SECONDS` | `1800` | Positive name-search cache TTL |
| `NAME_SEARCH_NEGATIVE_CACHE_TTL_SECONDS` | `300` | Negative cache TTL |
| `NAME_SEARCH_CACHE_MAX_SIZE` | `256` | Name-search cache capacity |
| `NAME_SEARCH_USER_RATE_LIMIT_PER_MINUTE` | `20` | Per-user name-search quota |
| `NAME_SEARCH_MAX_TAVILY_QUERIES` | `1` | Maximum configured Tavily queries (bounded in code) |
| `NAME_SEARCH_LLM_TIMEOUT_SECONDS` | `15.0` | Name-search model timeout |
| `TAVILY_API_KEY` | unset | Optional web-search provider |
| `SERPER_API_KEY` | unset | Optional web-search provider |

For production, also follow the validation and storage guidance in [security](SECURITY.md) and [deployment](DEPLOYMENT.md).

## Client variables

| Variable | Component | Default / effect |
|---|---|---|
| `VITE_API_BASE_URL` | React/Vite | `.env.example` points to the Render API; use `http://localhost:8000` for local backend |
| `API_BASE_URL` | Flutter Dart define | Render API URL from `app/lib/core/config/env.dart`; override for local development |
| `RECEIVE_TIMEOUT_SECONDS` | Flutter Dart define | `90` by default; effective Dio receive timeout is at least 45 seconds |

Flutter also configures fixed 20-second connect and 60-second send timeouts.

## Engine package settings

`engines/safescan_engines/config.py` defines standalone settings including `database_url` (SQLite default), OFF/OBF base URLs and user agent, HTTP timeout, fuzzy-match threshold (85), minimum fuzzy token length (6), and optional generic/Groq/Cloudflare LLM credentials and model names. The backend has its own settings object and supplies backend configuration to many engine calls; when changing configuration, verify which settings object the call path reads rather than assuming these values are all backend environment variables.

## Precedence and secret handling

Backend `ALLOWED_ORIGINS`, when set, overrides `CORS_ORIGINS`. Never use checked-in development defaults in production. Provider keys belong only in the runtime environment/secret manager.
