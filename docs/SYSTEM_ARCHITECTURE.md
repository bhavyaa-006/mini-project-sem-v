# System architecture

## Component boundaries

```mermaid
flowchart LR
  Flutter["Flutter app (app/)"] -->|"JSON / multipart + Bearer JWT"| API["FastAPI API (backend/)"]
  Web["React web client (frontend/)"] -->|"JSON / multipart + Bearer JWT"| API
  API --> DB[("PostgreSQL")]
  API --> Engine["Shared Python engines (engines/)"]
  API --> Catalog["OFF / OBF / OPF catalog APIs"]
  Engine --> Models["Groq / Cloudflare model APIs"]
  Engine --> Search["Tavily / Serper / ddgs web search"]
  API --> PDF["ReportLab PDF output"]
```

The diagram describes code-level integration points. Provider credentials and service availability are deployment-specific and were not tested.

## Clients

### Flutter

`app/lib/main.dart` creates a `ProviderScope` and `SafeScanApp`. `app/lib/app.dart` supplies the theme and router. `app/lib/core/router/app_router.dart` declares GoRouter routes and redirects based on the Riverpod auth provider. Feature screens use providers/repositories; `app/lib/core/network/dio_client.dart` configures HTTP and `auth_interceptor.dart` attaches the persisted bearer token.

The feature boundaries are under `app/lib/features/`: authentication, home, scan, result, alternatives, history, profile, and report. UI models map API JSON into Dart types. Local state controls capture/progress and selected filters; persisted product analysis remains server-owned.

### React

`frontend/src/main.tsx` mounts the app; `frontend/src/App.tsx` declares BrowserRouter routes. `AuthContext` verifies saved credentials through `/api/v1/auth/me`. `frontend/src/api/client.ts` owns Axios requests and response mapping between backend snake_case JSON and frontend types. Views and reusable components render analysis and account features.

### Backend

`backend/app/main.py` creates the FastAPI application, adds rate-limit and CORS middleware, installs exception handlers, imports models, and registers route modules. The `API_PREFIX` is `/api/v1`; the report router is intentionally mounted at `/report/{scan_id}/pdf`. Route handlers validate input and auth, then call services and SQLAlchemy.

`backend/app/services/` contains orchestration and persistence services. `engine_adapter.py` maps product/user/database inputs to the shared engines and API response schema. `analysis_service.py` persists analysis and scan/result snapshots. `product_service.py` resolves barcode records from cache, database, catalog sources, and optional web enrichment.

### Shared engines

`engines/safescan_engines/` is installed as an editable package by the backend requirements. It contains schemas, data-source normalization/clients, domain classification, ingredient matching, food/cosmetic score logic, legal-metrology parsing and evaluation, OCR/vision extraction, alternatives, summaries, and PDF code. The backend imports this package; `backend/app/engines/` is a tracked legacy duplicate and is not the import namespace used by current backend routes/services.

## Persistence and external systems

The API uses SQLAlchemy models in `backend/app/models/` with a configured database URL. Alembic migrations are in `backend/alembic/`. HTTP integrations include Open Food Facts, Open Beauty Facts, Open Products Facts, web search providers, and configured LLM/vision providers. Do not infer the provider that will succeed from configuration alone; fallback and timeouts are described in [analysis engine](ANALYSIS_ENGINE.md).

## Important cross-component contracts

- Route strings are centralized for Flutter in `app/lib/core/constants/api_endpoints.dart`; web calls are centralized in `frontend/src/api/client.ts`.
- Pydantic schemas under `backend/app/schemas/` define API payloads and shared-engine schemas under `engines/safescan_engines/schemas.py` define extraction/scoring contracts.
- `scan_id` identifies a persisted scan/result and is used by result, history, legal confirmation, and report routes.
- JSON fields may include nullable scores, status/confidence metadata, and field provenance. Clients should not treat a missing score as zero.

See [repository structure](REPOSITORY_STRUCTURE.md), [API reference](API_REFERENCE.md), and the [architecture diagrams](diagrams/system_architecture.md).
