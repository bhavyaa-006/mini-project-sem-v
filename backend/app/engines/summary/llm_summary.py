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

    prompt = (
        f"Summarize in exactly 2 concise sentences as a food/cosmetic safety expert:\n"
        f"Product: {product_name}\nHealth Score: {round(score)}/100\n"
        f"Flagged Ingredients: {[f.name for f in flagged]}\n"
        f"Legal Metrology Compliant: {lm_result.compliant}"
    )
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
