# Legal Metrology checks

## Scope

The code evaluates selected package declarations using raw OCR text and/or structured extraction. The principal implementation is `engines/safescan_engines/legal_metrology/compliance.py`; clause descriptions are in `legal_metrology/rules.py`, with parsing helpers under `legal_metrology/parsers/`.

This is a software screening result, not a legal opinion, official verification, or proof of product compliance. Requirements vary by product and context; do not treat every unknown value as a confirmed violation.

## Implemented clause map

| Code clause | Field / check in implementation | Behavior indicated by rule text |
|---|---|---|
| `6(1)(a)` | Manufacturer/packer/importer name and address | Requires entity declaration and a six-digit Indian PIN code |
| `6(1)(aa)` | Country of origin | Treated as required for imported products; otherwise not applicable |
| `6(1)(b)` | Common/generic commodity name | Requires a common or generic name |
| `6(1)(c)` | Net quantity | Parses numeric amount and supported quantity units/count forms |
| `6(1)(d)` | Manufacture/packing month and year | Checks for manufacture, packing, or import month/year |
| `6(1)(da)` | Best-before/use-by/expiry | Checks explicit or relative shelf-life/expiry declarations |
| `6(1)(e)` | Maximum retail price | Requires MRP and inclusive-of-all-taxes declaration |
| `6(2)` | Consumer-care contact | Looks for telephone/toll-free contact or email |
| `6(3)` | No tampering / dual-MRP consistency | Checks for conflicting MRP declarations |
| `6(8)` | Veg/non-veg mark | Rule metadata calls this an optional check for cosmetics when detected |

The evaluator marks a set of declaration clauses as universal mandatory in its no-data path, and adds a veg-mark unknown check for cosmetic domain. The precise conditions and statuses are in `LM_RULES` and `evaluate_legal_metrology`; product-specific applicability must be reviewed there.

## Status semantics

The engine uses pass/fail/unknown-like clause statuses and an overall status. Low-confidence extraction is guarded so it cannot produce a definitive failure; it is downgraded to unknown/insufficient data for review. The API exposes field values, checks, missing/failed fields, confidence, and source metadata. `compliant` is derived from the overall status in the API schema.

`PATCH /api/v1/scan/{scan_id}/legal-metrology` lets the authenticated owner confirm one of the allowed fields in the API schema; it updates the saved analysis. The current confirmation schema does not expose every legal field returned in the response (for example it does not accept `cdsco_license_number` or `isi_bis_number`).

## Where to inspect

- Clause definitions: `engines/safescan_engines/legal_metrology/rules.py`
- Rule evaluation and confidence guard: `engines/safescan_engines/legal_metrology/compliance.py`
- Field parsing: `legal_metrology/parsers/expiry_date.py`, `mrp.py`, `net_quantity.py`, and `manufacturer_address.py`
- Dual MRP helper: `legal_metrology/dual_mrp.py`
- API response: `backend/app/schemas/analysis.py::LegalMetrology`
- User confirmation contract: `backend/app/schemas/scan.py::LegalMetrologyFieldConfirmation`

Do not use the legacy duplicate tree `backend/app/engines/legal_metrology/` as the canonical implementation without checking its relation to the shared package.
