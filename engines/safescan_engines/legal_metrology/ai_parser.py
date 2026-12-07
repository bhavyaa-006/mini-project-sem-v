<<<<<<< HEAD
"""Gemini multimodal extraction, caching, and OCR text structuring."""
=======
"""Single-call Gemini Vision extraction, JSON repair, caching, and OCR text structuring."""
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9

import asyncio
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import json
import logging
import re
import threading
import time
from typing import Any, Literal, Mapping, Optional, Sequence

import httpx
from pydantic import BaseModel, Field, PrivateAttr, field_validator, model_validator

from safescan_engines.classifier import (
    detect_product_type,
    normalize_product_type,
    to_internal_category,
)
from safescan_engines.extraction_schema import (
    COSMETIC_EXTRACTION_PROMPT,
    DOMAIN_CLASSIFICATION_PROMPT,
    FOOD_EXTRACTION_PROMPT,
    CosmeticExtractionSchema,
    FoodExtractionSchema,
    detect_domain_from_inputs,
    parse_domain_extraction_dict,
    schema_to_product_extraction_result,
    select_domain_prompt_and_schema,
)
from safescan_engines.llm_client import (
    DEFAULT_CLOUDFLARE_MODEL,
    DEFAULT_CLOUDFLARE_VISION_MODEL,
    DEFAULT_GEMINI_BASE_URL,
    DEFAULT_GEMINI_FALLBACK_MODEL,
    DEFAULT_GEMINI_PRIMARY_MODEL,
    DEFAULT_GROQ_BASE_URL,
    DEFAULT_GROQ_MODEL,
    GEMINI_FALLBACK_TIMEOUT_SECONDS,
    GEMINI_MAX_IMAGES_PER_REQUEST,
    GEMINI_PRIMARY_TIMEOUT_SECONDS,
    GEMINI_PROVIDER,
    GROQ_MAX_IMAGES_PER_REQUEST,
    LLMProviderTarget,
    ScanCallBudget,
    build_provider_targets,
    coalesce_json_objects,
    extract_message_text as _extract_message_text,
    post_chat_json_async,
    post_chat_json_sync,
    strip_markdown_fences as _strip_markdown_fences,
)
from safescan_engines.legal_metrology import prompts as _prompts_module
from safescan_engines.legal_metrology.prompts import (
    GEMINI_VISION_LABEL_SYSTEM_PROMPT,
    GEMINI_VISION_LABEL_USER_PROMPT,
    OCR_TEXT_STRUCTURING_SYSTEM_PROMPT,
    PASS1_TRANSCRIPTION_SYSTEM_PROMPT,
    PASS1_TRANSCRIPTION_USER_PROMPT,
    PASS2_STRUCTURING_SYSTEM_PROMPT,
    build_ocr_structuring_user_payload,
    build_pass2_user_prompt,
)
from safescan_engines.legal_metrology.validators import (
    normalize_nutrition_dict,
    validate_extraction,
)
from safescan_engines.schemas import (
    CertificationMark,
    ConfidenceLevel,
    ExtractedField,
    ExtractionConflict,
    LabelRegionTranscription,
    ProductExtractionResult,
    RetakeReason,
)

logger = logging.getLogger(__name__)

_EMPTY_SENTINELS = {"", "null", "none", "n/a", "na", "not found", "unknown", "-"}
_FSSAI_TRANSLATION = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1"})
_CONFIDENCE_RANK = {"high": 3, "medium": 2, "low": 1}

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

_RETAKE_GUIDANCE: dict[RetakeReason, str] = {
    "blurry": "Hold the phone steady, tap to focus on the label text, and retake the photo.",
    "glare": "Tilt the package slightly or move away from direct overhead glare and retake.",
    "cut_off": "Step back slightly so the entire label panel fits inside the frame without cropping.",
    "label_not_visible": "Point the camera directly at the printed ingredients or back-of-pack label.",
    "too_dark": "Move to a brighter area or turn on your flashlight and retake the photo.",
    "unreadable": "Move closer in good lighting so the small printed text is sharp and legible.",
}

<<<<<<< HEAD
_DEFAULT_TIMEOUT_SECONDS = 10.0
_DEFAULT_PRIMARY_MODEL = "gemini-2.5-flash"
_DEFAULT_FALLBACK_MODEL = "gemini-2.0-flash"
_DEFAULT_BASE_URL = DEFAULT_GROQ_BASE_URL
=======
_DEFAULT_TIMEOUT_SECONDS = GEMINI_PRIMARY_TIMEOUT_SECONDS
_DEFAULT_PRIMARY_MODEL = DEFAULT_GEMINI_PRIMARY_MODEL
_DEFAULT_FALLBACK_MODEL = DEFAULT_GEMINI_FALLBACK_MODEL
_DEFAULT_BASE_URL = DEFAULT_GEMINI_BASE_URL
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9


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
    _structured_extraction: Optional[ProductExtractionResult] = PrivateAttr(default=None)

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
    structured_extraction: Optional[ProductExtractionResult] = None
    retake_photo: Optional[dict[str, Any]] = None
    cache_hit: bool = False
    provider_used: Optional[str] = None


class VisionExtractionCache:
    """Bounded in-memory LRU+TTL cache keyed strictly by SHA-256 image hash + provider:model."""

    def __init__(self, max_size: int = 256, ttl_seconds: int = 3600) -> None:
        self._max_size = max(1, max_size)
        self._ttl_seconds = max(1, ttl_seconds)
        self._store: OrderedDict[str, tuple[float, VisionExtractionOutcome]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, cache_key: str) -> Optional[VisionExtractionOutcome]:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(cache_key)
            if entry is None:
                return None
            expires_at, outcome = entry
            if now >= expires_at:
                del self._store[cache_key]
                return None
            self._store.move_to_end(cache_key)
            return VisionExtractionOutcome(
                extraction=outcome.extraction,
                structured_extraction=outcome.structured_extraction,
                model_used=outcome.model_used,
                retried_fallback_model=outcome.retried_fallback_model,
                error=outcome.error,
                retake_photo=dict(outcome.retake_photo) if outcome.retake_photo else None,
                cache_hit=True,
                provider_used=outcome.provider_used,
            )

    def set(
        self,
        cache_key: str,
        outcome: VisionExtractionOutcome,
        *,
        ttl_seconds: Optional[int] = None,
        max_size: Optional[int] = None,
    ) -> None:
        ttl = ttl_seconds if ttl_seconds is not None else self._ttl_seconds
        limit = max_size if max_size is not None else self._max_size
        if ttl <= 0 or limit <= 0:
            return
        expires_at = time.monotonic() + ttl
        with self._lock:
            self._store[cache_key] = (expires_at, outcome)
            self._store.move_to_end(cache_key)
            while len(self._store) > limit:
                self._store.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()


_VISION_CACHE = VisionExtractionCache()


def get_vision_cache() -> VisionExtractionCache:
    return _VISION_CACHE


def compute_image_hash(image_bytes: bytes) -> str:
    return hashlib.sha256(image_bytes).hexdigest()


def build_vision_cache_key(
    image_hash: str,
    *,
    provider: str,
    model: str,
    prompt_version: Optional[str] = None,
    domain_hint: Optional[str] = None,
) -> str:
    """Namespace VisionExtractionCache keys by active provider:model, prompt version, and optional domain."""
    ver = prompt_version or _prompts_module.PROMPT_VERSION
    base = f"{image_hash}:{provider}:{model}:{ver}"
    clean_domain = normalize_product_type(domain_hint) if domain_hint else None
    return f"{base}:{clean_domain}" if clean_domain else base


def _resolve_ocr_targets(
    *,
    gemini_api_key: Optional[str] = None,
<<<<<<< HEAD
=======
    gemini_base_url: Optional[str] = None,
    gemini_primary_model: Optional[str] = None,
    gemini_fallback_model: Optional[str] = None,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    groq_api_key: Optional[str] = None,
    groq_model: Optional[str] = None,
    groq_base_url: Optional[str] = None,
    cloudflare_account_id: Optional[str] = None,
    cloudflare_api_token: Optional[str] = None,
    cloudflare_model: Optional[str] = None,
    cloudflare_vision_model: Optional[str] = None,
    cloudflare_base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    fallback_model: Optional[str] = None,
    base_url: Optional[str] = None,
    primary_timeout: float = GEMINI_PRIMARY_TIMEOUT_SECONDS,
    fallback_timeout: float = GEMINI_FALLBACK_TIMEOUT_SECONDS,
) -> list[LLMProviderTarget]:
    return build_provider_targets(
        gemini_api_key=gemini_api_key,
<<<<<<< HEAD
=======
        gemini_base_url=gemini_base_url,
        gemini_primary_model=gemini_primary_model,
        gemini_fallback_model=gemini_fallback_model,
        api_key=api_key,
        model=model,
        fallback_model=fallback_model,
        base_url=base_url,
        groq_api_key=groq_api_key,
        groq_base_url=groq_base_url,
        groq_model=groq_model,
        cloudflare_account_id=cloudflare_account_id,
        cloudflare_api_token=cloudflare_api_token,
        cloudflare_model=cloudflare_model,
        cloudflare_vision_model=cloudflare_vision_model,
        cloudflare_base_url=cloudflare_base_url,
        primary_timeout_seconds=primary_timeout,
        fallback_timeout_seconds=fallback_timeout,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    )


def _build_ocr_structuring_messages(
    ocr_text: str,
    existing_fields: Optional[Mapping[str, Optional[str]]] = None,
    *,
    domain: Optional[Literal["food", "cosmetics"]] = None,
) -> list[dict[str, Any]]:
    user_payload = build_ocr_structuring_user_payload(ocr_text, existing_fields)
    if domain in {"food", "cosmetics"}:
        system_prompt, _ = select_domain_prompt_and_schema(domain)
    else:
        system_prompt = OCR_TEXT_STRUCTURING_SYSTEM_PROMPT
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_payload},
    ]


def _schema_to_parsed_legal_fields(
    schema_obj: FoodExtractionSchema | CosmeticExtractionSchema,
    *,
    raw_ocr_text: str,
    model_used: Optional[str] = None,
) -> ParsedLegalMetrologyFields:
    structured = schema_to_product_extraction_result(
        schema_obj,
        source_prefix="ocr",
        raw_ocr_text=raw_ocr_text,
        model_used=model_used,
    )
    if isinstance(schema_obj, FoodExtractionSchema):
        comp = schema_obj.food_compliance
        parsed = ParsedLegalMetrologyFields(
            mrp=comp.mrp,
            net_quantity=comp.net_quantity,
            manufacture_date=comp.manufacture_date,
            expiry_date=comp.expiry_date,
            batch_number=comp.batch_number,
            manufacturer_name=comp.manufacturer_name,
            manufacturer_address=comp.manufacturer_address,
            consumer_care_details=comp.consumer_care,
            country_of_origin=comp.country_of_origin,
            fssai_license_number=comp.fssai_license,
        )
    else:
        comp_c = schema_obj.cosmetic_compliance
        parsed = ParsedLegalMetrologyFields(
            mrp=comp_c.mrp,
            net_quantity=comp_c.net_quantity,
            manufacture_date=comp_c.manufacture_date,
            expiry_date=comp_c.expiry_date,
            batch_number=comp_c.batch_number,
            manufacturer_name=comp_c.manufacturer_name,
            manufacturer_address=comp_c.manufacturer_address,
            consumer_care_details=comp_c.consumer_care,
            country_of_origin=comp_c.country_of_origin,
            fssai_license_number=None,
        )
    parsed._structured_extraction = structured
    return parsed


def _validate_ocr_domain_or_legacy(
    raw_obj: Any,
    *,
    domain: Literal["food", "cosmetics"],
    raw_ocr_text: str,
    model_used: Optional[str] = None,
) -> ParsedLegalMetrologyFields:
    if not isinstance(raw_obj, Mapping):
        raise ValueError("OCR structuring output must be a JSON object")
    has_domain_envelope = any(
        k in raw_obj
        for k in (
            "product_type",
            "food_compliance",
            "cosmetic_compliance",
            "nutrition_per_100g",
            "active_ingredients",
            "cdsco_license",
            "fssai_license",
            "ingredients",
        )
    )
    if has_domain_envelope:
        schema_obj = parse_domain_extraction_dict(raw_obj, domain)
        return _schema_to_parsed_legal_fields(
            schema_obj,
            raw_ocr_text=raw_ocr_text,
            model_used=model_used,
        )
    return ParsedLegalMetrologyFields.model_validate(raw_obj)


def _flipped_domain_from_parsed_ocr(
    parsed: ParsedLegalMetrologyFields,
    current_domain: Optional[Literal["food", "cosmetics"]],
) -> Optional[Literal["food", "cosmetics"]]:
    se = getattr(parsed, "_structured_extraction", None)
    if se is None:
        return None
    detected = detect_product_type(
        {
            "product_name": se.product_name.value,
            "brand": se.brand.value,
            "ingredients": se.ingredients.value or [],
            "raw_ocr_text": se.raw_ocr_text,
            "cdsco_license_number": se.cdsco_license_number.value,
            "fssai_license_number": se.fssai_license_number.value,
            "nutrition_per_100g": se.nutrition_per_100g.value or {},
        }
    )
    if detected is not None and detected != current_domain:
        return detected
    return None


def parse_ocr_text_with_llm(
    ocr_text: str,
    existing_fields: Optional[Mapping[str, Optional[str]]] = None,
    *,
    category_hint: Optional[str] = None,
    gemini_api_key: Optional[str] = None,
<<<<<<< HEAD
=======
    gemini_base_url: Optional[str] = None,
    gemini_primary_model: Optional[str] = None,
    gemini_fallback_model: Optional[str] = None,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    groq_api_key: Optional[str] = None,
    groq_model: Optional[str] = None,
    groq_base_url: Optional[str] = None,
    cloudflare_account_id: Optional[str] = None,
    cloudflare_api_token: Optional[str] = None,
    cloudflare_model: str = DEFAULT_CLOUDFLARE_MODEL,
    cloudflare_base_url: Optional[str] = None,
    primary_timeout: float = GEMINI_PRIMARY_TIMEOUT_SECONDS,
    fallback_timeout: float = GEMINI_FALLBACK_TIMEOUT_SECONDS,
    max_retries: int = 0,
    backoff_base_seconds: float = 0.0,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    fallback_model: Optional[str] = None,
    base_url: Optional[str] = None,
) -> Optional[ParsedLegalMetrologyFields]:
    """Structure noisy Tesseract OCR text using domain-specific Food/Cosmetics prompt & schema."""
    if not ocr_text or not ocr_text.strip():
        return None
    targets = _resolve_ocr_targets(
        gemini_api_key=gemini_api_key,
<<<<<<< HEAD
=======
        gemini_base_url=gemini_base_url,
        gemini_primary_model=gemini_primary_model,
        gemini_fallback_model=gemini_fallback_model,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
        groq_api_key=groq_api_key,
        groq_model=groq_model,
        groq_base_url=groq_base_url,
        cloudflare_account_id=cloudflare_account_id,
        cloudflare_api_token=cloudflare_api_token,
        cloudflare_model=cloudflare_model,
        cloudflare_base_url=cloudflare_base_url,
        api_key=api_key,
        model=model,
        fallback_model=fallback_model,
        base_url=base_url,
        primary_timeout=primary_timeout,
        fallback_timeout=fallback_timeout,
    )
    if not targets:
        return None

    domain = detect_domain_from_inputs(category_hint=category_hint, raw_text=ocr_text)
    if domain is None:
        cls_res = post_chat_json_sync(
            targets=targets,
            messages=[
                {"role": "system", "content": DOMAIN_CLASSIFICATION_PROMPT},
                {"role": "user", "content": ocr_text},
            ],
            max_retries=max_retries,
            backoff_base_seconds=backoff_base_seconds,
            http_client_cls=httpx.Client,
        )
        if isinstance(cls_res.parsed, Mapping):
            if any(k in cls_res.parsed for k in ("mrp", "net_quantity", "food_compliance", "cosmetic_compliance")):
                return _validate_ocr_domain_or_legacy(
                    cls_res.parsed,
                    domain="food",
                    raw_ocr_text=ocr_text,
                    model_used=cls_res.model_used,
                )
            domain = normalize_product_type(cls_res.parsed.get("product_type")) or "food"
        else:
            domain = "food"

    res = post_chat_json_sync(
        targets=targets,
        messages=_build_ocr_structuring_messages(ocr_text, existing_fields, domain=domain),
        max_retries=max_retries,
        backoff_base_seconds=backoff_base_seconds,
        repair_validator=lambda obj: _validate_ocr_domain_or_legacy(
            obj,
            domain=domain,
            raw_ocr_text=ocr_text,
            model_used=targets[0].model,
        ),
        http_client_cls=httpx.Client,
    )
    parsed: Optional[ParsedLegalMetrologyFields] = res.parsed
    if parsed is not None:
        flipped = _flipped_domain_from_parsed_ocr(parsed, domain)
        if flipped is not None:
            re_res = post_chat_json_sync(
                targets=targets,
                messages=_build_ocr_structuring_messages(ocr_text, existing_fields, domain=flipped),
                max_retries=max_retries,
                backoff_base_seconds=backoff_base_seconds,
                repair_validator=lambda obj: _validate_ocr_domain_or_legacy(
                    obj,
                    domain=flipped,
                    raw_ocr_text=ocr_text,
                    model_used=targets[0].model,
                ),
                http_client_cls=httpx.Client,
            )
            if re_res.parsed is not None:
                return re_res.parsed
    return parsed


async def parse_ocr_text_with_llm_async(
    ocr_text: str,
    existing_fields: Optional[Mapping[str, Optional[str]]] = None,
    *,
    category_hint: Optional[str] = None,
    gemini_api_key: Optional[str] = None,
<<<<<<< HEAD
=======
    gemini_base_url: Optional[str] = None,
    gemini_primary_model: Optional[str] = None,
    gemini_fallback_model: Optional[str] = None,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    groq_api_key: Optional[str] = None,
    groq_model: Optional[str] = None,
    groq_base_url: Optional[str] = None,
    cloudflare_account_id: Optional[str] = None,
    cloudflare_api_token: Optional[str] = None,
    cloudflare_model: str = DEFAULT_CLOUDFLARE_MODEL,
    cloudflare_base_url: Optional[str] = None,
    primary_timeout: float = GEMINI_PRIMARY_TIMEOUT_SECONDS,
    fallback_timeout: float = GEMINI_FALLBACK_TIMEOUT_SECONDS,
    max_retries: int = 0,
    backoff_base_seconds: float = 0.0,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    fallback_model: Optional[str] = None,
    base_url: Optional[str] = None,
) -> Optional[ParsedLegalMetrologyFields]:
    """Async variant of parse_ocr_text_with_llm using domain-specific Food/Cosmetics prompt & schema."""
    if not ocr_text or not ocr_text.strip():
        return None
    targets = _resolve_ocr_targets(
        gemini_api_key=gemini_api_key,
<<<<<<< HEAD
=======
        gemini_base_url=gemini_base_url,
        gemini_primary_model=gemini_primary_model,
        gemini_fallback_model=gemini_fallback_model,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
        groq_api_key=groq_api_key,
        groq_model=groq_model,
        groq_base_url=groq_base_url,
        cloudflare_account_id=cloudflare_account_id,
        cloudflare_api_token=cloudflare_api_token,
        cloudflare_model=cloudflare_model,
        cloudflare_base_url=cloudflare_base_url,
        api_key=api_key,
        model=model,
        fallback_model=fallback_model,
        base_url=base_url,
        primary_timeout=primary_timeout,
        fallback_timeout=fallback_timeout,
    )
    if not targets:
        return None

    domain = detect_domain_from_inputs(category_hint=category_hint, raw_text=ocr_text)
    if domain is None:
        cls_res = await post_chat_json_async(
            targets=targets,
            messages=[
                {"role": "system", "content": DOMAIN_CLASSIFICATION_PROMPT},
                {"role": "user", "content": ocr_text},
            ],
            max_retries=max_retries,
            backoff_base_seconds=backoff_base_seconds,
            http_client_cls=httpx.AsyncClient,
        )
        if isinstance(cls_res.parsed, Mapping):
            if any(k in cls_res.parsed for k in ("mrp", "net_quantity", "food_compliance", "cosmetic_compliance")):
                return _validate_ocr_domain_or_legacy(
                    cls_res.parsed,
                    domain="food",
                    raw_ocr_text=ocr_text,
                    model_used=cls_res.model_used,
                )
            domain = normalize_product_type(cls_res.parsed.get("product_type")) or "food"
        else:
            domain = "food"

    res = await post_chat_json_async(
        targets=targets,
        messages=_build_ocr_structuring_messages(ocr_text, existing_fields, domain=domain),
        max_retries=max_retries,
        backoff_base_seconds=backoff_base_seconds,
        repair_validator=lambda obj: _validate_ocr_domain_or_legacy(
            obj,
            domain=domain,
            raw_ocr_text=ocr_text,
            model_used=targets[0].model,
        ),
        http_client_cls=httpx.AsyncClient,
    )
    parsed: Optional[ParsedLegalMetrologyFields] = res.parsed
    if parsed is not None:
        flipped = _flipped_domain_from_parsed_ocr(parsed, domain)
        if flipped is not None:
            re_res = await post_chat_json_async(
                targets=targets,
                messages=_build_ocr_structuring_messages(ocr_text, existing_fields, domain=flipped),
                max_retries=max_retries,
                backoff_base_seconds=backoff_base_seconds,
                repair_validator=lambda obj: _validate_ocr_domain_or_legacy(
                    obj,
                    domain=flipped,
                    raw_ocr_text=ocr_text,
                    model_used=targets[0].model,
                ),
                http_client_cls=httpx.AsyncClient,
            )
            if re_res.parsed is not None:
                return re_res.parsed
    return parsed


def parse_ocr_text_with_openrouter(
    ocr_text: str,
    existing_fields: Optional[Mapping[str, Optional[str]]] = None,
    api_key: Optional[str] = None,
    model: str = _DEFAULT_PRIMARY_MODEL,
    base_url: str = _DEFAULT_BASE_URL,
    **kwargs: Any,
) -> Optional[ParsedLegalMetrologyFields]:
    """Backwards-compatible alias for parse_ocr_text_with_llm."""
    return parse_ocr_text_with_llm(
        ocr_text,
        existing_fields=existing_fields,
        api_key=api_key,
        model=model,
        base_url=base_url,
        **kwargs,
    )


async def parse_ocr_text_with_openrouter_async(
    ocr_text: str,
    existing_fields: Optional[Mapping[str, Optional[str]]] = None,
    api_key: Optional[str] = None,
    model: str = _DEFAULT_PRIMARY_MODEL,
    base_url: str = _DEFAULT_BASE_URL,
    **kwargs: Any,
) -> Optional[ParsedLegalMetrologyFields]:
    """Backwards-compatible alias for parse_ocr_text_with_llm_async."""
    return await parse_ocr_text_with_llm_async(
        ocr_text,
        existing_fields=existing_fields,
        api_key=api_key,
        model=model,
        base_url=base_url,
        **kwargs,
    )


def encode_image_for_vision(image_bytes: bytes) -> str:
    """EXIF-orient, resize to max width 1400px, compress at JPEG quality 85, and base64 encode."""
    from safescan_engines.ocr.preprocess import prepare_gemini_vision_image

    return prepare_gemini_vision_image(image_bytes, max_width=1400, jpeg_quality=85)


def _transcription_to_ocr_text(transcription: Optional[LabelRegionTranscription]) -> str:
    if transcription is None:
        return ""
    parts: list[str] = []
    for region_name in (
        "front_panel",
        "ingredients",
        "nutrition_facts",
        "legal_block",
        "barcode_area",
        "other",
    ):
        val = getattr(transcription, region_name, None)
        if isinstance(val, str) and val.strip():
            parts.append(val.strip())
    return "\n".join(parts).strip()


def product_extraction_to_vision_extraction(
    extraction: ProductExtractionResult,
) -> VisionLabelExtraction:
    """Bridge ProductExtractionResult to legacy VisionLabelExtraction for downstream callers."""
    category_val = extraction.category.value
    product_type: Optional[Literal["food", "cosmetics"]] = None
    if category_val == "cosmetic":
        product_type = "cosmetics"
    elif category_val == "food":
        product_type = "food"

    nutrition: dict[str, float] = {}
    if extraction.nutrition_per_100g.value:
        nutrition = dict(extraction.nutrition_per_100g.value)
    elif extraction.nutrition_per_serving.value:
        nutrition = dict(extraction.nutrition_per_serving.value)

    return VisionLabelExtraction(
        product_name=extraction.product_name.value,
        brand=extraction.brand.value,
        category=category_val,
        product_type=product_type,
        mrp=extraction.mrp.value,
        mrp_value=extraction.mrp_value.value,
        mrp_raw=extraction.mrp.value,
        net_quantity=extraction.net_quantity.value,
        manufacture_date=extraction.manufacture_date.value,
        expiry_date=extraction.expiry_date.value,
        batch_number=extraction.batch_number.value,
        manufacturer_name=extraction.manufacturer_name.value,
        manufacturer_address=extraction.manufacturer_address.value,
        consumer_care_details=extraction.consumer_care_details.value,
        country_of_origin=extraction.country_of_origin.value,
        fssai_license_number=extraction.fssai_license_number.value,
        cdsco_license_number=extraction.cdsco_license_number.value,
        ingredients=list(extraction.ingredients.value or []),
        allergens=list(extraction.allergens.value or []),
        nutrition_facts=nutrition,
        raw_ocr_text=extraction.raw_ocr_text,
    )


def build_vision_ocr_text(
    extraction: VisionLabelExtraction | ProductExtractionResult,
) -> str:
    """Synthesize a unified OCR text transcript from a Vision extraction result."""
    if isinstance(extraction, ProductExtractionResult):
        extraction = product_extraction_to_vision_extraction(extraction)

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


def _normalize_conflict_value(field_name: str, val: Any) -> str:
    text = re.sub(r"\s+", " ", str(val)).strip().casefold()
    if field_name == "mrp":
        m = re.search(r"(\d+(?:\.\d{1,2})?)", text)
        return m.group(1) if m else text
    return text


def _field_clarity_score(field_name: str, field: ExtractedField[Any]) -> tuple[int, int, int, int]:
    conf = _CONFIDENCE_RANK.get(field.confidence or "", 0)
    no_note = 1 if not field.validation_note else 0
    bonus = 0
    val_str = str(field.value or "")
    if field_name == "manufacturer_address" and re.search(r"\b\d{6}\b", val_str):
        bonus += 10
    if field_name == "mrp" and "tax" in val_str.casefold():
        bonus += 5
    if field_name == "fssai_license_number" and re.fullmatch(r"[12]\d{13}", val_str.strip()):
        bonus += 10
    return (conf, no_note, bonus, len(val_str))


def merge_product_extractions(
    extractions: Sequence[ProductExtractionResult],
) -> Optional[ProductExtractionResult]:
    """Merge multi-panel ProductExtractionResult objects, preferring clearest reading and flagging conflicts."""
    items = [item for item in extractions if item is not None]
    if not items:
        return None
    if len(items) == 1:
        return items[0]

    scalar_fields = (
        "product_name",
        "brand",
        "category",
        "sub_category",
        "variant",
        "serving_size",
        "servings_per_pack",
        "skin_or_hair_type",
        "spf_or_pa_rating",
        "net_quantity",
        "mrp",
        "mrp_value",
        "unit_sale_price",
        "batch_number",
        "manufacture_date",
        "expiry_date",
        "pao_months",
        "shelf_life",
        "manufacturer_name",
        "importer_name",
        "manufacturer_address",
        "country_of_origin",
        "storage_instructions",
        "directions_for_use",
        "fssai_license_number",
        "isi_bis_number",
        "cdsco_license_number",
        "barcode",
        "consumer_care_details",
        "veg_non_veg_mark",
    )

    updates: dict[str, Any] = {}
    conflicts: list[ExtractionConflict] = [
        conflict for item in items for conflict in item.conflicts
    ]
    field_sources: dict[str, str] = {}

    for field_name in scalar_fields:
        candidates: list[ExtractedField[Any]] = [
            getattr(item, field_name)
            for item in items
            if getattr(item, field_name).value is not None
        ]
        if not candidates:
            updates[field_name] = ExtractedField()
            continue

        best = max(candidates, key=lambda c: _field_clarity_score(field_name, c))
        updates[field_name] = best
        if best.source:
            field_sources[field_name] = best.source

        # Flag genuine conflicts between panels.
        unique_norm: dict[str, tuple[str, str]] = {}
        for cand in candidates:
            norm = _normalize_conflict_value(field_name, cand.value)
            if norm and norm not in unique_norm:
                unique_norm[norm] = (str(cand.value), cand.source or "unknown_panel")
        if len(unique_norm) > 1:
            conflicts.append(
                ExtractionConflict(
                    field=field_name,
                    values=[v for v, _ in unique_norm.values()],
                    sources=[s for _, s in unique_norm.values()],
                    chosen_value=str(best.value),
                    chosen_source=best.source,
                    reason="Multiple panels reported differing values; selected clearest reading.",
                )
            )

    # Merge list fields cleanly.
    for list_field in (
        "ingredients",
        "active_ingredients",
        "fragrance_and_allergens",
        "allergens",
        "claims",
        "warnings",
    ):
        cand_fields: list[ExtractedField[list[str]]] = [
            getattr(item, list_field)
            for item in items
            if getattr(item, list_field).value
        ]
        if not cand_fields:
            updates[list_field] = ExtractedField()
            continue
        merged_vals: list[str] = []
        seen: set[str] = set()
        best_meta = max(
            cand_fields,
            key=lambda c: (_CONFIDENCE_RANK.get(c.confidence or "", 0), len(c.value or [])),
        )
        for cf in cand_fields:
            for val in cf.value or []:
                norm = val.strip().casefold()
                if norm and norm not in seen:
                    seen.add(norm)
                    merged_vals.append(val.strip())
        if list_field == "ingredients":
            from safescan_engines.health.ingredient_matcher import filter_ingredient_tokens

            merged_vals = filter_ingredient_tokens(merged_vals)
        updates[list_field] = ExtractedField(
            value=merged_vals or None,
            confidence=best_meta.confidence if merged_vals else None,
            source=", ".join(dict.fromkeys(cf.source for cf in cand_fields if cf.source)) or None,
            image_index=best_meta.image_index,
            region=best_meta.region,
        )
        if updates[list_field].source:
            field_sources[list_field] = updates[list_field].source

    # Merge nutrition dicts.
    for nutr_field in ("nutrition_per_100g", "nutrition_per_serving"):
        cand_fields_n: list[ExtractedField[dict[str, float]]] = [
            getattr(item, nutr_field)
            for item in items
            if getattr(item, nutr_field).value
        ]
        if not cand_fields_n:
            updates[nutr_field] = ExtractedField()
            continue
        merged_dict: dict[str, float] = {}
        ordered = sorted(
            cand_fields_n,
            key=lambda c: (_CONFIDENCE_RANK.get(c.confidence or "", 0), len(c.value or {})),
            reverse=True,
        )
        for cf in ordered:
            for k, v in (cf.value or {}).items():
                merged_dict.setdefault(k, v)
        best_n = ordered[0]
        updates[nutr_field] = ExtractedField(
            value=merged_dict or None,
            confidence=best_n.confidence if merged_dict else None,
            source=", ".join(dict.fromkeys(cf.source for cf in cand_fields_n if cf.source)) or None,
            image_index=best_n.image_index,
            region=best_n.region,
        )
        if updates[nutr_field].source:
            field_sources[nutr_field] = updates[nutr_field].source

    # Merge certification marks.
    certs: list[CertificationMark] = []
    seen_certs: set[tuple[str, Optional[str]]] = set()
    for item in items:
        for mark in item.other_certifications:
            key = (mark.scheme.upper(), mark.number)
            if key not in seen_certs:
                seen_certs.add(key)
                certs.append(mark)
    updates["other_certifications"] = certs

    merged_raw_parts = list(
        dict.fromkeys(item.raw_ocr_text.strip() for item in items if item.raw_ocr_text and item.raw_ocr_text.strip())
    )
    updates["raw_ocr_text"] = "\n".join(merged_raw_parts) or None
    raw_ing_parts = list(
        dict.fromkeys(
            item.ingredients_raw.strip()
            for item in items
            if item.ingredients_raw and item.ingredients_raw.strip()
        )
    )
    updates["ingredients_raw"] = ", ".join(raw_ing_parts) or None
    updates["extraction_notes"] = list(
        dict.fromkeys(note.strip() for item in items for note in item.extraction_notes if note and note.strip())
    )
    updates["score_assumptions"] = list(
        dict.fromkeys(note.strip() for item in items for note in item.score_assumptions if note and note.strip())
    )
    merged_food_comp: dict[str, Any] = {}
    for item in items:
        if item.food_compliance:
            for k, v in item.food_compliance.items():
                if v is not None and k not in merged_food_comp:
                    merged_food_comp[k] = v
    merged_cos_comp: dict[str, Any] = {}
    for item in items:
        if item.cosmetic_compliance:
            for k, v in item.cosmetic_compliance.items():
                if v not in (None, []) and k not in merged_cos_comp:
                    merged_cos_comp[k] = v
    updates["food_compliance"] = merged_food_comp or None
    updates["cosmetic_compliance"] = merged_cos_comp or None
    updates["conflicts"] = conflicts
    updates["field_sources"] = field_sources
    updates["image_hashes"] = list(dict.fromkeys(h for item in items for h in item.image_hashes))
    updates["model_used"] = "+".join(dict.fromkeys(item.model_used for item in items if item.model_used)) or None
    updates["raw_transcription"] = next(
        (item.raw_transcription for item in items if item.raw_transcription is not None),
        None,
    )
    merged = validate_extraction(ProductExtractionResult(**updates))
    if merged.category.value == "cosmetic":
        merged = merged.model_copy(
            update={
                "nutrition_per_100g": ExtractedField(),
                "nutrition_per_serving": ExtractedField(),
                "serving_size": ExtractedField(),
                "servings_per_pack": ExtractedField(),
                "fssai_license_number": ExtractedField(),
                "veg_non_veg_mark": ExtractedField(),
                "food_compliance": None,
            }
        )
    elif merged.category.value == "food":
        merged = merged.model_copy(
            update={
                "cdsco_license_number": ExtractedField(),
                "cosmetic_compliance": None,
            }
        )
    return merged


def _coerce_extracted_field(
    raw_val: Any,
    *,
    expected_kind: Literal["str", "float", "list", "dict"],
    panel_index: int,
    default_region: Optional[str] = None,
) -> ExtractedField[Any]:
    """Normalize LLM field output (either {value, confidence, region} or bare scalar) safely."""
    if raw_val is None:
        return ExtractedField()

    confidence: Optional[ConfidenceLevel] = None
    region: Optional[str] = default_region
    val = raw_val

    if isinstance(raw_val, Mapping) and (
        "value" in raw_val or "confidence" in raw_val or "region" in raw_val
    ) and expected_kind != "dict":
        val = raw_val.get("value")
        raw_conf = str(raw_val.get("confidence") or "").strip().casefold()
        if raw_conf in {"high", "medium", "low"}:
            confidence = raw_conf  # type: ignore[assignment]
        raw_reg = _clean_scalar(raw_val.get("region"))
        if raw_reg:
            region = raw_reg
    elif isinstance(raw_val, Mapping) and expected_kind == "dict" and (
        "value" in raw_val and (raw_val.get("value") is None or isinstance(raw_val.get("value"), Mapping))
    ):
        val = raw_val.get("value")
        raw_conf = str(raw_val.get("confidence") or "").strip().casefold()
        if raw_conf in {"high", "medium", "low"}:
            confidence = raw_conf  # type: ignore[assignment]
        raw_reg = _clean_scalar(raw_val.get("region"))
        if raw_reg:
            region = raw_reg

    if val is None:
        return ExtractedField()

    parsed_val: Any = None
    if expected_kind == "str":
        parsed_val = _clean_scalar(val)
    elif expected_kind == "float":
        if not isinstance(val, bool):
            try:
                num = float(re.sub(r"[^\d.\-]", "", str(val))) if isinstance(val, str) else float(val)
                if num > 0:
                    parsed_val = num
            except (TypeError, ValueError):
                parsed_val = None
    elif expected_kind == "list":
        if isinstance(val, str):
            items = [p.strip() for p in val.split(",")]
        elif isinstance(val, list):
            items = [re.sub(r"\s+", " ", str(i)).strip() for i in val]
        else:
            items = []
        cleaned_list = [i for i in items if i and i.casefold() not in _EMPTY_SENTINELS]
        parsed_val = cleaned_list or None
    elif expected_kind == "dict":
        if isinstance(val, Mapping):
            parsed_dict = normalize_nutrition_dict(val)
            parsed_val = parsed_dict or None

    if parsed_val is None:
        return ExtractedField()

    source = f"panel_{panel_index}:{region}" if region else f"panel_{panel_index}"
    return ExtractedField(
        value=parsed_val,
        confidence=confidence or "medium",
        source=source,
        image_index=panel_index,
        region=region,
    )


def _parse_pass2_dict(
    raw_dict: Mapping[str, Any],
    *,
    panel_index: int,
    transcription: LabelRegionTranscription,
    image_hash: str,
    model_used: str,
) -> ProductExtractionResult:
    str_fields = {
        "product_name": "front_panel",
        "brand": "front_panel",
        "sub_category": "front_panel",
        "variant": "front_panel",
        "serving_size": "nutrition_facts",
        "net_quantity": "legal_block",
        "mrp": "legal_block",
        "batch_number": "legal_block",
        "manufacture_date": "legal_block",
        "expiry_date": "legal_block",
        "manufacturer_name": "legal_block",
        "manufacturer_address": "legal_block",
        "country_of_origin": "legal_block",
        "fssai_license_number": "legal_block",
        "isi_bis_number": "legal_block",
        "cdsco_license_number": "legal_block",
        "barcode": "barcode_area",
        "consumer_care_details": "legal_block",
    }

    kwargs: dict[str, Any] = {}
    for fname, default_reg in str_fields.items():
        kwargs[fname] = _coerce_extracted_field(
            raw_dict.get(fname),
            expected_kind="str",
            panel_index=panel_index,
            default_region=default_reg,
        )

    kwargs["mrp_value"] = _coerce_extracted_field(
        raw_dict.get("mrp_value"),
        expected_kind="float",
        panel_index=panel_index,
        default_region="legal_block",
    )
    for lfield, default_reg in (
        ("ingredients", "ingredients"),
        ("active_ingredients", "ingredients"),
        ("fragrance_and_allergens", "ingredients"),
        ("allergens", "ingredients"),
        ("claims", "front_panel"),
        ("warnings", "ingredients"),
    ):
        kwargs[lfield] = _coerce_extracted_field(
            raw_dict.get(lfield),
            expected_kind="list",
            panel_index=panel_index,
            default_region=default_reg,
        )

    kwargs["nutrition_per_100g"] = _coerce_extracted_field(
        raw_dict.get("nutrition_per_100g"),
        expected_kind="dict",
        panel_index=panel_index,
        default_region="nutrition_facts",
    )
    kwargs["nutrition_per_serving"] = _coerce_extracted_field(
        raw_dict.get("nutrition_per_serving"),
        expected_kind="dict",
        panel_index=panel_index,
        default_region="nutrition_facts",
    )
    for lfield, default_reg in (
        ("skin_or_hair_type", "front_panel"),
        ("spf_or_pa_rating", "front_panel"),
        ("pao_months", "legal_block"),
        ("directions_for_use", "other"),
    ):
        kwargs[lfield] = _coerce_extracted_field(
            raw_dict.get(lfield),
            expected_kind="str",
            panel_index=panel_index,
            default_region=default_reg,
        )

    # Category normalization
    cat_field = _coerce_extracted_field(
        raw_dict.get("category"),
        expected_kind="str",
        panel_index=panel_index,
        default_region="front_panel",
    )
    if cat_field.value is not None:
        norm_cat = to_internal_category(normalize_product_type(cat_field.value))
        if norm_cat:
            cat_field = cat_field.model_copy(update={"value": norm_cat})
        else:
            cat_field = ExtractedField()
    kwargs["category"] = cat_field

    # Veg / non-veg mark normalization
    veg_field = _coerce_extracted_field(
        raw_dict.get("veg_non_veg_mark"),
        expected_kind="str",
        panel_index=panel_index,
        default_region="front_panel",
    )
    if veg_field.value is not None:
        vlow = veg_field.value.strip().casefold().replace("-", "_").replace(" ", "_")
        if vlow in {"veg", "vegetarian", "green_dot"}:
            veg_field = veg_field.model_copy(update={"value": "veg"})
        elif vlow in {"non_veg", "nonveg", "non_vegetarian"}:
            veg_field = veg_field.model_copy(update={"value": "non_veg"})
        elif vlow in {"egg", "contains_egg"}:
            veg_field = veg_field.model_copy(update={"value": "egg"})
        elif vlow == "vegan":
            veg_field = veg_field.model_copy(update={"value": "vegan"})
        else:
            veg_field = ExtractedField()
    kwargs["veg_non_veg_mark"] = veg_field

    # Other certifications
    certs: list[CertificationMark] = []
    raw_certs = raw_dict.get("other_certifications")
    if isinstance(raw_certs, list):
        for item in raw_certs:
            if not isinstance(item, Mapping):
                continue
            scheme = _clean_scalar(item.get("scheme"))
            if not scheme:
                continue
            conf_raw = str(item.get("confidence") or "medium").strip().casefold()
            conf: ConfidenceLevel = conf_raw if conf_raw in {"high", "medium", "low"} else "medium"  # type: ignore[assignment]
            certs.append(
                CertificationMark(
                    scheme=scheme,
                    number=_clean_scalar(item.get("number")),
                    confidence=conf,
                    source=_clean_scalar(item.get("source")) or f"panel_{panel_index}:legal_block",
                )
            )
    kwargs["other_certifications"] = certs

    kwargs["raw_transcription"] = transcription
    kwargs["raw_ocr_text"] = _transcription_to_ocr_text(transcription) or None
    kwargs["image_hashes"] = [image_hash]
    kwargs["model_used"] = model_used

    field_sources: dict[str, str] = {}
    for k, v in kwargs.items():
        if isinstance(v, ExtractedField) and v.value is not None and v.source:
            field_sources[k] = v.source
    kwargs["field_sources"] = field_sources

    return validate_extraction(ProductExtractionResult(**kwargs))


_DIRECT_VISION_SYSTEM_PROMPT = """You extract product and compliance data directly from an uploaded package label.
Read only text and marks visible in the image. Never infer missing declarations from product knowledge.
Return one JSON object using the exact keys and field wrappers in the schema below. Every extracted field uses
{"value": value-or-null, "confidence": "high"|"medium"|"low"|null, "region": region-or-null}.
Set image_quality_ok=false and unusable_reasons only if the image is genuinely unreadable or is not a label.
Use category "food" or "cosmetic". Ingredients must be the full visible ordered declaration; do not include
license numbers, MRP, dates, or manufacturer text as ingredients. Read nutrition values per 100g/100ml when
that table is printed. Capture MRP, net quantity, manufacturing/expiry dates, manufacturer and address, and
14-digit FSSAI or any CDSCO license number only when visible.

Return these keys:
product_name, brand, category, sub_category, variant, ingredients, active_ingredients,
fragrance_and_allergens, skin_or_hair_type, spf_or_pa_rating, pao_months, directions_for_use,
nutrition_per_100g, nutrition_per_serving, serving_size, allergens, claims, warnings, net_quantity,
mrp, mrp_value, batch_number, manufacture_date, expiry_date, manufacturer_name, manufacturer_address,
importer_name, country_of_origin, fssai_license_number, cdsco_license_number, consumer_care_details,
barcode, veg_non_veg_mark, raw_ocr_text, image_quality_ok, unusable_reasons, quality_notes.
Use null for unknown scalar/object fields and [] for unknown list fields. Cosmetics must not contain food-only
nutrition, FSSAI, or vegetarian declarations. Return strict JSON only."""


async def _run_single_multimodal_target_async(
    *,
    targets: Sequence[LLMProviderTarget],
    image_urls: list[str],
    image_hash: str,
    panel_index: int,
    domain_hint: Optional[str] = None,
    budget: Optional[ScanCallBudget] = None,
) -> tuple[
    Optional[ProductExtractionResult],
    bool,
    Optional[str],
    Optional[dict[str, Any]],
    Optional[str],
    Optional[str],
    bool,
]:
    """Extract and validate one panel in one structured multimodal Gemini request."""
    content: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": f"Extract the visible label fields. Category hint: {domain_hint or 'unknown'}.",
        }
    ]
    content.extend({"type": "image_url", "image_url": {"url": url}} for url in image_urls[:1])
    messages = [
        {"role": "system", "content": _DIRECT_VISION_SYSTEM_PROMPT},
        {"role": "user", "content": content},
    ]
    transcription_by_model: list[LabelRegionTranscription] = []

    def _validate_direct_output(raw_obj: Any) -> ProductExtractionResult:
        if not isinstance(raw_obj, Mapping):
            raise ValueError("Vision output must be a JSON object")
        category = raw_obj.get("category")
        if isinstance(category, Mapping):
            category = category.get("value")
        domain = normalize_product_type(
            category or raw_obj.get("product_type") or domain_hint
        ) or "food"
        if domain not in {"food", "cosmetics"}:
            domain = "food"
        unusable = raw_obj.get("unusable_reasons")
        transcription = LabelRegionTranscription(
            front_panel=" ".join(
                str(raw_obj.get(k) or "")
                for k in ("brand", "product_name", "sub_category", "variant")
                if raw_obj.get(k)
            ) or None,
            ingredients=", ".join(str(item) for item in raw_obj.get("ingredients", []) if item)
            if isinstance(raw_obj.get("ingredients"), list)
            else str(raw_obj.get("ingredients") or "") or None,
            nutrition_facts=json.dumps(raw_obj.get("nutrition_per_100g") or {}),
            legal_block=" ".join(
                str(raw_obj.get(k) or "")
                for k in (
                    "mrp",
                    "net_quantity",
                    "manufacture_date",
                    "expiry_date",
                    "manufacturer_name",
                    "manufacturer_address",
                    "fssai_license_number",
                    "cdsco_license_number",
                )
                if raw_obj.get(k)
            ) or None,
            barcode_area=str(raw_obj.get("barcode") or "") or None,
            other=str(raw_obj.get("raw_ocr_text") or "") or None,
            detected_product_type=domain,
            image_quality_ok=raw_obj.get("image_quality_ok") is not False,
            unusable_reasons=unusable if isinstance(unusable, list) else [],
            quality_notes=raw_obj.get("quality_notes"),
        )
        transcription_by_model.append(transcription)
        return _parse_domain_or_legacy_pass2(
            raw_obj,
            domain=domain,
            panel_index=panel_index,
            transcription=transcription,
            image_hash=image_hash,
            model_used=targets[0].model,
        )

    response = await post_chat_json_async(
        targets=targets,
        messages=messages,
        max_retries=0,
        backoff_base_seconds=0.0,
        repair_validator=_validate_direct_output,
        budget=budget,
        http_client_cls=httpx.AsyncClient,
    )
    if response.parsed is None:
        return (
            None,
            response.retryable,
            response.error,
            None,
            response.provider_used,
            response.model_used,
            response.used_fallback,
        )
    structured: ProductExtractionResult = response.parsed
    if _is_low_confidence_extraction(structured):
        return (
            None,
            True,
            "empty_extraction",
            None,
            response.provider_used,
            response.model_used,
            response.used_fallback,
        )
    if response.model_used and structured.model_used != response.model_used:
        structured = structured.model_copy(update={"model_used": response.model_used})
    transcription = transcription_by_model[-1] if transcription_by_model else None
    if transcription is not None and not transcription.image_quality_ok:
        return (
            None,
            False,
            "retake_photo",
            _build_retake_payload(transcription),
            response.provider_used,
            response.model_used,
            response.used_fallback,
        )
    return (
        structured,
        False,
        None,
        None,
        response.provider_used,
        response.model_used,
        response.used_fallback,
    )


def _build_retake_payload(transcription: LabelRegionTranscription) -> dict[str, Any]:
    reasons = list(transcription.unusable_reasons or ["unreadable"])
    primary: RetakeReason = reasons[0]
    guidance = " ".join(
        dict.fromkeys(_RETAKE_GUIDANCE.get(r, _RETAKE_GUIDANCE["unreadable"]) for r in reasons)
    )
    detail = transcription.quality_notes or _RETAKE_GUIDANCE.get(primary, _RETAKE_GUIDANCE["unreadable"])
    return {
        "reason": primary,
        "reasons": reasons,
        "guidance": guidance,
        "detail": detail,
    }


def _is_low_confidence_extraction(extraction: ProductExtractionResult) -> bool:
    """Return True when extraction found nothing or only low-confidence critical fields."""
    key_fields = (
        extraction.product_name,
        extraction.brand,
        extraction.ingredients,
        extraction.mrp,
        extraction.net_quantity,
        extraction.manufacturer_name,
        extraction.fssai_license_number,
        extraction.expiry_date,
        extraction.manufacture_date,
    )
    populated = [f for f in key_fields if f.value is not None]
    if not populated:
        return True
    return all(f.confidence == "low" for f in populated)


def _is_legacy_wrapped_pass2_dict(raw_obj: Mapping[str, Any]) -> bool:
    for key in ("product_name", "brand", "mrp", "net_quantity", "ingredients", "category"):
        val = raw_obj.get(key)
        if isinstance(val, Mapping) and ("value" in val or "confidence" in val or "region" in val):
            return True
    return False


def _parse_domain_or_legacy_pass2(
    raw_obj: Any,
    *,
    domain: Literal["food", "cosmetics"],
    panel_index: int,
    transcription: LabelRegionTranscription,
    image_hash: str,
    model_used: str,
) -> ProductExtractionResult:
    if not isinstance(raw_obj, Mapping):
        raise ValueError("Pass 2 output must be a JSON object")
    if _is_legacy_wrapped_pass2_dict(raw_obj):
        result = _parse_pass2_dict(
            raw_obj,
            panel_index=panel_index,
            transcription=transcription,
            image_hash=image_hash,
            model_used=model_used,
        )
        # Keep strict food vs cosmetic field isolation.
        if result.category.value == "cosmetic":
            result = result.model_copy(
                update={
                    "nutrition_per_100g": ExtractedField(),
                    "nutrition_per_serving": ExtractedField(),
                    "fssai_license_number": ExtractedField(),
                    "veg_non_veg_mark": ExtractedField(),
                    "food_compliance": None,
                }
            )
        return result

    schema_obj = parse_domain_extraction_dict(raw_obj, domain)
    return schema_to_product_extraction_result(
        schema_obj,
        panel_index=panel_index,
        transcription=transcription,
        raw_ocr_text=_transcription_to_ocr_text(transcription) or None,
        image_hashes=[image_hash],
        model_used=model_used,
    )


def _has_any_populated_extraction_field(extraction: ProductExtractionResult) -> bool:
    for name in (
        "product_name",
        "brand",
        "ingredients",
        "nutrition_per_100g",
        "nutrition_per_serving",
        "mrp",
        "net_quantity",
        "manufacture_date",
        "expiry_date",
        "batch_number",
        "manufacturer_name",
        "manufacturer_address",
        "consumer_care_details",
        "fssai_license_number",
        "cdsco_license_number",
        "barcode",
        "active_ingredients",
    ):
        ef = getattr(extraction, name, None)
        if ef is not None and ef.value not in (None, [], {}):
            return True
    return bool(extraction.raw_ocr_text and extraction.raw_ocr_text.strip())


def _parse_single_call_vision_payload(
    raw_obj: Any,
    *,
    panel_index: int,
    image_hashes: Sequence[str],
    model_used: str,
    domain_hint: Optional[str] = None,
) -> tuple[Literal["ok", "retake", "empty"], Optional[ProductExtractionResult], Optional[dict[str, Any]]]:
    """Validate single-call multimodal Gemini Vision JSON into ProductExtractionResult or retake payload."""
    if not isinstance(raw_obj, Mapping):
        raise ValueError("Vision output must be a JSON object")

    if raw_obj.get("image_quality_ok") is False:
        transcription = LabelRegionTranscription.model_validate(raw_obj)
        return "retake", None, _build_retake_payload(transcription)

    raw_ocr_text = _clean_scalar(raw_obj.get("raw_ocr_text"))
    image_hash = image_hashes[0] if image_hashes else ""

    if _is_legacy_wrapped_pass2_dict(raw_obj):
        transcription = LabelRegionTranscription(image_quality_ok=True)
        structured = _parse_pass2_dict(
            raw_obj,
            panel_index=panel_index,
            transcription=transcription,
            image_hash=image_hash,
            model_used=model_used,
        )
        if raw_ocr_text:
            structured = structured.model_copy(update={"raw_ocr_text": raw_ocr_text})
        if len(image_hashes) > 1:
            structured = structured.model_copy(update={"image_hashes": list(image_hashes)})
        if not _has_any_populated_extraction_field(structured):
            return "empty", None, None
        return "ok", structured, None

    raw_copy = dict(raw_obj)
    if not raw_copy.get("match_confidence"):
        raw_copy["match_confidence"] = "high"

    detected_domain = detect_product_type(
        {
            "product_name": raw_copy.get("product_name"),
            "brand": raw_copy.get("brand"),
            "category": raw_copy.get("category") or raw_copy.get("sub_category"),
            "product_type": raw_copy.get("product_type"),
            "ingredients": raw_copy.get("ingredients"),
            "raw_ocr_text": raw_ocr_text,
            "cdsco_license_number": raw_copy.get("cdsco_license_number") or raw_copy.get("cdsco_license"),
            "fssai_license_number": raw_copy.get("fssai_license_number") or raw_copy.get("fssai_license"),
            "nutrition_per_100g": raw_copy.get("nutrition_per_100g"),
        }
    )
    resolved_domain: Literal["food", "cosmetics"] = (
        detected_domain
        or normalize_product_type(
            str(raw_copy.get("product_type") or raw_copy.get("category") or domain_hint or "")
        )
        or "food"
    )

    schema_obj = parse_domain_extraction_dict(raw_copy, resolved_domain)
    structured = schema_to_product_extraction_result(
        schema_obj,
        panel_index=panel_index,
        raw_ocr_text=raw_ocr_text,
        image_hashes=list(image_hashes),
        model_used=model_used,
    )

    # Carry over extra optional fields not directly on FoodExtractionSchema/CosmeticExtractionSchema.
    extra_updates: dict[str, Any] = {}
    variant_ef = _coerce_extracted_field(
        raw_copy.get("variant"),
        expected_kind="str",
        panel_index=panel_index,
        default_region="front_panel",
    )
    if variant_ef.value is not None:
        extra_updates["variant"] = variant_ef
    claims_ef = _coerce_extracted_field(
        raw_copy.get("claims"),
        expected_kind="list",
        panel_index=panel_index,
        default_region="front_panel",
    )
    if claims_ef.value is not None:
        extra_updates["claims"] = claims_ef
    warnings_ef = _coerce_extracted_field(
        raw_copy.get("warnings"),
        expected_kind="list",
        panel_index=panel_index,
        default_region="other",
    )
    if warnings_ef.value is not None and not structured.warnings.value:
        extra_updates["warnings"] = warnings_ef
    if resolved_domain == "food" and raw_copy.get("nutrition_per_serving"):
        serv_ef = _coerce_extracted_field(
            raw_copy.get("nutrition_per_serving"),
            expected_kind="dict",
            panel_index=panel_index,
            default_region="nutrition_facts",
        )
        if serv_ef.value is not None:
            extra_updates["nutrition_per_serving"] = serv_ef
    sub_cat_val = _clean_scalar(raw_copy.get("sub_category"))
    if sub_cat_val:
        extra_updates["sub_category"] = ExtractedField(
            value=sub_cat_val,
            confidence="medium",
            source=f"panel_{panel_index}:front_panel",
            image_index=panel_index,
            region="front_panel",
        )
    if extra_updates:
        structured = validate_extraction(structured.model_copy(update=extra_updates))

    if not _has_any_populated_extraction_field(structured):
        if raw_copy.get("unusable_reasons"):
            transcription = LabelRegionTranscription.model_validate(raw_copy)
            return "retake", None, _build_retake_payload(transcription)
        return "empty", None, None

    return "ok", structured, None


async def _run_single_call_vision_async(
    *,
    targets: Sequence[LLMProviderTarget],
    image_urls: list[str],
    image_hashes: Sequence[str],
    panel_index: int,
    max_retries: int,
    backoff_base_seconds: float,
    domain_hint: Optional[str] = None,
    budget: Optional[ScanCallBudget] = None,
) -> tuple[
    Optional[ProductExtractionResult],
    bool,
    Optional[str],
    Optional[dict[str, Any]],
    Optional[str],
    Optional[str],
    bool,
]:
    """Run single-call multimodal Gemini Vision extraction with fast failover."""
    user_content: list[dict[str, Any]] = [
        {"type": "text", "text": GEMINI_VISION_LABEL_USER_PROMPT}
    ]
    for url in image_urls:
        user_content.append({"type": "image_url", "image_url": {"url": url}})

    vision_messages = [
        {"role": "system", "content": GEMINI_VISION_LABEL_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

    res = await post_chat_json_async(
        targets=targets,
        messages=vision_messages,
        max_retries=max_retries,
        backoff_base_seconds=backoff_base_seconds,
        repair_validator=lambda obj: _parse_single_call_vision_payload(
            obj,
            panel_index=panel_index,
            image_hashes=image_hashes,
            model_used=targets[0].model,
            domain_hint=domain_hint,
        ),
        budget=budget,
        http_client_cls=httpx.AsyncClient,
    )

    if res.parsed is None:
        return (
            None,
            res.retryable,
            res.error,
            None,
            res.provider_used,
            res.model_used,
            res.used_fallback,
        )

    status_kind, structured, retake_payload = res.parsed
    if status_kind == "retake":
        logger.info("[SCAN] step=vision_single_call image_quality_ok=false")
        return (
            None,
            False,
            "retake_photo",
            retake_payload,
            res.provider_used,
            res.model_used,
            res.used_fallback,
        )
    if status_kind == "empty" or structured is None:
        return (
            None,
            True,
            "empty_extraction",
            None,
            res.provider_used,
            res.model_used,
            res.used_fallback,
        )

    if res.model_used and structured.model_used != res.model_used:
        structured = structured.model_copy(update={"model_used": res.model_used})

    populated_fields = [
        name
        for name in structured.model_fields
        if isinstance(getattr(structured, name), ExtractedField)
        and getattr(structured, name).value is not None
    ]
    logger.info(
        "[SCAN] step=vision_single_call model=%s fallback=%s non_null_fields=%s",
        res.model_used,
        res.used_fallback,
        ",".join(populated_fields) if populated_fields else "none",
    )

<<<<<<< HEAD
    used_fb = p1_res.used_fallback or p2_res.used_fallback
=======
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    return (
        structured,
        False,
        None,
        None,
        res.provider_used,
        res.model_used,
        res.used_fallback,
    )


async def extract_label_with_vision_async(
    image_bytes: bytes,
    *,
    gemini_api_key: Optional[str] = None,
<<<<<<< HEAD
=======
    gemini_base_url: Optional[str] = None,
    gemini_primary_model: Optional[str] = None,
    gemini_fallback_model: Optional[str] = None,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    groq_api_key: Optional[str] = None,
    groq_model: Optional[str] = None,
    groq_base_url: Optional[str] = None,
    cloudflare_account_id: Optional[str] = None,
    cloudflare_api_token: Optional[str] = None,
    cloudflare_model: str = DEFAULT_CLOUDFLARE_MODEL,
    cloudflare_vision_model: str = DEFAULT_CLOUDFLARE_VISION_MODEL,
    cloudflare_base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    fallback_model: Optional[str] = None,
    base_url: Optional[str] = None,
    primary_timeout: float = GEMINI_PRIMARY_TIMEOUT_SECONDS,
    fallback_timeout: float = GEMINI_FALLBACK_TIMEOUT_SECONDS,
    max_retries: int = 0,
    backoff_base_seconds: float = 0.0,
    require_provider_params: bool = False,
    panel_index: int = 0,
    domain_hint: Optional[str] = None,
    use_cache: bool = True,
    cache_ttl_seconds: int = 3600,
    cache_max_size: int = 256,
    budget: Optional[ScanCallBudget] = None,
) -> VisionExtractionOutcome:
<<<<<<< HEAD
    """Extract label fields through Gemini Vision with a model failover and provider-namespaced cache."""
=======
    """Single-call multimodal Vision extraction via Gemini 2.5 Flash -> Gemini 2.0 Flash."""
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    del require_provider_params
    if not image_bytes:
        return VisionExtractionOutcome(extraction=None, model_used=None, error="empty_image")

    targets = _resolve_ocr_targets(
        gemini_api_key=gemini_api_key,
<<<<<<< HEAD
=======
        gemini_base_url=gemini_base_url,
        gemini_primary_model=gemini_primary_model,
        gemini_fallback_model=gemini_fallback_model,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
        groq_api_key=groq_api_key,
        groq_model=groq_model,
        groq_base_url=groq_base_url,
        cloudflare_account_id=cloudflare_account_id,
        cloudflare_api_token=cloudflare_api_token,
        cloudflare_model=cloudflare_model,
        cloudflare_vision_model=cloudflare_vision_model,
        cloudflare_base_url=cloudflare_base_url,
        api_key=api_key,
        model=model,
        fallback_model=fallback_model,
        base_url=base_url,
        primary_timeout=primary_timeout,
        fallback_timeout=fallback_timeout,
    )
    if not targets:
        return VisionExtractionOutcome(extraction=None, model_used=None, error="missing_api_key")

    primary_target = targets[0]
    image_hash = compute_image_hash(image_bytes)
    lookup_key = build_vision_cache_key(
        image_hash,
        provider=primary_target.provider,
        model=primary_target.model,
        domain_hint=domain_hint,
    )

    if use_cache:
        cached = _VISION_CACHE.get(lookup_key)
        if cached is not None:
            return cached

    try:
<<<<<<< HEAD
        image_urls = await asyncio.to_thread(
            prepare_vision_images, image_bytes, tile_threshold=10**9
        )
=======
        image_url = await asyncio.to_thread(encode_image_for_vision, image_bytes)
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    except Exception as exc:
        return VisionExtractionOutcome(
            extraction=None, model_used=None, error=f"encode_failed:{exc}"
        )

    (
        structured,
        retryable,
        error_reason,
        retake_payload,
        provider_used,
        model_used,
        used_fallback,
<<<<<<< HEAD
    ) = await _run_single_multimodal_target_async(
=======
    ) = await _run_single_call_vision_async(
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
        targets=targets,
        image_urls=[image_url],
        image_hashes=[image_hash],
        panel_index=panel_index,
        domain_hint=domain_hint,
        budget=budget,
    )

    if retake_payload is not None:
        return VisionExtractionOutcome(
            extraction=None,
            structured_extraction=None,
            model_used=model_used or primary_target.model,
            retried_fallback_model=used_fallback,
            error="retake_photo",
            retake_photo=retake_payload,
            provider_used=provider_used or primary_target.provider,
        )

    if structured is not None:
        eff_provider = provider_used or primary_target.provider
        eff_model = model_used or primary_target.model
        outcome = VisionExtractionOutcome(
            extraction=product_extraction_to_vision_extraction(structured),
            structured_extraction=structured,
            model_used=eff_model,
            retried_fallback_model=used_fallback,
            provider_used=eff_provider,
        )
        if use_cache:
            store_key = build_vision_cache_key(
                image_hash,
                provider=eff_provider,
                model=eff_model,
                domain_hint=domain_hint,
            )
            _VISION_CACHE.set(
                store_key,
                outcome,
                ttl_seconds=cache_ttl_seconds,
                max_size=cache_max_size,
            )
        return outcome

    return VisionExtractionOutcome(
        extraction=None,
        model_used=None,
        retried_fallback_model=used_fallback or (len(targets) > 1 and retryable),
        error=error_reason,
        provider_used=None,
    )


async def extract_panels_with_vision_async(
    panels: Sequence[bytes],
    *,
    gemini_api_key: Optional[str] = None,
<<<<<<< HEAD
=======
    gemini_base_url: Optional[str] = None,
    gemini_primary_model: Optional[str] = None,
    gemini_fallback_model: Optional[str] = None,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    groq_api_key: Optional[str] = None,
    groq_model: Optional[str] = None,
    groq_base_url: Optional[str] = None,
    cloudflare_account_id: Optional[str] = None,
    cloudflare_api_token: Optional[str] = None,
    cloudflare_model: str = DEFAULT_CLOUDFLARE_MODEL,
    cloudflare_vision_model: str = DEFAULT_CLOUDFLARE_VISION_MODEL,
    cloudflare_base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    fallback_model: Optional[str] = None,
    base_url: Optional[str] = None,
    primary_timeout: float = GEMINI_PRIMARY_TIMEOUT_SECONDS,
    fallback_timeout: float = GEMINI_FALLBACK_TIMEOUT_SECONDS,
    max_retries: int = 0,
    backoff_base_seconds: float = 0.0,
    domain_hint: Optional[str] = None,
    use_cache: bool = True,
    cache_ttl_seconds: int = 3600,
    cache_max_size: int = 256,
    budget: Optional[ScanCallBudget] = None,
) -> VisionExtractionOutcome:
<<<<<<< HEAD
    """Extract each packaging panel with one multimodal request and coalesce the results."""
=======
    """Extract 1-4 packaging panels in a single multimodal Gemini Vision call."""
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    valid_panels = [b for b in panels if b]
    if not valid_panels:
        return VisionExtractionOutcome(extraction=None, model_used=None, error="empty_image")

    if len(valid_panels) == 1:
        return await extract_label_with_vision_async(
            valid_panels[0],
            gemini_api_key=gemini_api_key,
<<<<<<< HEAD
=======
            gemini_base_url=gemini_base_url,
            gemini_primary_model=gemini_primary_model,
            gemini_fallback_model=gemini_fallback_model,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
            groq_api_key=groq_api_key,
            groq_model=groq_model,
            groq_base_url=groq_base_url,
            cloudflare_account_id=cloudflare_account_id,
            cloudflare_api_token=cloudflare_api_token,
            cloudflare_model=cloudflare_model,
            cloudflare_vision_model=cloudflare_vision_model,
            cloudflare_base_url=cloudflare_base_url,
            api_key=api_key,
            model=model,
            fallback_model=fallback_model,
            base_url=base_url,
            primary_timeout=primary_timeout,
            fallback_timeout=fallback_timeout,
            max_retries=max_retries,
            backoff_base_seconds=backoff_base_seconds,
            panel_index=0,
            domain_hint=domain_hint,
            use_cache=use_cache,
            cache_ttl_seconds=cache_ttl_seconds,
            cache_max_size=cache_max_size,
            budget=budget,
        )

    targets = _resolve_ocr_targets(
        gemini_api_key=gemini_api_key,
<<<<<<< HEAD
=======
        gemini_base_url=gemini_base_url,
        gemini_primary_model=gemini_primary_model,
        gemini_fallback_model=gemini_fallback_model,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
        groq_api_key=groq_api_key,
        groq_model=groq_model,
        groq_base_url=groq_base_url,
        cloudflare_account_id=cloudflare_account_id,
        cloudflare_api_token=cloudflare_api_token,
        cloudflare_model=cloudflare_model,
        cloudflare_vision_model=cloudflare_vision_model,
        cloudflare_base_url=cloudflare_base_url,
        api_key=api_key,
        model=model,
        fallback_model=fallback_model,
        base_url=base_url,
        primary_timeout=primary_timeout,
        fallback_timeout=fallback_timeout,
    )
    if not targets:
        return VisionExtractionOutcome(extraction=None, model_used=None, error="missing_api_key")

    primary_target = targets[0]
    panel_hashes = [compute_image_hash(b) for b in valid_panels]
    combined_hash = hashlib.sha256("|".join(panel_hashes).encode("ascii")).hexdigest()
    lookup_key = build_vision_cache_key(
        combined_hash,
        provider=primary_target.provider,
        model=primary_target.model,
        domain_hint=domain_hint,
    )
    if use_cache:
        cached = _VISION_CACHE.get(lookup_key)
        if cached is not None:
            return cached

    try:
        encoded_urls = [
            await asyncio.to_thread(encode_image_for_vision, raw_bytes)
            for raw_bytes in valid_panels
        ]
    except Exception as exc:
        return VisionExtractionOutcome(
            extraction=None, model_used=None, error=f"encode_failed:{exc}"
        )

<<<<<<< HEAD
    panel_batches = [
        [(idx, panel_hashes[idx], encoded_urls[idx])]
        for idx in range(len(valid_panels))
    ]

    structured_results: list[ProductExtractionResult] = []
    retake_payloads: list[dict[str, Any]] = []
    providers_used: list[str] = []
    models_used: list[str] = []
    used_fallback_any = False
    last_error: Optional[str] = None

    for batch in panel_batches:
        batch_urls = [item[2] for item in batch]
        batch_panel_idx = batch[0][0]
        batch_hash = batch[0][1]
        (
            b_struct,
            _,
            b_err,
            b_retake,
            b_prov,
            b_model,
            b_fb,
        ) = await _run_single_multimodal_target_async(
            targets=targets,
            image_urls=batch_urls,
            image_hash=batch_hash,
            panel_index=batch_panel_idx,
            domain_hint=domain_hint,
            budget=budget,
        )
        if b_fb:
            used_fallback_any = True
        if b_prov:
            providers_used.append(b_prov)
        if b_model:
            models_used.append(b_model)
        if b_retake is not None:
            b_retake["panel_index"] = batch_panel_idx
            retake_payloads.append(b_retake)
        elif b_struct is not None:
            structured_results.append(
                b_struct.model_copy(
                    update={"image_hashes": [item[1] for item in batch]}
                )
            )
        else:
            last_error = b_err

    if not structured_results and retake_payloads:
=======
    (
        structured,
        retryable,
        error_reason,
        retake_payload,
        provider_used,
        model_used,
        used_fallback,
    ) = await _run_single_call_vision_async(
        targets=targets,
        image_urls=encoded_urls,
        image_hashes=panel_hashes,
        panel_index=0,
        max_retries=max_retries,
        backoff_base_seconds=backoff_base_seconds,
        domain_hint=domain_hint,
        budget=budget,
    )

    if retake_payload is not None:
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
        return VisionExtractionOutcome(
            extraction=None,
            structured_extraction=None,
            model_used=model_used or primary_target.model,
            retried_fallback_model=used_fallback,
            error="retake_photo",
            retake_photo=retake_payload,
            provider_used=provider_used or primary_target.provider,
        )

    if structured is None:
        return VisionExtractionOutcome(
            extraction=None,
            model_used=None,
            retried_fallback_model=used_fallback or (len(targets) > 1 and retryable),
            error=error_reason or "empty_extraction",
            provider_used=None,
        )

<<<<<<< HEAD
    eff_provider = providers_used[0] if providers_used else primary_target.provider
    eff_model = "+".join(dict.fromkeys(models_used)) or primary_target.model
=======
    eff_provider = provider_used or primary_target.provider
    eff_model = model_used or primary_target.model
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    outcome = VisionExtractionOutcome(
        extraction=product_extraction_to_vision_extraction(structured),
        structured_extraction=structured,
        model_used=eff_model,
<<<<<<< HEAD
        retried_fallback_model=used_fallback_any,
=======
        retried_fallback_model=used_fallback,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
        provider_used=eff_provider,
    )
    if use_cache:
        store_key = build_vision_cache_key(
            combined_hash,
            provider=eff_provider,
            model=eff_model,
            domain_hint=domain_hint,
        )
        _VISION_CACHE.set(
            store_key,
            outcome,
            ttl_seconds=cache_ttl_seconds,
            max_size=cache_max_size,
        )
    return outcome


async def extract_label_with_openrouter_vision_async(
    image_bytes: bytes,
    *,
    api_key: Optional[str] = None,
    model: str = _DEFAULT_PRIMARY_MODEL,
    fallback_model: Optional[str] = None,
    base_url: str = _DEFAULT_BASE_URL,
    primary_timeout: float = GEMINI_PRIMARY_TIMEOUT_SECONDS,
    fallback_timeout: float = GEMINI_FALLBACK_TIMEOUT_SECONDS,
    max_retries: int = 0,
    backoff_base_seconds: float = 0.0,
    require_provider_params: bool = False,
    panel_index: int = 0,
    domain_hint: Optional[str] = None,
    use_cache: bool = True,
    cache_ttl_seconds: int = 3600,
    cache_max_size: int = 256,
    budget: Optional[ScanCallBudget] = None,
    **kwargs: Any,
) -> VisionExtractionOutcome:
    """Backwards-compatible alias for extract_label_with_vision_async."""
    return await extract_label_with_vision_async(
        image_bytes,
        api_key=api_key,
        model=model,
        fallback_model=fallback_model,
        base_url=base_url,
        primary_timeout=primary_timeout,
        fallback_timeout=fallback_timeout,
        max_retries=max_retries,
        backoff_base_seconds=backoff_base_seconds,
        require_provider_params=require_provider_params,
        panel_index=panel_index,
        domain_hint=domain_hint,
        use_cache=use_cache,
        cache_ttl_seconds=cache_ttl_seconds,
        cache_max_size=cache_max_size,
        budget=budget,
        **kwargs,
    )
