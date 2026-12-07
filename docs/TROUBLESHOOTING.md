# Troubleshooting

## Backend cannot connect to PostgreSQL

- Check `DATABASE_URL`, network access, database availability, and TLS options for hosted PostgreSQL.
- Run Alembic from `backend/`: `alembic current` and `alembic upgrade head`.
- Check `/api/v1/health/`; it runs `SELECT 1`, so failure indicates database readiness is not established.
- Do not assume the API starts the schema automatically; migrations are explicit deployment steps.

## Production startup fails immediately

For non-development `APP_ENV`, check that `SECRET_KEY` is a non-default value at least 16 characters long and `ADMIN_PASSWORD` differs from the built-in default and is at least 8 characters. Review `backend/app/core/config.py`; do not weaken the check to bypass misconfiguration.

## Web client calls the wrong API

Set `VITE_API_BASE_URL` in `frontend/.env.local`, restart Vite after editing it, and confirm the URL in browser network tools. For local API use `http://localhost:8000`. Check backend CORS origins if browser preflight fails.

## Flutter cannot reach local backend

- Android emulator: use `http://10.0.2.2:8000`, supplied with `--dart-define=API_BASE_URL=...`.
- Physical device: use the development machine’s LAN address and ensure it is reachable.
- Check that Uvicorn is listening on an address accessible to the device; `127.0.0.1` is local-only.
- Check the provider's 20s connection / 60s send / receive timeout settings for slow scans.

## Scan upload returns 422

- Confirm one to four multipart `files` are present and each file is under the configured backend size limit (10 MiB default).
- The Flutter client can accept up to 15 MiB locally, so the server may reject an image already accepted by the client.
- Use a decodable, non-empty image with sufficient dimensions. The backend verifies actual content and converts supported inputs.
- If the body has `code: "retake_photo"`, follow `guidance` and retake the indicated panel.

## OCR/model fallback or incomplete data

- Confirm Tesseract is installed (`tesseract --version`) in local environments; the root container installs English Tesseract.
- Check `GROQ_API_KEY` and/or Cloudflare account/token values if vision/model extraction is expected.
- Provider failure may leave a local OCR or incomplete result; inspect `extraction_path`, `extraction_note`, `field_sources`, confidence, and missing-field fields.
- A successful HTTP response with `score_status: insufficient_data` is a data-quality state, not an API crash.

## Name search returns ambiguous candidates

Select one of the returned candidates and send it as the `candidate` field in a new `/api/v1/analyze/` request. Do not treat an ambiguous search result as a saved product analysis or as a score.

## 401/403 responses

- 401: sign in again; confirm the `Authorization: Bearer` header and token expiry.
- Flutter removes local tokens when it sees 401.
- 403 on `/api/v1/admin/*`: verify server-side role and configured admin email; hiding the page in React is not sufficient.

## Tests or build commands unavailable

Install dependencies from the component manifests, use the commands in [testing](TESTING.md), and check SDK versions. No frontend unit-test runner is configured in the inspected package. This guide did not run any build or test command.

## Hosted files disappear after redeploy

Uploaded images and generated PDFs are local filesystem artifacts. Configure persistent storage or object storage if they must survive container replacement; database report/snapshot JSON is stored separately.
