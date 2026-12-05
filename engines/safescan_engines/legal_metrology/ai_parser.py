"""OpenRouter LLM parser that structures noisy Tesseract OCR text into Legal Metrology fields."""

import base64
from dataclasses import dataclass
from io import BytesIO
import json
import logging
import re
from typing import Any, Literal, Mapping, Optional, Sequence

import httpx
from pydantic import BaseModel, Field, field_validator, model_validator

from safescan_engines.classifier import (
    detect_product_type,
    normalize_product_type,
    to_internal_category,
)

logger = logging.getLogger(__name__)

_EMPTY_SENTINELS = {"", "null", "none", "n/a", "na", "not found", "unknown", "-"}
_FSSAI_TRANSLATION = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1"})

_SYSTEM_PROMPT = """You are an Indian Legal Metrology (Packaged Commodities) label parser.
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


_SCALAR_LEGAL_FIELDS = (
    "mrp",
    "net_quantity",
    "manufacture_date",
    "expiry_date",
    "batch_number",
    "manufacturer_name",
    "manufacturer_address",
    "consumer_care_details",
    "country_of_origin",
    "fssai_license_number",
)

_VISION_SYSTEM_PROMPT = """You are SafeScan's expert Indian packaged food & cosmetic label inspector.
Inspect the product label image and extract ONLY values visibly printed on the package into strict JSON.

Return a single JSON object with these keys:
- "product_name": Product name if clearly shown, else null.
- "brand": Brand name if clearly shown, else null.
- "product_type": "food", "cosmetics", or null (use "cosmetics" for skin/hair/personal-care items or INCI ingredient lists; use "food" for edible packaged food/drinks).
- "category": "food", "cosmetics", or null.
- "mrp": Clean printed MRP (preserve "inclusive of all taxes" / "Incl. of all taxes" if visible on pack, else e.g. "MRP: ₹330.00"), ignoring unit prices like "/g" or "/ml".
- "mrp_value": Numeric MRP float if printed (e.g. 330.0), else null.
- "mrp_raw": Exact verbatim MRP string printed on the pack including tax wording if present (e.g. "MRP ₹330.00 (Incl. of all taxes)"), else null.
- "net_quantity": Net weight/volume/count (e.g. "200 g", "500 ml").
- "manufacture_date": PKD / MFD / Mfg / Packed date as printed.
- "expiry_date": EXP / Use By / Best Before date or shelf-life statement.
- "batch_number": Batch / Lot No. (never literal "NO" or "DATE").
- "manufacturer_name": Name of manufacturer, packer, marketer, or importer.
- "manufacturer_address": Full address including 6-digit Indian PIN code if visible.
- "consumer_care_details": Customer care phone / toll-free number and/or email.
- "country_of_origin": Country of origin if printed.
- "fssai_license_number": 14-digit FSSAI license number if visible.
- "cdsco_license_number": CDSCO / cosmetic manufacturing license number if visible.
- "ingredients": ONLY extract when an explicit "Ingredients:" / "Composition:" / "Contains:" list is printed on this panel; otherwise return []. NEVER classify MRP, prices (₹, Rs, /g, /kg), dates (Mfg, Exp, Best Before, PKD), batch numbers, Net Wt, FSSAI numbers, or manufacturer names as ingredients.
- "allergens": Array of allergen strings if stated (empty array if none).
- "nutrition_facts": Extract the Nutrition Facts / Nutritional Information table (per 100g/100ml or per serving if shown) mapping keys ("energy_kcal", "protein_g", "carbohydrates_g", "sugars_g", "total_fat_g", "saturated_fat_g", "sodium_mg", "salt_g", "fiber_g") to numeric values, else {}.
- "raw_ocr_text": Full plain-text transcription of all visible label text (preserving lines, including "inclusive of all taxes" if printed).

Rules:
- Never guess or invent unreadable values; use null / [] / {} when missing."""


def _clean_scalar(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    if text.casefold() in _EMPTY_SENTINELS:
        return None
    return text


class ParsedLegalMetrologyFields(BaseModel):
    mrp: Optional[str] = None
    net_quantity: Optional[str] = None
    manufacture_date: Optional[str] = None
    expiry_date: Optional[str] = None
    batch_number: Optional[str] = None
    manufacturer_name: Optional[str] = None
    manufacturer_address: Optional[str] = None
    consumer_care_details: Optional[str] = None
    country_of_origin: Optional[str] = None
    fssai_license_number: Optional[str] = None

    @field_validator(*_SCALAR_LEGAL_FIELDS, mode="before")
    @classmethod
    def _clean_optional_text(cls, value: Any) -> Optional[str]:
        return _clean_scalar(value)

    @field_validator("fssai_license_number", mode="after")
    @classmethod
    def _normalize_fssai(cls, value: Optional[str]) -> Optional[str]:
        if not value:
            return None
        digits = re.sub(r"[\s\-]+", "", value.translate(_FSSAI_TRANSLATION))
        match = re.search(r"[12]\d{13}", digits)
        return match.group(0) if match else value


class VisionLabelExtraction(ParsedLegalMetrologyFields):
    product_name: Optional[str] = None
    brand: Optional[str] = None
    category: Optional[str] = None
    product_type: Optional[Literal["food", "cosmetics"]] = None
    mrp_value: Optional[float] = None
    mrp_raw: Optional[str] = None
    cdsco_license_number: Optional[str] = None
    ingredients: list[str] = Field(default_factory=list)
    allergens: list[str] = Field(default_factory=list)
    nutrition_facts: dict[str, float] = Field(default_factory=dict)
    raw_ocr_text: Optional[str] = None

    @field_validator("product_name", "brand", "mrp_raw", "cdsco_license_number", mode="before")
    @classmethod
    def _clean_identity_fields(cls, value: Any) -> Optional[str]:
        return _clean_scalar(value)

    @field_validator("mrp_value", mode="before")
    @classmethod
    def _clean_mrp_value(cls, value: Any) -> Optional[float]:
        if isinstance(value, bool) or value is None:
            return None
        try:
            num = float(re.sub(r"[^\d.]", "", str(value))) if isinstance(value, str) else float(value)
        except (TypeError, ValueError):
            return None
        return num if num > 0 else None

    @model_validator(mode="after")
    def _backfill_mrp_and_product_type(self) -> "VisionLabelExtraction":
        if not self.mrp:
            if self.mrp_raw:
                self.mrp = self.mrp_raw
            elif self.mrp_value is not None:
                self.mrp = f"₹{self.mrp_value:.2f}"
        detected = detect_product_type(
            {
                "product_name": self.product_name,
                "brand": self.brand,
                "ingredients": self.ingredients,
                "raw_ocr_text": self.raw_ocr_text,
                "cdsco_license_number": self.cdsco_license_number,
                "fssai_license_number": self.fssai_license_number,
                "nutrition_facts": self.nutrition_facts,
                "product_type": self.product_type,
                "category": self.category,
            }
        )
        ptype = detected or self.product_type or normalize_product_type(self.category)
        self.product_type = ptype
        self.category = to_internal_category(ptype)
        if ptype == "cosmetics":
            self.nutrition_facts = {}
        return self

    @field_validator("category", "product_type", mode="before")
    @classmethod
    def _normalize_category(cls, value: Any) -> Optional[str]:
        cleaned = _clean_scalar(value)
        if not cleaned:
            return None
        return normalize_product_type(cleaned)

    @field_validator("ingredients", "allergens", mode="before")
    @classmethod
    def _clean_string_list(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            items = [part.strip() for part in value.split(",")]
        elif isinstance(value, list):
            items = [re.sub(r"\s+", " ", str(item)).strip() for item in value]
        else:
            return []
        return [item for item in items if item and item.casefold() not in _EMPTY_SENTINELS]

    @field_validator("ingredients", mode="after")
    @classmethod
    def _filter_non_ingredient_metadata(cls, value: list[str]) -> list[str]:
        from safescan_engines.health.ingredient_matcher import filter_ingredient_tokens

        return filter_ingredient_tokens(value)
    @field_validator("nutrition_facts", mode="before")
    @classmethod
    def _clean_nutrition_facts(cls, value: Any) -> dict[str, float]:
        if not isinstance(value, Mapping):
            return {}
        parsed: dict[str, float] = {}
        for key, raw_val in value.items():
            if isinstance(raw_val, bool) or raw_val is None:
                continue
            try:
                num = float(re.sub(r"[^\d.\-]", "", str(raw_val))) if isinstance(raw_val, str) else float(raw_val)
            except (TypeError, ValueError):
                continue
            if num >= 0:
                parsed[str(key).strip()] = num
        return parsed

    @field_validator("raw_ocr_text", mode="before")
    @classmethod
    def _clean_raw_ocr_text(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        lines = [line.strip() for line in str(value).splitlines() if line.strip()]
        joined = "\n".join(lines).strip()
        return None if not joined or joined.casefold() in _EMPTY_SENTINELS else joined


@dataclass
class VisionExtractionOutcome:
    extraction: Optional[VisionLabelExtraction]
    model_used: Optional[str]
    retried_fallback_model: bool = False
    error: Optional[str] = None


def _strip_markdown_fences(content: str) -> str:
    text = content.strip()
    fenced = re.match(r"^```(?:json)?\s*([\s\S]*?)\s*```$", text, re.IGNORECASE)
    if fenced:
        return fenced.group(1).strip()
    if not text.startswith("{"):
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            return text[start : end + 1].strip()
    return text


def _extract_message_text(payload: Mapping[str, Any]) -> Optional[str]:
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    message = choices[0].get("message")
    if not isinstance(message, Mapping):
        return None
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            item.get("text", "")
            for item in content
            if isinstance(item, Mapping) and isinstance(item.get("text"), str)
        ]
        joined = "".join(parts).strip()
        return joined or None
    return None


_OPENROUTER_TIMEOUT_SECONDS = 10.0


def _build_openrouter_request(
    ocr_text: str,
    existing_fields: Optional[Mapping[str, Optional[str]]] = None,
    api_key: Optional[str] = None,
    model: str = "google/gemma-4-26b-a4b-it:free",
    base_url: str = "https://openrouter.ai/api/v1",
) -> Optional[tuple[str, dict[str, str], dict[str, Any]]]:
    if not ocr_text or not ocr_text.strip():
        return None
    if not api_key or not api_key.strip():
        return None

    endpoint = f"{base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://safescan.app",
        "X-Title": "SafeScan Legal Metrology Parser",
    }
    user_payload = json.dumps(
        {
            "existing_fields": dict(existing_fields or {}),
            "ocr_text": ocr_text,
        },
        ensure_ascii=False,
    )
    body = {
        "model": model or "google/gemma-4-26b-a4b-it:free",
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "plugins": [{"id": "response-healing"}],
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_payload},
        ],
    }
    return endpoint, headers, body


def _parse_openrouter_response(data: Any) -> Optional[ParsedLegalMetrologyFields]:
    raw_content = _extract_message_text(data) if isinstance(data, Mapping) else None
    if not raw_content:
        logger.warning("OpenRouter response contained no message content.")
        return None

    cleaned_json = _strip_markdown_fences(raw_content)
    try:
        return ParsedLegalMetrologyFields.model_validate_json(cleaned_json)
    except Exception as exc:
        logger.warning("OpenRouter returned invalid Legal Metrology JSON: %s", exc)
        return None


def parse_ocr_text_with_openrouter(
    ocr_text: str,
    existing_fields: Optional[Mapping[str, Optional[str]]] = None,
    api_key: Optional[str] = None,
    model: str = "google/gemma-4-26b-a4b-it:free",
    base_url: str = "https://openrouter.ai/api/v1",
) -> Optional[ParsedLegalMetrologyFields]:
    """Structure noisy Tesseract OCR text into Legal Metrology fields via OpenRouter."""
    req = _build_openrouter_request(
        ocr_text,
        existing_fields=existing_fields,
        api_key=api_key,
        model=model,
        base_url=base_url,
    )
    if req is None:
        return None
    endpoint, headers, body = req

    try:
        with httpx.Client(timeout=_OPENROUTER_TIMEOUT_SECONDS) as client:
            response = client.post(endpoint, headers=headers, json=body)
            response.raise_for_status()
            data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("OpenRouter Legal Metrology parsing request failed: %s", exc)
        return None

    return _parse_openrouter_response(data)


async def parse_ocr_text_with_openrouter_async(
    ocr_text: str,
    existing_fields: Optional[Mapping[str, Optional[str]]] = None,
    api_key: Optional[str] = None,
    model: str = "google/gemma-4-26b-a4b-it:free",
    base_url: str = "https://openrouter.ai/api/v1",
) -> Optional[ParsedLegalMetrologyFields]:
    """Async variant of parse_ocr_text_with_openrouter using httpx.AsyncClient."""
    req = _build_openrouter_request(
        ocr_text,
        existing_fields=existing_fields,
        api_key=api_key,
        model=model,
        base_url=base_url,
    )
    if req is None:
        return None
    endpoint, headers, body = req

    try:
        async with httpx.AsyncClient(timeout=_OPENROUTER_TIMEOUT_SECONDS) as client:
            response = await client.post(endpoint, headers=headers, json=body)
            response.raise_for_status()
            data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("OpenRouter async Legal Metrology parsing failed: %s", exc)
        return None

    return _parse_openrouter_response(data)


def encode_image_for_vision(image_bytes: bytes) -> str:
    """EXIF-orient, convert to RGB, cap longest side to 1024px, and encode JPEG base64."""
    from safescan_engines.ocr.preprocess import load_pil_image

    pil_rgb = load_pil_image(image_bytes, max_side=1024, resize_threshold=1024)
    buffer = BytesIO()
    pil_rgb.save(buffer, format="JPEG", quality=85, optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def build_vision_ocr_text(extraction: VisionLabelExtraction) -> str:
    """Synthesize a unified OCR text transcript from a Vision extraction result."""
    base_text = (extraction.raw_ocr_text or "").strip()
    if base_text:
        normalized_base = re.sub(r"\s+", " ", base_text).casefold()
        if extraction.ingredients:
            joined = ", ".join(extraction.ingredients)
            if joined.casefold() not in normalized_base and "ingredient" not in normalized_base:
                return f"{base_text}\nIngredients: {joined}"
        return base_text

    lines: list[str] = []
    if extraction.ingredients:
        lines.append(f"Ingredients: {', '.join(extraction.ingredients)}")
    for prefix, value in (
        ("MRP", extraction.mrp),
        ("Net quantity", extraction.net_quantity),
        ("MFD", extraction.manufacture_date),
        ("EXP", extraction.expiry_date),
        ("Batch No", extraction.batch_number),
        ("Mfd by", extraction.manufacturer_name),
        ("Address", extraction.manufacturer_address),
        ("Consumer Care", extraction.consumer_care_details),
        ("Country of origin", extraction.country_of_origin),
        ("FSSAI Lic No", extraction.fssai_license_number),
        ("CDSCO Lic No", extraction.cdsco_license_number),
    ):
        if value:
            lines.append(f"{prefix}: {value}")
    return "\n".join(lines)


def merge_vision_extractions(
    extractions: Sequence[VisionLabelExtraction],
) -> Optional[VisionLabelExtraction]:
    """Merge multi-panel Vision extractions into one deduplicated label record."""
    items = [item for item in extractions if item is not None]
    if not items:
        return None
    if len(items) == 1:
        return items[0]

    from safescan_engines.health.ingredient_matcher import filter_ingredient_tokens

    def _pick_first(attr: str) -> Optional[str]:
        for item in items:
            val = getattr(item, attr, None)
            if isinstance(val, str) and val.strip():
                return val.strip()
        return None

    def _pick_best_mrp() -> tuple[Optional[str], Optional[float], Optional[str]]:
        mrps = [item.mrp for item in items if item.mrp]
        mrp_raws = [item.mrp_raw for item in items if item.mrp_raw]
        mrp_vals = [item.mrp_value for item in items if item.mrp_value is not None]
        tax_mrp = next((m for m in (*mrp_raws, *mrps) if "tax" in m.casefold()), None)
        best_mrp = tax_mrp or (mrps[0] if mrps else (mrp_raws[0] if mrp_raws else None))
        return best_mrp, (mrp_vals[0] if mrp_vals else None), (mrp_raws[0] if mrp_raws else best_mrp)

    def _pick_best_address() -> Optional[str]:
        addrs = [item.manufacturer_address for item in items if item.manufacturer_address]
        if not addrs:
            return None
        with_pin = [a for a in addrs if re.search(r"\b\d{6}\b", a)]
        pool = with_pin or addrs
        return max(pool, key=len)

    def _pick_best_care() -> Optional[str]:
        cares = [item.consumer_care_details for item in items if item.consumer_care_details]
        if not cares:
            return None
        return max(cares, key=len)

    def _pick_best_fssai() -> Optional[str]:
        vals = [item.fssai_license_number for item in items if item.fssai_license_number]
        valid = [v for v in vals if re.fullmatch(r"[12]\d{13}", v.strip())]
        return valid[0] if valid else (vals[0] if vals else None)

    merged_ingredients = filter_ingredient_tokens(
        [ing for item in items for ing in item.ingredients]
    )
    merged_allergens = list(
        dict.fromkeys(al for item in items for al in item.allergens if al.strip())
    )
    merged_nutrition: dict[str, float] = {}
    for item in sorted(items, key=lambda x: len(x.nutrition_facts), reverse=True):
        for k, v in item.nutrition_facts.items():
            merged_nutrition.setdefault(k, v)

    merged_raw_parts = list(
        dict.fromkeys(item.raw_ocr_text.strip() for item in items if item.raw_ocr_text and item.raw_ocr_text.strip())
    )
    best_mrp, best_mrp_val, best_mrp_raw = _pick_best_mrp()

    return VisionLabelExtraction(
        product_name=_pick_first("product_name"),
        brand=_pick_first("brand"),
        category=_pick_first("category"),
        mrp=best_mrp,
        mrp_value=best_mrp_val,
        mrp_raw=best_mrp_raw,
        net_quantity=_pick_first("net_quantity"),
        manufacture_date=_pick_first("manufacture_date"),
        expiry_date=_pick_first("expiry_date"),
        batch_number=_pick_first("batch_number"),
        manufacturer_name=_pick_first("manufacturer_name"),
        manufacturer_address=_pick_best_address(),
        consumer_care_details=_pick_best_care(),
        country_of_origin=_pick_first("country_of_origin"),
        fssai_license_number=_pick_best_fssai(),
        cdsco_license_number=_pick_first("cdsco_license_number"),
        ingredients=merged_ingredients,
        allergens=merged_allergens,
        nutrition_facts=merged_nutrition,
        raw_ocr_text="\n".join(merged_raw_parts) or None,
    )


async def _call_vision_model_async(
    *,
    endpoint: str,
    api_key: str,
    model: str,
    data_url: str,
    timeout_seconds: float,
) -> tuple[Optional[VisionLabelExtraction], bool, Optional[str]]:
    """Invoke a single OpenRouter vision model. Returns (result, retryable_error, error_reason)."""
    headers = {
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://safescan.app",
        "X-Title": "SafeScan",
    }
    body = {
        "model": model,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": _VISION_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "Extract all visible Legal Metrology declarations, "
                            "ingredients, allergens, nutrition info, product identity, "
                            "and raw transcribed label text into strict JSON."
                        ),
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": data_url},
                    },
                ],
            },
        ],
    }

    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            response = await client.post(endpoint, headers=headers, json=body)
            response.raise_for_status()
            data = response.json()
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        retryable = status == 429 or status >= 500
        return None, retryable, f"http_{status}"
    except ValueError as exc:
        return None, True, f"invalid_json:{exc}"
    except httpx.HTTPError as exc:
        return None, False, f"http_error:{type(exc).__name__}"

    raw_content = _extract_message_text(data) if isinstance(data, Mapping) else None
    if not raw_content:
        return None, True, "empty_message_content"

    cleaned_json = _strip_markdown_fences(raw_content)
    try:
        parsed = VisionLabelExtraction.model_validate_json(cleaned_json)
    except Exception as exc:
        return None, True, f"schema_validation:{exc}"

    has_signal = bool(
        build_vision_ocr_text(parsed)
        or parsed.product_name
        or parsed.brand
        or parsed.ingredients
    )
    if not has_signal:
        return None, True, "empty_extraction"
    return parsed, False, None


async def extract_label_with_openrouter_vision_async(
    image_bytes: bytes,
    *,
    api_key: Optional[str] = None,
    model: str = "google/gemma-4-26b-a4b-it:free",
    fallback_model: str = "openrouter/free",
    base_url: str = "https://openrouter.ai/api/v1",
    primary_timeout: float = 14.0,
    fallback_timeout: float = 12.0,
) -> VisionExtractionOutcome:
    """Extract label fields directly via OpenRouter Vision with retry on openrouter/free."""
    if not image_bytes:
        return VisionExtractionOutcome(extraction=None, model_used=None, error="empty_image")
    if not api_key or not api_key.strip():
        return VisionExtractionOutcome(extraction=None, model_used=None, error="missing_api_key")

    import asyncio

    try:
        data_url = await asyncio.to_thread(encode_image_for_vision, image_bytes)
    except Exception as exc:
        return VisionExtractionOutcome(
            extraction=None, model_used=None, error=f"encode_failed:{exc}"
        )

    endpoint = f"{base_url.rstrip('/')}/chat/completions"
    primary_model = (model or "google/gemma-4-26b-a4b-it:free").strip()

    parsed, retryable, error_reason = await _call_vision_model_async(
        endpoint=endpoint,
        api_key=api_key,
        model=primary_model,
        data_url=data_url,
        timeout_seconds=primary_timeout,
    )
    if parsed is not None:
        return VisionExtractionOutcome(
            extraction=parsed,
            model_used=primary_model,
            retried_fallback_model=False,
        )

    logger.warning(
        "OpenRouter Vision primary model=%s failed (%s, retryable=%s)",
        primary_model,
        error_reason,
        retryable,
    )

    alt_model = (fallback_model or "openrouter/free").strip()
    if retryable and alt_model and alt_model != primary_model:
        parsed_alt, _, alt_error = await _call_vision_model_async(
            endpoint=endpoint,
            api_key=api_key,
            model=alt_model,
            data_url=data_url,
            timeout_seconds=fallback_timeout,
        )
        if parsed_alt is not None:
            return VisionExtractionOutcome(
                extraction=parsed_alt,
                model_used=alt_model,
                retried_fallback_model=True,
            )
        logger.warning(
            "OpenRouter Vision fallback model=%s failed (%s)",
            alt_model,
            alt_error,
        )
        return VisionExtractionOutcome(
            extraction=None,
            model_used=None,
            retried_fallback_model=True,
            error=alt_error or error_reason,
        )

    return VisionExtractionOutcome(
        extraction=None,
        model_used=None,
        retried_fallback_model=False,
        error=error_reason,
    )
