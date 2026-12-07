# Project overview

SafeScan / PackCheck AI is a product-label analysis system for food and cosmetic products. It combines client-side product search and package capture with a REST API, catalog lookup, OCR/vision extraction, deterministic scoring, ingredient screening, and Indian package-declaration checks.

## Goals and capabilities

- Search using barcode or product name; resolve ambiguous name matches by returning candidates.
- Analyze product metadata and ingredients from catalog records and package images.
- Classify a product into food or cosmetics and select the corresponding scoring path.
- Show score factors, ingredient flags, personalization alerts, and missing/uncertain legal-label data.
- Persist a user’s scans and profile settings; retrieve scan history and saved results.
- Generate a PDF report for a saved scan and offer alternatives when sufficient comparison data exists.

This is a screening and information tool, not a medical device, laboratory test, regulatory authority, or legal certification. The displayed result is limited by the source data, extraction confidence, and rules implemented in this repository.

## Technology

| Component | Technologies confirmed in manifests/source |
|---|---|
| Android client | Flutter, Dart `^3.10.0`, Riverpod, GoRouter, Dio |
| Web client | React, TypeScript, Vite, Axios, React Router |
| API | Python 3.11 container, FastAPI, Pydantic, SQLAlchemy, Alembic |
| Persistence | PostgreSQL configuration; SQLAlchemy UUID/JSON/text columns |
| Shared analysis package | Python package `safescan-engines`, Pydantic, RapidFuzz, HTTPX |
| Image handling | Pillow, NumPy, OpenCV, Tesseract; optional PaddleOCR dependencies |
| Reports | ReportLab |

See [configuration](CONFIGURATION.md) for version constraints and environment settings.

## Status at a glance

| Area | Status |
|---|---|
| Flutter authentication, scan, result, profile, history, and report screens | **Implemented**, with feature limitations noted in [features](FEATURES.md) |
| Web auth, search, history, profile, and product analysis | **Implemented**, but the search UI’s unauthenticated-demo promise conflicts with the auth gate |
| Backend auth, profile, analysis, scans, history, results, PDF, and alternatives routes | **Implemented** in source; production operation was not exercised |
| Food and cosmetic scoring / ingredient matching | **Implemented** as deterministic code paths; domain accuracy is not independently validated here |
| OCR and vision provider integration | **Implemented with fallbacks**, dependent on local OCR binaries and optional provider credentials |
| React hazard-admin add/edit UI | **Mocked** in client state; backend only exposes hazard list/delete |
| Password reset | **Not implemented** by the Flutter repository; it returns an explicit unavailable error |
| Production integrations, credentials, data quality, legal accuracy | **Not verified** |

Detailed statuses and confirmed limitations are in [features](FEATURES.md) and [inspection coverage](INSPECTION_COVERAGE.md).

## System boundary

The clients do not score products locally as their authoritative data source. They call FastAPI. The backend performs authentication, persistence, lookup orchestration, and response construction; `engines/safescan_engines/` supplies reusable analysis and extraction logic. PostgreSQL stores accounts, product records, scans, and result snapshots. External catalog, web-search, and model providers are optional dependencies of selected flows.

Continue with [system architecture](SYSTEM_ARCHITECTURE.md) and [data flow](DATA_FLOW.md).
