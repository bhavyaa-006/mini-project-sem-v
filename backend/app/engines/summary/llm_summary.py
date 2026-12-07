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

    prompt = (
        f"Summarize in exactly 2 concise sentences as a food/cosmetic safety expert:\n"
        f"Product: {product_name}\nHealth Score: {round(score)}/100\n"
        f"Flagged Ingredients: {[f.name for f in flagged]}\n"
        f"Legal Metrology Compliant: {lm_result.compliant}"
    )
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
