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
| **Android Mobile App** | [**Download `SafeScan-v1.1.0.apk` (Latest Release)**](https://github.com/bhavyaa-006/mini-project-sem-v/releases/latest) | Flutter client (`safescan_app`) with continuous `mobile_scanner` barcode detection, 1–4 multi-panel label capture (*Upload All Sides With Data to Verify*), domain-tailored Food vs. Cosmetics views, and inline Legal Metrology verification. |

---

## System Architecture

<p align="center">
  <img src="assets/readme/architecture.svg" alt="SafeScan Three-Tier Architecture: React Web and Flutter Mobile Clients connected to FastAPI, Multi-Stage OCR, and safescan_engines" width="100%" />
</p>

### How the Pipeline Works

1. **Client Layer (`frontend/` & `app/`)**
   - **React 19 + Vite Web App (Vercel):** Search-first interface using Axios (`45s` cold-start timeout), JWT auth (`/api/v1/auth/*`), and `<AdminRoute>` RBAC guards.
   - **Flutter Android App (`safescan_app`):** Built with `flutter_riverpod`, `go_router`, `dio` (`20s` connect / `60s` send / `90s` receive), `mobile_scanner` (auto-resetting camera lifecycle for back-to-back scans), `image_picker`, and `flutter_secure_storage`.
2. **Full-Coverage Lookup Waterfall (`backend/` → Render)**
   - **Parallel Catalog Query:** Queries **Neon PostgreSQL cache** and fires concurrent requests to **Open Food Facts**, **Open Beauty Facts**, and **Open Products Facts** without short-circuiting on incomplete stubs.
   - **Open-Web Enrichment (`web_lookup`):** Whenever a barcode misses structured catalogs or returns incomplete `ingredients`, `nutrition`, `net_quantity`, or `mrp`, automatically searches the open web via **Tavily** (`search_depth="basic"`, 1 credit/query), **Serper**, or zero-key **DuckDuckGo (`ddgs`)**, structuring verified product matches via OpenRouter before returning.
   - **Non-Destructive Coalescing:** Merges catalog, web-search, and 1–4 multi-panel Vision OCR extractions field-by-field (`sodium` → `salt` and `kJ` → `kcal` normalized), deduplicates ingredient/preference alerts, and re-runs scoring and summary synthesis after every merge.
3. **Multi-Stage Label OCR & Parsing (`engines/safescan_engines/`)**
   - Extracts text from 1–4 packaging panels via **OpenRouter Vision-Direct** (`OPENROUTER_MODEL`) with automatic fallback to **Tesseract OCR** (`pytesseract` + OpenCV/Pillow preprocessing), OpenRouter text structuring, and deterministic regex guards (strictly preventing `MRP`, currency values, batch codes, and `Mfg`/`Exp` dates from polluting ingredient lists).
4. **Deterministic Compliance & Scoring Engines (`safescan_engines`)**
   - **Unified Domain Classifier (`classify_product_type`):** Shares one single source of truth across barcode, web-search, and image scans—overriding misfiled `OFF` cosmetic stubs via INCI/product markers (`shampoo`, `conditioner`, `aqua`, `parfum`, `niacinamide`, etc.) so Food and Cosmetics always route to their respective views.
   - **Health & Hazard Scoring (`0–100`):** Applies 2017 Nutri-Score (`A`–`E`) + FSSAI/INS additive deductions for foods, and INCI toxicological screening (CDSCO / BIS / CIR / EU SCCS / EWG) for cosmetics without food-only Nutri-Score prompts.
   - **Legal Metrology PCR 2011 Validator:** Audits Rule 6 declarations (`MRP`, `Net Quantity`, `Manufacture Date`, `Expiry / Best Before`, `Batch Number`, `Manufacturer Name & Address`, `Consumer Care`, `Country of Origin`, and 14-digit `FSSAI License`).
   - **Recommendations & Audit PDF:** Ranks cleaner alternatives on the backend, flags personal dietary/allergen conflicts, and generates downloadable **ReportLab** PDF audit reports.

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
pip install -r requirements.txt          # Installs ../engines in editable mode and ddgs
cp .env.example .env
