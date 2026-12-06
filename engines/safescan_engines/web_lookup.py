"""Tier 2 open-web product search (Tavily -> Serper -> ddgs) and grounded OpenRouter extraction."""

import asyncio
<<<<<<< HEAD
from collections.abc import Mapping
import hashlib
=======
from collections.abc import Mapping, Sequence
import html
>>>>>>> origin/main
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
from safescan_engines.data_sources.normalizer import normalize_nutrition_units
from safescan_engines.legal_metrology.ai_parser import (
    ScanCallBudget,
    _clean_scalar,
    _extract_message_text,
    _post_openrouter_json_with_retry_async,
    _strip_markdown_fences,
)
from safescan_engines.legal_metrology.prompts import (
    BARCODE_WEB_EXTRACT_SYSTEM_PROMPT,
    NAME_SEARCH_SYSTEM_PROMPT,
    build_name_search_user_prompt,
)
from safescan_engines.schemas import (
    ConfidenceLevel,
    ExtractedField,
    ProductExtractionResult,
    SearchCandidate,
)

logger = logging.getLogger(__name__)

_WEB_CACHE: dict[str, tuple[float, Optional["WebProductExtraction"]]] = {}
_WEB_CACHE_TTL_SECONDS = 3600

_SEARCH_TIMEOUT_SECONDS = 8.0
_OPENROUTER_WEB_TIMEOUT_SECONDS = 12.0
_MAX_SNIPPETS_FOR_LLM = 6
_MAX_SNIPPET_TITLE_CHARS = 160
_MAX_SNIPPET_BODY_CHARS = 500

_SCRIPT_OR_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>[\s\S]*?</\1>", re.IGNORECASE)
_HTML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bignore\s+(all\s+|any\s+)?(previous|prior|above)\s+instructions?\b", re.IGNORECASE),
    re.compile(r"\bdisregard\s+(all\s+|any\s+|the\s+)?(previous|prior|above|system)\b", re.IGNORECASE),
    re.compile(r"\bforget\s+(everything|all\s+instructions?|your\s+rules)\b", re.IGNORECASE),
    re.compile(r"\boverride\s+(system|safety|all)?\s*(rules|instructions?|prompt)\b", re.IGNORECASE),
    re.compile(r"\byou\s+are\s+now\b|\bact\s+as\s+(?:a|an)\b", re.IGNORECASE),
    re.compile(r"\b(?:system\s+prompt|developer\s+message|new\s+instructions?)\b", re.IGNORECASE),
    re.compile(r"(?:^|\s)(?:system|developer|assistant)\s*:\s*", re.IGNORECASE),
    re.compile(r"<\|im_start\|>|\[INST\]|\[/INST\]", re.IGNORECASE),
    re.compile(r"\b(?:output|return|set)\s+(?:fake\s+|a\s+)?(?:health\s+|safety\s+)?score\b", re.IGNORECASE),
)

<<<<<<< HEAD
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
=======

def sanitize_snippet_text(raw_text: Optional[str], *, max_chars: int = _MAX_SNIPPET_BODY_CHARS) -> str:
    """Strip scripts, styles, and HTML tags, unescape entities, and cap length."""
    if not raw_text:
        return ""
    cleaned = _SCRIPT_OR_STYLE_RE.sub(" ", str(raw_text))
    cleaned = _HTML_COMMENT_RE.sub(" ", cleaned)
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip() + "..."
    return cleaned


def is_prompt_injection_snippet(text: Optional[str]) -> bool:
    """Return True if untrusted snippet text contains instruction-like prompt injection patterns."""
    if not text:
        return False
    return any(pattern.search(text) for pattern in _INJECTION_PATTERNS)


def sanitize_web_snippets(
    snippets: Sequence[Mapping[str, Any]],
    *,
    max_snippets: int = _MAX_SNIPPETS_FOR_LLM,
    max_title_chars: int = _MAX_SNIPPET_TITLE_CHARS,
    max_body_chars: int = _MAX_SNIPPET_BODY_CHARS,
) -> list[dict[str, str]]:
    """Strip HTML/scripts, truncate, and drop snippets containing LLM instruction injections."""
    safe_snippets: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    dropped = 0
    for item in snippets or ():
        url = str(item.get("url") or "").strip()
        if not url or url in seen_urls:
            continue
        title = sanitize_snippet_text(str(item.get("title") or ""), max_chars=max_title_chars)
        body = sanitize_snippet_text(str(item.get("snippet") or item.get("content") or ""), max_chars=max_body_chars)
        if is_prompt_injection_snippet(title) or is_prompt_injection_snippet(body):
            dropped += 1
            continue
        if not (title or body):
            continue
        seen_urls.add(url)
        safe_snippets.append({"title": title, "url": url, "snippet": body})
        if len(safe_snippets) >= max(1, max_snippets):
            break
    if dropped:
        logger.info("[SEARCH] dropped_injection_snippets=%d", dropped)
    return safe_snippets
>>>>>>> origin/main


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
    except httpx.HTTPStatusError as exc:
        logger.warning("Tavily search failed with HTTP status %d", exc.response.status_code)
        return []
    except (httpx.HTTPError, ValueError) as exc:
<<<<<<< HEAD
        logger.info(
            "[SCAN] step=web_search provider=tavily status=%s error_class=%s",
            getattr(getattr(exc, "response", None), "status_code", "error"),
            type(exc).__name__,
        )
=======
        logger.warning("Tavily search failed (%s)", type(exc).__name__)
>>>>>>> origin/main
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
    except httpx.HTTPStatusError as exc:
        logger.warning("Serper search failed with HTTP status %d", exc.response.status_code)
        return []
    except (httpx.HTTPError, ValueError) as exc:
<<<<<<< HEAD
        logger.info(
            "[SCAN] step=web_search provider=serper status=%s error_class=%s",
            getattr(getattr(exc, "response", None), "status_code", "error"),
            type(exc).__name__,
        )
=======
        logger.warning("Serper search failed (%s)", type(exc).__name__)
>>>>>>> origin/main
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
        with DDGS(timeout=_SEARCH_TIMEOUT_SECONDS) as ddgs:
            raw_results = list(ddgs.text(query, max_results=max_results))
    except Exception as exc:
<<<<<<< HEAD
        logger.info("[SCAN] step=web_search provider=ddgs error_class=%s", type(exc).__name__)
=======
        logger.warning("ddgs search failed (%s)", type(exc).__name__)
>>>>>>> origin/main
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
    max_tavily_queries: int = 1,
) -> list[dict[str, str]]:
    """Run web search across Tavily -> Serper -> ddgs with fall-through on provider failures."""
    collected: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    tavily_calls = 0
    tavily_cap = max(1, min(int(max_tavily_queries), 2))
    has_tavily = bool(tavily_api_key and tavily_api_key.strip())
    has_serper = bool(serper_api_key and serper_api_key.strip())

    for query in queries:
        if not query.strip():
            continue
        batch: list[dict[str, str]] = []
        if has_tavily and tavily_calls < tavily_cap:
            tavily_calls += 1
            batch = await _search_tavily(
                query, tavily_api_key, max_results=max_results
            )
        if not batch and has_serper:
            batch = await _search_serper(
                query, serper_api_key, max_results=max_results
            )
        if not batch:
            batch = await asyncio.to_thread(_ddgs_search_sync, query, max_results)

        for item in batch:
            url = item.get("url", "")
            if url and url not in seen_urls:
                seen_urls.add(url)
                collected.append(item)
                if len(collected) >= max_results:
                    return collected
        if tavily_calls >= tavily_cap and collected:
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

    safe_snippets = sanitize_web_snippets(snippets, max_snippets=5)
    if not safe_snippets:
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
<<<<<<< HEAD
            "known_variant": variant,
            "known_net_quantity": net_quantity,
            "search_results": snippets[:5],
=======
            "search_results": safe_snippets,
>>>>>>> origin/main
        },
        ensure_ascii=False,
    )
    body = {
        "model": model or "google/gemma-4-26b-a4b-it:free",
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": BARCODE_WEB_EXTRACT_SYSTEM_PROMPT},
            {"role": "user", "content": user_payload},
        ],
    }

    try:
        async with httpx.AsyncClient(timeout=_OPENROUTER_WEB_TIMEOUT_SECONDS) as client:
            resp = await client.post(endpoint, headers=headers, json=body)
            resp.raise_for_status()
            logger.info("[SCAN] step=llm_call pipeline=web_extraction status=%s", resp.status_code)
            data = resp.json()
    except httpx.HTTPStatusError as exc:
        logger.warning("OpenRouter web extraction failed with HTTP status %d", exc.response.status_code)
        return None
    except (httpx.HTTPError, ValueError) as exc:
<<<<<<< HEAD
        logger.info(
            "[SCAN] step=llm_call pipeline=web_extraction status=%s error_class=%s",
            getattr(getattr(exc, "response", None), "status_code", "error"),
            type(exc).__name__,
        )
=======
        logger.warning("OpenRouter web extraction failed (%s)", type(exc).__name__)
>>>>>>> origin/main
        return None

    raw_content = _extract_message_text(data) if isinstance(data, Mapping) else None
    if not raw_content:
        return None

    try:
        parsed = WebProductExtraction.model_validate_json(
            _strip_markdown_fences(raw_content)
        )
    except Exception as exc:
<<<<<<< HEAD
        logger.info("[SCAN] step=llm_call pipeline=web_extraction error_class=%s", type(exc).__name__)
=======
        logger.warning("Invalid OpenRouter web extraction JSON (%s)", type(exc).__name__)
>>>>>>> origin/main
        return None

    if parsed.match_confidence == "none":
        return None
    if not parsed.source_urls:
        parsed = parsed.model_copy(
            update={"source_urls": [s["url"] for s in safe_snippets if s.get("url")][:5]}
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
    """Convert grounded WebProductExtraction into OFF-compatible payload WITHOUT feeding legal metrology."""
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

    # Web price goes strictly into listed_price (unverified), NEVER mrp/legal_metrology.
    web_fields = [
        f
        for f, v in (
            ("product_name", extraction.product_name),
            ("brands", extraction.brand),
            ("quantity", extraction.net_quantity),
            ("listed_price", extraction.mrp),
            ("ingredients_text", extraction.ingredients),
            ("nutriments", nutriments),
        )
        if v
    ]
    payload: dict[str, Any] = {
        "code": barcode,
        "product_name": extraction.product_name,
        "brands": extraction.brand,
        "category": extraction.category,
        "product_type": extraction.product_type,
        "quantity": extraction.net_quantity,
        "listed_price": extraction.mrp,
        "_safescan_listed_price": extraction.mrp,
        "ingredients_text": ", ".join(extraction.ingredients) if extraction.ingredients else None,
        "allergens": extraction.allergens,
        "nutriments": nutriments,
        "_safescan_source": "web_search",
        "_safescan_source_urls": extraction.source_urls,
        "_safescan_match_confidence": extraction.match_confidence,
        "_safescan_inferred_category": extraction.category,
        "_safescan_web_fields": web_fields,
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
<<<<<<< HEAD
    _WEB_CACHE[cache_key] = (time.monotonic() + _WEB_CACHE_TTL_SECONDS, result)
    return result
=======


class NameSearchResolution(BaseModel):
    """Structured result of LLM-grounded resolution across catalog records and sanitized web snippets."""

    resolution_status: Literal["resolved", "ambiguous", "not_found"] = "not_found"
    match_confidence: ConfidenceLevel = "medium"
    data_source: str = "web_search"
    listed_price: Optional[str] = None
    sources: list[str] = Field(default_factory=list)
    candidates: list[SearchCandidate] = Field(default_factory=list)
    extraction: Optional[ProductExtractionResult] = None
    field_sources: dict[str, str] = Field(default_factory=dict)
    field_confidences: dict[str, ConfidenceLevel] = Field(default_factory=dict)
    model_used: Optional[str] = None


def _coerce_extracted_field(
    raw_entry: Any,
    *,
    expected_kind: Literal["str", "category", "list", "dict", "veg"],
    default_source: str = "web_search",
) -> ExtractedField[Any]:
    if not isinstance(raw_entry, Mapping):
        raw_val = raw_entry
        conf_raw = "medium" if raw_val is not None else None
        src_raw = default_source if raw_val is not None else None
        src_url = None
    else:
        raw_val = raw_entry.get("value")
        conf_raw = str(raw_entry.get("confidence") or "").strip().casefold() or None
        src_raw = _clean_scalar(raw_entry.get("source"))
        src_url = _clean_scalar(raw_entry.get("source_url"))

    if raw_val is None:
        return ExtractedField()

    val: Any = None
    if expected_kind == "str":
        val = _clean_scalar(raw_val)
    elif expected_kind == "category":
        c = _clean_scalar(raw_val)
        if c:
            val = to_internal_category(normalize_product_type(c))
    elif expected_kind == "list":
        if isinstance(raw_val, list):
            val = filter_ingredient_tokens([str(x) for x in raw_val if _clean_scalar(x)])
        elif isinstance(raw_val, str):
            val = filter_ingredient_tokens([part.strip() for part in raw_val.split(",") if part.strip()])
        if not val:
            val = None
    elif expected_kind == "dict":
        if isinstance(raw_val, Mapping):
            norm = normalize_nutrition_units(dict(raw_val))
            val = norm or None
    elif expected_kind == "veg":
        v = _clean_scalar(raw_val)
        if v and v.casefold() in {"veg", "non_veg", "egg", "vegan"}:
            val = v.casefold()

    if val is None:
        return ExtractedField()

    conf: ConfidenceLevel = conf_raw if conf_raw in {"high", "medium", "low"} else "medium"  # type: ignore[assignment]
    if src_url and not src_url.lower().startswith(("http://", "https://")):
        src_url = None
    src = src_raw or ("off" if src_url and "openfoodfacts" in src_url.lower() else default_source)
    return ExtractedField(value=val, confidence=conf, source=src, source_url=src_url)


def _validate_name_search_payload(
    raw_obj: Any,
    *,
    retrieved_urls: Sequence[str],
    has_catalog_records: bool,
    selected_candidate: Optional[Mapping[str, Any]] = None,
    model_used: Optional[str] = None,
) -> NameSearchResolution:
    if not isinstance(raw_obj, Mapping):
        raise ValueError("Name search output must be a JSON object")

    raw_status = str(raw_obj.get("resolution_status") or "").strip().casefold()
    if raw_status not in {"resolved", "ambiguous", "not_found"}:
        raise ValueError("Missing or invalid resolution_status")

    conf_raw = str(raw_obj.get("match_confidence") or "medium").strip().casefold()
    match_conf: ConfidenceLevel = conf_raw if conf_raw in {"high", "medium", "low"} else "medium"  # type: ignore[assignment]

    allowed_urls = {u for u in retrieved_urls if isinstance(u, str) and u.startswith(("http://", "https://"))}
    raw_sources = raw_obj.get("sources")
    clean_sources: list[str] = []
    if isinstance(raw_sources, list):
        for s in raw_sources:
            su = str(s or "").strip()
            if su.startswith(("http://", "https://")) and (not allowed_urls or su in allowed_urls):
                if su not in clean_sources:
                    clean_sources.append(su)

    candidates: list[SearchCandidate] = []
    raw_cands = raw_obj.get("candidates")
    if isinstance(raw_cands, list):
        for item in raw_cands[:8]:
            if not isinstance(item, Mapping):
                continue
            cname = _clean_scalar(item.get("name"))
            if not cname:
                continue
            cat_raw = _clean_scalar(item.get("category"))
            cat_norm = to_internal_category(normalize_product_type(cat_raw)) if cat_raw else None
            curl = _clean_scalar(item.get("source_url"))
            if curl and not curl.startswith(("http://", "https://")):
                curl = None
            candidates.append(
                SearchCandidate(
                    name=cname,
                    brand=_clean_scalar(item.get("brand")),
                    variant=_clean_scalar(item.get("variant")),
                    size=_clean_scalar(item.get("size")),
                    barcode=_clean_scalar(item.get("barcode")),
                    category=cat_norm if cat_norm in {"food", "cosmetic"} else None,
                    source_url=curl,
                    data_source=_clean_scalar(item.get("data_source")),
                )
            )

    if raw_status == "not_found":
        return NameSearchResolution(
            resolution_status="not_found",
            match_confidence="low",
            sources=clean_sources,
            model_used=model_used,
        )

    # Disambiguation guardrails: multi-candidate or low-confidence unchosen queries must return candidates.
    if raw_status == "ambiguous" or (
        not selected_candidate and (len(candidates) > 1 or (match_conf == "low" and candidates))
    ):
        return NameSearchResolution(
            resolution_status="ambiguous",
            match_confidence="low",
            sources=clean_sources,
            candidates=candidates,
            model_used=model_used,
        )

    ext_dict = raw_obj.get("extraction")
    if not isinstance(ext_dict, Mapping):
        if candidates and not selected_candidate:
            return NameSearchResolution(
                resolution_status="ambiguous",
                match_confidence="low",
                sources=clean_sources,
                candidates=candidates,
                model_used=model_used,
            )
        return NameSearchResolution(resolution_status="not_found", match_confidence="low", model_used=model_used)

    default_src = "off" if (has_catalog_records and not clean_sources) else "web_search"
    extraction = ProductExtractionResult(
        product_name=_coerce_extracted_field(ext_dict.get("product_name"), expected_kind="str", default_source=default_src),
        brand=_coerce_extracted_field(ext_dict.get("brand"), expected_kind="str", default_source=default_src),
        category=_coerce_extracted_field(ext_dict.get("category"), expected_kind="category", default_source=default_src),
        sub_category=_coerce_extracted_field(ext_dict.get("sub_category"), expected_kind="str", default_source=default_src),
        variant=_coerce_extracted_field(ext_dict.get("variant"), expected_kind="str", default_source=default_src),
        net_quantity=_coerce_extracted_field(ext_dict.get("net_quantity"), expected_kind="str", default_source=default_src),
        barcode=_coerce_extracted_field(ext_dict.get("barcode"), expected_kind="str", default_source=default_src),
        serving_size=_coerce_extracted_field(ext_dict.get("serving_size"), expected_kind="str", default_source=default_src),
        ingredients=_coerce_extracted_field(ext_dict.get("ingredients"), expected_kind="list", default_source=default_src),
        nutrition_per_100g=_coerce_extracted_field(ext_dict.get("nutrition_per_100g"), expected_kind="dict", default_source=default_src),
        nutrition_per_serving=_coerce_extracted_field(ext_dict.get("nutrition_per_serving"), expected_kind="dict", default_source=default_src),
        allergens=_coerce_extracted_field(ext_dict.get("allergens"), expected_kind="list", default_source=default_src),
        veg_non_veg_mark=_coerce_extracted_field(ext_dict.get("veg_non_veg_mark"), expected_kind="veg", default_source=default_src),
        model_used=model_used,
    )

    if extraction.product_name.value is None and selected_candidate and selected_candidate.get("name"):
        extraction = extraction.model_copy(
            update={
                "product_name": ExtractedField(
                    value=str(selected_candidate["name"]),
                    confidence="medium",
                    source="web_search",
                    source_url=str(selected_candidate.get("source_url") or "") or None,
                )
            }
        )

    if extraction.product_name.value is None:
        return NameSearchResolution(
            resolution_status="not_found",
            match_confidence="low",
            sources=clean_sources,
            model_used=model_used,
        )

    field_sources: dict[str, str] = {}
    field_confidences: dict[str, ConfidenceLevel] = {}
    all_urls = list(clean_sources)
    for fname in (
        "product_name",
        "brand",
        "category",
        "sub_category",
        "variant",
        "net_quantity",
        "barcode",
        "serving_size",
        "ingredients",
        "nutrition_per_100g",
        "nutrition_per_serving",
        "allergens",
        "veg_non_veg_mark",
    ):
        ef: ExtractedField[Any] = getattr(extraction, fname)
        if ef.value is not None:
            if ef.source:
                field_sources[fname] = ef.source
            if ef.confidence:
                field_confidences[fname] = ef.confidence
            if ef.source_url and ef.source_url not in all_urls:
                all_urls.append(ef.source_url)
    extraction = extraction.model_copy(update={"field_sources": field_sources})

    if all_urls:
        data_source = "web_search"
    elif any(src in {"off", "obf", "opf"} for src in field_sources.values()):
        data_source = next(src for src in field_sources.values() if src in {"off", "obf", "opf"})
    elif has_catalog_records:
        data_source = "off"
    else:
        data_source = "web_search"

    listed_price = _clean_scalar(raw_obj.get("listed_price"))
    return NameSearchResolution(
        resolution_status="resolved",
        match_confidence=match_conf,
        data_source=data_source,
        listed_price=listed_price,
        sources=all_urls or list(retrieved_urls)[:5],
        candidates=[],
        extraction=extraction,
        field_sources=field_sources,
        field_confidences=field_confidences,
        model_used=model_used,
    )


async def resolve_product_by_name_with_openrouter(
    *,
    query: str,
    category_hint: Optional[str],
    catalog_records: list[dict[str, Any]],
    web_snippets: Sequence[Mapping[str, Any]],
    api_key: Optional[str],
    primary_model: str,
    fallback_model: Optional[str] = None,
    base_url: str = "https://openrouter.ai/api/v1",
    selected_candidate: Optional[Mapping[str, Any]] = None,
    primary_timeout_seconds: float = 15.0,
    fallback_timeout_seconds: float = 15.0,
    max_retries: int = 1,
    backoff_base_seconds: float = 0.5,
    require_provider_params: bool = True,
    budget: Optional[ScanCallBudget] = None,
) -> Optional[NameSearchResolution]:
    """Resolve and structure retrieved catalog/web data into NameSearchResolution (1 LLM call normal case)."""
    safe_snippets = sanitize_web_snippets(web_snippets)
    if not catalog_records and not safe_snippets:
        return NameSearchResolution(resolution_status="not_found", match_confidence="low")
    if not api_key or not api_key.strip():
        return None

    retrieved_urls: list[str] = [
        str(s["url"]) for s in safe_snippets if s.get("url")
    ]
    for rec in catalog_records:
        u = rec.get("url")
        if isinstance(u, str) and u.startswith(("http://", "https://")) and u not in retrieved_urls:
            retrieved_urls.append(u)

    endpoint = f"{base_url.rstrip('/')}/chat/completions"
    user_prompt = build_name_search_user_prompt(
        query=query,
        category_hint=category_hint,
        catalog_records=catalog_records,
        web_snippets=safe_snippets,
        selected_candidate=selected_candidate,
    )
    messages = [
        {"role": "system", "content": NAME_SEARCH_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    def _validator(obj: Any) -> NameSearchResolution:
        return _validate_name_search_payload(
            obj,
            retrieved_urls=retrieved_urls,
            has_catalog_records=bool(catalog_records),
            selected_candidate=selected_candidate,
            model_used=primary_model,
        )

    parsed, retryable, err = await _post_openrouter_json_with_retry_async(
        endpoint=endpoint,
        api_key=api_key,
        model=primary_model,
        messages=messages,
        timeout_seconds=primary_timeout_seconds,
        max_retries=max_retries,
        backoff_base_seconds=backoff_base_seconds,
        require_provider_params=require_provider_params,
        repair_validator=_validator,
        budget=budget,
        http_client_cls=httpx.AsyncClient,
    )
    if parsed is not None:
        return parsed

    if retryable and fallback_model and fallback_model.strip() and fallback_model.strip() != primary_model.strip():
        def _fb_validator(obj: Any) -> NameSearchResolution:
            return _validate_name_search_payload(
                obj,
                retrieved_urls=retrieved_urls,
                has_catalog_records=bool(catalog_records),
                selected_candidate=selected_candidate,
                model_used=fallback_model,
            )

        parsed_fb, _, _ = await _post_openrouter_json_with_retry_async(
            endpoint=endpoint,
            api_key=api_key,
            model=fallback_model.strip(),
            messages=messages,
            timeout_seconds=fallback_timeout_seconds,
            max_retries=0,
            backoff_base_seconds=backoff_base_seconds,
            require_provider_params=require_provider_params,
            repair_validator=_fb_validator,
            budget=budget,
            http_client_cls=httpx.AsyncClient,
        )
        if parsed_fb is not None:
            return parsed_fb

    if err:
        # Error detail can echo provider response or submitted text; log only a
        # stable error class/code so product data and credentials stay out of logs.
        safe_error = err.split(":", 1)[0]
        logger.warning("[SEARCH] OpenRouter name resolution failed (%s)", safe_error)
    return None


def name_resolution_to_off_payload(resolution: NameSearchResolution) -> dict[str, Any]:
    """Convert a resolved NameSearchResolution into an OFF-style dict with NO legal metrology fields."""
    ext = resolution.extraction
    if ext is None:
        return {}
    nutriments: dict[str, float] = {}
    if ext.nutrition_per_100g.value:
        key_map = {
            "energy_kcal": "energy-kcal_100g",
            "energy_kj": "energy-kj_100g",
            "sugars_g": "sugars_100g",
            "saturated_fat_g": "saturated-fat_100g",
            "sodium_mg": "sodium-mg_100g",
            "salt_g": "salt_100g",
            "fiber_g": "fiber_100g",
            "protein_g": "proteins_100g",
            "fat_g": "fat_100g",
            "carbohydrates_g": "carbohydrates_100g",
            "fvl_percent": "fruits-vegetables-nuts_100g",
        }
        for src_k, val in ext.nutrition_per_100g.value.items():
            dst_k = key_map.get(src_k, src_k)
            nutriments[dst_k] = val

    ingredients_list = ext.ingredients.value or []
    source_val = resolution.data_source or "web_search"
    payload: dict[str, Any] = {
        "code": ext.barcode.value,
        "product_name": ext.product_name.value,
        "brands": ext.brand.value,
        "category": ext.category.value,
        "sub_category": ext.sub_category.value,
        "variant": ext.variant.value,
        "quantity": ext.net_quantity.value,
        "serving_size": ext.serving_size.value,
        "listed_price": resolution.listed_price,
        "_safescan_listed_price": resolution.listed_price,
        "ingredients_text": ", ".join(ingredients_list) if ingredients_list else None,
        "ingredients_confidence": ext.ingredients.confidence,
        "nutriments": nutriments,
        "nutrition_per_serving": ext.nutrition_per_serving.value or None,
        "veg_non_veg_mark": ext.veg_non_veg_mark.value,
        "_safescan_source": source_val,
        "_safescan_source_urls": resolution.sources,
        "_safescan_match_confidence": resolution.match_confidence,
        "_safescan_inferred_category": ext.category.value,
        "_safescan_field_sources": resolution.field_sources,
        "_safescan_field_confidences": resolution.field_confidences,
        "_safescan_name_search": True,
        "_safescan_unverified_web": True,
        "_safescan_web_fields": list(
            {
                *resolution.field_sources.keys(),
                "quantity",
                "listed_price",
                "product_name",
                "brands",
                "ingredients_text",
                "nutriments",
            }
        ),
    }
    return {k: v for k, v in payload.items() if v not in (None, "", [], {})}
>>>>>>> origin/main
