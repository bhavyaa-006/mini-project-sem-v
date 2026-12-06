# Scan API contract

`POST /api/v1/scan/upload` continues to return the existing `ProductAnalysisResponse` fields. The following fields are additive and may be absent on older saved scans:

| Field | Type | Meaning |
|---|---|---|
| `extraction_path` | `vision`, `vision_fallback_model`, `tesseract_fallback`, or `null` | Extraction route used for this scan. |
| `extraction_note` | string or `null` | Present for Tesseract output; warns that text may be incomplete. |
| `missing_panels_hint` | string array | Additional package panels that could supply currently missing declarations. |
| `enrichment_status` | `not_needed`, `applied`, `skipped_low_identity`, `no_match`, or `ambiguous` | Result of optional web enrichment. |
| `enrichment_note` | string or `null` | Explains unavailable or ambiguous web matches. |
| `enrichment_candidates` | object array | Candidate identity and source URLs when a match is ambiguous. |
| `enrichment_sources` | URL array | Supporting web sources when enrichment is applied. |
| `is_unverified_web_data` | boolean | Indicates that one or more displayed values came from the web. |
| `field_sources` | string map | Existing field source map; photo values use `ocr`/`vision`, web values use `web_search`, and database values use `off`. |
| `field_provenance` | object map | Per-field source, confidence, and optional supporting URL. |
| `score_source` | `label`, `off`, `web_enriched`, or `null` | Data source class used by deterministic scoring. |
| `listed_price` | string or `null` | Unverified listed price, separate from label-read legal metrology. |

Legal metrology values (`mrp`, dates, batch, manufacturer details, FSSAI, country of origin, and net quantity) are based on the package only. Older clients can ignore all additive fields.
