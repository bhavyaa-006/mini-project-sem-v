# Deployment and local run instructions

Commands below were checked against the source baseline manifests and project docs. They have not been run as part of this documentation task. Production credentials and hosts are not included here.

## Local backend

Prerequisites: Python 3.11 is used by the root Docker image; PostgreSQL is the documented persistent database. Tesseract English and system image libraries are needed for OCR. The engine package declares Python `>=3.10`.

From the repository root in PowerShell:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env and set the local DATABASE_URL and a development-only SECRET_KEY.
alembic upgrade head
python -m scripts.seed_hazard_ingredients
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The backend defaults to a PostgreSQL URL. Start/configure PostgreSQL before using the DB-backed API. API docs are served by FastAPI at `/docs` when the service is running.

## Local web client

```powershell
cd frontend
npm ci
Copy-Item .env.example .env.local
# Set VITE_API_BASE_URL=http://localhost:8000 in .env.local for local API use.
npm run dev
```

The manifest provides `npm run build`, `npm run lint`, and `npm run preview`. `npm ci` uses the committed package lock.

## Flutter app

```powershell
cd app
flutter pub get
flutter analyze
flutter test
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000
```

`10.0.2.2` is the Android emulator host alias for the development machine. For a physical device, use a reachable LAN address and configure backend CORS if the web app is involved. `API_BASE_URL` defaults to the configured Render URL; `RECEIVE_TIMEOUT_SECONDS` can also be supplied with `--dart-define`.

Build an Android release with `flutter build apk --release`. An iOS project exists but is not covered by the Android release instructions.

## Container and hosted deployment

The checked-in production-oriented root `Dockerfile` expects repository-root build context (`.`) and `Dockerfile Path ./Dockerfile`. It uses Python 3.11 slim, installs Tesseract/English and image libraries, copies both `engines/` and `backend/`, installs backend requirements (including editable engines), and starts Uvicorn on `${PORT:-8000}`. `DEPLOY.md` explicitly warns against using `backend/Dockerfile` for Render production.

The repository docs describe a Render backend, Neon PostgreSQL, Vercel web deployment, and GitHub Android releases. These are configuration/documentation targets, not verified live deployments. Configure production secrets, allowed origins, database TLS, persistent image/report storage if required, and migrations in the hosting environment.

Recommended migration workflow described by `DEPLOY.md`:

1. Back up the database.
2. Review a generated Alembic SQL migration (`alembic upgrade head --sql`) against the target database.
3. Apply `alembic upgrade head` once as a deployment step (prefer a platform pre-deploy command where available).
4. Deploy the application image and confirm `/api/v1/health/`.

Do not run multiple independent migration jobs concurrently. Follow the platform’s current documentation for UI-specific setup.

## Deployment caveats

- Caches and custom rate limits are process-local; multi-worker deployments do not share their state.
- Container files under uploads/reports are ephemeral unless a persistent disk/object store is configured.
- The service needs network egress and provider credentials for configured external API/model paths.
- Use a strong non-default `SECRET_KEY` and `ADMIN_PASSWORD` outside development; app configuration fails fast otherwise.
