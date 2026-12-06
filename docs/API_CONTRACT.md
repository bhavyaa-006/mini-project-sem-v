# SafeScan API contract

Base API prefix: `/api/v1`. Authenticated endpoints require
`Authorization: Bearer <access_token>`; obtain a token from `/api/v1/auth/login`
or `/api/v1/auth/register`. The barcode product lookup
`GET /api/v1/products/{barcode}` is public.

## Analyze a barcode or product name

`POST /api/v1/analyze/` accepts JSON:

```json
{
  "barcode": "8901234567890",
  "product_name": "Product name",
  "category": "auto",
  "ocr_text": null,
  "candidate": null
}
```

Provide a barcode or product name. `category` is `auto`, `food`, or
`cosmetic`. The optional `candidate` selects a result returned by an ambiguous
name search:

```json
{
  "name": "Product name",
  "brand": "Brand",
  "variant": "Variant",
  "size": "350 g",
  "barcode": null,
  "category": "food",
  "source_url": "https://example.com/product"
}
```

The candidate's `name` is required; remaining candidate properties are
optional. A selected candidate with a barcode follows the barcode lookup path.
Without a barcode, its name, brand, variant, size, and source URL are supplied
to the grounded name resolver.

Successful responses use `ProductAnalysisResponse`. Key fields include:

| Field | Meaning |
| --- | --- |
| `score`, `safety_score` | Nullable deterministic scores. Missing score is `null`. |
| `score_status` | `ok` or `insufficient_data`. |
| `score_source` | Optional provenance marker; `web_enriched` when web data contributed to scoring. |
| `score_confidence`, `score_reason`, `missing_score_fields` | Score confidence and reasons/data gaps. |
| `score_factors`, `score_assumptions` | Explanation of deterministic scoring. |
| `resolution_status` | `resolved` or `ambiguous`. |
| `candidates` | Candidate identities (`name`, optional `brand`, `variant`, `size`, `barcode`, `category`, `source_url`, `data_source`) for ambiguous results. |
| `data_source`, `sources` | Primary data source and source URL list. |
| `field_sources`, `field_confidences` | Per-field provenance and confidence maps. |
| `is_unverified_web_result` | Whether the result contains unverified web-derived data. |
| `extraction_path` | Processing path, e.g. `name_search_llm`, `name_search_llm_cache`, `name_search_catalog_fallback`, `candidate_barcode`, `barcode_analysis`, or `label_ocr`. |
| `listed_price`, `listed_price_label` | Unverified listing price, separate from legal metrology MRP. |
| `legal_metrology` | Legal declarations, tri-state `overall_status`, checks, confidence/source maps, missing/failed fields, and expiry fields. |
| `alternatives`, `alternatives_status`, `alternatives_reason` | Alternative products and their availability state. |

An ambiguous name search returns HTTP 200 with `resolution_status: "ambiguous"`,
candidate records, `score: null`, `score_status: "insufficient_data"`, and no
persisted product/scan/history entry. Submit the selected candidate in a second
request to resolve it.

Errors use `{"detail": "...", "code": "..."}` unless a route documents a
structured response. Common analyze errors:

| HTTP | Code | Meaning |
| --- | --- | --- |
| 401 | `unauthorized` | Missing or invalid authentication. |
| 404 | `not_found` | No matching product; name search detail is `No matching product found`. |
| 422 | `validation_error` | Missing/invalid input or invalid barcode. |
| 429 | `rate_limit_exceeded` | Per-user name-search limit reached. |

## Scan label images

`POST /api/v1/scan/upload` is authenticated multipart form data. Send one to
four image files as `files` (or one as `file`); optional fields are `scan_id`,
`barcode`, and `category`. A successful result uses `ProductAnalysisResponse`.

An unusable but valid image may return HTTP 422 with a structured retake
payload:

```json
{
  "code": "retake_photo",
  "status": "retake_photo",
  "detail": "...",
  "reason": "blurry",
  "reasons": ["blurry"],
  "guidance": "...",
  "panel_index": 0
}
```

`reason` is one of `blurry`, `glare`, `cut_off`, `label_not_visible`,
`too_dark`, or `unreadable`. Upload rate limiting returns HTTP 429 with code
`rate_limit_exceeded`.

## Product lookup and alternatives

- `GET /api/v1/products/{barcode}?category=auto|food|cosmetic` returns product
  metadata; invalid barcode returns 422, and no match returns 404.
- `GET /api/v1/alternatives/{product_id}?limit=3` requires authentication and
  returns an array of alternatives. Add `detailed=true` to receive an envelope
  with `alternatives`, `total`, `status` (`ok`, `insufficient_data`, or
  `none_found`), and `reason`. Rate limit returns 429; lookup timeout returns
  504.

## History and saved results

- `GET /api/v1/history/?page=1&limit=20` requires authentication and returns a
  list of history items. `X-Total-Count` contains the total matching count.
  `score`, `safety_score`, rating fields are nullable; `score_status` and
  `compliance_status` identify incomplete results.
- `GET /api/v1/history/{scan_id}` returns one history item; `DELETE` on that
  path removes it. `DELETE /api/v1/history/` clears the current user's history.
- `GET /api/v1/results/{scan_id}` returns a saved `ProductAnalysisResponse`.
- `PATCH /api/v1/scan/{scan_id}/legal-metrology` confirms one legal field and
  returns the updated `ProductAnalysisResponse`.

All history, result, scan, alternatives, and legal-confirmation endpoints
require authentication. Resource IDs are scoped to the authenticated user.

## Photo scan enrichment fields

`POST /api/v1/scan/upload` may return these additive fields. Older clients may
ignore them. Enrichment is grounded in retrieved, sanitized catalog and web
records; it fills missing product fields and does not supply legal metrology.

| Field | Type | Meaning |
|---|---|---|
| `extraction_path` | string or `null` | `vision`, `vision_fallback_model`, or `tesseract_fallback`. |
| `extraction_note` | string or `null` | Warns that Tesseract text may be incomplete. |
| `missing_panels_hint` | string array | Package panel and missing details that could add data. |
| `enrichment_status` | `not_needed`, `applied`, `skipped_low_identity`, `no_match`, or `ambiguous` | Photo scan enrichment outcome. |
| `enrichment_note` | string or `null` | Why enrichment data was not applied. |
| `enrichment_sources` | URL array | Sources supporting enrichment or ambiguous candidates. |
| `enrichment_candidates` | object array | Potential matches when enrichment is ambiguous. `candidates` also carries the Stage 8 picker shape. |
| `is_unverified_web_data` | boolean | At least one displayed field came from an unverified web/catalog source. |
| `field_sources` | string map | Existing per-field source labels, such as `vision`, `web_search`, or `off`. |
| `field_provenance` | object map | Filled field metadata: `source`, `confidence`, and optional `source_url`. |
| `score_source` | string or `null` | `label`, `off`, or `web_enriched`; web-enriched scoring is capped at medium confidence and includes `score_assumptions`. |
| `listed_price` | string or `null` | Unverified web-listed price, separate from label-read MRP. |

Legal metrology (MRP, dates, batch, manufacturer, FSSAI, origin, and net
quantity) remains based on the package only. Saved scan snapshots include the
enrichment result so reopening history does not repeat external calls.
