# Algorithms and scoring

The implemented algorithms are deterministic given their input data and loaded catalogs. They are screening heuristics, not medical or regulatory certification. Main implementation files are under `engines/safescan_engines/health/` and are adapted into public fields by `backend/app/services/engine_adapter.py`.

## Product classification

`classifier.detect_product_type` evaluates source metadata, names/tags, ingredient text, OCR text, license indicators, cosmetic/INCI patterns, and nutrition fields. Strong cosmetic signals generally classify as cosmetics; explicit food evidence can override specific ambiguous catalog defaults. An OBF source is not sufficient by itself to prove cosmetics when food evidence is present. If detection remains unclear, `classify_product_type` falls back to normalized explicit hints and ultimately `food`.

The database uses `food` / `cosmetic`; the canonical external/product type uses `food` / `cosmetics`. Use the shared normalization helpers instead of adding independent client-side heuristics.

## Food score

`calculate_nutri_score` requires all seven `NutrientProfile` values: energy (kcal), sugars (g), saturated fat (g), sodium (mg), fiber (g), protein (g), and fruit/vegetable/legume/nut share (FVL %). If any is missing, status is `INSUFFICIENT_DATA`.

For each nutrient, the scorer counts thresholds strictly below the supplied value (`bisect_left`):

| Input | Thresholds |
|---|---|
| Energy kcal | 80, 160, 240, 320, 400, 480, 560, 640, 720, 800 |
| Sugars g | 4.5, 9, 13.5, 18, 22.5, 27, 31, 36, 40, 45 |
| Saturated fat g | 1 through 10 in steps of 1 |
| Sodium mg | 90 through 900 in steps of 90 |
| Fiber g | 0.9, 1.9, 2.8, 3.7, 4.7 |
| Protein g | 1.6, 3.2, 4.8, 6.4, 8.0 |

FVL points are 5 for FVL >80%, 2 for >60%, 1 for >40%, otherwise 0. Let `N` be energy + sugar + saturated-fat + sodium points. Let `P` be fiber + FVL points, plus protein points except when `N >= 11` and FVL points are below 5. Raw score is `N - P`.

Grade mapping: `A` at raw score ≤ -1; `B` at ≤2; `C` at ≤10; `D` at ≤18; otherwise `E`. See `health/nutri_score.py` and `health/weights.py` for the source of truth.

The API-level `score` is assembled by the backend adapter and may be distinct from the raw grade calculation. Do not infer a linear conversion from the grade. Check `score_status`, confidence, factors, assumptions, and missing fields.

## Cosmetic ingredient score

`calculate_cosmetic_score` starts at 100. Matched hazard ingredients incur severity-weighted deductions:

| Severity | Base deduction |
|---|---:|
| High | 20 |
| Moderate | 10 |
| Low | 3 |

Position multiplier is 1.0 for ingredient positions 1–5, 0.7 for 6–10, and 0.4 after 10. The result is rounded after subtracting deductions and floored at zero. Any high-severity hit caps the final score at 49. Bands are Good ≥80, Fair ≥60, Caution ≥40, otherwise Avoid. Missing ingredient tokens produce insufficient data.

## Ingredient parsing and matching

`split_ingredients` separates on commas/semicolons outside parentheses/brackets/braces, filters likely package-price/date/legal metadata, and de-duplicates normalized overlapping tokens while retaining the richer string. `normalize_token` normalizes spacing, selected spelling variants, INS/E-number forms, and percentages.

`match_ingredients` checks canonical names and aliases exactly first. If enabled and the token is long enough, RapidFuzz WRatio matching is used with the configured threshold (default 85). Match output retains matched ingredient, severity, position, match type/score, and explanation. False positives/negatives remain possible, especially for OCR errors and short ingredient names.

## Personal alerts

`check_personal_flags` normalizes user-provided allergen triggers and compares them with parsed outer and parenthetical ingredient strings and matched catalog aliases. It emits alerts for text/catalog matches; it does not prove that a product is free from a trigger when no match is returned.

## Alternatives

Candidate products must be in the same product domain and have adequate comparison data. Food candidates need a better raw score and no worse Nutri-Score grade; the ranking produces comparisons such as nutrient reductions and grade. Cosmetic candidates need a higher score and cannot be capped by a high-severity hit. The richer adapter also ranks/explains compliance, hazards, profile conflicts, and price/quantity when those values exist. Search limits and returned result count are configurable; insufficient catalog data can mean no recommendations.
