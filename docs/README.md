# SafeScan / PackCheck AI documentation

This is the navigation hub for the SafeScan / PackCheck AI technical documentation. It explains what each guide is for, how the guides fit together, and which reading path to follow for common development tasks.

> **Branch scope:** The `docs` branch contains this documentation and the preserved `safescan_docs/` legacy tree; it does not contain the application source directories. These guides describe the source implementation inspected on `main` at commit `4ec4697`. If the source branch has moved beyond that baseline, verify implementation details against the current code before relying on them.

## Project at a glance

SafeScan / PackCheck AI analyzes packaged food and cosmetic product information. The documented system has four application components:

| Component | Responsibility |
|---|---|
| `app/` | Flutter client for Android; the source baseline also contains an iOS runner. |
| `frontend/` | React and TypeScript web client. |
| `backend/` | FastAPI API, authentication, persistence, product lookup orchestration, and report endpoints. |
| `engines/` | Shared Python package for extraction, classification, scoring, ingredient screening, and package-rule checks. |

The clients call the backend; the backend coordinates persistence and shared analysis logic. Results depend on input quality, available catalog/provider data, and extraction confidence. The project is an informational screening tool, not medical or legal advice, laboratory testing, or official regulatory certification.

## Choose a reading path

### New to the project

1. [Project overview](PROJECT_OVERVIEW.md) for purpose, capabilities, technology, and project boundaries.
2. [Repository structure](REPOSITORY_STRUCTURE.md) for the major directories and important entry points.
3. [System architecture](SYSTEM_ARCHITECTURE.md) for component responsibilities and integration boundaries.
4. [Data flow](DATA_FLOW.md) and [user flows](USER_FLOWS.md) to follow requests from a screen through the API and back.
5. [Features and implementation status](FEATURES.md) to understand what is implemented, partial, mocked, or unverified.

### Set up or run a component

1. Read [Configuration](CONFIGURATION.md) for environment variables and client settings.
2. Follow [Deployment and local run instructions](DEPLOYMENT.md) for local backend, web, Android, and container workflows.
3. Use [Troubleshooting](TROUBLESHOOTING.md) when a database, API, emulator, OCR, or provider integration fails.

### Change an API or client integration

1. Start with the [API reference](API_REFERENCE.md) for routes, authentication requirements, inputs, and response shapes.
2. Check [Authentication](AUTHENTICATION.md) for tokens, roles, and client session handling.
3. Follow [Data flow](DATA_FLOW.md) and [Error handling](ERROR_HANDLING.md) for request lifecycle and failure behavior.
4. Review the [API request lifecycle diagram](diagrams/api_request_lifecycle.md).

### Change scanning, OCR, or analysis

1. Read [User flows](USER_FLOWS.md) for the barcode and photo journeys in both clients.
2. Read [Analysis engine](ANALYSIS_ENGINE.md) for lookup, enrichment, analysis, and persistence orchestration.
3. Read [OCR and image processing](OCR_AND_IMAGE_PROCESSING.md) for upload validation, vision extraction, and local OCR fallback.
4. Read [Algorithms and scoring](ALGORITHMS_AND_SCORING.md) and [Legal Metrology](LEGAL_METROLOGY.md) for the deterministic checks and their limits.
5. Use the [product analysis](diagrams/product_analysis_flow.md) and [OCR flow](diagrams/ocr_image_flow.md) diagrams as sequence overviews.

### Change persistence, security, or operations

- For tables, relationships, snapshots, and migrations, read [Database](DATABASE.md) and [database relationships](diagrams/database_erd.md).
- For passwords, JWTs, roles, and sessions, read [Authentication](AUTHENTICATION.md) and [Security](SECURITY.md).
- For secrets, origins, API URLs, and runtime options, read [Configuration](CONFIGURATION.md).
- For test locations and commands, read [Testing](TESTING.md). It documents commands; it does not claim that they passed.
- Before contributing, read [Contributing](CONTRIBUTING.md) and [Inspection coverage](INSPECTION_COVERAGE.md).

## Guide catalog

### Project orientation and behavior

| Guide | What it explains |
|---|---|
| [Project overview](PROJECT_OVERVIEW.md) | The product's purpose and goals, supported capabilities, technology stack, implementation status at a glance, system boundary, and the distinction between screening information and official or medical conclusions. |
| [Repository structure](REPOSITORY_STRUCTURE.md) | How the source tree is organized, where the Flutter, React, FastAPI, and shared-engine code lives, and which entry points and configuration files matter when navigating the implementation. |
| [Features and implementation status](FEATURES.md) | Feature-by-feature status, including implemented and partial flows, mocked UI, known limitations, and integrations whose production behavior was not verified. Use this before describing a capability as complete. |
| [User flows](USER_FLOWS.md) | End-to-end journeys through Flutter startup and sign-in, barcode lookup, label capture, web analysis, history, profile, and reports. It connects screens to API and data responsibilities. |
| [Glossary](GLOSSARY.md) | Definitions for project-specific names and terms used throughout the technical guides. |

### Architecture and analysis

| Guide | What it explains |
|---|---|
| [System architecture](SYSTEM_ARCHITECTURE.md) | Responsibilities and boundaries of the two clients, FastAPI backend, shared engines, PostgreSQL, and external services; also records important cross-component contracts. |
| [Data flow](DATA_FLOW.md) | How product search, analysis, image scans, and persistence move through the system, from client request to stored result. |
| [Analysis engine](ANALYSIS_ENGINE.md) | The backend's barcode lookup and enrichment, product-name resolution, photo-analysis, scoring, snapshot persistence, and provider-resilience paths. |
| [Algorithms and scoring](ALGORITHMS_AND_SCORING.md) | Product-domain classification, food scoring inputs, cosmetic ingredient scoring, ingredient parsing and matching, personal alerts, and alternative ranking. |
| [OCR and image processing](OCR_AND_IMAGE_PROCESSING.md) | Image upload contract and validation, vision extraction, preprocessing/OCR fallback, barcode-related behavior, and operational constraints. |
| [Legal Metrology](LEGAL_METROLOGY.md) | Implemented package-declaration checks, the relevant rule mapping, status semantics, and limitations; it is not a claim of regulator approval. |

### API, identity, and data

| Guide | What it explains |
|---|---|
| [API reference](API_REFERENCE.md) | Implemented endpoint index, authentication requirements, request examples, key parameters, response shapes, and special analysis or scan behaviors. |
| [Authentication](AUTHENTICATION.md) | Registration and password storage, login and access-token handling, admin authorization, and how client applications manage sessions. |
| [Database](DATABASE.md) | PostgreSQL usage, SQLAlchemy entities and relationships, scan/result snapshot semantics, Alembic migrations, and retention/deletion behavior. |
| [Error handling](ERROR_HANDLING.md) | API-wide error responses, special response paths, how clients react, and a practical sequence for debugging failed requests. |

### Configuration, security, and operations

| Guide | What it explains |
|---|---|
| [Configuration](CONFIGURATION.md) | Backend environment variables, web and Flutter client settings, shared-engine options, configuration precedence, and safe secret handling. |
| [Security](SECURITY.md) | Authentication and authorization controls, secrets and deployment settings, input/image validation, CORS and browser storage, operational risks, and the limits of the security review. |
| [Deployment and local run instructions](DEPLOYMENT.md) | Local backend, web, and Flutter startup commands, container setup, hosted deployment configuration, and deployment caveats. |
| [Testing](TESTING.md) | Test locations and component-specific commands for backend, engines, Flutter, and web static validation/build. It distinguishes available checks from checks actually run. |
| [Troubleshooting](TROUBLESHOOTING.md) | Diagnosis for database connection failures, unsafe production settings, incorrect API URLs, emulator networking, scan `422` responses, OCR/provider fallback, ambiguous search, auth errors, and ephemeral hosted files. |
| [Contributing](CONTRIBUTING.md) | Repository workflow, pre-change checks, validation expectations, API/database change coordination, and a pull-request checklist. |
| [Inspection coverage](INSPECTION_COVERAGE.md) | The source baseline used for the audit, inspected paths, files only inventoried, generated/dependency exclusions, and what was not comprehensively reviewed. Use it to understand the limits of the documentation evidence. |

## Diagram catalog

The files below contain Mermaid source. They are complementary to the written guides: use them for relationships and sequence, then consult the corresponding guide for details and limitations.

| Diagram | Use it to understand |
|---|---|
| [Overall system architecture](diagrams/system_architecture.md) | The high-level relationship between clients, API, shared engines, persistence, and integrations. |
| [Flutter application architecture](diagrams/flutter_architecture.md) | The mobile app's presentation, state, data, and service layers. |
| [React frontend architecture](diagrams/react_architecture.md) | The web application's views, shared components, API client, and client-side state boundaries. |
| [Backend architecture](diagrams/backend_architecture.md) | API routing, backend services, persistence, and how the Python engines are used. |
| [Database entity relationships](diagrams/database_erd.md) | The main stored entities and their relationships. |
| [Authentication flow](diagrams/authentication_flow.md) | Registration/login, token issuance, authenticated requests, and authorization checks. |
| [Product analysis flow](diagrams/product_analysis_flow.md) | Product resolution through analysis and result persistence. |
| [OCR and image-processing flow](diagrams/ocr_image_flow.md) | Image upload, extraction stages, fallback behavior, and structured fields. |
| [API request lifecycle](diagrams/api_request_lifecycle.md) | A request's path through routing, validation, authorization, service work, and response/error handling. |
| [Deployment architecture](diagrams/deployment_architecture.md) | The documented local/container/hosted deployment relationships and their boundaries. |

## Evidence, status, and limitations

- The technical descriptions were checked against the source/configuration baseline recorded in [Inspection coverage](INSPECTION_COVERAGE.md); this documentation is not a substitute for rechecking later code changes.
- Status labels describe source implementation, not production readiness, legal validity, clinical accuracy, or successful operation of external services.
- Provider credentials, production configuration, live deployments, and runtime performance were not verified as part of the documentation audit.
- [Testing](TESTING.md) lists commands and test locations. Do not interpret that inventory as evidence that tests or builds passed.

## Legacy documentation tree

[`../safescan_docs/`](../safescan_docs/README.md) is a separate legacy documentation tree. The audit recorded its 94 tracked files as zero-byte placeholders at that time. It was preserved, but this `docs/` directory is the maintained technical guide and this file is its index.

## Keeping the documentation useful

When implementation changes affect behavior, update the closest guide and any related diagram in the same change. Keep route examples aligned with the API schemas, configuration names aligned with settings, and status statements aligned with inspected source. Add or update tests only when describing test changes; never report a test as passing unless it was run.
