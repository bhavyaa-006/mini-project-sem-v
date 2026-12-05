"""OpenRouter LLM parser that structures noisy Tesseract OCR text into Legal Metrology fields."""

import json
import logging
import re
from typing import Any, Mapping, Optional

import httpx
from pydantic import BaseModel, field_validator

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

    @field_validator("*", mode="before")
    @classmethod
    def _clean_optional_text(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        text = re.sub(r"\s+", " ", str(value)).strip()
        if text.casefold() in _EMPTY_SENTINELS:
            return None
        return text

    @field_validator("fssai_license_number", mode="after")
    @classmethod
    def _normalize_fssai(cls, value: Optional[str]) -> Optional[str]:
        if not value:
            return None
        digits = re.sub(r"[\s\-]+", "", value.translate(_FSSAI_TRANSLATION))
        match = re.search(r"[12]\d{13}", digits)
        return match.group(0) if match else value


def _strip_markdown_fences(content: str) -> str:
    text = content.strip()
    fenced = re.match(r"^```(?:json)?\s*([\s\S]*?)\s*```$", text, re.IGNORECASE)
    if fenced:
        return fenced.group(1).strip()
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
