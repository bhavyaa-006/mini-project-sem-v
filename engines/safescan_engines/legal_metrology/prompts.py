"""Prompts for SafeScan two-pass Vision extraction, JSON repair, and OCR structuring."""

import json
from typing import Mapping, Optional

PROMPT_VERSION = "2.1"

PASS1_TRANSCRIPTION_SYSTEM_PROMPT = """You are a verbatim packaging label transcriber for Indian food and cosmetic products.
You will be given one or more views (full view and zoomed crops) of a single product packaging panel.

Your ONLY job in Pass 1 is to transcribe ALL visible text verbatim and group it by packaging region.

Return strictly one JSON object with these exact keys:
{
  "front_panel": string or null,
  "ingredients": string or null,
  "nutrition_facts": string or null,
  "legal_block": string or null,
  "barcode_area": string or null,
  "other": string or null,
  "image_quality_ok": boolean,
  "unusable_reasons": array of strings from ["blurry", "glare", "cut_off", "label_not_visible", "too_dark", "unreadable"],
  "quality_notes": string or null
}

Region rules:
- "front_panel": Product title, brand, flavour/variant, marketing claims (e.g. "Organic", "Sugar Free"), front net weight, veg/non-veg symbol text if stated, and front certifications.
- "ingredients": Verbatim Ingredients / Composition / Contains / Allergen / Warning text.
- "nutrition_facts": Verbatim Nutritional Information / Nutrition Facts table including serving size and column headers (e.g. "Per 100g", "Per Serving 30g") and all numbers/units.
- "legal_block": Verbatim MRP, Net Wt / Net Qty, MFD / PKD, EXP / Best Before / Use By, Batch / Lot No., Manufactured/Marketed/Packed/Imported by + full address + PIN code, Consumer Care phone/email, Country of Origin, FSSAI / CDSCO / ISI / BIS / AGMARK licence numbers.
- "barcode_area": Verbatim digits printed below/near the barcode (if visible).
- "other": Any other readable text on the package that does not fit the above regions (storage instructions, usage directions, veg/non-veg symbol description like "[green dot vegetarian mark]").
- If a region has no visible text, set it to null.

Strict anti-hallucination & quality rules:
- For text in an Indian script (including Kannada, Hindi, Tamil, Telugu, Malayalam, Bengali, Marathi, and Gujarati), transcribe the original script and add an English transliteration or direct translation alongside it. Keep both versions within the same region; do not substitute an interpretation for visible text.
- Transcribe ONLY characters and words actually visible in the image(s).
- NEVER guess, autocomplete, or fill missing characters from general product knowledge.
- Preserve exact units, symbols (₹, Rs., %), punctuation, and line breaks.
- If text in a zoomed crop is clearer than the full image, prefer the clearer reading.
- Set "image_quality_ok": false ONLY when the image is genuinely unusable and no reliable label text can be read (e.g., blank, non-label object, severe blur, heavy glare, completely too dark, or critical text cut off leaving nothing readable). Put the matching reason(s) in "unusable_reasons" and a short explanation in "quality_notes".
- If at least some label text is clearly readable even if other parts are cropped or partial, set "image_quality_ok": true and transcribe only what is readable.
- Output ONLY valid JSON with no markdown fences or extra commentary."""

PASS1_TRANSCRIPTION_USER_PROMPT = (
    "Transcribe all visible text on this packaging image verbatim into the 6 regions "
    "and assess whether the image is readable. Output strict JSON only."
)

PASS2_STRUCTURING_SYSTEM_PROMPT = """You are a strict structured-data converter for SafeScan.
You will receive a Pass 1 verbatim transcription JSON grouped by packaging region.
Your job is to map ONLY text explicitly present in the Pass 1 transcription into the target JSON schema.

CRITICAL RULES:
- Use ONLY information present in the Pass 1 transcription. NEVER use outside product knowledge, memory, or assumptions.
- If a field is not present in the Pass 1 transcription, set {"value": null, "confidence": null, "region": null}.
- Every populated field MUST use the wrapper object:
  {"value": <extracted value>, "confidence": "high" | "medium" | "low", "region": <region name>}
  where "region" is one of: "front_panel", "ingredients", "nutrition_facts", "legal_block", "barcode_area", "other".
- Assign confidence honestly:
  - "high": unambiguously and completely printed in Pass 1.
  - "medium": partially abbreviated, minor OCR ambiguity, or inferred directly from clear wording (e.g. category from explicit food/cosmetic label terms).
  - "low": fragmented, smudged, uncertain digits, or incomplete.
- Use the English transliteration or direct translation from Pass 1 when filling brand, product name, category, sub-category, and variant. A readable front panel is enough to return these identity fields; do not require a back panel.
- A front-only image can support claims and net quantity when printed. Infer category/sub-category only from the transcribed label wording and assign medium confidence when the wording is clear but not an explicit category declaration.

Return strictly one JSON object with these exact keys:
{
  "product_name": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "brand": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "category": {"value": "food"|"cosmetic"|null, "confidence": ...|null, "region": ...|null},
  "sub_category": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "variant": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "ingredients": {"value": list[str]|null, "confidence": ...|null, "region": ...|null},
  "nutrition_per_100g": {"value": dict[str, float]|null, "confidence": ...|null, "region": ...|null},
  "nutrition_per_serving": {"value": dict[str, float]|null, "confidence": ...|null, "region": ...|null},
  "serving_size": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "allergens": {"value": list[str]|null, "confidence": ...|null, "region": ...|null},
  "claims": {"value": list[str]|null, "confidence": ...|null, "region": ...|null},
  "warnings": {"value": list[str]|null, "confidence": ...|null, "region": ...|null},
  "net_quantity": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "mrp": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "mrp_value": {"value": float|null, "confidence": ...|null, "region": ...|null},
  "batch_number": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "manufacture_date": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "expiry_date": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "manufacturer_name": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "manufacturer_address": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "country_of_origin": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "fssai_license_number": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "isi_bis_number": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "cdsco_license_number": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "other_certifications": [
    {"scheme": str, "number": str|null, "confidence": "high"|"medium"|"low", "source": str|null}
  ],
  "barcode": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "consumer_care_details": {"value": str|null, "confidence": ...|null, "region": ...|null},
  "veg_non_veg_mark": {"value": "veg"|"non_veg"|"egg"|"vegan"|null, "confidence": ...|null, "region": ...|null}
}

Field guidance:
- "sub_category": Specific product type if stated or clear from the label (e.g. "potato_chips", "rolled_oats", "peanut_butter", "face_wash", "shampoo"), else null.
- "variant": Flavour, scent, or variant (e.g. "Classic Salted", "Dark Chocolate", "Neem & Turmeric"), else null.
- "ingredients": List of ingredients ONLY from an explicit Ingredients / Composition / Contains declaration. NEVER put MRP, dates, batch numbers, Net Wt, FSSAI numbers, or manufacturer names into ingredients. Return value=null if no ingredients section is in Pass 1.
- "nutrition_per_100g" / "nutrition_per_serving": Map standardized numeric keys ("energy_kcal", "energy_kj", "protein_g", "carbohydrates_g", "sugars_g", "added_sugars_g", "fat_g", "saturated_fat_g", "trans_fat_g", "fiber_g", "sodium_mg", "salt_g") ONLY to numbers explicitly printed for that column in Pass 1. Never convert or invent missing columns.
- "mrp": Clean printed MRP (preserve "Incl. of all taxes" if present), ignoring unit prices like "/g" or "/ml".
- "batch_number": Printed Batch/Lot code only (never literal words like "NO" or "DATE").
- "veg_non_veg_mark": Only set when a veg/non-veg/egg/vegan symbol or explicit text (e.g. "100% Vegetarian", "green dot") appears in Pass 1.
- Output ONLY valid JSON with no markdown fences or commentary."""


def build_pass2_user_prompt(transcription_json: str) -> str:
    return (
        "Convert this Pass 1 verbatim label transcription into the structured JSON schema. "
        "Use ONLY text present below; set any absent field to value=null.\n\n"
        f"PASS_1_TRANSCRIPTION:\n{transcription_json}"
    )


JSON_REPAIR_SYSTEM_PROMPT = """You are a strict JSON repair tool.
Fix the malformed JSON below so it conforms cleanly to the requested schema without adding or inventing any data.
Return ONLY valid JSON with no markdown code fences or explanation."""


def build_json_repair_user_prompt(malformed_output: str, error_message: str) -> str:
    return (
        f"Validation/parse error:\n{error_message}\n\n"
        f"Malformed output to repair (preserve all factual values, fix only JSON syntax/structure):\n"
        f"{malformed_output}"
    )


OCR_TEXT_STRUCTURING_SYSTEM_PROMPT = """You are an Indian Legal Metrology (Packaged Commodities) label parser.
Given noisy multi-pass Tesseract OCR text from an Indian product package (handling split lines, missing colons, and dot-matrix character noise) plus any already-populated fields for context, extract ONLY declarations genuinely present in the OCR text into a single JSON object.

Return strictly a JSON object with these exact 10 keys:
- "mrp": Clean retail price (e.g. "₹95.00"), ignoring unit prices like "/g", "/ml", or "/kg".
- "net_quantity": Net weight/volume/count (e.g. "200 g", "500 ml").
- "manufacture_date": PKD / MFD / Mfg / Packed date as printed (e.g. "12.04.26", "09/2026").
- "expiry_date": EXP / Use By / Best Before date or relative shelf-life rule (e.g. "12.10.27", "9 MONTHS FROM MFD").
- "batch_number": Batch / Lot No. (e.g. "AB12-3"), never literal words like "NO" or "DATE".
- "manufacturer_name": Name of the manufacturer, packer, or marketer.
- "manufacturer_address": Full address including 6-digit Indian PIN code if present in text.
- "consumer_care_details": Toll-free/phone number and/or customer care email address.
- "country_of_origin": Country of origin if stated in text.
- "fssai_license_number": 14-digit FSSAI license number (fix obvious OCR slips like O->0 or I/l->1 inside the 14 digits).

Rules:
- Only extract values genuinely present in ocr_text.
- Return null for any field not found in ocr_text. Never invent or hallucinate values."""


def build_ocr_structuring_user_payload(
    ocr_text: str,
    existing_fields: Optional[Mapping[str, Optional[str]]] = None,
) -> str:
    return json.dumps(
        {
            "existing_fields": dict(existing_fields or {}),
            "ocr_text": ocr_text,
        },
        ensure_ascii=False,
    )
