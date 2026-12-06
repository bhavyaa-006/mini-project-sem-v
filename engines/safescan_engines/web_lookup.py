"""Tier 2 open-web product search (Tavily -> Serper -> ddgs) and grounded OpenRouter extraction."""

import asyncio
from collections.abc import Mapping
import hashlib
import json
import logging
import re
import time
from typing import Any, Literal, Optional

import httpx
from pydantic import BaseModel, Field, field_validator, model_validator

from safescan_engines.classifier import (
    detect_product_type,
    normalize_product_type,
    to_internal_category,
)
from safescan_engines.health.ingredient_matcher import filter_ingredient_tokens
from safescan_engines.legal_metrology.ai_parser import (
    ScanCallBudget,
    _clean_scalar,
    _extract_message_text,
    _strip_markdown_fences,
)

logger = logging.getLogger(__name__)

_WEB_CACHE: dict[str, tuple[float, Optional["WebProductExtraction"]]] = {}
_WEB_CACHE_TTL_SECONDS = 3600

_SEARCH_TIMEOUT_SECONDS = 8.0
_OPENROUTER_WEB_TIMEOUT_SECONDS = 12.0

_WEB_EXTRACT_SYSTEM_PROMPT = """You are a strict product metadata extractor for SafeScan.
Given web search snippets and URLs for a queried barcode or product name, extract ONLY facts genuinely supported by the snippets for that exact product.

Return a single JSON object with keys:
- "product_name": string or null
- "brand": string or null
- "product_type": "food", "cosmetics", or null (use "cosmetics" for skincare, haircare, soaps, shampoos, serums, lotions, sunscreens, or INCI labels; use "food" for edible packaged foods/drinks)
- "category": "food", "cosmetics", or null
- "net_quantity": string or null (e.g. "200 g", "100 ml")
- "variant": string or null (flavour, fat level, scent, or other variant printed for this product)
- "mrp": string or null (e.g. "₹150.00")
- "manufacturer_name": string or null (manufacturer, marketer, or importer company name if stated)
- "ingredients": array of ingredient strings ONLY if an ingredient/composition list appears in the snippets (never prices, dates, batch codes, or URLs; [] if absent)
- "allergens": array of explicitly declared allergen strings ONLY when the snippets state them; [] if absent
- "nutrition_per_100g": object mapping numeric keys ("energy_kcal", "energy_kj", "fat_g", "saturated_fat_g", "carbohydrates_g", "sugars_g", "protein_g", "fiber_g", "salt_g", "sodium_g", "sodium_mg") to numbers if nutrition per 100g/100ml is stated, else {}
- "source_urls": array of supporting URL strings from the provided search results
- "match_confidence": "high", "medium", or "none"

Rules:
- Set "match_confidence": "none" if snippets do not clearly describe the queried product, variant, and size or are ambiguous/unrelated. Never fabricate or guess ingredients or nutrition values."""


class WebProductExtraction(BaseModel):
    product_name: Optional[str] = None
    brand: Optional[str] = None
    category: Optional[str] = None
    product_type: Optional[Literal["food", "cosmetics"]] = None
    net_quantity: Optional[str] = None
    variant: Optional[str] = None
    mrp: Optional[str] = None
    manufacturer_name: Optional[str] = None
    ingredients: list[str] = Field(default_factory=list)
    allergens: list[str] = Field(default_factory=list)
    nutrition_per_100g: dict[str, float] = Field(default_factory=dict)
    source_urls: list[str] = Field(default_factory=list)
    match_confidence: Literal["high", "medium", "none"] = "none"

    @field_validator("product_name", "brand", "net_quantity", "variant", "mrp", "manufacturer_name", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> Optional[str]:
        return _clean_scalar(value)

    @field_validator("category", "product_type", mode="before")
    @classmethod
    def _normalize_category(cls, value: Any) -> Optional[str]:
        cleaned = _clean_scalar(value)
        if not cleaned:
            return None
        ptype = normalize_product_type(cleaned)
        return ptype

    @model_validator(mode="after")
    def _resolve_product_type(self) -> "WebProductExtraction":
        detected = detect_product_type(
            {
                "product_name": self.product_name,
                "brand": self.brand,
                "ingredients": self.ingredients,
                "nutrition_per_100g": self.nutrition_per_100g,
                "product_type": self.product_type,
                "category": self.category,
            }
        )
        ptype = detected or self.product_type or normalize_product_type(self.category)
        self.product_type = ptype
        self.category = to_internal_category(ptype)
        if ptype == "cosmetics":
            self.nutrition_per_100g = {}
        return self

    @field_validator("ingredients", mode="before")
    @classmethod
    def _clean_ingredients(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            raw_list = [part.strip() for part in value.split(",")]
        elif isinstance(value, list):
            raw_list = [re.sub(r"\s+", " ", str(item)).strip() for item in value]
        else:
            return []
        return filter_ingredient_tokens(raw_list)

    @field_validator("allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, value: Any) -> list[str]:
        return WebProductExtraction._clean_ingredients(value)

    @field_validator("nutrition_per_100g", mode="before")
    @classmethod
    def _clean_nutrition(cls, value: Any) -> dict[str, float]:
        if not isinstance(value, Mapping):
            return {}
        out: dict[str, float] = {}
        for key, raw_val in value.items():
            if isinstance(raw_val, bool) or raw_val is None:
                continue
            try:
                num = (
                    float(re.sub(r"[^\d.\-]", "", str(raw_val)))
                    if isinstance(raw_val, str)
                    else float(raw_val)
                )
            except (TypeError, ValueError):
                continue
            if num >= 0:
                out[str(key).strip()] = num
        return out

    @field_validator("source_urls", mode="before")
    @classmethod
    def _clean_urls(cls, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        urls: list[str] = []
        for item in value:
            url = str(item).strip()
            if url.startswith(("http://", "https://")) and url not in urls:
                urls.append(url)
        return urls

    @field_validator("match_confidence", mode="before")
    @classmethod
    def _normalize_confidence(cls, value: Any) -> str:
        low = str(value or "none").strip().casefold()
        if low in {"high", "medium", "none"}:
            return low
        return "none"


async def _search_tavily(
    query: str,
    api_key: str,
    *,
    max_results: int = 5,
) -> list[dict[str, str]]:
    payload = {
        "api_key": api_key.strip(),
        "query": query,
        "max_results": max_results,
        "search_depth": "basic",
        "include_answer": False,
        "include_raw_content": False,
    }
    try:
        async with httpx.AsyncClient(timeout=_SEARCH_TIMEOUT_SECONDS) as client:
            resp = await client.post("https://api.tavily.com/search", json=payload)
            resp.raise_for_status()
            data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.info(
            "[SCAN] step=web_search provider=tavily status=%s error_class=%s",
            getattr(getattr(exc, "response", None), "status_code", "error"),
            type(exc).__name__,
        )
        return []

    results = data.get("results")
    if not isinstance(results, list):
        return []
    snippets: list[dict[str, str]] = []
    for item in results[:max_results]:
        if not isinstance(item, Mapping):
            continue
        url = str(item.get("url") or "").strip()
        title = str(item.get("title") or "").strip()
        content = str(item.get("content") or "").strip()
        if url and (title or content):
            snippets.append({"title": title, "url": url, "snippet": content})
    return snippets


async def _search_serper(
    query: str,
    api_key: str,
    *,
    max_results: int = 5,
) -> list[dict[str, str]]:
    headers = {"X-API-KEY": api_key.strip(), "Content-Type": "application/json"}
    payload = {"q": query, "gl": "in", "num": max_results}
    try:
        async with httpx.AsyncClient(timeout=_SEARCH_TIMEOUT_SECONDS) as client:
            resp = await client.post(
                "https://google.serper.dev/search",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.info(
            "[SCAN] step=web_search provider=serper status=%s error_class=%s",
            getattr(getattr(exc, "response", None), "status_code", "error"),
            type(exc).__name__,
        )
        return []

    organic = data.get("organic")
    if not isinstance(organic, list):
        return []
    snippets: list[dict[str, str]] = []
    for item in organic[:max_results]:
        if not isinstance(item, Mapping):
            continue
        url = str(item.get("link") or "").strip()
        title = str(item.get("title") or "").strip()
        snippet = str(item.get("snippet") or "").strip()
        if url and (title or snippet):
            snippets.append({"title": title, "url": url, "snippet": snippet})
    return snippets


def _ddgs_search_sync(query: str, max_results: int = 5) -> list[dict[str, str]]:
    try:
        from ddgs import DDGS
    except ImportError:
        logger.info("ddgs package unavailable; skipping zero-key web search")
        return []

    try:
        with DDGS() as ddgs:
            raw_results = list(ddgs.text(query, max_results=max_results))
    except Exception as exc:
        logger.info("[SCAN] step=web_search provider=ddgs error_class=%s", type(exc).__name__)
        return []

    snippets: list[dict[str, str]] = []
    for item in raw_results[:max_results]:
        if not isinstance(item, Mapping):
            continue
        url = str(item.get("href") or item.get("url") or "").strip()
        title = str(item.get("title") or "").strip()
        snippet = str(item.get("body") or item.get("snippet") or "").strip()
        if url and (title or snippet):
            snippets.append({"title": title, "url": url, "snippet": snippet})
    return snippets


async def search_web_snippets(
    queries: list[str],
    *,
    tavily_api_key: Optional[str] = None,
    serper_api_key: Optional[str] = None,
    max_results: int = 5,
) -> list[dict[str, str]]:
    """Run search across Tavily -> Serper -> ddgs and return top deduplicated snippets."""
    collected: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    tavily_called = False

    for query in queries:
        if not query.strip():
            continue
        if tavily_api_key and tavily_api_key.strip() and not tavily_called:
            # Enforce a strict 1-credit budget: never issue more than one Tavily call per lookup.
            tavily_called = True
            batch = await _search_tavily(
                query, tavily_api_key, max_results=max_results
            )
        elif serper_api_key and serper_api_key.strip():
            batch = await _search_serper(
                query, serper_api_key, max_results=max_results
            )
        else:
            batch = await asyncio.to_thread(_ddgs_search_sync, query, max_results)

        for item in batch:
            url = item.get("url", "")
            if url and url not in seen_urls:
                seen_urls.add(url)
                collected.append(item)
                if len(collected) >= max_results:
                    return collected
        if tavily_called and collected:
            return collected
    return collected


def build_web_search_queries(
    *,
    barcode: Optional[str] = None,
    brand: Optional[str] = None,
    product_name: Optional[str] = None,
    variant: Optional[str] = None,
    net_quantity: Optional[str] = None,
) -> list[str]:
    queries: list[str] = []
    clean_code = barcode.strip() if barcode and barcode.strip() else ""
    clean_brand = brand.strip() if brand and brand.strip() else ""
    clean_name = (
        product_name.strip()
        if product_name
        and product_name.strip()
        and product_name.strip().casefold() not in {"unknown", "unknown product"}
        else ""
    )
    identity_tail = " ".join(part.strip() for part in (variant, net_quantity) if part and part.strip())

    if clean_code and (clean_brand or clean_name):
        # Single high-recall primary query combining barcode + discovered identity for 1-credit Tavily searches.
        identity = " ".join(part for part in (clean_brand, clean_name) if part)
        queries.append(f'"{clean_code}" {identity} ingredients nutrition mrp')
    elif clean_code:
        queries.append(f'"{clean_code}" ingredients nutrition mrp')

    if clean_code:
        queries.append(f'"{clean_code}"')
    if clean_name:
        if clean_brand:
            queries.append(f'"{clean_brand}" "{clean_name}" {identity_tail} ingredients nutrition')
        else:
            queries.append(f'"{clean_name}" ingredients nutrition')
    return queries


async def extract_web_product_with_openrouter(
    *,
    barcode: Optional[str],
    brand: Optional[str],
    product_name: Optional[str],
    snippets: list[dict[str, str]],
    api_key: Optional[str],
    variant: Optional[str] = None,
    net_quantity: Optional[str] = None,
    model: str = "google/gemma-4-26b-a4b-it:free",
    base_url: str = "https://openrouter.ai/api/v1",
) -> Optional[WebProductExtraction]:
    """Extract and confidence-check product data from top web snippets via OpenRouter."""
    if not snippets or not api_key or not api_key.strip():
        return None

    endpoint = f"{base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://safescan.app",
        "X-Title": "SafeScan",
    }
    user_payload = json.dumps(
        {
            "target_barcode": barcode,
            "known_brand": brand,
            "known_product_name": product_name,
            "known_variant": variant,
            "known_net_quantity": net_quantity,
            "search_results": snippets[:5],
        },
        ensure_ascii=False,
    )
    body = {
        "model": model or "google/gemma-4-26b-a4b-it:free",
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": _WEB_EXTRACT_SYSTEM_PROMPT},
            {"role": "user", "content": user_payload},
        ],
    }

    try:
        async with httpx.AsyncClient(timeout=_OPENROUTER_WEB_TIMEOUT_SECONDS) as client:
            resp = await client.post(endpoint, headers=headers, json=body)
            resp.raise_for_status()
            logger.info("[SCAN] step=llm_call pipeline=web_extraction status=%s", resp.status_code)
            data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.info(
            "[SCAN] step=llm_call pipeline=web_extraction status=%s error_class=%s",
            getattr(getattr(exc, "response", None), "status_code", "error"),
            type(exc).__name__,
        )
        return None

    raw_content = _extract_message_text(data) if isinstance(data, Mapping) else None
    if not raw_content:
        return None

    try:
        parsed = WebProductExtraction.model_validate_json(
            _strip_markdown_fences(raw_content)
        )
    except Exception as exc:
        logger.info("[SCAN] step=llm_call pipeline=web_extraction error_class=%s", type(exc).__name__)
        return None

    if parsed.match_confidence == "none":
        return None
    if not parsed.source_urls:
        parsed = parsed.model_copy(
            update={"source_urls": [s["url"] for s in snippets if s.get("url")][:5]}
        )
    if not (
        parsed.product_name
        or parsed.ingredients
        or parsed.allergens
        or parsed.nutrition_per_100g
        or parsed.net_quantity
        or parsed.mrp
        or parsed.manufacturer_name
    ):
        return None
    return parsed


def web_extraction_to_off_payload(
    extraction: WebProductExtraction,
    *,
    barcode: Optional[str] = None,
) -> dict[str, Any]:
    """Convert a grounded WebProductExtraction into an OFF-compatible dict with provenance."""
    nutriments: dict[str, float] = {}
    for key, val in extraction.nutrition_per_100g.items():
        if key == "energy_kcal":
            nutriments["energy-kcal_100g"] = val
        elif key == "energy_kj":
            nutriments["energy-kj_100g"] = val
        elif key in {"saturated_fat_g", "saturated-fat_100g"}:
            nutriments["saturated-fat_100g"] = val
        elif key in {"sugars_g", "sugars_100g"}:
            nutriments["sugars_100g"] = val
        elif key in {"fiber_g", "fiber_100g"}:
            nutriments["fiber_100g"] = val
        elif key in {"protein_g", "proteins_g", "proteins_100g"}:
            nutriments["proteins_100g"] = val
        elif key in {"fat_g", "total_fat_g", "fat_100g"}:
            nutriments["fat_100g"] = val
        elif key in {"carbohydrates_g", "carbohydrates_100g"}:
            nutriments["carbohydrates_100g"] = val
        elif key in {"salt_g", "salt_100g"}:
            nutriments["salt_100g"] = val
        elif key == "sodium_mg":
            nutriments["sodium-mg_100g"] = val
        elif key in {"sodium_g", "sodium_100g"}:
            nutriments["sodium_100g"] = val
        elif key in {"fvl_percent", "fruits-vegetables-nuts_100g", "fruits_vegetables_nuts_100g"}:
            nutriments["fruits-vegetables-nuts_100g"] = val

    payload: dict[str, Any] = {
        "code": barcode,
        "product_name": extraction.product_name,
        "brands": extraction.brand,
        "category": extraction.category,
        "product_type": extraction.product_type,
        "quantity": extraction.net_quantity,
        "mrp": extraction.mrp,
        "manufacturer": extraction.manufacturer_name,
        "manufacturer_name": extraction.manufacturer_name,
        "ingredients_text": ", ".join(extraction.ingredients) if extraction.ingredients else None,
        "allergens": extraction.allergens,
        "nutriments": nutriments,
        "_safescan_source": "web_search",
        "_safescan_source_urls": extraction.source_urls,
        "_safescan_match_confidence": extraction.match_confidence,
        "_safescan_inferred_category": extraction.category,
    }
    return {k: v for k, v in payload.items() if v not in (None, "", [], {})}


async def lookup_product_on_web_async(
    *,
    barcode: Optional[str] = None,
    brand: Optional[str] = None,
    product_name: Optional[str] = None,
    variant: Optional[str] = None,
    net_quantity: Optional[str] = None,
    tavily_api_key: Optional[str] = None,
    serper_api_key: Optional[str] = None,
    openrouter_api_key: Optional[str] = None,
    openrouter_model: str = "google/gemma-4-26b-a4b-it:free",
    openrouter_base_url: str = "https://openrouter.ai/api/v1",
    budget: Optional[ScanCallBudget] = None,
) -> Optional[WebProductExtraction]:
    """Search the open web and extract grounded product metadata with strict confidence checks."""
    if not openrouter_api_key or not openrouter_api_key.strip():
        return None
    cache_material = "|".join(
        " ".join(value.casefold().split())
        for value in (barcode or "", brand or "", product_name or "", variant or "", net_quantity or "")
    )
    cache_key = hashlib.sha256(cache_material.encode("utf-8")).hexdigest()
    cached = _WEB_CACHE.get(cache_key)
    if cached is not None:
        if cached[0] > time.monotonic():
            return cached[1].model_copy(deep=True) if cached[1] is not None else None
        _WEB_CACHE.pop(cache_key, None)
    queries = build_web_search_queries(
        barcode=barcode,
        brand=brand,
        product_name=product_name,
        variant=variant,
        net_quantity=net_quantity,
    )
    if not queries:
        return None
    snippets = await search_web_snippets(
        queries,
        tavily_api_key=tavily_api_key,
        serper_api_key=serper_api_key,
        max_results=5,
    )
    if not snippets:
        _WEB_CACHE[cache_key] = (time.monotonic() + _WEB_CACHE_TTL_SECONDS, None)
        return None
    if budget is not None and not budget.try_consume():
        return None
    result = await extract_web_product_with_openrouter(
        barcode=barcode,
        brand=brand,
        product_name=product_name,
        variant=variant,
        net_quantity=net_quantity,
        snippets=snippets,
        api_key=openrouter_api_key,
        model=openrouter_model,
        base_url=openrouter_base_url,
    )
    _WEB_CACHE[cache_key] = (time.monotonic() + _WEB_CACHE_TTL_SECONDS, result)
    return result
