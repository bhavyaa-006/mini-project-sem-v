# OCR and image processing

## Upload contract and validation

`POST /api/v1/scan/upload` accepts `files` (multiple) or a single `file`, with optional `scan_id`, `barcode`, `product_name`, and `category`. The backend accepts one to four images and applies `SCAN_MAX_UPLOAD_BYTES` (default 10 MiB **per panel**).

`engines/safescan_engines/ocr/preprocess.py::normalize_image_upload_to_jpeg` checks byte length, verifies image data with Pillow rather than trusting the HTTP MIME type, applies EXIF orientation, rejects tiny dimensions, and returns normalized RGB JPEG bytes. The code recognizes JPEG, PNG, WebP, and ISO-BMFF image signatures; optional HEIF decoding depends on `pillow_heif` being installed and registered.

There is a client/server size difference: the Flutter scan provider permits 15 MiB before upload while the backend default is 10 MiB. A file accepted by the client can therefore be rejected by the server.

## Vision path

The AI parser in `engines/safescan_engines/legal_metrology/ai_parser.py`:

1. Prepares an EXIF-corrected full-panel image, resizing large panels and emitting overlapping tiles for dense labels.
2. Requests structured product/label extraction through the configured vision provider when credentials are available.
3. Parses and validates domain-aware structured results, merges panel extractions and records conflicts/provenance.
4. Uses prompt/version/provider/model-aware in-memory caching and a per-scan call budget.
5. Returns a retake reason/guidance when image quality or extraction is inadequate.

Exact provider model values come from configuration; do not rely on model names in marketing text as a current provider guarantee.

## OCR fallback

Local OCR code includes `ocr/tesseract_ocr.py`, preprocessing variants, and `ocr/field_extractor.py`. Tesseract may run multiple preprocessing/recognition passes and normalize/deduplicate text; regex and structured extraction then identify product and package fields. PaddleOCR support is present as an optional dependency path, not a required baseline.

The scan API response can report the extraction path and notes. OCR can miss small, curved, reflective, cropped, or multilingual text; legal and score outputs should be interpreted alongside confidence and missing-field indicators.

## Barcode flow

Flutter uses `mobile_scanner` to read barcode text locally. The API validates barcode format/checksum rules in the engine validators. Product lookup then resolves a catalog record; successful lookup is followed by authenticated analysis. A barcode identifies a lookup query, not proof that the returned metadata matches the physical package.

## Operational notes

- Backend files are saved under `backend/uploads/`; generated reports are written under report storage.
- The repository’s root Docker image installs Tesseract and English language data. OCR runtime also depends on Python image libraries.
- The local API may use external model services for vision extraction; missing credentials can cause a fallback path or reduced result completeness.
- For structured `retake_photo` responses and errors, see [error handling](ERROR_HANDLING.md).
