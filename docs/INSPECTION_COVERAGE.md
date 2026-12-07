# Repository inspection coverage

## Baseline and limits

- The active checkout during documentation work was branch `docs`, whose root contained only `safescan_docs/`; it had no application source, manifests, or deployment files.
- Source was therefore cross-checked from the local `main` branch at commit `4ec4697` (467 tracked files). This is an explicit baseline, not a claim that `docs` branch currently includes that source tree.
- `safescan_docs/` contained 94 tracked files, all zero bytes. It was left unchanged.
- Generated `.git` metadata, eight files under `app/android/.gradle/`, static images, and binaries were not reviewed as source.
- This was a targeted architecture/documentation inspection, **not a complete line-by-line review of all 467 files**. A count of unread/partially read source files was not computed.

## Inspected source and configuration paths

“Read” below means full file or targeted code sections were examined as relevant; it does not mean every file in the same directory was reviewed.

### Root and manifests/docs

- `README.md` (selected setup/architecture/API sections), `DEPLOY.md`, `Dockerfile`, `.dockerignore`, `docs/API_CONTRACT.md`.
- `app/pubspec.yaml`, `frontend/package.json`, `backend/requirements.txt`, `backend/requirements-dev.txt`, `engines/pyproject.toml`.
- `backend/.env.example`, `frontend/.env.example`.

### Flutter

- `app/lib/main.dart`, `app/lib/app.dart`.
- `app/lib/core/config/env.dart`, `core/constants/api_endpoints.dart`, `core/network/dio_client.dart`, `core/network/auth_interceptor.dart`, `core/storage/secure_storage.dart`.
- `app/lib/core/router/app_router.dart` (selected route/auth sections).
- `app/lib/features/auth/data/auth_repository.dart`.
- `app/lib/features/scan/data/scan_repository.dart`, `features/scan/providers/scan_provider.dart` (selected sections).
- `app/lib/features/history/data/history_repository.dart`, `features/profile/data/profile_repository.dart`.
- Additional Flutter flow details in the prior architecture audit included selected result/history/home/profile screen and model sections; those were not all reread during this documentation pass.

### React

- `frontend/src/App.tsx`, `frontend/src/context/AuthContext.tsx`, `frontend/src/api/client.ts` (selected sections).
- `frontend/src/components/AdminRoute.tsx`, `frontend/src/views/AdminView.tsx` (initial state and local CRUD sections).
- `frontend/src/views/ProfileView.tsx` (save payload and sample profile metrics).
- `frontend/src/views/ProductAnalysisView.tsx` (authentication gates), `frontend/src/mockData.ts` references.
- Prior audit also inspected selected History and Profile/Search view sections. No web test files were found in the baseline inventory.

### FastAPI backend and data

- `backend/app/main.py`; `app/core/config.py`, `core/security.py`, `core/rate_limit.py`; `app/api/deps.py`.
- Routes: `app/api/routes/auth.py`, `profile.py`, `history.py`, `product.py`, selected sections of `analyze.py` and `scan.py`, and `results.py`, `report.py`, `alternatives.py`, `admin.py`, `health.py`.
- Models: `app/models/user.py`, `product.py`, `scan.py`, `result.py`, `ingredient.py`, `hazard_ingredient.py`.
- Schemas: selected sections of `app/schemas/auth.py`, `user.py`, `product.py`, `scan.py`, `analysis.py`, `history.py`, `alternatives.py`.
- Services: selected `product_service.py` lookup flow; function index/import sections of `engine_adapter.py`, `analysis_service.py`, and `name_search_service.py`; selected history/persistence behavior from prior audit.
- Migrations: revision graph and sections of `20261203_01_user_ingredient_preferences.py` and `20261206_01_baseline_and_stage6_snapshots.py`.

### Shared engines

- `safescan_engines/config.py`, `classifier.py` (selected rules), `health/nutri_score.py`, `health/weights.py`, `health/cosmetic_score.py`, `health/ingredient_matcher.py` (selected), `health/personal_flags.py`.
- `alternatives/recommender.py` and `alternatives/reasoning.py` (selected ranking/reasoning).
- `legal_metrology/rules.py`, initial evaluation sections of `legal_metrology/compliance.py`; parser entry points.
- OCR preprocess implementation sections and function indexes for `ocr/field_extractor.py`, `tesseract_ocr.py`, and `legal_metrology/ai_parser.py`.
- Web provider selection references in `web_lookup.py`; selected OCR/score/data-source modules were also examined in the prior audit.

## Inventoried but not read comprehensively

- Remaining Flutter feature screens/widgets/models, most providers and utilities, platform Gradle/Xcode settings, images/assets, and all test implementations.
- Most React views/components/styles/types and Vite/Vercel behavior beyond configuration inventory.
- Most backend services and route internals; notably the full 4,545-line `engine_adapter.py` was not read end to end, and `analysis_service.py` was only sampled/indexed.
- Most `engines/safescan_engines/` modules, hazard source datasets, scripts, package docs, and all engine test implementations.
- Backend tests/fixtures were inventoried by name but not executed or read comprehensively.
- iOS behavior, live hosting configuration, database contents, provider credentials/availability, and production runtime behavior.
- Legacy `backend/app/engines/` duplicate files were identified and one recommender was sampled; no full divergence audit was done.

## Exclusions

- `.git/`: repository metadata/history.
- `app/android/.gradle/`: generated Gradle cache.
- Static image/vector content, platform icons, and binary presentation files: inventoried only; not source.
- Dependency/build/cache directories were not present in the inspected active docs branch; source-branch generated directory contents were not fetched/read.

## Validation boundary

No source tests, builds, linters, runtime checks, Mermaid renderer, or live API/database requests were run. Documentation links and Mermaid blocks were checked statically after authoring; see the final response for results.
