import json
from collections.abc import Sequence

import httpx

from safescan_engines.alternatives.recommender import AlternativeRecommendation
from safescan_engines.config import settings
from safescan_engines.http_pool import borrow_async_client
from safescan_engines.schemas import ComplianceResult, HealthResult, NormalizedProduct
from safescan_engines.summary.rule_based_summary import generate_rule_based_highlights


async def generate_summary_highlights(
    product: NormalizedProduct,
    health: HealthResult,
    compliance: ComplianceResult,
    alternatives: Sequence[AlternativeRecommendation] = (),
    client: httpx.AsyncClient | None = None,
) -> list[str]:
    baseline = generate_rule_based_highlights(product, health, compliance, alternatives)
    api_key = (settings.gemini_api_key or settings.llm_api_key or "").strip()
    if not api_key:
        return baseline

    use_gemini = bool((settings.gemini_api_key or "").strip())
    base_url = (
        settings.gemini_base_url if use_gemini else settings.llm_base_url
    ).rstrip("/")
    model = settings.gemini_primary_model if use_gemini else settings.llm_model
    timeout = 12.0 if use_gemini else settings.http_timeout_seconds

    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Rephrase these verified audit highlights into concise, consumer-friendly "
                    "bullet points. Do NOT alter numbers, grades, scores, ingredient names, "
                    "or legal statuses."
                ),
            },
            {"role": "user", "content": json.dumps(baseline)},
        ],
        "response_format": {"type": "json_object"},
    }
    try:
        if client is not None:
            response = await client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json=payload,
                timeout=timeout,
            )
        else:
            async with borrow_async_client(timeout=timeout) as active_client:
                response = await active_client.post(
                    f"{base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=payload,
                    timeout=timeout,
                )
        response.raise_for_status()
        body = response.json()
        content = body["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        if isinstance(parsed, dict):
            parsed = parsed.get("bullets") or parsed.get("highlights")
        if not isinstance(parsed, list) or not parsed:
            return baseline
        if not all(isinstance(item, str) and item.strip() for item in parsed):
            return baseline
        return parsed
    except Exception:
        return baseline