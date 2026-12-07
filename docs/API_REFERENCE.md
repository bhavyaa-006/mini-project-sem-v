# API reference

Base API prefix: `/api/v1`, except the PDF route at `/report/{scan_id}/pdf` and the root health message at `/`. Routes are registered in `backend/app/main.py`. All routes described below are implemented in the source baseline, but were not exercised against a running server.

Authenticated routes require `Authorization: Bearer <access_token>`. Product barcode lookup and the database readiness endpoint are public. Admin routes require the admin authorization rule described in [authentication](AUTHENTICATION.md).

## Authentication example

Registration request:

```json
{
  "name": "Example User",
  "email": "developer@example.test",
  "password": "replace-with-a-long-password"
}
```

The `TokenResponse` shape is:

```json
{
  "access_token": "<signed-jwt>",
  "token_type": "bearer",
  "user": {
    "id": "<user-uuid>",
    "name": "Example User",
    "email": "developer@example.test",
    "role": "user",
    "is_admin": false
  }
}
```

The token and identity fields follow `backend/app/schemas/auth.py`; replace all example values and never commit an actual token.

## Endpoint index

| Method | Path | Auth | Parameters / body | Response |
|---|---|---|---|---|
| `GET` | `/` | No | None | Service message and docs path |
| `GET` | `/api/v1/health/` | No | None | `status` and service name; checks database with `SELECT 1` |
| `POST` | `/api/v1/auth/register` | No | JSON `name`, `email`, `password` (minimum 8 chars) | `TokenResponse`; HTTP 201 |
| `POST` | `/api/v1/auth/login` | No | JSON `email`, `password` | `TokenResponse` |
| `GET` | `/api/v1/auth/me` | Yes | None | Current user identity/role |
| `GET` | `/api/v1/products/{barcode}` | No | `category`: `auto`, `food`, `cosmetic`, or `cosmetics`; default `auto` | `ProductResponse`; invalid barcode 422, unresolved product 404 |
| `POST` | `/api/v1/analyze/` | Yes | JSON `AnalyzeRequest` (below) | `ProductAnalysisResponse`; name lookup may return `resolution_status: ambiguous` |
| `POST` | `/api/v1/scan/upload` | Yes | Multipart `files` (up to 4) or `file`, optional `scan_id`, `barcode`, `product_name`, `category` | `ProductAnalysisResponse`; invalid/retake image 422 |
| `PATCH` | `/api/v1/scan/{scan_id}/legal-metrology` | Yes | JSON `field`, `value` | Updated `ProductAnalysisResponse` |
| `GET` | `/api/v1/results/{scan_id}` | Yes | None | Saved `ProductAnalysisResponse` for the owner |
| `GET` | `/api/v1/history/` | Yes | `page` (1-based, default 1), `limit` (default 20, max 100) | Array of history items; `X-Total-Count` header |
| `GET` | `/api/v1/history/{scan_id}` | Yes | None | One history item |
| `DELETE` | `/api/v1/history/{scan_id}` | Yes | None | Deletion detail and scan id |
| `DELETE` | `/api/v1/history/` | Yes | None | Deletion detail and deleted count |
| `GET` | `/api/v1/user/profile` | Yes | None | Profile fields and scan count |
| `PUT` | `/api/v1/user/profile` | Yes | Any subset of supported profile fields | Updated profile |
| `GET` | `/api/v1/alternatives/{product_id}` | Yes | `limit` 1–10 (default config 3); `detailed` boolean (default false) | Alternative array, or detailed envelope if requested |
| `GET` | `/report/{scan_id}/pdf` | Yes | None | `application/pdf` attachment |
| `GET` | `/api/v1/admin/hazards` | Admin | None | Hazard ingredient rows |
| `DELETE` | `/api/v1/admin/hazards/{hazard_id}` | Admin | None | `{"detail":"Deleted"}` |

## Analyze request

`backend/app/schemas/scan.py::AnalyzeRequest` accepts:

```json
{
  "barcode": "8901234567890",
  "product_name": "Example product",
  "category": "auto",
  "ocr_text": null,
  "candidate": null
}
```

Provide a barcode or a product name. A candidate can be submitted after an ambiguous name search; its required `name` and optional `brand`, `variant`, `size`, `barcode`, `category`, and `source_url` are defined by `SelectedSearchCandidate`.

## Photo upload example

For a local API and one image, the multipart request can be sent with:

```sh
curl -X POST http://localhost:8000/api/v1/scan/upload \
  -H "Authorization: Bearer <access_token>" \
  -F "files=@front-panel.jpg" \
  -F "category=food"
```

Add additional `-F "files=@..."` parts for other panels, up to four total. The backend returns a `ProductAnalysisResponse` on success or a structured/generic 422 response for invalid input.

## Profile update

Allowed properties are `name`, `skin_type`, `dietary_preferences`, `allergies`, and `ingredient_preferences`. Email is returned in profile data but is not accepted by `UpdateProfileRequest`.

## Legal-field confirmation

`field` must be one of `mrp`, `net_quantity`, `manufacture_date`, `expiry_date`, `batch_number`, `manufacturer_name`, `manufacturer_address`, `consumer_care_details`, `country_of_origin`, or `fssai_license_number`. `value` must be 1–500 characters.

## Response shape

Analysis uses `backend/app/schemas/analysis.py::ProductAnalysisResponse`. Important fields include:

- Identity and classification: `scan_id`, `name`, `brand`, `barcode`, `category`, `product_type`, `resolution_status`, `candidates`.
- Scores: nullable `score`, `nutri_score`, `safety_score`, `score_status`, confidence/reason, factors, assumptions, and missing fields.
- Ingredients and alerts: `ingredients`, `flagged_ingredients`, `allergens`, warnings and personalization flags.
- Legal checks: `legal_metrology` including overall status, fields, checks, confidence/source maps, and missing/failed fields.
- Provenance: `source`, `sources`, `field_sources`, `field_confidences`, `field_provenance`, and web-enrichment status.
- Alternatives: list plus status and reason.

See [error handling](ERROR_HANDLING.md) for common HTTP error bodies and the special structured retake-photo 422.
