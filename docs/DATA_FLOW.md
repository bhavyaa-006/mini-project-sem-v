# Data flow

## Search and analysis

```mermaid
sequenceDiagram
  participant U as User
  participant C as Flutter or React client
  participant A as FastAPI route
  participant P as Product / analysis services
  participant E as Shared engines
  participant D as PostgreSQL
  participant X as Catalog / optional external providers
  U->>C: Search barcode or product name
  C->>A: POST /api/v1/analyze/ + Bearer JWT
  A->>P: Validate request and resolve product
  P->>D: Check product cache / saved analysis
  opt Catalog or enrichment needed
    P->>X: Catalog and optional web/model requests
    X-->>P: Product fields with source data
  end
  P->>E: Classify, match ingredients, score, check label fields
  E-->>P: Structured result, status, confidence and provenance
  P->>D: Persist product, scan and result snapshots
  P-->>A: ProductAnalysisResponse
  A-->>C: JSON response
  C-->>U: Render result and data-quality states
```

This sequence is representative. Cache hits, unresolved products, ambiguous name searches, missing providers, or insufficient data change which steps occur.

## Image scan

1. The client sends multipart image file(s) with optional product hints and existing `scan_id`.
2. FastAPI checks per-user upload rate, image count, byte limits, and image validity. It normalizes supported images to RGB JPEG and saves panel files.
3. Vision extraction and/or OCR returns text and structured product/legal fields. Tesseract/regex fallbacks are available.
4. Product lookup/enrichment can supply missing identity or non-legal product fields. Code guards web merges on product identity/confidence. Legal-label fields are intended to remain package-grounded.
5. Backend adapter runs domain scoring, ingredient and personal checks, and compliance checks.
6. The result is persisted as scan/result snapshots; later panel uploads or legal-field confirmations can update the analysis associated with the scan.

## Persistence

- `Product` is a barcode-oriented catalog cache with normalized fields and serialized source data.
- `Scan` records user ownership, product association, scan images, and product snapshot data.
- `Result` stores score/compliance summaries and JSON report/extraction/alternative snapshots.
- History queries are user-scoped and return a page plus a total-count header.
- Report PDFs and uploaded images are filesystem artifacts; database JSON snapshots are persisted separately.

See [database](DATABASE.md), [analysis engine](ANALYSIS_ENGINE.md), and [OCR and image processing](OCR_AND_IMAGE_PROCESSING.md).
