# SafeScan / PackCheck AI developer documentation

This directory is the maintained technical guide for the repository. It describes the implementations present on source branch `main` at commit `4ec4697` (the source tree was not checked out in the active documentation branch when this guide was prepared). Confirm implementation details against the code when working from a later revision.

## Get started

The project has four application areas:

- `app/`: Flutter client for Android (and a checked-in iOS runner).
- `frontend/`: React + TypeScript web client.
- `backend/`: FastAPI API and PostgreSQL persistence.
- `engines/`: shared Python package for classification, extraction, scoring, and compliance checks.

For the first local setup, use the linked [configuration guide](CONFIGURATION.md), then start the backend, web client, or Flutter app using the commands in [deployment and local run instructions](DEPLOYMENT.md). Read [system architecture](SYSTEM_ARCHITECTURE.md) before changing cross-component behavior.

## Documentation map

| Document | What it covers |
|---|---|
| [Project overview](PROJECT_OVERVIEW.md) | Purpose, capabilities, technologies, and scope |
| [System architecture](SYSTEM_ARCHITECTURE.md) | Components, boundaries, and communication |
| [Repository structure](REPOSITORY_STRUCTURE.md) | Source layout and important entry points |
| [Features and status](FEATURES.md) | Implemented, partial, mocked, and unverified behavior |
| [User flows](USER_FLOWS.md) | Major journeys through both clients and the API |
| [Database](DATABASE.md) | SQLAlchemy models, relations, and Alembic migrations |
| [API reference](API_REFERENCE.md) | Implemented routes, inputs, auth, and response shapes |
| [Authentication](AUTHENTICATION.md) | Passwords, JWTs, authorization, and client sessions |
| [Data flow](DATA_FLOW.md) | UI-to-API-to-engine/database flow |
| [Analysis engine](ANALYSIS_ENGINE.md) | Product lookup, extraction, scoring, and persistence orchestration |
| [Algorithms and scoring](ALGORITHMS_AND_SCORING.md) | Domain classification, formulas, matching, and alternatives |
| [OCR and image processing](OCR_AND_IMAGE_PROCESSING.md) | Upload validation, preprocessing, OCR, and vision extraction |
| [Legal Metrology](LEGAL_METROLOGY.md) | Implemented declaration checks and their limitations |
| [Security](SECURITY.md) | Auth controls, validation, configuration risks, and deployment cautions |
| [Error handling](ERROR_HANDLING.md) | HTTP errors, structured payloads, and failure recovery |
| [Testing](TESTING.md) | Test locations and commands (not a claim that tests passed) |
| [Deployment](DEPLOYMENT.md) | Local commands and the checked-in container/deployment path |
| [Configuration](CONFIGURATION.md) | Environment and Dart/Vite settings |
| [Troubleshooting](TROUBLESHOOTING.md) | Common environment and integration failures |
| [Contributing](CONTRIBUTING.md) | Safe, focused development workflow |
| [Glossary](GLOSSARY.md) | Project-specific terminology |
| [Inspection coverage](INSPECTION_COVERAGE.md) | Audited baseline, inspected paths, exclusions, and unread scope |

## Diagrams

Mermaid source diagrams live under [`diagrams/`](diagrams/):

- [Overall system](diagrams/system_architecture.md)
- [Flutter application](diagrams/flutter_architecture.md)
- [React frontend](diagrams/react_architecture.md)
- [Backend](diagrams/backend_architecture.md)
- [Database relationships](diagrams/database_erd.md)
- [Authentication](diagrams/authentication_flow.md)
- [Product analysis](diagrams/product_analysis_flow.md)
- [OCR and image processing](diagrams/ocr_image_flow.md)
- [API request lifecycle](diagrams/api_request_lifecycle.md)
- [Deployment](diagrams/deployment_architecture.md)

## Evidence and status convention

Implementation descriptions are based on source/configuration reads from the documented baseline, not on running a deployment. Status labels distinguish working code paths from prototypes and unverified integrations. External provider availability, production environment values, runtime performance, and test/build success were not verified.

The repository also contains `safescan_docs/`, a separate legacy documentation tree. At the time of this audit its 94 tracked files were all empty placeholders; it was preserved and is not the maintained index.
