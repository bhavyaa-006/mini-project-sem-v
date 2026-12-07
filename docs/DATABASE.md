# Database and persistence

## Database technology

The backend creates a SQLAlchemy engine from `DATABASE_URL` in `backend/app/db/session.py`. The documented deployment target uses PostgreSQL. SQLite connection arguments are handled for local/test usage, but the default configured URL is PostgreSQL. Alembic manages schema revisions under `backend/alembic/`.

## Tables and relationships

| Table / model | Important fields | Relationship / purpose |
|---|---|---|
| `users` / `User` | UUID id, name, unique email, hashed password, role, skin type, JSON dietary preferences/allergies/ingredient preferences, active flag, timestamps | One user has many scans. |
| `products` / `Product` | UUID id, optional unique barcode, name/brand/category, health/Nutri/safety scores, ingredients, image URL, raw `off_data`, cached timestamp | Product can have scans and normalized ingredient rows. |
| `ingredients` / `Ingredient` | UUID id, product FK, name, optional hazard level/reason | Product-level ingredient records; deleting the product cascades. |
| `hazard_ingredients` / `HazardIngredient` | UUID id, name/index, JSON aliases, category, hazard level, source, reason, optional scientific detail and E-number | Master catalog used for ingredient screening. |
| `scans` / `Scan` | UUID id, user FK, optional product FK, image path(s), product snapshot JSON, barcode, scan time | User owns scan; product deletion nulls its FK; one scan has at most one result. |
| `results` / `Result` | UUID id, unique scan FK, score/status fields, legal-compliance summary, alternatives summary, extraction/alternatives/report JSON, generated timestamp | One persisted analysis/result per scan; deleting scan cascades. |

`users.id` and other primary keys use SQLAlchemy `Uuid`. Relationships are declared in `backend/app/models/`. The foreign keys and model fields are the primary schema reference; some JSON snapshots and serialized JSON-in-text fields are intentionally denormalized.

## Entity relationship diagram

See [database ER diagram](diagrams/database_erd.md).

## Snapshot semantics

`Scan.product_snapshot_json` and the `Result` JSON fields preserve analysis-time values used by history/result/report views. The backend may update a scan’s analysis when more label panels or a legal-field confirmation arrives, so these are persisted snapshots, not immutable audit records.

Uploaded images and generated PDFs are written to local filesystem directories by the backend. Unless deployment mounts durable storage, those files may be ephemeral; database snapshots remain separate.

## Migrations

Two tracked revisions are present:

1. `20261203_01_user_ingredient_preferences.py` adds the JSON user preference column if the users table exists and it is absent.
2. `20261206_01_baseline_and_stage6_snapshots.py` creates missing baseline tables and adds/backfills scan/result snapshot fields with idempotent guards.

The second revision has `down_revision = "20261203_01"`. Use `alembic upgrade head` from `backend/`. Review migration code and back up production data before applying migrations; documentation does not guarantee compatibility with arbitrary pre-existing schemas.

## Data retention and deletion

History endpoints only access scans for the authenticated user. Deleting history also deletes the related result and attempts to remove image/PDF files if they resolve inside expected upload/report roots. There is no documented retention policy or external object-store integration in the inspected code.
