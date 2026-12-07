<<<<<<< HEAD
"""Optional Gemini summary generation with rule-based fallback."""
import logging
from collections.abc import Mapping

from app.core.config import settings
from app.engines.summary.rule_based_summary import build_summary
from safescan_engines.llm_client import build_provider_targets, post_chat_json_async

logger = logging.getLogger(__name__)


async def generate_llm_summary(product_name: str, score: float, flagged: list, lm_result) -> str:
    fallback_summary = build_summary(product_name, score, flagged, lm_result)
    targets = build_provider_targets(gemini_api_key=settings.GEMINI_API_KEY)
    if not targets:
        return fallback_summary
=======
"""
LLM-powered summary using Google Gemini API (optional).
Falls back to rule-based summary if GEMINI_API_KEY is not set or models fail.
"""
import asyncio

import httpx
from app.core.config import settings
from app.engines.summary.rule_based_summary import build_summary
from safescan_engines.http_pool import borrow_async_client


async def generate_llm_summary(product_name: str, score: float, flagged: list, lm_result) -> str:
    api_key = (settings.GEMINI_API_KEY or "").strip()
    if not api_key:
        return build_summary(product_name, score, flagged, lm_result)
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9

    prompt = (
        f"Summarize in exactly 2 concise sentences as a food/cosmetic safety expert:\n"
        f"Product: {product_name}\nHealth Score: {round(score)}/100\n"
        f"Flagged Ingredients: {[f.name for f in flagged]}\n"
        f"Legal Metrology Compliant: {lm_result.compliant}"
    )
<<<<<<< HEAD
    result = await post_chat_json_async(
        targets=targets,
        messages=[
            {
                "role": "system",
                "content": 'Return one JSON object with a non-empty "summary" string.',
            },
            {"role": "user", "content": prompt},
        ],
    )
    if isinstance(result.parsed, Mapping):
        summary = result.parsed.get("summary")
        if isinstance(summary, str) and summary.strip():
            return summary.strip()
    logger.warning("Gemini summary unavailable (%s); using deterministic summary", result.error)
    return fallback_summary
=======
    base_url = settings.GEMINI_BASE_URL.rstrip("/")
    attempts = (
        (settings.GEMINI_PRIMARY_MODEL, settings.LLM_PRIMARY_TIMEOUT_SECONDS),
        (settings.GEMINI_FALLBACK_MODEL, settings.LLM_FALLBACK_TIMEOUT_SECONDS),
    )
    for model, timeout in attempts:
        if not model:
            continue
        try:
            async with borrow_async_client(timeout=timeout) as client:
                resp = await asyncio.wait_for(
                    client.post(
                        f"{base_url}/chat/completions",
                        headers={
                            "Authorization": f"Bearer {api_key}",
                            "Content-Type": "application/json",
                        },
                        json={
                            "model": model,
                            "temperature": 0.0,
                            "messages": [{"role": "user", "content": prompt}],
                        },
                    ),
                    timeout=timeout,
                )
                resp.raise_for_status()
                data = resp.json()
                text = (
                    data.get("choices", [{}])[0]
                    .get("message", {})
                    .get("content", "")
                    .strip()
                )
                if text:
                    return text
        except Exception:
            continue
    return build_summary(product_name, score, flagged, lm_result)
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
