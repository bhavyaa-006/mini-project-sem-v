<<<<<<< HEAD
"""Shared Gemini OpenAI-compatible JSON LLM and Vision client."""
=======
"""Shared Google Gemini OpenAI-compatible LLM & Vision client with fast model failover."""
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9

import asyncio
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
import json
import logging
import re
import threading
import time
from typing import Any, Optional

import httpx

from safescan_engines.http_pool import borrow_async_client
logger = logging.getLogger(__name__)

GEMINI_PROVIDER = "gemini"
<<<<<<< HEAD
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GEMINI_PRIMARY_MODEL = "gemini-2.5-flash"
GEMINI_FALLBACK_MODEL = "gemini-2.0-flash"
GEMINI_PRIMARY_TIMEOUT_SECONDS = 12.0
GEMINI_FALLBACK_TIMEOUT_SECONDS = 10.0
DEFAULT_MAX_TOKENS = 900

GEMINI_MAX_IMAGES_PER_REQUEST = 1
# Deprecated import aliases retained for internal callers migrating from the old router.
GROQ_PROVIDER = "groq"
CLOUDFLARE_PROVIDER = "cloudflare"
DEFAULT_GROQ_BASE_URL = GEMINI_BASE_URL
DEFAULT_GROQ_MODEL = GEMINI_PRIMARY_MODEL
DEFAULT_CLOUDFLARE_MODEL = GEMINI_FALLBACK_MODEL
DEFAULT_CLOUDFLARE_VISION_MODEL = GEMINI_FALLBACK_MODEL
GROQ_MAX_IMAGES_PER_REQUEST = GEMINI_MAX_IMAGES_PER_REQUEST
=======
DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
DEFAULT_GEMINI_PRIMARY_MODEL = "gemini-2.5-flash"
DEFAULT_GEMINI_FALLBACK_MODEL = "gemini-2.0-flash"
GEMINI_PRIMARY_TIMEOUT_SECONDS = 12.0
GEMINI_FALLBACK_TIMEOUT_SECONDS = 10.0
GEMINI_MAX_IMAGES_PER_REQUEST = 4

# Legacy constants retained as optional aliases for backwards compatibility.
GROQ_PROVIDER = "groq"
CLOUDFLARE_PROVIDER = "cloudflare"
DEFAULT_GROQ_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_GROQ_MODEL = "qwen/qwen3.8-27b"
DEFAULT_CLOUDFLARE_MODEL = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
DEFAULT_CLOUDFLARE_VISION_MODEL = "@cf/meta/llama-3.2-11b-vision-instruct"
CLOUDFLARE_STRICT_TIMEOUT_SECONDS = 10.0
DEFAULT_MAX_TOKENS = 1800

GROQ_MAX_IMAGES_PER_REQUEST = GEMINI_MAX_IMAGES_PER_REQUEST
CLOUDFLARE_MAX_IMAGES_PER_REQUEST = 1
GROQ_MAX_PAYLOAD_BYTES = 20 * 1024 * 1024

>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
_EMPTY_SENTINELS = {"", "null", "none", "n/a", "na", "not found", "unknown", "-"}
_CONFIDENCE_RANK = {"high": 3, "medium": 2, "low": 1, "none": 0}
_CONCAT_TEXT_KEYS = {
    "front_panel",
    "ingredients",
    "nutrition_facts",
    "legal_block",
    "barcode_area",
    "other",
    "raw_ocr_text",
    "quality_notes",
}


class ScanCallBudget:
    """Thread-safe per-scan LLM call cap counter (counts calls only, no data)."""

    def __init__(self, max_calls: Optional[int] = None) -> None:
        self.max_calls = max_calls
        self.calls_used = 0
        self._lock = threading.Lock()

    def try_consume(self) -> bool:
        with self._lock:
            if self.max_calls is not None and self.calls_used >= self.max_calls:
                return False
            self.calls_used += 1
            return True

    @property
    def exhausted(self) -> bool:
        with self._lock:
            return self.max_calls is not None and self.calls_used >= self.max_calls


@dataclass(frozen=True)
class LLMProviderTarget:
    """Resolved endpoint, credentials, and model parameters for one OpenAI-compatible provider."""

    provider: str
    base_url: str
    api_key: str
    model: str
    timeout_seconds: float = 18.0
    reasoning_effort: Optional[str] = None
    max_images_per_request: Optional[int] = None
    vision_model: Optional[str] = None
    max_tokens: Optional[int] = DEFAULT_MAX_TOKENS

    @property
    def endpoint(self) -> str:
        return f"{self.base_url.rstrip('/')}/chat/completions"

    @property
    def namespace(self) -> str:
        return f"{self.provider}:{self.model}"


@dataclass
class LLMCallResult:
    """Result envelope returned by the shared provider router."""

    parsed: Optional[Any]
    provider_used: Optional[str] = None
    model_used: Optional[str] = None
    used_fallback: bool = False
    retryable: bool = False
    error: Optional[str] = None


def build_provider_targets(
    *,
    gemini_api_key: Optional[str] = None,
<<<<<<< HEAD
    max_tokens: Optional[int] = DEFAULT_MAX_TOKENS,
) -> list[LLMProviderTarget]:
    """Build the fixed Gemini primary/fallback sequence when a Google API key is configured."""
    clean_key = (gemini_api_key or "").strip()
    if not clean_key:
        return []
    return [
        LLMProviderTarget(
            provider=GEMINI_PROVIDER,
            base_url=GEMINI_BASE_URL,
            api_key=clean_key,
            model=GEMINI_PRIMARY_MODEL,
            timeout_seconds=GEMINI_PRIMARY_TIMEOUT_SECONDS,
            max_images_per_request=GEMINI_MAX_IMAGES_PER_REQUEST,
            max_tokens=max_tokens,
        ),
        LLMProviderTarget(
            provider=GEMINI_PROVIDER,
            base_url=GEMINI_BASE_URL,
            api_key=clean_key,
            model=GEMINI_FALLBACK_MODEL,
            timeout_seconds=GEMINI_FALLBACK_TIMEOUT_SECONDS,
            max_images_per_request=GEMINI_MAX_IMAGES_PER_REQUEST,
            max_tokens=max_tokens,
        ),
    ]


def derive_cloudflare_ai_base_url(_account_id: Optional[str]) -> Optional[str]:
    """Deprecated compatibility helper; no Cloudflare endpoint is used."""
    return None
=======
    gemini_base_url: Optional[str] = None,
    gemini_primary_model: Optional[str] = None,
    gemini_fallback_model: Optional[str] = None,
    primary_timeout_seconds: float = GEMINI_PRIMARY_TIMEOUT_SECONDS,
    fallback_timeout_seconds: float = GEMINI_FALLBACK_TIMEOUT_SECONDS,
    max_tokens: Optional[int] = DEFAULT_MAX_TOKENS,
    # Optional legacy parameters retained for signature compatibility
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    fallback_model: Optional[str] = None,
    base_url: Optional[str] = None,
    groq_api_key: Optional[str] = None,
    groq_base_url: Optional[str] = None,
    groq_model: Optional[str] = None,
    cloudflare_account_id: Optional[str] = None,
    cloudflare_api_token: Optional[str] = None,
    cloudflare_model: Optional[str] = None,
    cloudflare_vision_model: Optional[str] = None,
    cloudflare_base_url: Optional[str] = None,
) -> list[LLMProviderTarget]:
    """Build ordered Gemini targets: primary gemini-2.5-flash (12s) -> fallback gemini-2.0-flash (10s)."""
    del (
        groq_api_key,
        groq_base_url,
        groq_model,
        cloudflare_account_id,
        cloudflare_api_token,
        cloudflare_model,
        cloudflare_vision_model,
        cloudflare_base_url,
    )
    clean_gemini_key = (gemini_api_key if gemini_api_key is not None else api_key or "").strip()
    if not clean_gemini_key:
        return []

    clean_base = (
        (gemini_base_url or base_url or DEFAULT_GEMINI_BASE_URL).strip()
        or DEFAULT_GEMINI_BASE_URL
    )
    clean_primary = (
        (gemini_primary_model or model or DEFAULT_GEMINI_PRIMARY_MODEL).strip()
        or DEFAULT_GEMINI_PRIMARY_MODEL
    )
    if gemini_fallback_model is not None:
        clean_fallback = gemini_fallback_model.strip()
    elif fallback_model is not None:
        clean_fallback = fallback_model.strip()
    else:
        clean_fallback = DEFAULT_GEMINI_FALLBACK_MODEL

    targets: list[LLMProviderTarget] = [
        LLMProviderTarget(
            provider=GEMINI_PROVIDER,
            base_url=clean_base,
            api_key=clean_gemini_key,
            model=clean_primary,
            timeout_seconds=max(0.1, float(primary_timeout_seconds)),
            reasoning_effort=None,
            max_images_per_request=GEMINI_MAX_IMAGES_PER_REQUEST,
            max_tokens=max_tokens,
        )
    ]

    if clean_fallback and clean_fallback != clean_primary:
        targets.append(
            LLMProviderTarget(
                provider=GEMINI_PROVIDER,
                base_url=clean_base,
                api_key=clean_gemini_key,
                model=clean_fallback,
                timeout_seconds=max(0.1, float(fallback_timeout_seconds)),
                reasoning_effort=None,
                max_images_per_request=GEMINI_MAX_IMAGES_PER_REQUEST,
                max_tokens=max_tokens,
            )
        )

    return targets
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9


def strip_markdown_fences(content: str) -> str:
    """Defensively strip <think> blocks, markdown code fences, and surrounding prose from JSON."""
    text = content.strip()
    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()
    fenced = re.match(r"^```(?:json)?\s*([\s\S]*?)\s*```$", text, re.IGNORECASE)
    if fenced:
        return fenced.group(1).strip()
    if not text.startswith("{"):
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            return text[start : end + 1].strip()
    return text


def extract_message_text(payload: Mapping[str, Any]) -> Optional[str]:
    """Extract assistant text content from an OpenAI-compatible chat completion response."""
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


def build_chat_completion_body(
    target: LLMProviderTarget,
    messages: list[dict[str, Any]],
    *,
    temperature: float = 0.0,
) -> dict[str, Any]:
    """Construct an OpenAI-compatible /chat/completions request body for the target provider."""
    body: dict[str, Any] = {
        "model": target.model,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
        "messages": messages,
    }
    if target.max_tokens is not None:
        body["max_tokens"] = target.max_tokens
    if target.reasoning_effort is not None:
        body["reasoning_effort"] = target.reasoning_effort
    return body


def count_message_images(messages: Sequence[Mapping[str, Any]]) -> int:
    """Count total image_url content items across chat messages."""
    total = 0
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, Mapping) and part.get("type") == "image_url":
                    total += 1
    return total


def split_messages_by_image_limit(
    messages: list[dict[str, Any]],
    max_images: int = GEMINI_MAX_IMAGES_PER_REQUEST,
) -> list[list[dict[str, Any]]]:
    """Chunk multi-image user messages so no single request exceeds max_images."""
    if max_images <= 0 or count_message_images(messages) <= max_images:
        return [messages]

    system_msgs: list[dict[str, Any]] = []
    text_parts: list[dict[str, Any]] = []
    image_parts: list[dict[str, Any]] = []

    for msg in messages:
        role = msg.get("role")
        content = msg.get("content")
        if role == "system":
            system_msgs.append(dict(msg))
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, Mapping) and part.get("type") == "image_url":
                    image_parts.append(dict(part))
                elif isinstance(part, Mapping):
                    text_parts.append(dict(part))
        elif isinstance(content, str):
            text_parts.append({"type": "text", "text": content})

    chunks: list[list[dict[str, Any]]] = []
    for idx in range(0, len(image_parts), max_images):
        batch_images = image_parts[idx : idx + max_images]
        user_content = [*text_parts, *batch_images]
        chunks.append([*system_msgs, {"role": "user", "content": user_content}])
    return chunks


def _is_empty_json_value(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, str):
        return val.strip().casefold() in _EMPTY_SENTINELS
    if isinstance(val, (list, dict)):
        return len(val) == 0
    return False


def _is_wrapped_field(obj: Any) -> bool:
    return isinstance(obj, Mapping) and (
        "value" in obj or "confidence" in obj or "region" in obj
    )


def _merge_list_values(existing: list[Any], incoming: list[Any]) -> list[Any]:
    out = list(existing)
    seen_str = {
        str(item).strip().casefold()
        for item in existing
        if isinstance(item, str) and item.strip()
    }
    seen_json = {
        json.dumps(item, sort_keys=True, ensure_ascii=False)
        for item in existing
        if not isinstance(item, str)
    }
    for item in incoming:
        if isinstance(item, str):
            norm = item.strip().casefold()
            if norm and norm not in seen_str:
                seen_str.add(norm)
                out.append(item.strip())
        else:
            key = json.dumps(item, sort_keys=True, ensure_ascii=False)
            if key not in seen_json:
                seen_json.add(key)
                out.append(item)
    return out


def _merge_two_values(key: str, existing: Any, incoming: Any) -> Any:
    if _is_empty_json_value(existing):
        return incoming
    if _is_empty_json_value(incoming):
        return existing

    if key == "image_quality_ok":
        return bool(existing) or bool(incoming)

    if key == "match_confidence":
        rank_e = _CONFIDENCE_RANK.get(str(existing).strip().casefold(), 0)
        rank_i = _CONFIDENCE_RANK.get(str(incoming).strip().casefold(), 0)
        return existing if rank_e >= rank_i else incoming

    if isinstance(existing, list) and isinstance(incoming, list):
        return _merge_list_values(existing, incoming)

    if _is_wrapped_field(existing) and _is_wrapped_field(incoming):
        ev = existing.get("value")
        iv = incoming.get("value")
        if _is_empty_json_value(ev):
            return dict(incoming)
        if _is_empty_json_value(iv):
            return dict(existing)
        merged_val = _merge_two_values(key, ev, iv)
        ec = str(existing.get("confidence") or "").strip().casefold()
        ic = str(incoming.get("confidence") or "").strip().casefold()
        best_meta = (
            existing
            if _CONFIDENCE_RANK.get(ec, 0) >= _CONFIDENCE_RANK.get(ic, 0)
            else incoming
        )
        return {
            "value": merged_val,
            "confidence": best_meta.get("confidence"),
            "region": best_meta.get("region"),
        }

    if isinstance(existing, Mapping) and isinstance(incoming, Mapping):
        merged_dict = dict(existing)
        for k, v in incoming.items():
            if k not in merged_dict or _is_empty_json_value(merged_dict[k]):
                merged_dict[k] = v
            else:
                merged_dict[k] = _merge_two_values(str(k), merged_dict[k], v)
        return merged_dict

    if isinstance(existing, str) and isinstance(incoming, str):
        e_clean = existing.strip()
        i_clean = incoming.strip()
        if key in _CONCAT_TEXT_KEYS:
            parts = list(dict.fromkeys([e_clean, i_clean]))
            return "\n".join(parts)
        if key == "manufacturer_address":
            has_pin_e = bool(re.search(r"\b\d{6}\b", e_clean))
            has_pin_i = bool(re.search(r"\b\d{6}\b", i_clean))
            if has_pin_i and not has_pin_e:
                return i_clean
            if len(i_clean) > len(e_clean) and has_pin_i == has_pin_e:
                return i_clean
        if key == "mrp" and "tax" in i_clean.casefold() and "tax" not in e_clean.casefold():
            return i_clean
        return e_clean

    return existing


def coalesce_json_objects(objects: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Non-destructively coalesce multiple extracted JSON objects across image batches."""
    valid_objs = [dict(obj) for obj in objects if isinstance(obj, Mapping)]
    if not valid_objs:
        return {}
    merged: dict[str, Any] = {}
    for obj in valid_objs:
        for key, val in obj.items():
            if key not in merged:
                merged[key] = val
            else:
                merged[key] = _merge_two_values(str(key), merged[key], val)
    return merged


def _is_image_message(msgs: Sequence[Mapping[str, Any]]) -> bool:
    return count_message_images(msgs) > 0


def target_for_messages(
    target: LLMProviderTarget,
    messages: Sequence[Mapping[str, Any]],
) -> LLMProviderTarget:
    """Resolve the effective text vs vision model on the target for the outgoing messages."""
    if target.vision_model and target.vision_model != target.model and _is_image_message(messages):
        return replace(target, model=target.vision_model)
    return target


async def _send_with_retry_async(
    *,
    target: LLMProviderTarget,
    messages: list[dict[str, Any]],
    max_retries: int,
    backoff_base_seconds: float,
    temperature: float,
    budget: Optional[ScanCallBudget],
    http_client_cls: Any,
    has_fallback: bool = False,
) -> tuple[Optional[dict[str, Any]], bool, Optional[str]]:
    resolved_target = target_for_messages(target, messages)
    headers = {
        "Authorization": f"Bearer {resolved_target.api_key}",
        "Content-Type": "application/json",
    }
    body = build_chat_completion_body(resolved_target, messages, temperature=temperature)
<<<<<<< HEAD
    attempts = 1
=======
    # Gemini and Cloudflare targets perform 0 automatic SDK retries so failover is immediate.
    attempts = (
        1
        if resolved_target.provider in {GEMINI_PROVIDER, CLOUDFLARE_PROVIDER}
        else (max(0, max_retries) + 1)
    )
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    last_error: Optional[str] = None
    last_retryable = False
    is_vision = _is_image_message(messages)

    for attempt in range(attempts):
        if budget is not None and not budget.try_consume():
            return None, False, "budget_exhausted"
        try:
            async with borrow_async_client(
                http_client_cls or httpx.AsyncClient,
                timeout=resolved_target.timeout_seconds,
            ) as client:
                response = await asyncio.wait_for(
                    client.post(
                        resolved_target.endpoint,
                        headers=headers,
                        json=body,
                    ),
                    timeout=resolved_target.timeout_seconds,
                )
                response.raise_for_status()
                logger.info(
                    "[LLM] provider=%s model=%s pipeline=%s status=%s",
                    resolved_target.provider,
                    resolved_target.model,
                    "vision" if is_vision else "text",
                    getattr(response, "status_code", 200),
                )
                data = response.json()
            if isinstance(data, Mapping) and "error" in data and not data.get("choices"):
                err_obj = data.get("error")
                code = err_obj.get("code") if isinstance(err_obj, Mapping) else None
                last_error = f"provider_error:{code or 'unknown'}"
                last_retryable = True
            else:
                return dict(data), False, None
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            logger.info(
                "[LLM] provider=%s model=%s status=%s error_class=%s",
                resolved_target.provider,
                resolved_target.model,
                status,
                type(exc).__name__,
            )
            last_error = f"http_{status}"
            last_retryable = status == 429 or status >= 500
            if not last_retryable:
                return None, False, last_error
            if status == 429 and has_fallback:
                return None, True, last_error
        except asyncio.TimeoutError:
            logger.info(
                "[LLM] provider=%s model=%s error_class=TimeoutError",
                resolved_target.provider,
                resolved_target.model,
            )
            last_error = "timeout:TimeoutError"
            last_retryable = True
            if has_fallback:
                return None, True, last_error
        except httpx.TimeoutException as exc:
            logger.info(
                "[LLM] provider=%s model=%s error_class=%s",
                resolved_target.provider,
                resolved_target.model,
                type(exc).__name__,
            )
            last_error = f"timeout:{type(exc).__name__}"
            last_retryable = True
            if has_fallback:
                return None, True, last_error
        except ValueError as exc:
            logger.info(
                "[LLM] provider=%s model=%s error_class=%s",
                resolved_target.provider,
                resolved_target.model,
                type(exc).__name__,
            )
            return None, True, f"invalid_json:{type(exc).__name__}"
        except httpx.HTTPError as exc:
            logger.info(
                "[LLM] provider=%s model=%s error_class=%s",
                resolved_target.provider,
                resolved_target.model,
                type(exc).__name__,
            )
            last_error = f"http_error:{type(exc).__name__}"
            last_retryable = True

        if attempt < attempts - 1 and last_retryable and backoff_base_seconds > 0:
            delay = backoff_base_seconds * (2**attempt)
            await asyncio.sleep(delay)

    return None, last_retryable, last_error


async def _run_target_batch_async(
    *,
    target: LLMProviderTarget,
    messages: list[dict[str, Any]],
    max_retries: int,
    backoff_base_seconds: float,
    temperature: float,
    repair_validator: Optional[Callable[[Any], Any]],
    budget: Optional[ScanCallBudget],
    http_client_cls: Any,
    has_fallback: bool = False,
) -> tuple[Optional[Any], bool, Optional[str]]:
    data, retryable, err = await _send_with_retry_async(
        target=target,
        messages=messages,
        max_retries=max_retries,
        backoff_base_seconds=backoff_base_seconds,
        temperature=temperature,
        budget=budget,
        http_client_cls=http_client_cls,
        has_fallback=has_fallback,
    )
    if data is None:
        return None, retryable, err

    raw_content = extract_message_text(data)
    if not raw_content:
        return None, True, "empty_message_content"

    cleaned_json = strip_markdown_fences(raw_content)
    try:
        parsed_obj = json.loads(cleaned_json)
        if repair_validator is not None:
            return repair_validator(parsed_obj), False, None
        return parsed_obj, False, None
    except Exception as exc:
        return None, True, f"schema_validation:{type(exc).__name__}"


async def post_chat_json_async(
    *,
    targets: Sequence[LLMProviderTarget],
    messages: list[dict[str, Any]],
    max_retries: int = 0,
    backoff_base_seconds: float = 0.0,
    temperature: float = 0.0,
    repair_validator: Optional[Callable[[Any], Any]] = None,
    budget: Optional[ScanCallBudget] = None,
    http_client_cls: Any = None,
) -> LLMCallResult:
    """Execute chat/vision JSON completion across ordered providers with automatic failover."""
    if not targets:
        return LLMCallResult(parsed=None, error="missing_api_key")

    last_error: Optional[str] = None
    last_retryable = False

    for idx, target in enumerate(targets):
        has_fallback = idx + 1 < len(targets)
        image_batches = (
            split_messages_by_image_limit(messages, target.max_images_per_request)
            if target.max_images_per_request
            else [messages]
        )

        if len(image_batches) == 1:
            resolved_batch_target = target_for_messages(target, image_batches[0])
            parsed, retryable, err = await _run_target_batch_async(
                target=target,
                messages=image_batches[0],
                max_retries=max_retries,
                backoff_base_seconds=backoff_base_seconds,
                temperature=temperature,
                repair_validator=repair_validator,
                budget=budget,
                http_client_cls=http_client_cls,
                has_fallback=has_fallback,
            )
            if parsed is not None:
                return LLMCallResult(
                    parsed=parsed,
                    provider_used=resolved_batch_target.provider,
                    model_used=resolved_batch_target.model,
                    used_fallback=(idx > 0),
                    retryable=False,
                    error=None,
                )
        else:
            batch_objs: list[Mapping[str, Any]] = []
            failed_batches: list[list[dict[str, Any]]] = []
            retryable = False
            err = None
            resolved_primary_target = target_for_messages(target, image_batches[0])
            for batch_msgs in image_batches:
                b_obj, b_retryable, b_err = await _run_target_batch_async(
                    target=target,
                    messages=batch_msgs,
                    max_retries=max_retries,
                    backoff_base_seconds=backoff_base_seconds,
                    temperature=temperature,
                    repair_validator=None,
                    budget=budget,
                    http_client_cls=http_client_cls,
                    has_fallback=has_fallback,
                )
                if isinstance(b_obj, Mapping):
                    batch_objs.append(b_obj)
                else:
                    failed_batches.append(batch_msgs)
                    retryable = retryable or b_retryable
                    err = b_err
                    if b_err == "budget_exhausted":
                        break

            # If some batches succeeded on primary and remaining hit retryable errors,
            # fail over only the failed batches to the next target so no panel data is lost.
            active_provider = resolved_primary_target.provider
            active_model = resolved_primary_target.model
            used_fb = idx > 0
            if failed_batches and idx < len(targets) - 1 and err != "budget_exhausted" and retryable:
                next_target = targets[idx + 1]
                next_has_cf = idx + 2 < len(targets)
                resolved_next = target_for_messages(next_target, failed_batches[0])
                logger.warning(
                    "[LLM] provider=%s model=%s partial batch failed (%s); failing over %d batch(es) to provider=%s model=%s",
                    resolved_primary_target.provider,
                    resolved_primary_target.model,
                    err,
                    len(failed_batches),
                    resolved_next.provider,
                    resolved_next.model,
                )
                remaining_batches: list[list[dict[str, Any]]] = []
                for fb_msgs in failed_batches:
                    sub_batches = (
                        split_messages_by_image_limit(fb_msgs, next_target.max_images_per_request)
                        if next_target.max_images_per_request
                        else [fb_msgs]
                    )
                    remaining_batches.extend(sub_batches)
                for rem_msgs in remaining_batches:
                    fb_resolved = target_for_messages(next_target, rem_msgs)
                    fb_obj, fb_retryable, fb_err = await _run_target_batch_async(
                        target=next_target,
                        messages=rem_msgs,
                        max_retries=max_retries,
                        backoff_base_seconds=backoff_base_seconds,
                        temperature=temperature,
                        repair_validator=None,
                        budget=budget,
                        http_client_cls=http_client_cls,
                        has_fallback=next_has_cf,
                    )
                    if isinstance(fb_obj, Mapping):
                        batch_objs.append(fb_obj)
                        active_provider = fb_resolved.provider
                        active_model = fb_resolved.model
                        used_fb = True
                    else:
                        retryable = fb_retryable
                        err = fb_err

            if batch_objs and (not failed_batches or used_fb or not retryable):
                coalesced = coalesce_json_objects(batch_objs)
                try:
                    final_obj = (
                        repair_validator(coalesced)
                        if repair_validator is not None
                        else coalesced
                    )
                    return LLMCallResult(
                        parsed=final_obj,
                        provider_used=active_provider,
                        model_used=active_model,
                        used_fallback=used_fb,
                        retryable=False,
                        error=None,
                    )
                except Exception as exc:
                    retryable = True
                    err = f"schema_validation:{type(exc).__name__}"

        last_error = err
        last_retryable = retryable

        if idx < len(targets) - 1 and err != "budget_exhausted" and retryable:
            logger.warning(
                "[LLM] provider=%s model=%s failed (%s); failing over to provider=%s model=%s",
                target.provider,
                target.model,
                err,
                targets[idx + 1].provider,
                targets[idx + 1].model,
            )
            continue
        if not retryable or err == "budget_exhausted":
            break

    return LLMCallResult(
        parsed=None,
        provider_used=None,
        model_used=None,
        used_fallback=len(targets) > 1,
        retryable=last_retryable,
        error=last_error,
    )


def post_chat_json_sync(
    *,
    targets: Sequence[LLMProviderTarget],
    messages: list[dict[str, Any]],
    max_retries: int = 0,
    backoff_base_seconds: float = 0.0,
    temperature: float = 0.0,
    repair_validator: Optional[Callable[[Any], Any]] = None,
    http_client_cls: Any = None,
) -> LLMCallResult:
    """Synchronous variant of post_chat_json_async for sync callers."""
    if not targets:
        return LLMCallResult(parsed=None, error="missing_api_key")

    last_error: Optional[str] = None
    last_retryable = False

    for idx, target in enumerate(targets):
        resolved_target = target_for_messages(target, messages)
        has_fallback = idx + 1 < len(targets)
        headers = {
            "Authorization": f"Bearer {resolved_target.api_key}",
            "Content-Type": "application/json",
        }
        body = build_chat_completion_body(resolved_target, messages, temperature=temperature)
<<<<<<< HEAD
        attempts = 1
=======
        attempts = (
            1
            if resolved_target.provider in {GEMINI_PROVIDER, CLOUDFLARE_PROVIDER}
            else (max(0, max_retries) + 1)
        )
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
        data: Optional[dict[str, Any]] = None
        err: Optional[str] = None
        retryable = False

        for attempt in range(attempts):
            try:
                client_factory = http_client_cls or httpx.Client
                with client_factory(timeout=resolved_target.timeout_seconds) as client:
                    response = client.post(
                        resolved_target.endpoint,
                        headers=headers,
                        json=body,
                    )
                    response.raise_for_status()
                    data = dict(response.json())
                if isinstance(data, Mapping) and "error" in data and not data.get("choices"):
                    err_obj = data.get("error")
                    code = err_obj.get("code") if isinstance(err_obj, Mapping) else None
                    err = f"provider_error:{code or 'unknown'}"
                    retryable = True
                    data = None
                else:
                    retryable = False
                    err = None
                    break
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                err = f"http_{status}"
                retryable = status == 429 or status >= 500
                if not retryable:
                    break
                if status == 429 and has_fallback:
                    break
            except httpx.TimeoutException as exc:
                err = f"timeout:{type(exc).__name__}"
                retryable = True
                if has_fallback:
                    break
            except ValueError as exc:
                err = f"invalid_json:{type(exc).__name__}"
                retryable = True
                break
            except httpx.HTTPError as exc:
                err = f"http_error:{type(exc).__name__}"
                retryable = True

            if attempt < attempts - 1 and retryable and backoff_base_seconds > 0:
                time.sleep(backoff_base_seconds * (2**attempt))

        if data is not None:
            raw_content = extract_message_text(data)
            if raw_content:
                try:
                    parsed_obj = json.loads(strip_markdown_fences(raw_content))
                    final_obj = (
                        repair_validator(parsed_obj)
                        if repair_validator is not None
                        else parsed_obj
                    )
                    return LLMCallResult(
                        parsed=final_obj,
                        provider_used=resolved_target.provider,
                        model_used=resolved_target.model,
                        used_fallback=(idx > 0),
                        retryable=False,
                        error=None,
                    )
                except Exception as exc:
                    err = f"schema_validation:{type(exc).__name__}"
                    retryable = True
            else:
                err = "empty_message_content"
                retryable = True

        last_error = err
        last_retryable = retryable
        if idx < len(targets) - 1 and retryable:
            logger.warning(
                "[LLM] sync provider=%s model=%s failed (%s); failing over to provider=%s model=%s",
                target.provider,
                target.model,
                err,
                targets[idx + 1].provider,
                targets[idx + 1].model,
            )
            continue
        if not retryable:
            break

    return LLMCallResult(
        parsed=None,
        provider_used=None,
        model_used=None,
        used_fallback=len(targets) > 1,
        retryable=last_retryable,
        error=last_error,
    )
