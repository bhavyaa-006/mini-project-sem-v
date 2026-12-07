# Glossary

| Term | Meaning in this project |
|---|---|
| Analysis | The backend result combining product identity, score, ingredients, compliance, provenance, and optional alternatives. |
| Candidate | A possible product identity returned when a product-name query cannot be resolved confidently. |
| Confidence | Extraction/analysis certainty metadata (`low`, `medium`, `high`) associated with fields or scores. |
| Data provenance | The source and confidence for a field, for example label vision, OCR, catalog, or web search. |
| FVL | Fruit, vegetable, and legume share used in the food score pipeline. |
| Hazard catalog | Records of ingredient names/aliases, severity, domain, and reason used for ingredient screening. |
| Health score | API-facing food score assembled by the backend adapter; not necessarily the raw Nutri-Score score. |
| INS / E-number | Additive identifiers that may appear in ingredient lists and be normalized by the matcher. |
| Legal Metrology | Package declaration rules represented by the project’s clause evaluator; not an official legal determination. |
| MRP | Maximum Retail Price declaration on a package. |
| OBF | Open Beauty Facts. |
| OFF | Open Food Facts. |
| OPF | Open Products Facts. |
| OCR | Optical character recognition: converting package-image text into machine-readable text. |
| Product domain | The food or cosmetics path chosen by the shared classifier. |
| Scan | A user-owned persisted analysis attempt with optional panel image files and product snapshot. |
| Scan ID | UUID-like identifier used to retrieve results/history, confirm fields, and generate a report. |
| Score factor | A structured reason/contribution shown to explain an API-facing score. |
| Snapshot | Serialized analysis/product information saved with a scan/result to support later retrieval. It can be updated by follow-up scan inputs. |
| Tesseract | Local OCR engine used by fallback paths. |
| Tri-state check | A compliance check that can represent pass, fail, or insufficient/unknown evidence. |
| Vision extraction | Model-assisted reading of package panels and conversion into structured product fields. |
