# Repository structure

This map describes the source baseline `main` at `4ec4697`. Generated outputs, caches, vendored dependencies, and binary assets are not detailed here. The exact review limitations are in [inspection coverage](INSPECTION_COVERAGE.md).

## Root

| Path | Purpose |
|---|---|
| `README.md` | Project introduction, pipeline summary, developer quickstart, and high-level API contract |
| `DEPLOY.md` | Render/Neon deployment and migration guidance |
| `Dockerfile` | Root-context backend image, Python runtime, Tesseract packages, and Uvicorn command |
| `.dockerignore` | Files excluded from the root Docker build context |
| `assets/readme/` | README diagrams and artwork |
| `docs/API_CONTRACT.md` | Existing concise contract on the source baseline; this guide’s [API reference](API_REFERENCE.md) expands the route map |

## `app/` — Flutter client

- `pubspec.yaml`, `pubspec.lock`, `analysis_options.yaml`: Flutter dependencies, lock state, and static-analysis rules.
- `lib/main.dart`, `lib/app.dart`: app bootstrap, providers, theme, and router entry.
- `lib/core/config/`, `constants/`, `network/`, `permissions/`, `router/`, `services/`, `storage/`, `theme/`, `utils/`: API configuration, endpoints, Dio/auth interception, navigation, secure storage, styling, and reusable utilities.
- `lib/features/auth/`: onboarding, sign-in/up, session provider, and forgot-password screen.
- `lib/features/scan/`: barcode and label capture UI, image helper, upload repository, and scan state.
- `lib/features/result/`: result, ingredient, scoring, safety and legal presentation models/widgets.
- `lib/features/alternatives/`, `history/`, `home/`, `profile/`, `report/`: respective API repositories, Riverpod providers, screens, and widgets.
- `lib/shared/widgets/`: common loading, error, score, status, and form widgets.
- `test/`, `integration_test/`: unit/widget and scan-to-report test suites.
- `android/`, `ios/`: platform runners. Android is the documented delivery target; an iOS runner exists, but iOS build/runtime behavior was not verified.

## `frontend/` — web client

- `package.json`, `package-lock.json`: scripts and pinned dependency graph.
- `vite.config.ts`, `tsconfig*.json`, `eslint.config.js`, `vercel.json`: build, type-check, lint, and hosting configuration.
- `src/main.tsx`, `src/App.tsx`, `src/App.css`, `src/index.css`: bootstrap, route composition, and styles.
- `src/api/client.ts`, `src/types/api.ts`: API requests, transformations, and frontend contract types.
- `src/context/`: auth context and hook.
- `src/components/`: reusable navigation, route protection, score, alternative, ingredient, and compliance UI.
- `src/views/`: login, product analysis/search, history, profile, and admin views.
- `src/mockData.ts`: local admin hazard records used to initialize the client-only admin view.
- No frontend test files or test script were found in the baseline inventory; see [testing](TESTING.md).

## `backend/` — API and persistence

- `app/main.py`: FastAPI construction, middleware, exception handlers, router registration.
- `app/api/routes/`: `health`, `auth`, `product`, `analyze`, `scan`, `profile`, `history`, `results`, `report`, `alternatives`, and `admin`.
- `app/api/deps.py`: database dependency, current-user lookup, and admin authorization.
- `app/core/`: configuration, security, rate limits, and admin seeding.
- `app/db/`: SQLAlchemy base and session/engine.
- `app/models/`, `app/schemas/`: database entities and API contracts.
- `app/services/`: product/catalog lookup, scan orchestration, analysis persistence, history, alternatives, OCR adapter, and PDF report service.
- `alembic/`: database migration environment and revisions.
- `data/`, `scripts/`: hazard data and seed/maintenance scripts.
- `tests/`: API, pipeline, persistence, and integration-contract tests.
- `app/engines/`: tracked legacy implementation copies. Current app services import `safescan_engines` from the separate `engines/` package.

## `engines/` — shared Python package

- `pyproject.toml`, `requirements.txt`: package/dependency metadata.
- `safescan_engines/schemas.py`: shared typed data contracts.
- `classifier.py`, `nutrition_defaults.py`, `extraction_schema.py`: classification and extraction support.
- `data_sources/`: catalog clients, normalization, cache, scraping/robots helpers.
- `health/`: nutrient scoring, cosmetic scoring, ingredient matching, FVL, and personal alerts.
- `legal_metrology/`: extraction prompts, parsers, rules, validators, and compliance evaluation.
- `ocr/`: image preprocessing, Tesseract/PaddleOCR, vision adapters, field extraction, and evaluation.
- `alternatives/`, `summary/`, `pdf/`: recommendation, narrative, and report helpers.
- `hazard_db/`: hazard data loading and validation.
- `tests/`: engine unit, integration, and provider-routing suites.
- `data/`, `scripts/`, `reports/`, `docs/`: package data and supporting artifacts; individual content was not exhaustively audited.

## Existing documentation trees

`safescan_docs/` has a legacy hierarchy for APIs, architecture, scoring, testing, legal metrology, user guides, and reports. All 94 tracked files in that tree were zero bytes at the time checked. This new `docs/` directory is the maintained technical documentation index.
