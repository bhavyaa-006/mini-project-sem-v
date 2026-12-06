
<p align="center">
  <img src="assets/readme/hero.svg" alt="SafeScan / PackCheck AI — Automated FSSAI, CDSCO, and Legal Metrology Compliance Verification" width="100%" />
</p>

<p align="center">
  <strong>Automated health scoring, ingredient hazard screening, and statutory packaging compliance for Indian food and cosmetic products under FSSAI, CDSCO, and Legal Metrology (PCR 2011).</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/FastAPI-0.115.5-009688?logo=fastapi&logoColor=white" alt="FastAPI 0.115.5" />
  <img src="https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white" alt="Python 3.11" />
  <img src="https://img.shields.io/badge/React-19.3-61DAFB?logo=react&logoColor=black" alt="React 19.3" />
  <img src="https://img.shields.io/badge/TypeScript-6.0-3178C6?logo=typescript&logoColor=white" alt="TypeScript 6.0" />
  <img src="https://img.shields.io/badge/Flutter-Dart%203.10-02569B?logo=flutter&logoColor=white" alt="Flutter Dart 3.10" />
  <img src="https://img.shields.io/badge/PostgreSQL-Neon%20%2F%20SQLAlchemy-4169E1?logo=postgresql&logoColor=white" alt="PostgreSQL Neon / SQLAlchemy" />
</p>

---

## Live Deployments & Releases

| Surface | Target | Capabilities |
|---|---|---|
| **Search Web App** | [**mini-project-sem-v.vercel.app**](https://mini-project-sem-v.vercel.app/) | Camera-free instant search by product, brand, EAN/UPC barcode, or additive/INS code (`INS 102`, `Methylparaben`), allergen/dietary profile alerts, PDF audit downloads, and RBAC Admin Panel (`/admin`). |
| **Android Mobile App** | [**Download `app-release.apk` (v1.1.2)**](https://github.com/bhavyaa-006/mini-project-sem-v/releases/download/v1.1.2/app-release.apk) | Flutter client (`safescan_app`) with live `mobile_scanner` barcode detection, 1–4 panel label capture, inline Legal Metrology confirmation, side-by-side alternatives, and native PDF sharing (`share_plus`). |

---

## System Architecture

<p align="center">
  <img src="assets/readme/architecture.svg" alt="SafeScan Three-Tier Architecture: React Web and Flutter Mobile Clients connected to FastAPI, Multi-Stage OCR, and safescan_engines" width="100%" />
</p>

### How the Pipeline Works


1. **Client Layer (`frontend/` & `app/`)**
- **React 19 + Vite Web App (Vercel):** Search-first interface using Axios (`45s` cold-start timeout), JWT auth (`/api/v1/auth/*`), and `<AdminRoute>` RBAC guards.
  - **Flutter Android App (APK v1.0):** Built with `flutter_riverpod`, `go_router`, `dio` (`20s` connect / `60s` send / `90s` receive), `mobile_scanner`, `image_picker`, and `flutter_secure_storage`.
1. **API & Lookup Waterfall (`backend/` → Render)**
- Resolves product metadata in order: **Neon PostgreSQL cache** → **Open Food Facts / Open Beauty Facts / Open Products Facts** → web search fallback (**Tavily**, **Serper**, or zero-key **DuckDuckGo / `ddgs`**).
1. **Multi-Stage Label OCR & Parsing (`engines/safescan_engines/`)**
- Extracts text from 1–4 packaging panels via **Groq Vision-Direct** (`qwen/qwen3.8-27b`, `reasoning_effort="none"`, chunked to `<= 3` images per request) with automatic failover to **Cloudflare Workers AI** (`@cf/qwen/qwen3.8-27b`) whenever Groq is unconfigured, times out, or returns HTTP `429` / `5xx`, followed by **Tesseract OCR** (`pytesseract` + OpenCV/Pillow preprocessing), LLM text structuring, and deterministic regex extractors. Both OCR structuring and `web_lookup.py` share the unified provider router in `safescan_engines/llm_client.py`.
1. **Deterministic Compliance & Scoring Engines (`safescan_engines`)**
- **Domain Classifier:** Routes items between `food` and `cosmetic` rulesets using barcode metadata, category tags, and INCI/additive markers.
  - **Health & Hazard Scoring (`0–100`):** Applies 2017 Nutri-Score (`A`–`E`) + FSSAI/INS additive deductions for foods, and INCI toxicological screening (CDSCO / BIS / CIR / EU SCCS / EWG) for cosmetics.
  - **Legal Metrology PCR 2011 Validator:** Audits Rule 6 declarations (`MRP`, `Net Quantity`, `Manufacture Date`, `Expiry / Best Before`, `Batch Number`, `Manufacturer Name & Address`, `Consumer Care`, `Country of Origin`, and 14-digit `FSSAI License`).
  - **Recommendations & Audit PDF:** Ranks cleaner alternatives, flags personal dietary/allergen conflicts, and generates downloadable **ReportLab** PDF audit reports.

---

## Quickstart (Local Development)

### Prerequisites
- **Python 3.11** (`uv` or `venv` + `pip`) and **Tesseract OCR** (`tesseract-ocr` / `tesseract-ocr-eng`)
- **Node.js 20+** and **npm**
- **Flutter SDK** (Dart `^3.10.0`) + Android Studio / ADB (for mobile builds)
- **PostgreSQL** (local instance or [Neon](https://neon.tech/) serverless Postgres)

### 1. Backend & Compliance Engines (`backend/` + `engines/`)

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # Installs ../engines in editable mode
cp .env.example .env

```

Configure `backend/.env` (never commit secrets):

```env
DATABASE_URL=postgresql://<user>:<password>@<host>/<database>?sslmode=require
SECRET_KEY=<your-long-random-secret-at-least-32-chars>
ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=60
APP_ENV=development
CORS_ORIGINS=http://localhost:5173,http://localhost:3000

# Primary LLM & Vision provider (Groq)
GROQ_API_KEY=<your-groq-api-key>
GROQ_BASE_URL=https://api.groq.com/openai/v1
GROQ_MODEL=qwen/qwen3.8-27b

# Automatic fallback LLM & Vision provider (Cloudflare Workers AI)
CLOUDFLARE_ACCOUNT_ID=<your-cloudflare-account-id>
CLOUDFLARE_API_TOKEN=<your-cloudflare-api-token>
CLOUDFLARE_MODEL=@cf/qwen/qwen3.8-27b

# Optional web search & summary keys
TAVILY_API_KEY=
SERPER_API_KEY=
GEMINI_API_KEY=

```

Run migrations, seed hazard rules, and start FastAPI:

```bash
alembic upgrade head
python -m scripts.seed_hazard_ingredients
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

```

Run verification suites:

```bash
pip install -r requirements-dev.txt && pytest tests/ -v
cd ../engines && pip install -e ".[dev]" && pytest -v

```

### 2. React Web Frontend (`frontend/`)

```bash
cd frontend
npm install
cp .env.example .env.local   # Set VITE_API_BASE_URL to http://localhost:8000 or Render URL
npm run dev

```

Verify production build and linting:

```bash
npm run build && npm run lint

```

### 3. Flutter Android App (`app/`)

```bash
cd app
flutter pub get
flutter analyze && flutter test

# Run on Android device/emulator (override API_BASE_URL for local backend)
flutter run --dart-define=API_BASE_URL=[http://10.0.2.2:8000](http://10.0.2.2:8000)

# Build release APK -> app/build/app/outputs/flutter-apk/app-release.apk
flutter build apk --release

```

---

## API Contract Summary

All `/api/v1/*` routes mount under `API_PREFIX = "/api/v1"` in `backend/app/main.py`; PDF reports mount at `/report/{scan_id}/pdf`. For Render + Neon deployment steps and environment variables, see [`DEPLOY.md`](DEPLOY.md).

| Method | Endpoint | Auth | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/v1/health/` | Public | Service and Neon PostgreSQL readiness check (`SELECT 1`). |
| `POST` | `/api/v1/auth/register` | Public | Create standard account (`role="user"`, `is_admin=false`) and issue JWT. |
| `POST` | `/api/v1/auth/login` | Public | Authenticate credentials and return JWT + user profile (`role`, `is_admin`). |
| `GET` | `/api/v1/auth/me` | Bearer | Validate active JWT and return current user profile. |
| `GET` | `/api/v1/products/{barcode}` | Public | Lookup cached or external product by EAN/UPC (`?category=auto\|food\|cosmetic\|cosmetics`). |
| `POST` | `/api/v1/analyze/` | Bearer | Analyze product by `barcode` or `product_name` (+ optional `ocr_text`); creates immutable scan snapshots when label/catalog data changes. |
| `POST` | `/api/v1/scan/upload` | Bearer | Upload 1–4 packaging panel images (`multipart/form-data`). Validates image magic bytes/bounds (`422`); unreadable photos return `422` `retake_photo` without creating history rows. |
| `PATCH` | `/api/v1/scan/{scan_id}/legal-metrology` | Bearer | Confirm or update a Legal Metrology Rule 6 field on an owned scan (`404` otherwise). |
| `GET` | `/api/v1/results/{scan_id}` | Bearer | Retrieve persisted `ProductAnalysisResponse` snapshot by scan UUID (`404` if not owned). |
| `GET` | `/api/v1/history/` | Bearer | Paginated user history (`?page=1&limit=20`, max `100`) returning a raw JSON array newest-first with `X-Total-Count` header (CORS-exposed). Includes pending scans without a `Result` row. |
| `GET` | `/api/v1/history/{scan_id}` | Bearer | Fetch one owned `ScanHistoryItem` summary (`404` if not owned). |
| `DELETE` | `/api/v1/history/{scan_id}` | Bearer | Delete one owned scan plus its uploaded panel images and generated PDF (`DELETE /api/v1/history/` clears all owned scans and files). |
| `GET` | `/api/v1/alternatives/{product_id}` | Bearer | Rate-limited (`30/min`) cleaner alternatives (`?limit=3`, `?detailed=true` returns `{alternatives, total, status, reason}`, default returns raw JSON array). |
| `GET` / `PUT` | `/api/v1/user/profile` | Bearer | Read or update skin type, dietary rules, allergies, and ingredient preferences. |
| `GET` | `/report/{scan_id}/pdf` | Bearer | Generate and stream statutory PDF audit report (`application/pdf`, `404` if not owned). |
| `GET` / `DELETE` | `/api/v1/admin/hazards` | Admin | List or delete (`/{hazard_id}`) master hazard rules (`403` for non-admin tokens). |

### Key Response Contract Semantics


- **Nullable Scoring:** `score` and `safety_score` are `null` (`rating_label: null`, `score_status: "insufficient_data"`) whenever required inputs are missing/low-confidence — never defaulted to `50.0`. `score_confidence`, `score_reason`, `missing_score_fields`, `score_factors`, and `score_assumptions` explain every score and derived `fvl_percent` rule.
- **Tri-State Legal Metrology:** `legal_metrology.overall_status` (`"compliant" \| "non_compliant" \| "insufficient_data"`) is authoritative; legacy `compliant` boolean is derived strictly as `overall_status == "compliant"`. Expired dates surface via `product_expired` and `expiry_warning` as safety warnings rather than Legal Metrology failures.
- **Retake Photo (`422`):** Unreadable/blurry uploads return HTTP `422` with `{"code": "retake_photo", "status": "retake_photo", "reason": ..., "guidance": ..., "detail": ...}` and create no `Scan` or history row.

---

## Repository Layout

```text
mini-project-sem-v/
├── Dockerfile                  # Multi-stage backend container (engines + backend + tesseract-ocr)
├── assets/
│   └── readme/
│       ├── hero.svg            # Project-native SafeScan / PackCheck AI hero banner
│       └── architecture.svg    # Three-tier client, FastAPI, and compliance engine diagram
├── backend/                    # FastAPI REST API, Alembic migrations, SQLAlchemy models & pytest suite
│   ├── alembic/
│   ├── app/                    # api/, core/, db/, models/, schemas/, services/
│   ├── data/                   # hazard_ingredients_seed.csv
│   ├── scripts/                # seed_hazard_ingredients.py, fetch_off_products.py, measure_ocr_accuracy.py
│   └── tests/
├── engines/                    # Installable `safescan-engines` compliance & OCR package
│   ├── safescan_engines/       # alternatives/, data_sources/, hazard_db/, health/, legal_metrology/, ocr/, pdf/, summary/
│   └── tests/
├── frontend/                   # React 19 + TypeScript + Vite + Tailwind CSS v4 web client (Vercel)
│   └── src/                    # api/, components/, context/, types/, utils/, views/
└── app/                        # Flutter Android client (`safescan_app`)
    ├── android/
    ├── config/
    ├── lib/                    # core/, features/, shared/
    └── test/

```

---

## Engineering Process & Team Ownership

### Methodology: Waterfall SDLC with Continuous Integration & Delivery

Development followed a gated **Waterfall SDLC** across three 4-week milestones, paired with branch-isolated CI/CD (`flutter`, `react`, `backend`, `full-integration`):


- **Contract-First Boundaries:** Frozen OpenAPI / Pydantic v2 schemas kept FastAPI, React TypeScript interfaces, and Flutter Dart models aligned during parallel development.
- **Automated Cloud Delivery:** Push-triggered builds on **Vercel** (`tsc -b && vite build`), containerized multi-stage Docker deployments on **Render**, and reproducible Android release builds (`flutter build apk --release`) published to **GitHub Releases**.
- **Defense-in-Depth RBAC & Verification:** Enforced via server-side `require_admin` dependencies (`403 Forbidden`), `<AdminRoute>` client guards, `pytest` backend/engine suites, ESLint, and `flutter analyze` / `flutter test`.

### 12-Week Execution Roadmap

| Phase | Window | Key Deliverables | Ownership |
| --- | --- | --- | --- |
| **1. Requirements & Architecture** | **Weeks 1–4** | Functional/non-functional specs, deterministic Nutri-Score & INCI scoring rules, Legal Metrology Rule 6 checklist, Neon PostgreSQL ER schema, and API contracts. | **All Team Members** |
| **2. Parallel Module Implementation** | **Weeks 5–8** | Independent builds against frozen OpenAPI contracts:<br>

<br>• **Flutter Android App (`safescan_app`):** Barcode scanner, 1–4 panel capture, history & PDF sharing.<br>

<br>• **React Web Client (`frontend/`):** Instant search, category filters, breakdown cards & routing.<br>

<br>• **FastAPI Core (`backend/`):** Auth/RBAC, Neon PostgreSQL + Alembic persistence & lookup connectors.<br>

<br>• **Compliance Engines (`engines/`):** FSSAI/CDSCO hazard matching, Legal Metrology validator & OCR/LLM pipeline. | **Kartik** (Flutter)<br>

<br>**Amey** (React)<br>

<br>**Vishnu** (Backend)<br>

<br>**Bhavya** (Engines) |
| **3. Integration, QA & Release** | **Weeks 9–12** | • **Full-Stack Integration & CloudOps:** End-to-end wiring across clients, API, and engines; Vercel, Render & GitHub Release deployments.<br>

<br>• **Documentation & Verification:** Architecture/API docs, project report, edge-case label QA, timeout/RBAC testing & defect sign-off. | **Bhavya** (Integration & Deployments)<br>

<br>**Kartik, Amey & Vishnu** (Docs & QA) |

```

---

## Operational Notes: Vision Cache, Rate Limiting & Privacy


- **In-Process Cache & Rate Limiter (Single-Worker):** Both `VisionExtractionCache` (LRU TTL keyed by `SHA-256(image_bytes) + provider:model + PROMPT_VERSION`, e.g. `groq:qwen/qwen3.8-27b` vs `cloudflare:@cf/qwen/qwen3.8-27b`) and `SlidingWindowUserLimiter` live in-memory inside the FastAPI worker process. They work out of the box for single-worker local runs or single-container deployments (`uvicorn app.main:app --workers 1`).
- **Multi-Worker Deployment:** When running multiple Gunicorn/Uvicorn workers or horizontal replicas, replace the in-memory stores with:
  - A shared Redis (or PostgreSQL) cache keyed by `image_sha256:provider:model:prompt_version` so extracted label JSON is shared across workers without storing raw image bytes.
  - A shared Redis sliding-window or token-bucket rate limiter keyed by hashed `user_id` so per-user upload quotas apply globally across workers.
- **Privacy & Vision Endpoints:** Groq (primary) and Cloudflare Workers AI (automatic fallback) receive only the preprocessed packaging image(s) and label-extraction prompts (no user IDs, emails, filenames, or account metadata). Local cache/rate-limit keys store only SHA-256 image digests and user UUIDs, never image bytes or PII. Avoid uploading sensitive or non-packaging photos when using external inference endpoints.
```
