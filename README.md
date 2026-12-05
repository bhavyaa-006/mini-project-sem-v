# SafeScan / PackCheck AI

> Automated health, ingredient hazard, and statutory packaging compliance verification for Indian food and cosmetic products under **FSSAI**, **CDSCO**, and **Legal Metrology (Packaged Commodities) Rules, 2011**.

![FastAPI](https://img.shields.io/badge/FastAPI-0.115.5-009688?logo=fastapi&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![React](https://img.shields.io/badge/React-19.3-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-6.0-3178C6?logo=typescript&logoColor=white)
![Flutter](https://img.shields.io/badge/Flutter-Dart%203.10-02569B?logo=flutter&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon%20%2F%20SQLAlchemy-4169E1?logo=postgresql&logoColor=white)

---

## Live Deployments & Downloads

| Platform | Link | Description |
|---|---|---|
| **Search Web App (Vercel)** | [**mini-project-sem-v.vercel.app**](https://mini-project-sem-v.vercel.app/) | Camera-free browser interface for instant product, brand, barcode/EAN, and ingredient/INS search. |
| **Android Mobile App (v1.0 APK)** | [**Download `app-release.apk`**](https://github.com/bhavyaa-006/mini-project-sem-v/releases/download/v1.0/app-release.apk) | Flutter mobile client (`safescan_app`) with live barcode scanning, multi-side label OCR capture, and PDF report sharing. |
| **Backend REST API (Render)** | [**mini-project-sem-v.onrender.com**](https://mini-project-sem-v.onrender.com) · [**Swagger Docs (`/docs`)**](https://mini-project-sem-v.onrender.com/docs) | Shared FastAPI + `safescan_engines` service. *Note: Render's free tier spins down when idle and may take ~30–45 seconds to wake on the first request.* |

---

## System Architecture & Pipeline Overview

SafeScan / PackCheck AI is organized as a three-tier system sharing a single FastAPI + Python compliance engine backend:

1. **React + Vite Web Client (`frontend/` → Vercel)**
   - Provides a camera-free, search-first web experience backed by Axios (`45s` cold-start timeout) and JWT authentication (`/api/v1/auth/*`).
   - Supports product/ingredient search, scan history, dietary/allergen profile preferences, PDF audit report downloads, and an RBAC-protected Admin Panel (`/admin`).
2. **Flutter Android App (`app/`, package `safescan_app` → APK v1.0)**
   - Uses `flutter_riverpod`, `go_router`, `dio` (`20s` connect / `60s` send / `90s` receive timeouts), `mobile_scanner`, `image_picker`, and `flutter_secure_storage`.
   - Captures EAN/UPC barcodes and 1–4 packaging label panels (front, ingredients, nutrition, MRP/legal declarations) and downloads/shares PDF compliance reports via `share_plus`.
3. **FastAPI Backend (`backend/`) + `safescan_engines` (`engines/` → Render)**
   - **Data Lookup Waterfall:** Checks the PostgreSQL product cache first, then queries **Open Food Facts**, **Open Beauty Facts**, **Open Products Facts**, and falls back to web lookup (**Tavily**, **Serper**, or zero-key **DuckDuckGo / `ddgs`**).
   - **Multi-Stage Label OCR & Parsing:** Processes uploaded packaging photos using **OpenRouter Vision-Direct** (`OPENROUTER_MODEL`) with automatic fallback to **Tesseract OCR** (`pytesseract` + OpenCV/Pillow preprocessing) + OpenRouter text structuring and deterministic regex extractors.
   - **Classification & Compliance Engines:** Classifies products (`food` vs. `cosmetic`), computes 0–100 health/safety scores (2017 Nutri-Score for foods, INCI hazard deductions for cosmetics), screens against seeded **FSSAI** / **CDSCO** / **EWG** / **BIS** / **CIR** hazard rules, validates **Legal Metrology PCR 2011 Rule 6** fields, recommends cleaner alternatives, and flags personal allergens/dietary conflicts.
   - **Persistence & Reporting:** Stores users, products, scans, and itemized results in **Neon PostgreSQL** via SQLAlchemy, and generates downloadable **ReportLab** PDF audit reports.

---

## Key Features

### Web App (`frontend/`)
- **Camera-Free Instant Search:** Search by product name, brand, EAN/UPC barcode, or additive/INS code (e.g., `INS 102`, `Methylparaben`) with category filters (`All`, `Food`, `Cosmetics`).
- **Compliance & Hazard Breakdown:** Visual 0–100 score gauge, Nutri-Score grade, flagged ingredient severity badges, Legal Metrology PCR 2011 declaration checklist, and cleaner alternatives.
- **Health Profile & History:** Manage household dietary/allergen alerts, review past scans, and export PDF audit reports.
- **Role-Based Admin Panel:** Conditionally rendered and guarded via `AdminRoute` + backend `require_admin` (`403 Forbidden` for non-admin accounts).

### Android App (`app/` / `safescan_app`)
- **Live Barcode Scanner:** Camera barcode detection (`mobile_scanner`) mapped directly to `/api/v1/products/{barcode}` and `/api/v1/analyze/`.
- **Multi-Side Label Capture & Upload:** Capture or pick 1–4 packaging sides and upload via `multipart/form-data` (`POST /api/v1/scan/upload`), plus inline confirmation of missing Legal Metrology fields (`PATCH /api/v1/scan/{scan_id}/legal-metrology`).
- **History, Alternatives & PDF Reports:** View grouped scan history, compare up to 3 safer alternatives side-by-side, and download/share statutory PDF audit reports.

### Compliance & Hazard Engines (`engines/safescan_engines/`)
- **Domain Classifier:** Distinguishes food vs. cosmetic products from barcode metadata, category tags, and ingredient/INCI markers.
- **Food & Cosmetic Health Scoring:** Nutri-Score (`A`–`E`) and additive hazard deductions (FSSAI / INS numbers) for foods; INCI toxicological matching and severity deductions (CDSCO / BIS / CIR / EU SCCS / EWG) for cosmetics.
- **Legal Metrology Validator:** Checks Rule 6 declarations (`MRP`, `Net Quantity`, `Manufacture Date`, `Expiry / Best Before Date`, `Batch Number`, `Manufacturer Name & Address`, `Consumer Care`, `Country of Origin`, and 14-digit `FSSAI License`).

---

## Repository Structure

```text
mini-project-sem-v/
├── Dockerfile                  # Production multi-stage backend image (installs engines + backend + tesseract-ocr)
├── .dockerignore
├── README.md
├── backend/                    # FastAPI REST API, SQLAlchemy models, Alembic migrations, services & tests
│   ├── alembic/                # Database migration environment & versions
│   ├── app/
│   │   ├── api/                # deps.py (JWT/RBAC) & routes/ (auth, analyze, scan, product, history, etc.)
│   │   ├── core/               # config.py, security.py, rate_limit.py, admin_seed.py
│   │   ├── db/                 # base.py, session.py
│   │   ├── models/             # User, Product, Ingredient, HazardIngredient, Scan, Result
│   │   ├── schemas/            # Pydantic request/response contracts
│   │   └── services/           # analysis_service, engine_adapter, product_service, off_client, report_service
│   ├── data/                   # hazard_ingredients_seed.csv
│   ├── scripts/                # seed_hazard_ingredients.py, fetch_off_products.py, measure_ocr_accuracy.py
│   ├── tests/                  # FastAPI + SQLite pytest suite
│   ├── docker-compose.yml
│   ├── requirements.txt
│   └── .env.example
├── engines/                    # Installable `safescan-engines` Python package
│   ├── safescan_engines/
│   │   ├── alternatives/       # Safer product recommender
│   │   ├── data_sources/       # OFF/OBF clients, normalizer, robots check, scraper
│   │   ├── hazard_db/          # CSV loader, schema & validators
│   │   ├── health/             # nutri_score, cosmetic_score, ingredient_matcher, personal_flags
│   │   ├── legal_metrology/    # PCR 2011 rules, compliance checks, dual_mrp, AI parser
│   │   ├── ocr/                # Image preprocessing, Tesseract/PaddleOCR, field extractor
│   │   ├── pdf/                # ReportLab audit report templates & styles
│   │   └── summary/            # Rule-based & LLM summary generators
│   ├── tests/
│   ├── pyproject.toml
│   └── .env.example
├── frontend/                   # React 19 + TypeScript + Vite + Tailwind CSS v4 web app
│   ├── src/
│   │   ├── api/                # client.ts (Axios instance, JWT interceptor, snake_case -> camelCase mappers)
│   │   ├── components/         # Navbar, Footer, AdminRoute, ScoreGauge, LegalMetrologyCard, FlaggedIngredientsList
│   │   ├── context/            # AuthContext.tsx, useAuth.ts
│   │   ├── types/              # api.ts domain interfaces
│   │   ├── utils/              # pdfGenerator.ts (client-side fallback)
│   │   └── views/              # ProductAnalysisView, HistoryView, ProfileView, AdminView, LoginView
│   ├── package.json
│   ├── vercel.json             # outputDirectory: "dist" + SPA rewrites
│   └── .env.example
└── app/                        # Flutter Android app (`safescan_app`)
    ├── android/                # Gradle & AndroidManifest.xml (CAMERA, INTERNET)
    ├── config/                 # example.json (--dart-define-from-file template)
    ├── lib/
    │   ├── core/               # Env config, Dio client, AuthInterceptor, GoRouter, theme, permissions
    │   ├── features/           # auth, home, scan, result, alternatives, history, profile, report
    │   └── shared/             # Reusable widgets
    ├── test/                   # Unit, widget & navigation tests
    └── pubspec.yaml
```

---

## API Endpoints Summary

All `/api/v1/*` routes are prefixed under `API_PREFIX = "/api/v1"` in `backend/app/main.py`; the PDF report router is mounted directly at `/report/{scan_id}/pdf`.

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `GET` | `/api/v1/health/` | Public | Service & database health check (`SELECT 1`). |
| `POST` | `/api/v1/auth/register` | Public | Register a standard user (`role="user"`, `is_admin=false`) and issue JWT. |
| `POST` | `/api/v1/auth/login` | Public | Authenticate user and return JWT + user profile (`role`, `is_admin`). |
| `GET` | `/api/v1/auth/me` | Bearer | Verify active JWT and return current authenticated user info. |
| `GET` | `/api/v1/products/{barcode}` | Public | Lookup product by barcode (`?category=auto\|food\|cosmetic\|cosmetics`). |
| `POST` | `/api/v1/analyze/` | Bearer | Full product analysis by `barcode` or `product_name` (+ optional `ocr_text`). |
| `POST` | `/api/v1/scan/upload` | Bearer | Upload 1–4 label panel images (`file` / `files`) for Vision/Tesseract OCR + analysis. |
| `PATCH` | `/api/v1/scan/{scan_id}/legal-metrology` | Bearer | Confirm or correct a Legal Metrology declaration field on a scan. |
| `GET` | `/api/v1/results/{scan_id}` | Bearer | Fetch a persisted `ProductAnalysisResponse` by scan UUID. |
| `GET` | `/api/v1/history/` | Bearer | List the authenticated user's scan history. |
| `DELETE` | `/api/v1/history/{scan_id}` | Bearer | Delete a specific scan from history (`DELETE /api/v1/history/` clears all). |
| `GET` | `/api/v1/alternatives/{product_id}` | Public | Recommend healthier/cleaner alternatives for a product UUID or barcode. |
| `GET` / `PUT` | `/api/v1/user/profile` | Bearer | Read or update user skin type, dietary preferences, allergies & ingredient preferences. |
| `GET` | `/report/{scan_id}/pdf` | Bearer | Generate and download the statutory PDF audit report (`application/pdf`). |
| `GET` | `/api/v1/admin/hazards` | Admin | List master hazard ingredients (`403 Forbidden` for non-admins). |
| `DELETE` | `/api/v1/admin/hazards/{hazard_id}` | Admin | Remove a hazard ingredient (`403 Forbidden` for non-admins). |

---

## Local Development Setup

### Prerequisites
- **Python 3.10+** (3.11 recommended) and **`uv`** or `venv` + `pip`
- **Node.js 20+** and **npm**
- **Flutter SDK** (Dart `^3.10.0`) and Android Studio / ADB for mobile builds
- **Tesseract OCR** (`tesseract-ocr` / `tesseract-ocr-eng`) for local OCR fallback
- **PostgreSQL** (local instance or [Neon](https://neon.tech/) serverless Postgres connection string)
- Optional API keys (see `backend/.env.example`): `OPENROUTER_API_KEY`, `TAVILY_API_KEY`, `SERPER_API_KEY`, `GEMINI_API_KEY`

### 1. Backend & Engines Setup (`backend/` + `engines/`)

```bash
cd backend

# Create and activate a virtual environment (using uv or python -m venv)
python -m venv .venv
source .venv/bin/activate

# Install backend dependencies (also installs ../engines in editable mode)
pip install -r requirements.txt

# Configure environment variables
cp .env.example .env
```

Edit `backend/.env` with your local or Neon PostgreSQL URL and secrets (never commit `.env`):

```env
DATABASE_URL=postgresql://<user>:<password>@<host>/<database>?sslmode=require
SECRET_KEY=<your-long-random-secret-at-least-32-chars>
ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=60
APP_ENV=development
CORS_ORIGINS=http://localhost:5173,http://localhost:3000

# Optional AI & web search keys
OPENROUTER_API_KEY=<your-openrouter-api-key>
OPENROUTER_MODEL=google/gemma-4-26b-a4b-it:free
OPENROUTER_FALLBACK_MODEL=openrouter/free
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
TAVILY_API_KEY=
SERPER_API_KEY=
GEMINI_API_KEY=
```

Apply migrations, seed the hazard database, and start Uvicorn:

```bash
alembic upgrade head
python -m scripts.seed_hazard_ingredients
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Run tests:

```bash
# Backend API tests
pip install -r requirements-dev.txt
pytest tests/ -v

# Engine unit tests (from repo root)
cd ../engines && pip install -e ".[dev]" && pytest -v
```

### 2. React Web Frontend Setup (`frontend/`)

```bash
cd frontend
npm install

# Configure API target (point to http://localhost:8000 for local backend,
# or https://mini-project-sem-v.onrender.com for the live Render API)
cp .env.example .env.local

# Start Vite dev server
npm run dev
```

Verify TypeScript compilation, production bundle, and linting:

```bash
npm run build
npm run lint
```

### 3. Flutter Android App Setup (`app/`)

```bash
cd app
flutter pub get

# Run static analyzer and unit/widget tests
flutter analyze
flutter test

# Run on a connected Android device (defaults to https://mini-project-sem-v.onrender.com;
# override with --dart-define=API_BASE_URL=http://10.0.2.2:8000 for local emulator)
flutter run

# Build release APK
flutter build apk --release
```

The compiled APK is output to `app/build/app/outputs/flutter-apk/app-release.apk`.

---

## Deployment Notes

- **Backend (Render — `https://mini-project-sem-v.onrender.com`):**
  - Built from the root [`Dockerfile`](Dockerfile), which copies both `engines/` and `backend/`, installs `tesseract-ocr` + `libgl1` + Python requirements, sets `PYTHONPATH=/app/engines:/app/backend`, and runs `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'`.
  - Required Render environment variables: `DATABASE_URL`, `SECRET_KEY`, `APP_ENV=production`, `OPENROUTER_API_KEY`, and optionally `TAVILY_API_KEY`, `SERPER_API_KEY`, `CORS_ORIGINS` / `ALLOWED_ORIGINS` (`*.vercel.app` origins are also matched automatically via `allow_origin_regex`).
- **Web Frontend (Vercel — `https://mini-project-sem-v.vercel.app/`):**
  - Configure the Vercel project **Root Directory** to `frontend`.
  - [`frontend/vercel.json`](frontend/vercel.json) sets `"outputDirectory": "dist"` and rewrites all routes to `/index.html` for React Router SPA navigation.
  - Set `VITE_API_BASE_URL=https://mini-project-sem-v.onrender.com` in Vercel Environment Variables.
