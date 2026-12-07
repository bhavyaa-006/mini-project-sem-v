# Analysis engine and integration

## Responsibilities

The backend owns the API transaction and the shared engine package owns reusable product-analysis logic:

- `backend/app/services/product_service.py`: barcode cache/catalog waterfall and optional web enrichment.
- `backend/app/services/name_search_service.py`: name-search candidate resolution, cache, source annotation, and photo enrichment.
- `backend/app/services/engine_adapter.py`: adapts product/user inputs to shared classifiers, ingredient/safety scoring, compliance, alternatives, and the API response schema.
- `backend/app/services/analysis_service.py`: creates/updates persisted scans and results, snapshots data, and reconstructs saved responses.
- `engines/safescan_engines/`: source integrations, schema contracts, extraction, scoring, legal checks, and report helpers.

## Barcode lookup and enrichment

For a barcode, the product service checks its in-process hot cache, then the database. If the record is missing or stale/incomplete, it can query Open Food Facts (OFF), Open Beauty Facts (OBF), and Open Products Facts (OPF). When enabled and credentials exist, web lookup may fill selected gaps. The source code records timing and provenance fields; a lookup result is not necessarily a verified package read.

The engine classifier uses explicit category hints and signals from product metadata, tags, ingredient terms, OCR, licenses, and nutrition data. Strong cosmetic or food indicators take precedence over a bare external-catalog category in defined cases.

## Product-name search

The analyze route accepts either `barcode` or `product_name`. Name search uses the `name_search_service` and may call catalog search, a grounded web search, and configured language-model extraction. If identity cannot be resolved confidently, the API can return an HTTP 200 response marked `resolution_status: ambiguous` with candidates, no authoritative score, and no saved analysis. Selecting a candidate and submitting it again is the intended continuation.

## Label-photo analysis

`POST /api/v1/scan/upload` sends one to four package panels through upload validation, vision/OCR extraction, optional enrichment, adapter scoring, and persistence. Extraction records field source/confidence and conflicts where available. Failed/unclear images can return a structured retake response. The scan processing path is described in [OCR and image processing](OCR_AND_IMAGE_PROCESSING.md).

## Scoring and persistence

`EngineAdapter` produces a result using the food or cosmetic pipeline. A missing required nutrient or ingredient input is represented as insufficient data rather than silently interpreted as zero. API response status fields and `score_assumptions` describe uncertainty. Alternatives depend on candidate and comparison data.

Persisted `Result.report_json`, extraction and alternatives snapshots allow saved results to be rebuilt without repeating all external lookups. The snapshot can still be updated by follow-up scan panels or a legal-field confirmation.

## External integrations and resilience

- Catalog clients target OFF, OBF, and OPF endpoints.
- Web search fallback order is Tavily → Serper → `ddgs` where available.
- The LLM/vision client supports configured Groq and Cloudflare Workers AI credentials; configuration and fallback behavior are implemented in `engines/safescan_engines/llm_client.py` and the legal-metrology AI parser.
- Tesseract and deterministic regex extraction provide local fallback paths.
- Timeouts, request budgets, caches, and in-process user rate limits are configurable. In-memory state is per worker and resets on process restart.

Do not treat “fallback available” as a guarantee that every request can complete offline. Provider setup and outbound network are required for corresponding paths.
