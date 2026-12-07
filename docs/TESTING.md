# Testing

## Test inventory

The source baseline contains:

| Area | Test location | Inventory |
|---|---|---|
| Flutter | `app/test/`, `app/integration_test/` | 21 unit/widget/support test files plus one integration test |
| FastAPI backend | `backend/tests/` | 26 `test_*.py` files |
| Shared engines | `engines/tests/` | 16 `test_*.py` files |
| React | `frontend/` | No test files or test script found in `package.json` |

Tests cover auth, routes/contracts, scan and OCR, score logic, legal checks, persistence/history, alternatives, provider routing, and UI/widget state. File names indicate test topics; they are not proof that each edge case is covered. Coverage percentage was not computed.

## Commands

Run from the relevant component directory:

```powershell
# Backend
cd backend
python -m pip install -r requirements-dev.txt
python -m pytest tests -v

# Shared engine package
cd ..\engines
python -m pip install -e ".[dev]"
python -m pytest -v

# Flutter
cd ..\app
flutter pub get
flutter analyze
flutter test

# Web static validation/build (no frontend test runner is configured)
cd ..\frontend
npm ci
npm run lint
npm run build
```

Backend tests may use the fixtures in `backend/tests/conftest.py`; inspect that fixture before assuming they need a live production database or external provider credentials. The API test environment was not executed in this documentation task.

## Validation expectations

- Keep tests deterministic by injecting/mocking external HTTP and model calls as existing suites do.
- For response changes, run the relevant backend tests and the Flutter contract/serialization tests.
- For scoring changes, run the focused score/ingredient/legal tests and shared-engine suite.
- For UI changes, run Flutter tests/analyzer or web lint/build; the web repository has no configured automated unit test command in the inspected manifest.
- Integration tests may require a running API, database, Android emulator/device, or configured external services. Document what was actually used.

**No tests, builds, or static-analysis commands were run for this documentation change.** The active branch did not contain the source checkout. Commands above are documented from manifests and project instructions, not reported as passing.
