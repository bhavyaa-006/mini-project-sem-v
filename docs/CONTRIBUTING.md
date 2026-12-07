# Contributing

## Before changing code

1. Read [system architecture](SYSTEM_ARCHITECTURE.md), [data flow](DATA_FLOW.md), and the feature-specific guide.
2. Verify the current source branch/revision. This guide was prepared against `main` at `4ec4697`; the active docs branch originally contained documentation placeholders only.
3. Keep changes inside the owning layer: UI in the relevant client, API validation/persistence in `backend/`, shared domain logic in `engines/safescan_engines/`.
4. Do not copy behavior into `backend/app/engines/` without first confirming whether that legacy duplicate is still intended to be used.

## Development workflow

- Keep changes focused and preserve API compatibility where possible.
- Reuse existing Pydantic schemas, shared classification/normalization helpers, client repositories, and engine functions rather than implementing a second variant.
- Do not silently convert missing or uncertain analysis data to zero or “safe”; preserve status, confidence, provenance, and missing-field information.
- Keep secrets out of source, fixtures, logs, screenshots, and documentation.
- Avoid real calls to paid external model/search providers in unit tests. Follow existing test fakes/fixtures.
- Update API and developer docs when route contracts, configuration, commands, migrations, or user-facing status change.

## Validation

Run the narrow relevant test(s), then expand to the owning suite:

- Flutter: `flutter analyze` and `flutter test` from `app/`.
- Backend: `python -m pytest tests -v` from `backend/`.
- Engines: install `-e ".[dev]"` and run `python -m pytest -v` from `engines/`.
- Web: `npm run lint` and `npm run build` from `frontend/`; no frontend test runner is configured in the inspected manifest.

See [testing](TESTING.md). Report commands and outcomes exactly; a documentation or code review is not a test run.

## Database/API changes

- Update Pydantic request/response types and the relevant clients when the API shape changes.
- Add an Alembic migration for schema changes; do not rely on `create_all` or a production database existing in a desired shape.
- Preserve ownership checks on user resources and server-side authorization on admin operations.
- Add focused tests for new behavior and migration compatibility.
- Review [database](DATABASE.md), [API reference](API_REFERENCE.md), and [security](SECURITY.md).

## Pull request checklist

- [ ] Scope is limited to the requested behavior.
- [ ] Relevant tests, lint, analysis, or build checks have been run and their results recorded.
- [ ] API/client schemas remain aligned.
- [ ] Migrations and rollback behavior have been reviewed where applicable.
- [ ] Documentation and diagrams reflect implementation, not intended future work.
- [ ] No generated output, credentials, or personal data were added.
