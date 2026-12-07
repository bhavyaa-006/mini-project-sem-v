"""Tier 2 open-web product search and grounded Gemini extraction."""

import asyncio
from collections import OrderedDict
from collections.abc import Mapping, Sequence
import html
from html.parser import HTMLParser
import json
import logging
import re
import threading
import time
from typing import Any, Literal, Optional

import httpx
from pydantic import BaseModel, Field, field_validator, model_validator

from safescan_engines.classifier import (
    detect_product_type,
    normalize_product_type,
    to_internal_category,
)
from safescan_engines.cleaners import (
    build_clean_sources,
    clean_nullable_scalar,
    clean_product_title_and_brand,
    format_mrp_rupees,
    format_net_quantity,
    sanitize_ingredients_list,
)
from safescan_engines.extraction_schema import (
    DOMAIN_CLASSIFICATION_PROMPT,
    CosmeticExtractionSchema,
    FoodExtractionSchema,
    detect_domain_from_inputs,
    parse_domain_extraction_dict,
    select_domain_prompt_and_schema,
)
from safescan_engines.health.ingredient_matcher import filter_ingredient_tokens, split_ingredients
from safescan_engines.data_sources.normalizer import (
    is_indian_market_product,
    normalize_nutrition_units,
)
from safescan_engines.http_pool import borrow_async_client
from safescan_engines.legal_metrology.ai_parser import _clean_scalar
from safescan_engines.llm_client import (
    DEFAULT_CLOUDFLARE_MODEL,
    DEFAULT_GEMINI_BASE_URL,
    DEFAULT_GEMINI_FALLBACK_MODEL,
    DEFAULT_GEMINI_PRIMARY_MODEL,
    DEFAULT_GROQ_BASE_URL,
    DEFAULT_GROQ_MODEL,
    GEMINI_FALLBACK_TIMEOUT_SECONDS,
    GEMINI_PRIMARY_TIMEOUT_SECONDS,
    ScanCallBudget,
    build_provider_targets,
    post_chat_json_async,
)
from safescan_engines.legal_metrology.prompts import (
    NAME_SEARCH_SYSTEM_PROMPT,
    build_name_search_system_prompt,
    build_name_search_user_prompt,
)
from safescan_engines.schemas import (
    ConfidenceLevel,
    ExtractedField,
    ProductExtractionResult,
    SearchCandidate,
)

logger = logging.getLogger(__name__)

_SEARCH_TIMEOUT_SECONDS = 4.5
<<<<<<< HEAD
=======
_TAVILY_TIMEOUT_SECONDS = 4.5
_TAVILY_MAX_RESULTS = 3
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
_PAGE_FETCH_TIMEOUT_SECONDS = 2.5
_LLM_WEB_TIMEOUT_SECONDS = GEMINI_PRIMARY_TIMEOUT_SECONDS
_MAX_SNIPPETS_FOR_LLM = 3
_MAX_SNIPPET_TITLE_CHARS = 160
_MAX_SNIPPET_BODY_CHARS = 400
_MAX_PAGE_BODY_CHARS = 12000
_MAX_PAGE_WINDOW_CHARS = 1800
_MAX_TOTAL_LLM_CONTEXT_CHARS = 2400
_MAX_PAGES_TO_FETCH = 2
_WEB_CACHE_MAX_SIZE = 512
_WEB_CACHE_TTL_SECONDS = 3600.0


class _WebLookupTTLCache:
    """Bounded LRU + TTL cache (maxsize=512, ttl=3600s) for web search and LLM-resolved payloads."""

    def __init__(
        self,
        *,
        max_size: int = _WEB_CACHE_MAX_SIZE,
        ttl_seconds: float = _WEB_CACHE_TTL_SECONDS,
    ) -> None:
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[str, ...], tuple[float, Any]] = OrderedDict()
        self._max_size = max_size
        self._ttl_seconds = ttl_seconds

    def get(self, key: tuple[str, ...]) -> Optional[Any]:
        now = time.monotonic()
        with self._lock:
            item = self._entries.get(key)
            if item is None:
                return None
            expires_at, value = item
            if now >= expires_at:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return value

    def set(self, key: tuple[str, ...], value: Any, *, ttl_seconds: Optional[float] = None) -> None:
        ttl = self._ttl_seconds if ttl_seconds is None else float(ttl_seconds)
        expires_at = time.monotonic() + ttl
        with self._lock:
            if self._max_size > 0:
                while len(self._entries) >= self._max_size and key not in self._entries:
                    self._entries.popitem(last=False)
            self._entries[key] = (expires_at, value)
            self._entries.move_to_end(key)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


_WEB_LOOKUP_CACHE = _WebLookupTTLCache()


def get_web_lookup_cache() -> _WebLookupTTLCache:
    """Return the shared in-memory TTL cache (maxsize=512, ttl=3600s) for web lookup results."""
    return _WEB_LOOKUP_CACHE


def clear_web_lookup_cache() -> None:
    """Clear all entries in the web lookup TTL cache."""
    _WEB_LOOKUP_CACHE.clear()


def _norm_cache_token(val: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (val or "").strip().casefold())
_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

_SCRIPT_OR_STYLE_RE = re.compile(r"<(script|style|nav|footer|header|aside|noscript|svg)\b[^>]*>[\s\S]*?</\1>", re.IGNORECASE)
_JSON_LD_SCRIPT_RE = re.compile(
    r'<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>([\s\S]*?)</script>',
    re.IGNORECASE,
)
_NOISE_SECTION_RE = re.compile(
    r"<(?:section|div)\b[^>]*(?:review|rating|carousel|related[-_]?product|recommend)[^>]*>[\s\S]*?</(?:section|div)>",
    re.IGNORECASE,
)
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


def extract_json_ld_products(raw_html: Optional[str]) -> list[dict[str, Any]]:
    """Extract schema.org/Product objects from <script type='application/ld+json'> blocks."""
    if not raw_html:
        return []
    products: list[dict[str, Any]] = []

    def _collect_nodes(node: Any) -> None:
        if isinstance(node, list):
            for child in node:
                _collect_nodes(child)
            return
        if not isinstance(node, Mapping):
            return
        raw_type = node.get("@type")
        type_list = (
            [str(t).casefold() for t in raw_type]
            if isinstance(raw_type, list)
            else ([str(raw_type).casefold()] if raw_type else [])
        )
        if any("product" in t for t in type_list):
            brand_raw = node.get("brand")
            brand_name = (
                clean_nullable_scalar(brand_raw.get("name"))
                if isinstance(brand_raw, Mapping)
                else clean_nullable_scalar(brand_raw)
            )
            offers_raw = node.get("offers")
            first_offer = offers_raw[0] if isinstance(offers_raw, list) and offers_raw else offers_raw
            price_str = None
            if isinstance(first_offer, Mapping):
                raw_price = first_offer.get("price") or first_offer.get("lowPrice")
                currency = str(first_offer.get("priceCurrency") or "").strip().upper()
                if raw_price is not None and (not currency or currency == "INR"):
                    price_str = format_mrp_rupees(raw_price)
            gtin = clean_nullable_scalar(
                node.get("gtin13") or node.get("gtin14") or node.get("gtin") or node.get("sku")
            )
            products.append(
                {
                    "name": clean_nullable_scalar(node.get("name")),
                    "brand": brand_name,
                    "gtin13": gtin,
                    "description": clean_nullable_scalar(node.get("description")),
                    "price_inr": price_str,
                    "ingredients": node.get("ingredients"),
                }
            )
        if "@graph" in node:
            _collect_nodes(node["@graph"])

    for match in _JSON_LD_SCRIPT_RE.finditer(raw_html):
        raw_json = html.unescape(match.group(1)).strip()
        if not raw_json:
            continue
        try:
            parsed = json.loads(raw_json)
        except (ValueError, TypeError):
            continue
        _collect_nodes(parsed)
    return products


class _VisibleTextHTMLParser(HTMLParser):
    _SKIP_TAGS = {"script", "style", "nav", "footer", "header", "aside", "noscript", "svg"}

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self.chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in self._SKIP_TAGS:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data.strip():
            self.chunks.append(data.strip())


def extract_clean_html_body(
    raw_html: Optional[str],
    *,
    max_chars: int = _MAX_PAGE_BODY_CHARS,
) -> str:
    """Extract clean visible body text from HTML (~12k chars), stripping scripts/nav/footer/reviews."""
    if not raw_html:
        return ""
    try:
        from bs4 import BeautifulSoup  # type: ignore[import-not-found]

        soup = BeautifulSoup(raw_html, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside", "noscript", "svg"]):
            tag.decompose()
        for div in soup.find_all(["section", "div"]):
            classes = " ".join(div.get("class") or []).casefold()
            elem_id = str(div.get("id") or "").casefold()
            if any(tok in classes or tok in elem_id for tok in ("review", "carousel", "related-product")):
                div.decompose()
        visible = soup.get_text(" ", strip=True)
    except ImportError:
        stripped = _NOISE_SECTION_RE.sub(" ", raw_html)
        stripped = _SCRIPT_OR_STYLE_RE.sub(" ", stripped)
        stripped = _HTML_COMMENT_RE.sub(" ", stripped)
        parser = _VisibleTextHTMLParser()
        try:
            parser.feed(stripped)
            parser.close()
            visible = " ".join(parser.chunks)
        except Exception:
            visible = _HTML_TAG_RE.sub(" ", stripped)

    cleaned = html.unescape(visible)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip() + "..."
    return cleaned


def _format_json_ld_summary(products: Sequence[Mapping[str, Any]]) -> str:
    parts: list[str] = []
    for prod in products[:2]:
        fields = [
            f"{k}: {v}"
            for k, v in (
                ("Product", prod.get("name")),
                ("Brand", prod.get("brand")),
                ("GTIN", prod.get("gtin13")),
                ("Price", prod.get("price_inr")),
                ("Description", prod.get("description")),
                ("Ingredients", prod.get("ingredients")),
            )
            if v
        ]
        if fields:
            parts.append(" | ".join(fields))
    return "\n".join(parts)


_PRODUCT_WINDOW_KEYWORDS_RE = re.compile(
    r"\b(?:ingredients?|composition|inci|nutrition|nutritional|mrp|fssai|cdsco|net\s*(?:wt|weight|qty|quantity|vol)|manufacturer|country\s+of\s+origin)\b",
    re.IGNORECASE,
)


def extract_focused_product_context(
    raw_text: Optional[str],
    *,
    max_chars: int = _MAX_PAGE_WINDOW_CHARS,
) -> str:
    """Keep JSON-LD Product lines plus focused ~2.5k-char windows around product spec keywords."""
    if not raw_text:
        return ""
    text = str(raw_text).strip()
    if len(text) <= max_chars:
        return text

    lines = text.splitlines()
    ld_prefix_lines = [line for line in lines[:4] if line.startswith("Product:") or "Brand:" in line]
    prefix = "\n".join(ld_prefix_lines)
    budget = max(400, max_chars - (len(prefix) + 1 if prefix else 0))

    windows: list[tuple[int, int]] = []
    for match in _PRODUCT_WINDOW_KEYWORDS_RE.finditer(text):
        start = max(0, match.start() - 250)
        end = min(len(text), match.end() + 900)
        if windows and start <= windows[-1][1] + 80:
            windows[-1] = (windows[-1][0], max(windows[-1][1], end))
        else:
            windows.append((start, end))

    if not windows:
        snippet = text[:budget].rstrip()
        return f"{prefix}\n{snippet}" if prefix else snippet

    parts: list[str] = []
    used = 0
    for start, end in windows:
        chunk = text[start:end].strip()
        if not chunk:
            continue
        remaining = budget - used
        if remaining <= 0:
            break
        if len(chunk) > remaining:
            chunk = chunk[:remaining].rstrip()
        parts.append(chunk)
        used += len(chunk) + 5

    focused = " ... ".join(parts)
    return f"{prefix}\n{focused}" if prefix else focused


async def enrich_snippets_with_full_pages(
    snippets: Sequence[Mapping[str, Any]],
    *,
    max_pages: int = _MAX_PAGES_TO_FETCH,
    timeout_seconds: float = _PAGE_FETCH_TIMEOUT_SECONDS,
    max_chars: int = _MAX_PAGE_BODY_CHARS,
) -> list[dict[str, str]]:
    """Concurrently fetch top search URLs (max 2, timeout 2.5s) ONLY when Tavily raw_content is empty."""
    enriched: list[dict[str, str]] = [dict(s) for s in snippets]  # type: ignore[arg-type]
    # Fast-path: skip slow secondary HTML scraping whenever Tavily already returned raw_content.
    if any(str(item.get("raw_content") or "").strip() for item in enriched):
        return enriched

    to_fetch: list[tuple[int, str]] = []
    for idx, item in enumerate(enriched):
        short_snip = str(item.get("snippet") or item.get("content") or "").strip()
        url = str(item.get("url") or "").strip()
        if len(short_snip) >= 600:
            continue
        if url.startswith(("http://", "https://")):
            to_fetch.append((idx, url))
        if len(to_fetch) >= max_pages:
            break

    if not to_fetch:
        return enriched

    async def _fetch_one(client: httpx.AsyncClient, idx: int, url: str) -> tuple[int, Optional[str]]:
        try:
            resp = await asyncio.wait_for(
                client.get(url, headers={"User-Agent": _BROWSER_USER_AGENT}),
                timeout=timeout_seconds,
            )
            if resp.status_code != 200:
                return idx, None
            ctype = str(resp.headers.get("content-type") or "").casefold()
            text = resp.text or ""
            if ctype and "html" not in ctype and "<html" not in text[:500].casefold():
                return idx, None
            return idx, text
        except Exception:
            return idx, None

    try:
        async with borrow_async_client(
            timeout=timeout_seconds,
            headers={"User-Agent": _BROWSER_USER_AGENT},
        ) as client:
            fetched_pages = await asyncio.wait_for(
                asyncio.gather(*(_fetch_one(client, idx, url) for idx, url in to_fetch)),
                timeout=timeout_seconds + 0.3,
            )
    except Exception:
        return enriched

    def _parse_page(page_html: str) -> tuple[str, str]:
        ld_products = extract_json_ld_products(page_html)
        ld_summary = _format_json_ld_summary(ld_products)
        body_text = extract_clean_html_body(page_html, max_chars=max_chars)
        return ld_summary, body_text

    for idx, page_html in fetched_pages:
        if not page_html:
            continue
        ld_summary, body_text = await asyncio.to_thread(_parse_page, page_html)
        existing_snip = str(enriched[idx].get("snippet") or "").strip()
        combined_parts = [p for p in (ld_summary, body_text or existing_snip) if p]
        if combined_parts:
            full_text = "\n".join(combined_parts)[:max_chars]
            enriched[idx]["raw_content"] = full_text
            enriched[idx]["snippet"] = full_text
    return enriched


_BLOCKED_PAGE_MARKERS_RE = re.compile(
    r"access\s+denied|enable\s+javascript|just\s+a\s+moment\.{0,3}|"
    r"checking\s+your\s+browser|attention\s+required|javascript\s+is\s+disabled|"
    r"verify\s+you\s+are\s+human|please\s+turn\s+javascript\s+on|"
    r"pardon\s+our\s+interruption",
    re.IGNORECASE,
)
_INGREDIENT_SIGNAL_RE = re.compile(
    r"\b(?:ingredients?|inci|composition|contains|active\s+ingredients?|nutrients?|nutrition|"
    r"kcal|energy|protein|saturated\s+fat|sugars?|sodium|fssai|mrp)\b",
    re.IGNORECASE,
)
_JS_SHELL_DOMAINS = (
    "blinkit.com",
    "zepto.com",
    "zeptonow.com",
    "swiggy.com/instamart",
)


def is_blocked_search_result(item: Mapping[str, Any]) -> bool:
    """Return True if a search hit or fetched page contains anti-bot or JS-only block markers."""
    combined = " ".join(
        str(item.get(k) or "")
        for k in ("title", "content", "snippet", "raw_content")
    ).strip()
    return bool(combined and _BLOCKED_PAGE_MARKERS_RE.search(combined))


def _snippet_body_length(item: Mapping[str, Any]) -> int:
    raw_content = str(item.get("raw_content") or "").strip()
    content = str(item.get("content") or item.get("snippet") or "").strip()
    if raw_content and content and raw_content == content:
        return len(raw_content)
    return len(raw_content) + len(content)


def filter_ingredient_search_results(
    snippets: Sequence[Mapping[str, Any]],
    *,
    min_chars: int = 150,
) -> list[dict[str, str]]:
    """Filter out anti-bot blocked shells and low-value thin pages (<150 chars without ingredient content)."""
    candidates: list[tuple[dict[str, str], int, bool]] = []
    has_rich = False
    for item in snippets or ():
        if is_blocked_search_result(item):
            continue
        url = str(item.get("url") or "").strip()
        lower_url = url.casefold()
        body_len = _snippet_body_length(item)
        raw_text = " ".join(
            str(item.get(k) or "") for k in ("raw_content", "snippet", "content")
        )
        is_js_shell_host = any(host in lower_url for host in _JS_SHELL_DOMAINS)
        has_ing_signal = bool(_INGREDIENT_SIGNAL_RE.search(raw_text))

        if body_len < min_chars:
            if is_js_shell_host and not str(item.get("raw_content") or "").strip():
                continue
            if not has_ing_signal:
                continue

        if body_len >= min_chars:
            has_rich = True
        copied = {str(k): str(v) for k, v in item.items() if v is not None}
        candidates.append((copied, body_len, is_js_shell_host))

    if has_rich:
        # Prefer dense >=150-char pages so thin stubs don't consume the 4,500-char LLM context.
        rich_only = [entry for entry, length, _ in candidates if length >= min_chars]
        if rich_only:
            return rich_only
    return [entry for entry, _, _ in candidates]


def sanitize_web_snippets(
    snippets: Sequence[Mapping[str, Any]],
    *,
    max_snippets: int = _MAX_SNIPPETS_FOR_LLM,
    max_title_chars: int = _MAX_SNIPPET_TITLE_CHARS,
    max_body_chars: int = _MAX_SNIPPET_BODY_CHARS,
    max_total_chars: Optional[int] = None,
) -> list[dict[str, str]]:
    """Strip HTML/scripts, focus product spec windows, enforce char cap, and drop prompt injections/blocks."""
    safe_snippets: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    dropped = 0
    total_chars = 0
    for item in snippets or ():
        if is_blocked_search_result(item):
            dropped += 1
            continue
        url = str(item.get("url") or "").strip()
        if not url or url in seen_urls:
            continue
        title = sanitize_snippet_text(str(item.get("title") or ""), max_chars=max_title_chars)
        raw_body_source = (
            item.get("raw_content")
            or item.get("snippet")
            or item.get("content")
            or ""
        )
        raw_str = str(raw_body_source)
        body_cap = max_body_chars
        if max_total_chars is not None:
            remaining = max_total_chars - total_chars - len(title)
            if remaining <= 120:
                break
            body_cap = max(0, min(max_body_chars, _MAX_PAGE_WINDOW_CHARS, remaining - 3))
            raw_str = extract_focused_product_context(raw_str, max_chars=body_cap)
        body = sanitize_snippet_text(raw_str, max_chars=body_cap)
        if is_prompt_injection_snippet(title) or is_prompt_injection_snippet(body):
            dropped += 1
            continue
        if not (title or body):
            continue
        seen_urls.add(url)
        safe_snippets.append({"title": title, "url": url, "snippet": body})
        total_chars += len(title) + len(body)
        if len(safe_snippets) >= max(1, max_snippets):
            break
    if dropped:
        logger.info("[SEARCH] dropped_injection_snippets=%d", dropped)
    return safe_snippets


class WebProductExtraction(BaseModel):
    product_name: Optional[str] = None
    brand: Optional[str] = None
    category: Optional[str] = None
    sub_category: Optional[str] = None
    product_type: Optional[Literal["food", "cosmetics"]] = None
    net_quantity: Optional[str] = None
    mrp: Optional[str] = None
    manufacturer_name: Optional[str] = None
    ingredients_raw: Optional[str] = None
    ingredients: list[str] = Field(default_factory=list)
    nutrition_per_100g: dict[str, float] = Field(default_factory=dict)
    serving_size: Optional[str] = None
    servings_per_pack: Optional[float] = None
    allergens: list[str] = Field(default_factory=list)
    fssai_license: Optional[str] = None
    veg_non_veg_mark: Optional[str] = None
    active_ingredients: list[str] = Field(default_factory=list)
    fragrance_and_allergens: list[str] = Field(default_factory=list)
    skin_or_hair_type: Optional[str] = None
    spf_or_pa_rating: Optional[str] = None
    cdsco_license: Optional[str] = None
    pao_months: Optional[str] = None
    directions_for_use: Optional[str] = None
    warnings_and_precautions: list[str] = Field(default_factory=list)
    food_compliance: Optional[dict[str, Any]] = None
    cosmetic_compliance: Optional[dict[str, Any]] = None
    extraction_notes: list[str] = Field(default_factory=list)
    score_assumptions: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    match_confidence: Literal["high", "medium", "low", "none"] = "none"

    @field_validator(
        "product_name",
        "brand",
        "sub_category",
        "manufacturer_name",
        "ingredients_raw",
        "serving_size",
        "fssai_license",
        "veg_non_veg_mark",
        "skin_or_hair_type",
        "spf_or_pa_rating",
        "cdsco_license",
        "pao_months",
        "directions_for_use",
        mode="before",
    )
    @classmethod
    def _clean_text(cls, value: Any) -> Optional[str]:
        return clean_nullable_scalar(_clean_scalar(value))

    @field_validator("mrp", mode="before")
    @classmethod
    def _clean_mrp(cls, value: Any) -> Optional[str]:
        return format_mrp_rupees(_clean_scalar(value))

    @field_validator("net_quantity", mode="before")
    @classmethod
    def _clean_qty(cls, value: Any) -> Optional[str]:
        return format_net_quantity(_clean_scalar(value))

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
        clean_name, clean_brand = clean_product_title_and_brand(self.product_name, self.brand)
        self.product_name = clean_name
        self.brand = clean_brand
        self.sources = build_clean_sources(self.sources, self.source_urls)
        detected = detect_product_type(
            {
                "product_name": self.product_name,
                "brand": self.brand,
                "ingredients": self.ingredients,
                "active_ingredients": self.active_ingredients,
                "nutrition_per_100g": self.nutrition_per_100g,
                "product_type": self.product_type,
                "category": self.category or self.sub_category,
            }
        )
        ptype = detected or self.product_type or normalize_product_type(self.category)
        self.product_type = ptype
        self.category = to_internal_category(ptype)
        if ptype == "cosmetics":
            self.nutrition_per_100g = {}
            self.serving_size = None
            self.servings_per_pack = None
            self.allergens = []
            self.fssai_license = None
            self.veg_non_veg_mark = None
            self.food_compliance = None
            self.score_assumptions = []
        elif ptype == "food":
            self.active_ingredients = []
            self.fragrance_and_allergens = []
            self.skin_or_hair_type = None
            self.spf_or_pa_rating = None
            self.cdsco_license = None
            self.pao_months = None
            self.directions_for_use = None
            self.warnings_and_precautions = []
            self.cosmetic_compliance = None
        return self

    @field_validator("ingredients", mode="before")
    @classmethod
    def _clean_ingredients(cls, value: Any) -> list[str]:
        return sanitize_ingredients_list(value)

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
        if low in {"high", "medium", "low", "none"}:
            return low
        return "none"


async def _search_tavily(
    query: str,
    api_key: str,
    *,
    max_results: int = _TAVILY_MAX_RESULTS,
    include_raw_content: Any = "markdown",
) -> list[dict[str, str]]:
<<<<<<< HEAD
    capped_results = max(1, min(int(max_results), 3))
=======
    capped_results = max(1, min(int(max_results), _TAVILY_MAX_RESULTS))
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    payload = {
        "api_key": api_key.strip(),
        "query": query,
        "max_results": capped_results,
        "search_depth": "basic",
        "country": "india",
        "include_answer": False,
        "include_raw_content": include_raw_content,
    }
    try:
        async with borrow_async_client(timeout=_TAVILY_TIMEOUT_SECONDS) as client:
            resp = await asyncio.wait_for(
                client.post("https://api.tavily.com/search", json=payload),
                timeout=_TAVILY_TIMEOUT_SECONDS,
            )
            resp.raise_for_status()
            data = resp.json()
    except asyncio.TimeoutError:
        logger.warning("Tavily search timed out after %.1fs", _TAVILY_TIMEOUT_SECONDS)
        return []
    except httpx.HTTPStatusError as exc:
        logger.warning("Tavily search failed with HTTP status %d", exc.response.status_code)
        return []
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Tavily search failed (%s)", type(exc).__name__)
        return []

    results = data.get("results")
    if not isinstance(results, list):
        return []
    snippets: list[dict[str, str]] = []
    for item in results:
        if not isinstance(item, Mapping):
            continue
        if is_blocked_search_result(item):
            continue
        url = str(item.get("url") or "").strip()
        title = str(item.get("title") or "").strip()
        content = str(item.get("content") or "").strip()
        raw_md = str(item.get("raw_content") or "").strip()[:_MAX_PAGE_BODY_CHARS]
        if url and (title or content or raw_md):
            entry: dict[str, str] = {
                "title": title,
                "url": url,
                "snippet": (content or raw_md)[:_MAX_SNIPPET_BODY_CHARS],
            }
            if raw_md:
                entry["raw_content"] = raw_md
            snippets.append(entry)
            if len(snippets) >= capped_results:
                break
    return snippets


async def _search_serper(
    query: str,
    api_key: str,
    *,
    max_results: int = 4,
) -> list[dict[str, str]]:
    headers = {"X-API-KEY": api_key.strip(), "Content-Type": "application/json"}
    payload = {"q": query, "gl": "in", "num": max_results}
    try:
        async with borrow_async_client(timeout=_SEARCH_TIMEOUT_SECONDS) as client:
            resp = await asyncio.wait_for(
                client.post(
                    "https://google.serper.dev/search",
                    headers=headers,
                    json=payload,
                ),
                timeout=_SEARCH_TIMEOUT_SECONDS,
            )
            resp.raise_for_status()
            data = resp.json()
    except asyncio.TimeoutError:
        logger.warning("Serper search timed out after %.1fs", _SEARCH_TIMEOUT_SECONDS)
        return []
    except httpx.HTTPStatusError as exc:
        logger.warning("Serper search failed with HTTP status %d", exc.response.status_code)
        return []
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Serper search failed (%s)", type(exc).__name__)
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
        logger.warning("ddgs search failed (%s)", type(exc).__name__)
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
    max_results: int = _TAVILY_MAX_RESULTS,
    max_tavily_queries: int = 1,
    include_raw_content: Any = "markdown",
) -> list[dict[str, str]]:
    """Run web search across Tavily -> Serper -> ddgs with fall-through on provider failures."""
    collected: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    tavily_calls = 0
    tavily_cap = max(1, min(int(max_tavily_queries), 2))
    effective_max = max(1, min(int(max_results), _TAVILY_MAX_RESULTS))
    has_tavily = bool(tavily_api_key and tavily_api_key.strip())
    has_serper = bool(serper_api_key and serper_api_key.strip())

    for query in queries:
        if not query.strip():
            continue
        batch: list[dict[str, str]] = []
        if has_tavily and tavily_calls < tavily_cap:
            tavily_calls += 1
            batch = await _search_tavily(
                query,
                tavily_api_key,
                max_results=effective_max,
                include_raw_content=include_raw_content,
            )
        if not batch and has_serper:
            batch = await _search_serper(
                query, serper_api_key, max_results=effective_max
            )
        if not batch:
            batch = await asyncio.to_thread(_ddgs_search_sync, query, effective_max)

        for item in batch:
            if is_blocked_search_result(item):
                continue
            url = item.get("url", "")
            if url and url not in seen_urls:
                seen_urls.add(url)
                collected.append(item)
                if len(collected) >= effective_max:
                    return collected
        if tavily_calls >= tavily_cap and collected:
            return collected
    return collected


def build_web_search_queries(
    *,
    barcode: Optional[str] = None,
    brand: Optional[str] = None,
    product_name: Optional[str] = None,
    domain: Optional[str] = None,
    is_indian: bool = False,
    include_site_scope: bool = False,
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
    norm_domain = normalize_product_type(domain)
    india_flag = is_indian or (clean_code.startswith("890") if clean_code else False)
    india_suffix = " India" if india_flag else ""
    base_terms = " ".join(
        part
        for part in (
            f'"{clean_code}"' if clean_code else "",
            clean_brand,
            clean_name,
        )
        if part
    ).strip()

    if include_site_scope and base_terms:
        # Single-shot India query (Tavily country="india" already prioritizes top Indian retail domains without cascade latency).
        if norm_domain == "cosmetics":
            queries.append(f"{base_terms} ingredients INCI mrp net quantity India")
        else:
            queries.append(f"{base_terms} ingredients nutrition facts fssai mrp India")
        return list(dict.fromkeys(queries))

    if norm_domain == "cosmetics":
        if clean_code and (clean_brand or clean_name):
            identity = " ".join(part for part in (clean_brand, clean_name) if part)
            queries.append(f'"{clean_code}" {identity} ingredients INCI mrp{india_suffix}')
        elif clean_code:
            queries.append(f'"{clean_code}" ingredients INCI mrp{india_suffix}')
        if clean_code:
            queries.append(f'"{clean_code}"')
        if clean_name:
            base = f'"{clean_brand}" "{clean_name}"' if clean_brand else f'"{clean_name}"'
            queries.append(f"{base} ingredients INCI mrp cdsco{india_suffix}")
        return list(dict.fromkeys(queries))

    if clean_code and (clean_brand or clean_name):
        # Single high-recall primary query combining barcode + discovered identity for 1-credit Tavily searches.
        identity = " ".join(part for part in (clean_brand, clean_name) if part)
        queries.append(f'"{clean_code}" {identity} ingredients nutrition mrp')
    elif clean_code:
        queries.append(f'"{clean_code}" ingredients nutrition mrp{india_suffix}')

    if clean_code:
        queries.append(f'"{clean_code}"')
    if clean_name:
        base = f'"{clean_brand}" "{clean_name}"' if clean_brand else f'"{clean_name}"'
        queries.append(f"{base} ingredients nutrition")
        if india_suffix:
            queries.append(f"{base} ingredients nutrition fssai mrp India")
    elif clean_code and india_suffix:
        queries.append(f'"{clean_code}" ingredients nutrition fssai mrp India')
    return list(dict.fromkeys(queries))


def _domain_schema_to_web_extraction(
    schema_obj: FoodExtractionSchema | CosmeticExtractionSchema,
    *,
    fallback_urls: Sequence[str],
) -> WebProductExtraction:
    """Convert FoodExtractionSchema or CosmeticExtractionSchema into WebProductExtraction."""
    urls = list(schema_obj.source_urls or []) or list(fallback_urls)[:5]
    raw_conf = schema_obj.match_confidence
    conf: Literal["high", "medium", "low", "none"] = (
        raw_conf if raw_conf in {"high", "medium", "low"} else "none"
    )
    if isinstance(schema_obj, FoodExtractionSchema):
        from safescan_engines.nutrition_defaults import apply_category_nutrition_defaults

        nutr_dict = schema_obj.nutrition_per_100g.to_nutriments_dict() if schema_obj.nutrition_per_100g else {}
        comp = schema_obj.food_compliance
        default_payload: dict[str, Any] = {
            "product_type": "food",
            "product_name": schema_obj.product_name,
            "brand": schema_obj.brand,
            "category": schema_obj.category,
            "ingredients": list(schema_obj.ingredients),
            "ingredients_raw": schema_obj.ingredients_raw,
            "nutrition_per_100g": dict(nutr_dict),
            "score_assumptions": list(schema_obj.score_assumptions),
        }
        apply_category_nutrition_defaults(default_payload, is_web_sourced=True)
        nutr_dict = dict(default_payload.get("nutrition_per_100g") or {})
        merged_assumptions = list(
            dict.fromkeys([*schema_obj.score_assumptions, *(default_payload.get("score_assumptions") or [])])
        )
        return WebProductExtraction(
            product_name=schema_obj.product_name,
            brand=schema_obj.brand,
            category="food",
            sub_category=schema_obj.category,
            product_type="food",
            net_quantity=comp.net_quantity,
            mrp=comp.mrp,
            manufacturer_name=comp.manufacturer_name,
            ingredients_raw=schema_obj.ingredients_raw,
            ingredients=list(schema_obj.ingredients),
            nutrition_per_100g=nutr_dict,
            serving_size=schema_obj.nutrition_per_100g.serving_size if schema_obj.nutrition_per_100g else None,
            servings_per_pack=(
                schema_obj.nutrition_per_100g.servings_per_pack if schema_obj.nutrition_per_100g else None
            ),
            allergens=list(schema_obj.allergens),
            fssai_license=comp.fssai_license,
            veg_non_veg_mark=comp.veg_non_veg_mark,
            food_compliance=comp.model_dump(exclude_none=True),
            extraction_notes=list(schema_obj.extraction_notes),
            score_assumptions=merged_assumptions,
            source_urls=urls,
            match_confidence=conf,
        )
    comp_c = schema_obj.cosmetic_compliance
    return WebProductExtraction(
        product_name=schema_obj.product_name,
        brand=schema_obj.brand,
        category="cosmetic",
        sub_category=schema_obj.category,
        product_type="cosmetics",
        net_quantity=comp_c.net_quantity,
        mrp=comp_c.mrp,
        manufacturer_name=comp_c.manufacturer_name,
        ingredients_raw=schema_obj.ingredients_raw,
        ingredients=list(schema_obj.ingredients),
        active_ingredients=list(schema_obj.active_ingredients),
        fragrance_and_allergens=list(schema_obj.fragrance_and_allergens),
        skin_or_hair_type=schema_obj.skin_or_hair_type,
        spf_or_pa_rating=schema_obj.spf_or_pa_rating,
        cdsco_license=comp_c.cdsco_license,
        pao_months=comp_c.pao_months,
        directions_for_use=comp_c.directions_for_use,
        warnings_and_precautions=list(comp_c.warnings_and_precautions),
        cosmetic_compliance=comp_c.model_dump(exclude_none=True),
        extraction_notes=list(schema_obj.extraction_notes),
        source_urls=urls,
        match_confidence=conf,
    )


def _parse_web_domain_or_legacy(
    raw_obj: Any,
    *,
    domain: Literal["food", "cosmetics"],
    fallback_urls: Sequence[str],
) -> WebProductExtraction:
    if not isinstance(raw_obj, Mapping):
        raise ValueError("Web extraction response must be a JSON object")
    domain_markers = {
        "food_compliance",
        "cosmetic_compliance",
        "active_ingredients",
        "fragrance_and_allergens",
        "skin_or_hair_type",
        "spf_or_pa_rating",
        "allergens",
        "ingredients_raw",
    }
    nutr_raw = raw_obj.get("nutrition_per_100g")
    has_nested_domain = any(k in raw_obj for k in domain_markers) or (
        isinstance(nutr_raw, Mapping)
        and any(k in nutr_raw for k in ("serving_size", "servings_per_pack", "total_fat_g", "total_sugars_g"))
    )
    if has_nested_domain or raw_obj.get("product_type") in ("food", "cosmetics"):
        try:
            schema_obj = parse_domain_extraction_dict(dict(raw_obj), domain)
            return _domain_schema_to_web_extraction(schema_obj, fallback_urls=fallback_urls)
        except Exception:
            pass
    return WebProductExtraction.model_validate(raw_obj)


async def _classify_domain_with_llm_or_extract(
    *,
    targets: Sequence[Any],
    user_payload: str,
    max_retries: int,
    backoff_base_seconds: float,
    budget: Optional[ScanCallBudget] = None,
) -> tuple[Literal["food", "cosmetics"], Optional[dict[str, Any]]]:
    """Run lightweight domain classifier; if a mock directly returns extraction JSON, reuse it."""
    classified_domain: Optional[Literal["food", "cosmetics"]] = None
    passthrough_payload: Optional[dict[str, Any]] = None

    def _cls_validator(obj: Any) -> dict[str, Any]:
        if not isinstance(obj, Mapping):
            raise ValueError("Domain classifier output must be a JSON object")
        return dict(obj)

    res = await post_chat_json_async(
        targets=targets,
        messages=[
            {"role": "system", "content": DOMAIN_CLASSIFICATION_PROMPT},
            {"role": "user", "content": user_payload},
        ],
        max_retries=max_retries,
        backoff_base_seconds=backoff_base_seconds,
        repair_validator=_cls_validator,
        budget=budget,
        http_client_cls=httpx.AsyncClient,
    )
    if isinstance(res.parsed, dict):
        obj = res.parsed
        if any(k in obj for k in ("resolution_status", "extraction", "product_name", "ingredients")):
            passthrough_payload = obj
            classified_domain = detect_domain_from_inputs(
                category_hint=str(obj.get("product_type") or obj.get("category") or ""),
                product_name=str(obj.get("product_name") or ""),
            )
        else:
            raw_pt = str(obj.get("product_type") or obj.get("domain") or "").strip().casefold()
            if raw_pt in ("cosmetic", "cosmetics", "personal_care", "skincare", "haircare"):
                classified_domain = "cosmetics"
            elif raw_pt == "food":
                classified_domain = "food"
    return (classified_domain or "food"), passthrough_payload


async def extract_web_product_with_llm(
    *,
    barcode: Optional[str],
    brand: Optional[str],
    product_name: Optional[str],
    snippets: list[dict[str, str]],
    category_hint: Optional[str] = None,
    catalog_context: Optional[Mapping[str, Any]] = None,
    ocr_text: Optional[str] = None,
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
    primary_timeout_seconds: float = GEMINI_PRIMARY_TIMEOUT_SECONDS,
    fallback_timeout_seconds: float = GEMINI_FALLBACK_TIMEOUT_SECONDS,
    max_retries: int = 0,
    backoff_base_seconds: float = 0.0,
    budget: Optional[ScanCallBudget] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    fallback_model: Optional[str] = None,
    base_url: Optional[str] = None,
) -> Optional[WebProductExtraction]:
<<<<<<< HEAD
    """Extract and confidence-check product data from compact web snippets via Gemini."""
=======
    """Extract and confidence-check product data from top web snippets via Gemini 2.5 Flash -> 2.0 Flash."""
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    if not snippets and not catalog_context and not (ocr_text and ocr_text.strip()):
        return None
    targets = build_provider_targets(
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
        cloudflare_base_url=cloudflare_base_url,
        primary_timeout_seconds=primary_timeout_seconds,
        fallback_timeout_seconds=fallback_timeout_seconds,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    )
    if not targets:
        return None

    safe_snippets = sanitize_web_snippets(
        snippets,
<<<<<<< HEAD
        max_snippets=4,
        max_body_chars=400,
=======
        max_snippets=_TAVILY_MAX_RESULTS,
        max_body_chars=_MAX_SNIPPET_BODY_CHARS,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
        max_total_chars=_MAX_TOTAL_LLM_CONTEXT_CHARS,
    )
    if not safe_snippets and not catalog_context and not (ocr_text and ocr_text.strip()):
        return None

    snippet_urls = [s["url"] for s in safe_snippets if s.get("url")]
    payload_dict: dict[str, Any] = {
        "target_barcode": barcode,
        "known_brand": brand,
        "known_product_name": product_name,
        "search_results": safe_snippets,
    }
    if catalog_context:
        payload_dict["catalog_record"] = dict(catalog_context)
    if ocr_text and ocr_text.strip():
        payload_dict["ocr_text"] = ocr_text.strip()[:1500]
    user_payload = json.dumps(payload_dict, ensure_ascii=False)

    domain = detect_domain_from_inputs(
        category_hint=category_hint,
        brand=brand,
        product_name=product_name,
        raw_text=ocr_text,
        catalog_records=([catalog_context] if catalog_context else None),
        snippets=safe_snippets,
    )
    passthrough_obj: Optional[dict[str, Any]] = None
    if domain is None:
        domain, passthrough_obj = await _classify_domain_with_llm_or_extract(
            targets=targets,
            user_payload=user_payload,
            max_retries=max_retries,
            backoff_base_seconds=backoff_base_seconds,
            budget=budget,
        )

    parsed: Optional[WebProductExtraction] = None
    if passthrough_obj is not None:
        try:
            parsed = _parse_web_domain_or_legacy(passthrough_obj, domain=domain, fallback_urls=snippet_urls)
        except Exception:
            parsed = None

    if parsed is None:
        system_prompt, _schema_cls = select_domain_prompt_and_schema(domain)
        res = await post_chat_json_async(
            targets=targets,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_payload},
            ],
            max_retries=max_retries,
            backoff_base_seconds=backoff_base_seconds,
            repair_validator=lambda obj: _parse_web_domain_or_legacy(
                obj, domain=domain, fallback_urls=snippet_urls
            ),
            budget=budget,
            http_client_cls=httpx.AsyncClient,
        )
        parsed = res.parsed
        if parsed is None:
            if res.error:
                logger.warning("Web extraction LLM failed (%s)", res.error.split(":", 1)[0])
            return None

    # Automatic domain-flip re-extraction when domain flips from initial assumption
    if parsed.product_type in ("food", "cosmetics") and parsed.product_type != domain:
        flipped_domain: Literal["food", "cosmetics"] = parsed.product_type
        flipped_prompt, _ = select_domain_prompt_and_schema(flipped_domain)
        res_flip = await post_chat_json_async(
            targets=targets,
            messages=[
                {"role": "system", "content": flipped_prompt},
                {"role": "user", "content": user_payload},
            ],
            max_retries=max_retries,
            backoff_base_seconds=backoff_base_seconds,
            repair_validator=lambda obj: _parse_web_domain_or_legacy(
                obj, domain=flipped_domain, fallback_urls=snippet_urls
            ),
            budget=budget,
            http_client_cls=httpx.AsyncClient,
        )
        if res_flip.parsed is not None:
            parsed = res_flip.parsed

    if parsed.match_confidence == "none":
        return None
    if not parsed.source_urls:
        parsed = parsed.model_copy(
            update={
                "source_urls": snippet_urls[:5],
                "sources": build_clean_sources(parsed.sources, snippet_urls[:5]),
            }
        )
    elif not parsed.sources:
        parsed = parsed.model_copy(update={"sources": build_clean_sources(parsed.source_urls)})
    if not (
        parsed.product_name
        or parsed.ingredients
        or parsed.active_ingredients
        or parsed.nutrition_per_100g
        or parsed.net_quantity
        or parsed.mrp
        or parsed.manufacturer_name
    ):
        return None
    if parsed.product_type == "food":
        from safescan_engines.nutrition_defaults import apply_category_nutrition_defaults

        default_payload: dict[str, Any] = {
            "product_type": "food",
            "product_name": parsed.product_name,
            "brand": parsed.brand,
            "category": parsed.sub_category or parsed.category,
            "ingredients": list(parsed.ingredients),
            "ingredients_raw": parsed.ingredients_raw,
            "nutrition_per_100g": dict(parsed.nutrition_per_100g),
            "score_assumptions": list(parsed.score_assumptions),
        }
        apply_category_nutrition_defaults(default_payload, is_web_sourced=True)
        updated_nutr = default_payload.get("nutrition_per_100g")
        updated_assumptions = default_payload.get("score_assumptions")
        if updated_nutr or updated_assumptions:
            parsed = parsed.model_copy(
                update={
                    **({"nutrition_per_100g": dict(updated_nutr)} if updated_nutr else {}),
                    **({"score_assumptions": list(updated_assumptions)} if updated_assumptions else {}),
                }
            )
    return parsed


async def extract_web_product_with_openrouter(
    *,
    barcode: Optional[str],
    brand: Optional[str],
    product_name: Optional[str],
    snippets: list[dict[str, str]],
    api_key: Optional[str],
    model: str = DEFAULT_GROQ_MODEL,
    base_url: str = DEFAULT_GROQ_BASE_URL,
    **kwargs: Any,
) -> Optional[WebProductExtraction]:
    """Backwards-compatible alias for extract_web_product_with_llm."""
    return await extract_web_product_with_llm(
        barcode=barcode,
        brand=brand,
        product_name=product_name,
        snippets=snippets,
        api_key=api_key,
        model=model,
        base_url=base_url,
        **kwargs,
    )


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
        elif key in {"sugars_g", "sugars_100g", "total_sugars_g"}:
            nutriments["sugars_100g"] = val
        elif key in {"added_sugars_g", "added-sugars_100g"}:
            nutriments["added-sugars_100g"] = val
        elif key in {"trans_fat_g", "trans-fat_100g"}:
            nutriments["trans-fat_100g"] = val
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
    is_cosmetic = extraction.product_type == "cosmetics"
    effective_nutriments = {} if is_cosmetic else nutriments
    web_fields = [
        f
        for f, v in (
            ("product_name", extraction.product_name),
            ("brands", extraction.brand),
            ("quantity", extraction.net_quantity),
            ("listed_price", extraction.mrp),
            ("ingredients_text", extraction.ingredients),
            ("nutriments", effective_nutriments),
        )
        if v
    ]
    payload: dict[str, Any] = {
        "code": barcode,
        "product_name": extraction.product_name,
        "brands": extraction.brand,
        "category": extraction.category,
        "sub_category": extraction.sub_category,
        "product_type": extraction.product_type,
        "quantity": extraction.net_quantity,
        "serving_size": None if is_cosmetic else extraction.serving_size,
        "listed_price": extraction.mrp,
        "_safescan_listed_price": extraction.mrp,
        "ingredients_text": ", ".join(extraction.ingredients) if extraction.ingredients else extraction.ingredients_raw,
        "nutriments": effective_nutriments,
        "allergens_tags": [] if is_cosmetic else extraction.allergens,
        "veg_non_veg_mark": None if is_cosmetic else extraction.veg_non_veg_mark,
        "_safescan_ingredients_raw": extraction.ingredients_raw,
        "_safescan_allergens": [] if is_cosmetic else extraction.allergens,
        "_safescan_fssai_license": None if is_cosmetic else extraction.fssai_license,
        "_safescan_food_compliance": None if is_cosmetic else extraction.food_compliance,
        "_safescan_active_ingredients": extraction.active_ingredients if is_cosmetic else [],
        "_safescan_fragrance_and_allergens": extraction.fragrance_and_allergens if is_cosmetic else [],
        "_safescan_skin_or_hair_type": extraction.skin_or_hair_type if is_cosmetic else None,
        "_safescan_spf_or_pa_rating": extraction.spf_or_pa_rating if is_cosmetic else None,
        "_safescan_cdsco_license": extraction.cdsco_license if is_cosmetic else None,
        "_safescan_pao_months": extraction.pao_months if is_cosmetic else None,
        "_safescan_directions_for_use": extraction.directions_for_use if is_cosmetic else None,
        "_safescan_warnings_and_precautions": extraction.warnings_and_precautions if is_cosmetic else [],
        "_safescan_cosmetic_compliance": extraction.cosmetic_compliance if is_cosmetic else None,
        "_safescan_extraction_notes": extraction.extraction_notes,
        "_safescan_score_assumptions": extraction.score_assumptions if not is_cosmetic else [],
        "_safescan_is_indian_product": is_indian_market_product(
            barcode=barcode,
            brand=extraction.brand,
            record={"product_name": extraction.product_name, "brands": extraction.brand},
        ),
        "_safescan_source": "web_search",
        "_safescan_source_urls": extraction.source_urls,
        "sources": build_clean_sources(extraction.sources, extraction.source_urls),
        "_safescan_match_confidence": extraction.match_confidence,
        "_safescan_inferred_category": extraction.sub_category or extraction.category,
        "_safescan_web_fields": web_fields,
        "_safescan_web_timings": getattr(extraction, "_timings", None),
    }
    return {k: v for k, v in payload.items() if v not in (None, "", [], {})}


def _clean_product_name_candidate(product_name: Optional[str]) -> str:
    clean_name = (product_name or "").strip()
    if clean_name.casefold() in {"unknown", "unknown product", "unidentified", "null", "none"}:
        return ""
    return clean_name


_BARCODE_DIR_TITLE_RE = re.compile(
    r"^(?:barcode|ean|gtin|upc)?\s*\d{8,14}\b|barcode\s+lookup|ean\s+search|product\s+not\s+found",
    re.IGNORECASE,
)


def _extract_identity_from_stage1_snippets(
    snippets: Sequence[Mapping[str, Any]],
    *,
    barcode: Optional[str] = None,
) -> tuple[Optional[str], Optional[str]]:
    """Extract candidate (brand, product_name) from Stage 1 barcode-identification snippets."""
    clean_code = (barcode or "").strip()
    for item in snippets or ():
        if is_blocked_search_result(item):
            continue
        raw_title = str(item.get("title") or "").strip()
        if not raw_title or _BARCODE_DIR_TITLE_RE.search(raw_title):
            continue
        cleaned_title, _ = clean_product_title_and_brand(raw_title, None)
        if not cleaned_title:
            continue
        if clean_code:
            cleaned_title = re.sub(rf"\b{re.escape(clean_code)}\b", "", cleaned_title).strip(" |-–:,")
        if len(cleaned_title) < 3 or cleaned_title.isdigit():
            continue
        resolved_brand: Optional[str] = None
        body = str(item.get("snippet") or item.get("content") or "")
        brand_match = re.search(r"\bBrand\s*:\s*([A-Za-z0-9'&.\- ]{2,30})", body, re.IGNORECASE)
        if brand_match:
            resolved_brand = clean_nullable_scalar(brand_match.group(1).strip(" .,|;-"))
        return resolved_brand, cleaned_title
    return None, None


async def _search_two_stage_if_barcode_only(
    *,
    barcode: Optional[str],
    brand: Optional[str],
    product_name: Optional[str],
    category_hint: Optional[str],
    pre_domain: Optional[str],
    tavily_api_key: Optional[str],
    serper_api_key: Optional[str],
    fallback_queries: list[str],
    diagnostics: Optional[dict[str, Any]] = None,
) -> tuple[list[dict[str, str]], Optional[str], Optional[str], str]:
    """Run Stage 1 (barcode -> product name) + Stage 2 (name -> ingredients markdown) when name is unknown."""
    clean_code = (barcode or "").strip()
    clean_brand = (brand or "").strip() or None
    clean_name = _clean_product_name_candidate(product_name) or None

    if clean_code and not clean_name:
        stage1_query = f'"{clean_code}"'
        stage1_snippets = await search_web_snippets(
            [stage1_query],
            tavily_api_key=tavily_api_key,
            serper_api_key=serper_api_key,
            max_results=3,
            max_tavily_queries=1,
            include_raw_content=False,
        )
        has_stage1_raw_ingredients = any(
            len(str(s.get("raw_content") or "").strip()) >= 80
            and _INGREDIENT_SIGNAL_RE.search(str(s.get("raw_content") or ""))
            for s in stage1_snippets
        )
        s1_brand, s1_name = _extract_identity_from_stage1_snippets(stage1_snippets, barcode=clean_code)
        eff_brand = clean_brand or s1_brand
        eff_name = s1_name
        if eff_name and not has_stage1_raw_ingredients:
            inferred_domain = (
                normalize_product_type(pre_domain)
                or normalize_product_type(category_hint)
                or detect_domain_from_inputs(
                    category_hint=category_hint,
                    brand=eff_brand,
                    product_name=eff_name,
                    snippets=stage1_snippets,
                )
            )
            stage2_query = build_ingredient_discovery_query(
                brand=eff_brand,
                product_name=eff_name,
                barcode=None,
                domain=inferred_domain,
                category_hint=category_hint,
            )
            stage2_raw = await search_web_snippets(
                [stage2_query],
                tavily_api_key=tavily_api_key,
                serper_api_key=serper_api_key,
                max_results=_TAVILY_MAX_RESULTS,
                max_tavily_queries=1,
                include_raw_content="markdown",
            )
            enriched_s2 = await enrich_snippets_with_full_pages(
                stage2_raw,
                max_pages=_MAX_PAGES_TO_FETCH,
                timeout_seconds=_PAGE_FETCH_TIMEOUT_SECONDS,
                max_chars=_MAX_PAGE_BODY_CHARS,
            )
            filtered_s2 = filter_ingredient_search_results(enriched_s2, min_chars=150)
            if filtered_s2:
                if diagnostics is not None:
                    diagnostics["query"] = stage2_query
                    diagnostics["hits"] = len(filtered_s2)
                return filtered_s2, eff_brand, eff_name, stage2_query

        enriched_s1 = await enrich_snippets_with_full_pages(
            stage1_snippets,
            max_pages=_MAX_PAGES_TO_FETCH,
            timeout_seconds=_PAGE_FETCH_TIMEOUT_SECONDS,
            max_chars=_MAX_PAGE_BODY_CHARS,
        )
        filtered_s1 = filter_ingredient_search_results(enriched_s1, min_chars=150)
        used_query = stage1_query
        if filtered_s1:
            if diagnostics is not None:
                diagnostics["query"] = used_query
                diagnostics["hits"] = len(filtered_s1)
            return filtered_s1, eff_brand, eff_name, used_query
        # Final fallback to fallback_queries if Stage 1 returned nothing usable
        if not fallback_queries:
            if diagnostics is not None:
                diagnostics["query"] = used_query
                diagnostics["hits"] = 0
            return [], eff_brand, eff_name, used_query

    used_query = fallback_queries[0] if fallback_queries else ""
    snippets = await search_web_snippets(
        fallback_queries,
        tavily_api_key=tavily_api_key,
        serper_api_key=serper_api_key,
        max_results=_TAVILY_MAX_RESULTS,
        max_tavily_queries=1,
        include_raw_content="markdown",
    )
    if not snippets:
        if diagnostics is not None:
            diagnostics["query"] = used_query
            diagnostics["hits"] = 0
        return [], clean_brand, clean_name, used_query

    enriched = await enrich_snippets_with_full_pages(
        snippets,
        max_pages=_MAX_PAGES_TO_FETCH,
        timeout_seconds=_PAGE_FETCH_TIMEOUT_SECONDS,
        max_chars=_MAX_PAGE_BODY_CHARS,
    )
    filtered = filter_ingredient_search_results(enriched, min_chars=150)
    if diagnostics is not None:
        diagnostics["query"] = used_query
        diagnostics["hits"] = len(filtered)
    return filtered, clean_brand, clean_name, used_query


async def lookup_product_on_web_async(
    *,
    barcode: Optional[str] = None,
    brand: Optional[str] = None,
    product_name: Optional[str] = None,
    category_hint: Optional[str] = None,
    catalog_context: Optional[Mapping[str, Any]] = None,
    ocr_text: Optional[str] = None,
    gemini_api_key: Optional[str] = None,
    tavily_api_key: Optional[str] = None,
    serper_api_key: Optional[str] = None,
    gemini_api_key: Optional[str] = None,
    gemini_base_url: Optional[str] = None,
    gemini_primary_model: Optional[str] = None,
    gemini_fallback_model: Optional[str] = None,
    groq_api_key: Optional[str] = None,
    groq_model: Optional[str] = None,
    groq_base_url: Optional[str] = None,
    cloudflare_account_id: Optional[str] = None,
    cloudflare_api_token: Optional[str] = None,
    cloudflare_model: str = DEFAULT_CLOUDFLARE_MODEL,
    cloudflare_base_url: Optional[str] = None,
    openrouter_api_key: Optional[str] = None,
    openrouter_model: Optional[str] = None,
    openrouter_base_url: Optional[str] = None,
    use_cache: bool = False,
    diagnostics: Optional[dict[str, Any]] = None,
) -> Optional[WebProductExtraction]:
    """Search the open web and extract grounded product metadata with strict confidence checks."""
<<<<<<< HEAD
    effective_gemini_key = gemini_api_key
    targets = build_provider_targets(
        gemini_api_key=effective_gemini_key,
=======
    effective_api_key = gemini_api_key if gemini_api_key is not None else openrouter_api_key
    targets = build_provider_targets(
        gemini_api_key=effective_api_key,
        gemini_base_url=gemini_base_url,
        gemini_primary_model=gemini_primary_model,
        gemini_fallback_model=gemini_fallback_model,
        model=openrouter_model,
        base_url=openrouter_base_url,
        groq_api_key=groq_api_key,
        groq_base_url=groq_base_url,
        groq_model=groq_model,
        cloudflare_account_id=cloudflare_account_id,
        cloudflare_api_token=cloudflare_api_token,
        cloudflare_model=cloudflare_model,
        cloudflare_base_url=cloudflare_base_url,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    )
    if not targets:
        return None
    cache_key: Optional[tuple[str, ...]] = None
    if use_cache:
        cache_key = (
            "web_lookup",
            _norm_cache_token(barcode),
            _norm_cache_token(brand),
            _norm_cache_token(product_name),
            _norm_cache_token(category_hint),
            targets[0].namespace,
        )
        cached_ext = _WEB_LOOKUP_CACHE.get(cache_key)
        if cached_ext is not None:
            logger.info("[SEARCH] step=web_lookup_cache_hit key=%s", cache_key[1] or cache_key[3])
            if diagnostics is not None:
                cached_diag = getattr(cached_ext, "_diag", None)
                if isinstance(cached_diag, Mapping):
                    diagnostics.update(cached_diag)
            return cached_ext
    pre_domain = detect_domain_from_inputs(
        category_hint=category_hint,
        brand=brand,
        product_name=product_name,
    )
    indian_market = is_indian_market_product(barcode=barcode, brand=brand, record={"product_name": product_name})
    queries = build_web_search_queries(
        barcode=barcode,
        brand=brand,
        product_name=product_name,
        domain=pre_domain,
        is_indian=indian_market,
        include_site_scope=bool(pre_domain in {"food", "cosmetics"} or indian_market),
    )
    if not queries:
        return None
    t_web_start = time.perf_counter()
    enriched_snippets, resolved_brand, resolved_name, active_query = await _search_two_stage_if_barcode_only(
        barcode=barcode,
        brand=brand,
        product_name=product_name,
        category_hint=category_hint,
        pre_domain=pre_domain,
        tavily_api_key=tavily_api_key,
        serper_api_key=serper_api_key,
        fallback_queries=queries,
        diagnostics=diagnostics,
    )
    if not enriched_snippets:
        return None
    web_search_ms = round((time.perf_counter() - t_web_start) * 1000, 1)

    t_llm_start = time.perf_counter()
    extraction = await extract_web_product_with_llm(
        barcode=barcode,
        brand=resolved_brand or brand,
        product_name=resolved_name or product_name,
        category_hint=category_hint or pre_domain,
        catalog_context=catalog_context,
        ocr_text=ocr_text,
        snippets=enriched_snippets,
<<<<<<< HEAD
        gemini_api_key=effective_gemini_key,
=======
        gemini_api_key=effective_api_key,
        gemini_base_url=gemini_base_url,
        gemini_primary_model=gemini_primary_model,
        gemini_fallback_model=gemini_fallback_model,
        model=openrouter_model,
        base_url=openrouter_base_url,
        groq_api_key=groq_api_key,
        groq_model=groq_model,
        groq_base_url=groq_base_url,
        cloudflare_account_id=cloudflare_account_id,
        cloudflare_api_token=cloudflare_api_token,
        cloudflare_model=cloudflare_model,
        cloudflare_base_url=cloudflare_base_url,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    )
    llm_ms = round((time.perf_counter() - t_llm_start) * 1000, 1)
    logger.info(
        "[TIMING] pipeline=web_lookup barcode=%s web_search_ms=%.1f llm_ms=%.1f",
        barcode or "-",
        web_search_ms,
        llm_ms,
    )
    if extraction is not None:
        object.__setattr__(
            extraction,
            "_timings",
            {"web_search_ms": web_search_ms, "llm_ms": llm_ms},
        )
        object.__setattr__(
            extraction,
            "_diag",
            {"query": active_query, "hits": len(enriched_snippets)},
        )
        if use_cache and cache_key is not None:
            _WEB_LOOKUP_CACHE.set(cache_key, extraction)
    return extraction


_SINGLE_INGREDIENT_RE = re.compile(
    r"\b(?:"
    r"toned\s+milk|double\s+toned\s+milk|full\s+cream\s+milk|skimmed\s+milk|pasteuri[sz]ed.*milk|cow\s+milk|buffalo\s+milk|"
    r"curd|dahi|paneer|ghee|clarified\s+butter|honey|sugar|jaggery|gur|gud|"
    r"water|mineral\s+water|drinking\s+water|tea\s+leaves|coffee|rolled\s+oats|"
    r"roasted\s+peanuts|peanuts|almonds|cashews|olive\s+oil|mustard\s+oil|sunflower\s+oil|"
    r"coconut\s+oil|groundnut\s+oil|rice\s+bran\s+oil|atta|whole\s+wheat\s+flour|salt|eggs?"
    r")\b",
    re.IGNORECASE,
)


def ingredients_need_discovery(
    ingredients: Optional[Sequence[str]],
    *,
    product_name: Optional[str] = None,
    category: Optional[str] = None,
) -> bool:
    """Return True if ingredients are missing or suspiciously truncated (<=1 item on multi-ingredient goods)."""
    items = [str(item).strip() for item in (ingredients or ()) if str(item).strip()]
    if not items:
        return True
    if len(items) > 1:
        return False
    # Single-ingredient item: allow genuine pure single-ingredient foods, trigger for packaged multi-ingredient goods.
    norm_cat = normalize_product_type(category)
    if norm_cat == "cosmetics":
        return True
    blob = f"{product_name or ''} {items[0]}".strip()
    if _SINGLE_INGREDIENT_RE.search(blob):
        return False
    return True


def build_ingredient_discovery_query(
    *,
    brand: Optional[str] = None,
    product_name: Optional[str] = None,
    barcode: Optional[str] = None,
    domain: Optional[str] = None,
    category_hint: Optional[str] = None,
) -> str:
    """Build India-targeted, ingredient-dense query prioritizing static sites over raw EAN strings."""
    clean_brand = (brand or "").strip()
    clean_name = _clean_product_name_candidate(product_name)
    clean_code = (barcode or "").strip()

    parts: list[str] = []
    if clean_brand and (not clean_name or clean_brand.casefold() not in clean_name.casefold()):
        parts.append(clean_brand)
    if clean_name:
        parts.append(clean_name)
    if not parts:
        return f'"{clean_code}"' if clean_code else ""

    resolved_domain = (
        normalize_product_type(domain)
        or normalize_product_type(category_hint)
        or detect_domain_from_inputs(
            category_hint=category_hint,
            brand=clean_brand,
            product_name=clean_name,
        )
    )
    base = " ".join(parts)
    if resolved_domain == "cosmetics":
        return f"{base} ingredients INCI"
    return f"{base} ingredients nutrition India"


async def discover_missing_ingredients_async(
    *,
    barcode: Optional[str] = None,
    brand: Optional[str] = None,
    product_name: Optional[str] = None,
    category_hint: Optional[str] = None,
    catalog_context: Optional[Mapping[str, Any]] = None,
    ocr_text: Optional[str] = None,
    gemini_api_key: Optional[str] = None,
    tavily_api_key: Optional[str] = None,
    serper_api_key: Optional[str] = None,
    gemini_api_key: Optional[str] = None,
    gemini_base_url: Optional[str] = None,
    gemini_primary_model: Optional[str] = None,
    gemini_fallback_model: Optional[str] = None,
    groq_api_key: Optional[str] = None,
    groq_model: Optional[str] = None,
    groq_base_url: Optional[str] = None,
    cloudflare_account_id: Optional[str] = None,
    cloudflare_api_token: Optional[str] = None,
    cloudflare_model: str = DEFAULT_CLOUDFLARE_MODEL,
    cloudflare_base_url: Optional[str] = None,
    budget: Optional[ScanCallBudget] = None,
    use_cache: bool = True,
    diagnostics: Optional[dict[str, Any]] = None,
) -> Optional[WebProductExtraction]:
    """Run India-targeted web + domain-LLM lookup to discover missing/truncated ingredients & metadata."""
<<<<<<< HEAD
    targets = build_provider_targets(gemini_api_key=gemini_api_key)
=======
    targets = build_provider_targets(
        gemini_api_key=gemini_api_key,
        gemini_base_url=gemini_base_url,
        gemini_primary_model=gemini_primary_model,
        gemini_fallback_model=gemini_fallback_model,
        groq_api_key=groq_api_key,
        groq_base_url=groq_base_url,
        groq_model=groq_model,
        cloudflare_account_id=cloudflare_account_id,
        cloudflare_api_token=cloudflare_api_token,
        cloudflare_model=cloudflare_model,
        cloudflare_base_url=cloudflare_base_url,
    )
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    if not targets:
        return None

    pre_domain = detect_domain_from_inputs(
        category_hint=category_hint,
        brand=brand,
        product_name=product_name,
        raw_text=ocr_text,
        catalog_records=([catalog_context] if catalog_context else None),
    )
    cache_key: Optional[tuple[str, ...]] = None
    if use_cache:
        cache_key = (
            "ing_discovery",
            _norm_cache_token(barcode),
            _norm_cache_token(brand),
            _norm_cache_token(product_name),
            _norm_cache_token(pre_domain or category_hint),
            targets[0].namespace,
        )
        cached_ext = _WEB_LOOKUP_CACHE.get(cache_key)
        if cached_ext is not None:
            logger.info("[SEARCH] step=ingredient_discovery_cache_hit key=%s", cache_key[3] or cache_key[1])
            if diagnostics is not None:
                cached_diag = getattr(cached_ext, "_diag", None)
                if isinstance(cached_diag, Mapping):
                    diagnostics.update(cached_diag)
            return cached_ext

    query = build_ingredient_discovery_query(
        brand=brand,
        product_name=product_name,
        barcode=barcode,
        domain=pre_domain,
        category_hint=category_hint,
    )
    if not query:
        return None

    t_web_start = time.perf_counter()
    enriched_snippets, resolved_brand, resolved_name, active_query = await _search_two_stage_if_barcode_only(
        barcode=barcode,
        brand=brand,
        product_name=product_name,
        category_hint=category_hint,
        pre_domain=pre_domain,
        tavily_api_key=tavily_api_key,
        serper_api_key=serper_api_key,
        fallback_queries=[query],
        diagnostics=diagnostics,
    )
    if not enriched_snippets:
        return None
    web_search_ms = round((time.perf_counter() - t_web_start) * 1000, 1)

    t_llm_start = time.perf_counter()
    extraction = await extract_web_product_with_llm(
        barcode=barcode,
        brand=resolved_brand or brand,
        product_name=resolved_name or product_name,
        category_hint=category_hint or pre_domain,
        catalog_context=catalog_context,
        ocr_text=ocr_text,
        snippets=enriched_snippets,
        gemini_api_key=gemini_api_key,
<<<<<<< HEAD
=======
        gemini_base_url=gemini_base_url,
        gemini_primary_model=gemini_primary_model,
        gemini_fallback_model=gemini_fallback_model,
        groq_api_key=groq_api_key,
        groq_model=groq_model,
        groq_base_url=groq_base_url,
        cloudflare_account_id=cloudflare_account_id,
        cloudflare_api_token=cloudflare_api_token,
        cloudflare_model=cloudflare_model,
        cloudflare_base_url=cloudflare_base_url,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
        budget=budget,
    )
    llm_ms = round((time.perf_counter() - t_llm_start) * 1000, 1)
    logger.info(
        "[TIMING] pipeline=ingredient_discovery product=%s web_search_ms=%.1f llm_ms=%.1f",
        resolved_name or product_name or barcode or "-",
        web_search_ms,
        llm_ms,
    )
    if extraction is not None:
        if "Ingredients enriched via Indian product lookup" not in extraction.extraction_notes:
            extraction = extraction.model_copy(
                update={
                    "extraction_notes": [
                        *extraction.extraction_notes,
                        "Ingredients enriched via Indian product lookup",
                    ]
                }
            )
        object.__setattr__(
            extraction,
            "_diag",
            {"query": active_query, "hits": len(enriched_snippets)},
        )
        if use_cache and cache_key is not None:
            _WEB_LOOKUP_CACHE.set(cache_key, extraction)
    return extraction


def _brands_compatible(label_brand: Optional[str], web_brand: Optional[str]) -> bool:
    norm_a = " ".join((label_brand or "").casefold().split())
    norm_b = " ".join((web_brand or "").casefold().split())
    if not norm_a or not norm_b:
        return True
    if norm_a in norm_b or norm_b in norm_a:
        return True
    tokens_a = {tok for tok in norm_a.split() if len(tok) > 1}
    tokens_b = {tok for tok in norm_b.split() if len(tok) > 1}
    return bool(tokens_a and tokens_b and (tokens_a & tokens_b))


def _coerce_ingredients_list(raw_val: Any) -> list[str]:
    if isinstance(raw_val, list):
        return [str(item).strip() for item in raw_val if str(item).strip()]
    if isinstance(raw_val, str) and raw_val.strip():
        return split_ingredients(raw_val)
    return []


def coalesce_web_extraction_into_product_extraction(
    extraction: ProductExtractionResult,
    web_ext: Optional[WebProductExtraction],
    *,
    skip_if_truthy: Optional[Mapping[str, Any]] = None,
) -> tuple[ProductExtractionResult, dict[str, dict[str, Any]], bool]:
    """Non-destructively coalesce Indian web/LLM discovery into ProductExtractionResult."""
    if web_ext is None or not _brands_compatible(extraction.brand.value, web_ext.brand):
        return extraction, {}, False

    updates: dict[str, Any] = {}
    provenance: dict[str, dict[str, Any]] = {}
    source_url = (
        web_ext.sources[0]
        if web_ext.sources
        else (web_ext.source_urls[0] if web_ext.source_urls else None)
    )
    confidence: ConfidenceLevel = (
        web_ext.match_confidence
        if web_ext.match_confidence in {"high", "medium", "low"}
        else "medium"
    )
    guarded = skip_if_truthy or {}

    def _set_if_missing(field_name: str, web_val: Any, *, guard_existing: bool = False) -> None:
        if web_val is None or web_val == [] or web_val == {}:
            return
        current = getattr(extraction, field_name)
        cur_val = getattr(current, "value", None)
        if cur_val is not None and cur_val != [] and cur_val != {}:
            return
        if guard_existing and guarded.get(field_name):
            return
        updates[field_name] = ExtractedField(
            value=web_val,
            confidence=confidence,
            source="web_search",
            source_url=source_url,
        )
        provenance[field_name] = {
            "source": "web_search",
            "confidence": confidence,
            "source_url": source_url,
        }

    web_cat_raw = web_ext.category or web_ext.product_type
    web_cat = (
        "cosmetic"
        if isinstance(web_cat_raw, str) and "cosmetic" in web_cat_raw.casefold()
        else ("food" if isinstance(web_cat_raw, str) and "food" in web_cat_raw.casefold() else None)
    )
    _set_if_missing("category", web_cat)
    effective_cat = extraction.category.value or web_cat or "food"
    is_cosmetic = effective_cat == "cosmetic"

    _set_if_missing("brand", web_ext.brand)
    _set_if_missing("product_name", web_ext.product_name)
    _set_if_missing("sub_category", web_ext.sub_category)
    _set_if_missing("net_quantity", web_ext.net_quantity, guard_existing=True)
    _set_if_missing("mrp", web_ext.mrp, guard_existing=True)
    _set_if_missing("manufacturer_name", web_ext.manufacturer_name, guard_existing=True)

    current_ing = _coerce_ingredients_list(extraction.ingredients.value)
    web_ing = list(web_ext.ingredients or [])
    enriched_ingredients = False
    if web_ing and (not current_ing or (len(current_ing) <= 1 and len(web_ing) > len(current_ing))):
        updates["ingredients"] = ExtractedField(
            value=web_ing,
            confidence=confidence,
            source="web_search",
            source_url=source_url,
        )
        provenance["ingredients"] = {
            "source": "web_search",
            "confidence": confidence,
            "source_url": source_url,
        }
        enriched_ingredients = True
        if web_ext.ingredients_raw:
            updates["ingredients_raw"] = web_ext.ingredients_raw
    elif not extraction.ingredients_raw and web_ext.ingredients_raw:
        updates["ingredients_raw"] = web_ext.ingredients_raw

    if is_cosmetic:
        _set_if_missing("active_ingredients", web_ext.active_ingredients)
        _set_if_missing("fragrance_and_allergens", web_ext.fragrance_and_allergens)
        _set_if_missing("skin_or_hair_type", web_ext.skin_or_hair_type)
        _set_if_missing("spf_or_pa_rating", web_ext.spf_or_pa_rating)
        _set_if_missing("cdsco_license_number", web_ext.cdsco_license, guard_existing=True)
        _set_if_missing("pao_months", web_ext.pao_months, guard_existing=True)
        _set_if_missing("directions_for_use", web_ext.directions_for_use)
        _set_if_missing("warnings", web_ext.warnings_and_precautions)
    else:
        web_nutr = dict(web_ext.nutrition_per_100g or {})
        if web_nutr:
            cur_nutr = (
                dict(extraction.nutrition_per_100g.value)
                if isinstance(extraction.nutrition_per_100g.value, dict)
                else {}
            )
            merged_nutr = {**web_nutr, **cur_nutr}
            if merged_nutr != cur_nutr:
                updates["nutrition_per_100g"] = ExtractedField(
                    value=merged_nutr,
                    confidence=confidence,
                    source="web_search" if not cur_nutr else (extraction.nutrition_per_100g.source or "web_search"),
                    source_url=source_url,
                )
                if not cur_nutr:
                    provenance["nutrition_per_100g"] = {
                        "source": "web_search",
                        "confidence": confidence,
                        "source_url": source_url,
                    }
        _set_if_missing("serving_size", web_ext.serving_size)
        _set_if_missing("servings_per_pack", web_ext.servings_per_pack)
        _set_if_missing("allergens", web_ext.allergens)
        _set_if_missing("fssai_license_number", web_ext.fssai_license, guard_existing=True)
        _set_if_missing("veg_non_veg_mark", web_ext.veg_non_veg_mark, guard_existing=True)
        _set_if_missing("warnings", web_ext.warnings_and_precautions)

    if web_ext.food_compliance and not extraction.food_compliance and not is_cosmetic:
        updates["food_compliance"] = web_ext.food_compliance
    if web_ext.cosmetic_compliance and not extraction.cosmetic_compliance and is_cosmetic:
        updates["cosmetic_compliance"] = web_ext.cosmetic_compliance

    notes = list(extraction.extraction_notes)
    for note in web_ext.extraction_notes or []:
        if note and note not in notes:
            notes.append(note)
    if enriched_ingredients and "Ingredients enriched via Indian product lookup" not in notes:
        notes.append("Ingredients enriched via Indian product lookup")
    if notes != extraction.extraction_notes:
        updates["extraction_notes"] = notes

    web_assumptions = list(web_ext.score_assumptions or [])
    if web_assumptions:
        merged_assumptions = list(dict.fromkeys([*extraction.score_assumptions, *web_assumptions]))
        if merged_assumptions != extraction.score_assumptions:
            updates["score_assumptions"] = merged_assumptions

    if not updates:
        return extraction, {}, False
    return extraction.model_copy(update=updates), provenance, enriched_ingredients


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
    expected_kind: Literal["str", "category", "list", "str_list", "dict", "veg", "float", "json_dict"],
    default_source: str = "web_search",
) -> ExtractedField[Any]:
    if not isinstance(raw_entry, Mapping) or expected_kind in {"dict", "json_dict"} and "value" not in raw_entry:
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
        val = clean_nullable_scalar(_clean_scalar(raw_val))
    elif expected_kind == "category":
        c = clean_nullable_scalar(_clean_scalar(raw_val))
        if c:
            val = to_internal_category(normalize_product_type(c))
    elif expected_kind == "list":
        val = sanitize_ingredients_list(raw_val)
        if not val:
            val = None
    elif expected_kind == "str_list":
        if isinstance(raw_val, list):
            val = [cleaned for x in raw_val if (cleaned := clean_nullable_scalar(_clean_scalar(x)))]
        elif isinstance(raw_val, str):
            val = [cleaned for part in raw_val.split(",") if (cleaned := clean_nullable_scalar(part))]
        if not val:
            val = None
    elif expected_kind == "dict":
        if isinstance(raw_val, Mapping):
            raw_dict = dict(raw_val)
            if "total_fat_g" in raw_dict and "fat_g" not in raw_dict:
                raw_dict["fat_g"] = raw_dict["total_fat_g"]
            if "total_sugars_g" in raw_dict and "sugars_g" not in raw_dict:
                raw_dict["sugars_g"] = raw_dict["total_sugars_g"]
            norm = normalize_nutrition_units(raw_dict)
            val = norm or None
    elif expected_kind == "json_dict":
        if isinstance(raw_val, Mapping) and raw_val:
            val = dict(raw_val)
    elif expected_kind == "veg":
        v = _clean_scalar(raw_val)
        if v and v.casefold() in {"veg", "non_veg", "egg", "vegan"}:
            val = v.casefold()
    elif expected_kind == "float":
        if not isinstance(raw_val, bool):
            try:
                num = float(re.sub(r"[^\d.\-]", "", str(raw_val))) if isinstance(raw_val, str) else float(raw_val)
                if num > 0:
                    val = num
            except (TypeError, ValueError):
                val = None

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
        # Also accept flat domain-schema JSON directly if returned without outer wrapper.
        if raw_obj.get("product_name") or raw_obj.get("ingredients"):
            ext_dict = raw_obj
        else:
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
    food_comp_raw = ext_dict.get("food_compliance") if isinstance(ext_dict.get("food_compliance"), Mapping) else {}
    cosm_comp_raw = ext_dict.get("cosmetic_compliance") if isinstance(ext_dict.get("cosmetic_compliance"), Mapping) else {}
    nutr_raw = ext_dict.get("nutrition_per_100g")
    nutr_meta = nutr_raw if isinstance(nutr_raw, Mapping) else {}

    cat_ef = _coerce_extracted_field(
        ext_dict.get("category") or ext_dict.get("product_type"),
        expected_kind="category",
        default_source=default_src,
    )
    sub_cat_val = ext_dict.get("sub_category")
    if sub_cat_val is None and isinstance(ext_dict.get("category"), str):
        raw_cat_str = _clean_scalar(ext_dict.get("category"))
        if raw_cat_str and raw_cat_str.casefold() not in {"food", "cosmetic", "cosmetics"}:
            sub_cat_val = raw_cat_str

    raw_warnings = ext_dict.get("warnings") or ext_dict.get("warnings_and_precautions") or cosm_comp_raw.get("warnings_and_precautions")
    raw_veg = ext_dict.get("veg_non_veg_mark") if "veg_non_veg_mark" in ext_dict else food_comp_raw.get("veg_non_veg_mark")
    raw_fssai = ext_dict.get("fssai_license") if "fssai_license" in ext_dict else food_comp_raw.get("fssai_license")
    raw_cdsco = ext_dict.get("cdsco_license") if "cdsco_license" in ext_dict else cosm_comp_raw.get("cdsco_license")
    raw_pao = ext_dict.get("pao_months") if "pao_months" in ext_dict else cosm_comp_raw.get("pao_months")
    raw_directions = ext_dict.get("directions_for_use") if "directions_for_use" in ext_dict else cosm_comp_raw.get("directions_for_use")
    raw_serving = ext_dict.get("serving_size") if "serving_size" in ext_dict else nutr_meta.get("serving_size")
    raw_servings_pack = ext_dict.get("servings_per_pack") if "servings_per_pack" in ext_dict else nutr_meta.get("servings_per_pack")
    raw_qty = ext_dict.get("net_quantity") or food_comp_raw.get("net_quantity") or cosm_comp_raw.get("net_quantity")
    raw_mfr = ext_dict.get("manufacturer_name") or food_comp_raw.get("manufacturer_name") or cosm_comp_raw.get("manufacturer_name")

    raw_ingredients_raw = _clean_scalar(ext_dict.get("ingredients_raw"))
    raw_food_comp = dict(food_comp_raw) if food_comp_raw else None
    raw_cosm_comp: Optional[dict[str, Any]] = (
        {**cosm_comp_raw, **({"cdsco_license": _clean_scalar(raw_cdsco)} if _clean_scalar(raw_cdsco) else {})}
        if (cosm_comp_raw or _clean_scalar(raw_cdsco))
        else None
    )
    raw_notes_ef = _coerce_extracted_field(ext_dict.get("extraction_notes"), expected_kind="str_list", default_source=default_src)
    notes_list = list(raw_notes_ef.value or [])
    raw_assumptions_ef = _coerce_extracted_field(ext_dict.get("score_assumptions"), expected_kind="str_list", default_source=default_src)
    assumptions_list = list(raw_assumptions_ef.value or [])

    raw_name_ef = _coerce_extracted_field(ext_dict.get("product_name"), expected_kind="str", default_source=default_src)
    raw_brand_ef = _coerce_extracted_field(ext_dict.get("brand"), expected_kind="str", default_source=default_src)
    clean_p_name, clean_p_brand = clean_product_title_and_brand(raw_name_ef.value, raw_brand_ef.value)
    if clean_p_name != raw_name_ef.value:
        raw_name_ef = raw_name_ef.model_copy(update={"value": clean_p_name})
    if clean_p_brand != raw_brand_ef.value:
        raw_brand_ef = raw_brand_ef.model_copy(update={"value": clean_p_brand})

    raw_qty_ef = _coerce_extracted_field(raw_qty, expected_kind="str", default_source=default_src)
    if raw_qty_ef.value:
        raw_qty_ef = raw_qty_ef.model_copy(update={"value": format_net_quantity(raw_qty_ef.value)})

    extraction = ProductExtractionResult(
        product_name=raw_name_ef,
        brand=raw_brand_ef,
        category=cat_ef,
        sub_category=_coerce_extracted_field(sub_cat_val, expected_kind="str", default_source=default_src),
        variant=_coerce_extracted_field(ext_dict.get("variant"), expected_kind="str", default_source=default_src),
        net_quantity=raw_qty_ef,
        barcode=_coerce_extracted_field(ext_dict.get("barcode"), expected_kind="str", default_source=default_src),
        serving_size=_coerce_extracted_field(raw_serving, expected_kind="str", default_source=default_src),
        servings_per_pack=_coerce_extracted_field(raw_servings_pack, expected_kind="float", default_source=default_src),
        ingredients_raw=raw_ingredients_raw,
        ingredients=_coerce_extracted_field(ext_dict.get("ingredients"), expected_kind="list", default_source=default_src),
        nutrition_per_100g=_coerce_extracted_field(nutr_raw, expected_kind="dict", default_source=default_src),
        nutrition_per_serving=_coerce_extracted_field(ext_dict.get("nutrition_per_serving"), expected_kind="dict", default_source=default_src),
        allergens=_coerce_extracted_field(ext_dict.get("allergens"), expected_kind="str_list", default_source=default_src),
        veg_non_veg_mark=_coerce_extracted_field(raw_veg, expected_kind="veg", default_source=default_src),
        fssai_license_number=_coerce_extracted_field(raw_fssai, expected_kind="str", default_source=default_src),
        cdsco_license_number=_coerce_extracted_field(raw_cdsco, expected_kind="str", default_source=default_src),
        manufacturer_name=_coerce_extracted_field(raw_mfr, expected_kind="str", default_source=default_src),
        active_ingredients=_coerce_extracted_field(ext_dict.get("active_ingredients"), expected_kind="str_list", default_source=default_src),
        fragrance_and_allergens=_coerce_extracted_field(ext_dict.get("fragrance_and_allergens"), expected_kind="str_list", default_source=default_src),
        skin_or_hair_type=_coerce_extracted_field(ext_dict.get("skin_or_hair_type"), expected_kind="str", default_source=default_src),
        spf_or_pa_rating=_coerce_extracted_field(ext_dict.get("spf_or_pa_rating"), expected_kind="str", default_source=default_src),
        pao_months=_coerce_extracted_field(raw_pao, expected_kind="str", default_source=default_src),
        directions_for_use=_coerce_extracted_field(raw_directions, expected_kind="str", default_source=default_src),
        warnings=_coerce_extracted_field(raw_warnings, expected_kind="str_list", default_source=default_src),
        food_compliance=raw_food_comp,
        cosmetic_compliance=raw_cosm_comp,
        extraction_notes=notes_list,
        score_assumptions=assumptions_list,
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

    # Enforce strict Food vs Cosmetics schema isolation on resolved ProductExtractionResult.
    detected_ptype = detect_product_type(
        {
            "product_name": extraction.product_name.value,
            "brand": extraction.brand.value,
            "category": extraction.sub_category.value or extraction.category.value,
            "ingredients": extraction.ingredients.value or [],
            "active_ingredients": extraction.active_ingredients.value or [],
            "nutrition_per_100g": extraction.nutrition_per_100g.value or {},
        }
    )
    resolved_cat = to_internal_category(detected_ptype) if detected_ptype else extraction.category.value
    if resolved_cat == "cosmetic":
        extraction = extraction.model_copy(
            update={
                "category": ExtractedField(
                    value="cosmetic",
                    confidence=extraction.category.confidence or "high",
                    source=extraction.category.source or default_src,
                ),
                "nutrition_per_100g": ExtractedField(),
                "nutrition_per_serving": ExtractedField(),
                "serving_size": ExtractedField(),
                "servings_per_pack": ExtractedField(),
                "allergens": ExtractedField(),
                "veg_non_veg_mark": ExtractedField(),
                "fssai_license_number": ExtractedField(),
                "food_compliance": None,
            }
        )
    elif resolved_cat == "food":
        extraction = extraction.model_copy(
            update={
                "category": ExtractedField(
                    value="food",
                    confidence=extraction.category.confidence or "high",
                    source=extraction.category.source or default_src,
                ),
                "active_ingredients": ExtractedField(),
                "fragrance_and_allergens": ExtractedField(),
                "skin_or_hair_type": ExtractedField(),
                "spf_or_pa_rating": ExtractedField(),
                "cdsco_license_number": ExtractedField(),
                "pao_months": ExtractedField(),
                "directions_for_use": ExtractedField(),
                "cosmetic_compliance": None,
            }
        )
        from safescan_engines.nutrition_defaults import apply_category_nutrition_defaults

        default_payload_ns: dict[str, Any] = {
            "product_type": "food",
            "product_name": extraction.product_name.value,
            "brand": extraction.brand.value,
            "category": extraction.sub_category.value or extraction.category.value,
            "ingredients": list(extraction.ingredients.value or []),
            "ingredients_raw": extraction.ingredients_raw,
            "nutrition_per_100g": dict(extraction.nutrition_per_100g.value or {}),
            "score_assumptions": list(extraction.score_assumptions),
        }
        apply_category_nutrition_defaults(default_payload_ns, is_web_sourced=True)
        updated_ns_nutr = default_payload_ns.get("nutrition_per_100g")
        updated_ns_assumptions = default_payload_ns.get("score_assumptions")
        ns_updates: dict[str, Any] = {}
        if updated_ns_nutr:
            ns_updates["nutrition_per_100g"] = ExtractedField(
                value=dict(updated_ns_nutr),
                confidence=extraction.nutrition_per_100g.confidence or "medium",
                source=extraction.nutrition_per_100g.source or default_src,
                source_url=extraction.nutrition_per_100g.source_url,
            )
        if updated_ns_assumptions:
            ns_updates["score_assumptions"] = list(updated_ns_assumptions)
        if ns_updates:
            extraction = extraction.model_copy(update=ns_updates)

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
        "fssai_license_number",
        "cdsco_license_number",
        "active_ingredients",
        "fragrance_and_allergens",
        "skin_or_hair_type",
        "spf_or_pa_rating",
        "pao_months",
        "directions_for_use",
        "warnings",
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

    listed_price = format_mrp_rupees(_clean_scalar(raw_obj.get("listed_price")))
    return NameSearchResolution(
        resolution_status="resolved",
        match_confidence=match_conf,
        data_source=data_source,
        listed_price=listed_price,
        sources=build_clean_sources(all_urls or list(retrieved_urls)[:5]),
        candidates=[],
        extraction=extraction,
        field_sources=field_sources,
        field_confidences=field_confidences,
        model_used=model_used,
    )


async def resolve_product_by_name_with_llm(
    *,
    query: str,
    category_hint: Optional[str],
    catalog_records: list[dict[str, Any]],
    web_snippets: Sequence[Mapping[str, Any]],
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
    selected_candidate: Optional[Mapping[str, Any]] = None,
    primary_timeout_seconds: float = GEMINI_PRIMARY_TIMEOUT_SECONDS,
    fallback_timeout_seconds: float = GEMINI_FALLBACK_TIMEOUT_SECONDS,
    max_retries: int = 0,
    backoff_base_seconds: float = 0.0,
    budget: Optional[ScanCallBudget] = None,
    api_key: Optional[str] = None,
    primary_model: Optional[str] = None,
    fallback_model: Optional[str] = None,
    base_url: Optional[str] = None,
    require_provider_params: bool = False,
    use_cache: bool = False,
) -> Optional[NameSearchResolution]:
    """Resolve and structure retrieved catalog/web data into NameSearchResolution via Gemini."""
    del require_provider_params
    compact_catalog = list(catalog_records or [])
    while compact_catalog and len(json.dumps(compact_catalog, ensure_ascii=False)) > 2000:
        compact_catalog.pop()
    catalog_chars = len(json.dumps(compact_catalog, ensure_ascii=False)) if compact_catalog else 0
    snippet_budget = max(1200, _MAX_TOTAL_LLM_CONTEXT_CHARS - catalog_chars)
    safe_snippets = sanitize_web_snippets(
        web_snippets,
<<<<<<< HEAD
        max_snippets=4,
        max_body_chars=400,
=======
        max_snippets=_TAVILY_MAX_RESULTS,
        max_body_chars=_MAX_SNIPPET_BODY_CHARS,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
        max_total_chars=snippet_budget,
    )
    if not compact_catalog and not safe_snippets:
        return NameSearchResolution(resolution_status="not_found", match_confidence="low")

    targets = build_provider_targets(
        gemini_api_key=gemini_api_key,
<<<<<<< HEAD
=======
        gemini_base_url=gemini_base_url,
        gemini_primary_model=gemini_primary_model or primary_model,
        gemini_fallback_model=gemini_fallback_model or fallback_model,
        api_key=api_key,
        model=primary_model,
        fallback_model=fallback_model,
        base_url=base_url,
        groq_api_key=groq_api_key,
        groq_base_url=groq_base_url,
        groq_model=groq_model,
        cloudflare_account_id=cloudflare_account_id,
        cloudflare_api_token=cloudflare_api_token,
        cloudflare_model=cloudflare_model,
        cloudflare_base_url=cloudflare_base_url,
        primary_timeout_seconds=primary_timeout_seconds,
        fallback_timeout_seconds=fallback_timeout_seconds,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    )
    if not targets:
        return None

    res_cache_key: Optional[tuple[str, ...]] = None
    if use_cache:
        cand_tok = (
            f"{_norm_cache_token(str(selected_candidate.get('barcode') or ''))}|"
            f"{_norm_cache_token(str(selected_candidate.get('name') or ''))}|"
            f"{_norm_cache_token(str(selected_candidate.get('variant') or ''))}|"
            f"{_norm_cache_token(str(selected_candidate.get('size') or ''))}"
            if selected_candidate
            else ""
        )
        res_cache_key = (
            "name_resolve",
            _norm_cache_token(query),
            _norm_cache_token(category_hint),
            cand_tok,
            targets[0].namespace,
        )
        cached_res = _WEB_LOOKUP_CACHE.get(res_cache_key)
        if cached_res is not None:
            logger.info("[SEARCH] step=web_resolve_cache_hit query=%s", res_cache_key[1])
            return cached_res

    retrieved_urls: list[str] = [
        str(s["url"]) for s in safe_snippets if s.get("url")
    ]
    for rec in compact_catalog:
        u = rec.get("url")
        if isinstance(u, str) and u.startswith(("http://", "https://")) and u not in retrieved_urls:
            retrieved_urls.append(u)

    user_prompt = build_name_search_user_prompt(
        query=query,
        category_hint=category_hint,
        catalog_records=compact_catalog,
        web_snippets=safe_snippets,
        selected_candidate=selected_candidate,
    )

    def _validator(obj: Any) -> NameSearchResolution:
        return _validate_name_search_payload(
            obj,
            retrieved_urls=retrieved_urls,
            has_catalog_records=bool(compact_catalog),
            selected_candidate=selected_candidate,
            model_used=targets[0].model,
        )

    initial_domain = detect_domain_from_inputs(
        category_hint=category_hint,
        query=query,
        product_name=(str(selected_candidate.get("name") or "") if selected_candidate else None),
        catalog_records=compact_catalog,
        snippets=safe_snippets,
    )
    passthrough_obj: Optional[dict[str, Any]] = None
    if initial_domain is None:
        initial_domain, passthrough_obj = await _classify_domain_with_llm_or_extract(
            targets=targets,
            user_payload=user_prompt,
            max_retries=max_retries,
            backoff_base_seconds=backoff_base_seconds,
            budget=budget,
        )

    resolution: Optional[NameSearchResolution] = None
    used_model: Optional[str] = None
    if passthrough_obj is not None:
        try:
            resolution = _validator(passthrough_obj)
        except Exception:
            resolution = None

    if resolution is None:
        system_prompt = build_name_search_system_prompt(initial_domain)
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        res = await post_chat_json_async(
            targets=targets,
            messages=messages,
            max_retries=max_retries,
            backoff_base_seconds=backoff_base_seconds,
            repair_validator=_validator,
            budget=budget,
            http_client_cls=httpx.AsyncClient,
        )
        resolution = res.parsed
        used_model = res.model_used
        if resolution is None:
            if res.error:
                safe_error = res.error.split(":", 1)[0]
                logger.warning("[SEARCH] Name resolution LLM failed (%s)", safe_error)
            return None

    # Re-extract under the opposite domain schema if resolved category flips product_type.
    if resolution.resolution_status == "resolved" and resolution.extraction is not None:
        ext_cat = normalize_product_type(
            resolution.extraction.sub_category.value or resolution.extraction.category.value
        )
        if ext_cat in ("food", "cosmetics") and ext_cat != initial_domain:
            flipped_prompt = build_name_search_system_prompt(ext_cat)
            res_flip = await post_chat_json_async(
                targets=targets,
                messages=[
                    {"role": "system", "content": flipped_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                max_retries=max_retries,
                backoff_base_seconds=backoff_base_seconds,
                repair_validator=_validator,
                budget=budget,
                http_client_cls=httpx.AsyncClient,
            )
            if res_flip.parsed is not None and res_flip.parsed.resolution_status == "resolved":
                resolution = res_flip.parsed
                used_model = res_flip.model_used or used_model

    if used_model and resolution.model_used != used_model:
        ext = (
            resolution.extraction.model_copy(update={"model_used": used_model})
            if resolution.extraction is not None
            else None
        )
        resolution = resolution.model_copy(
            update={"model_used": used_model, "extraction": ext}
        )
    if use_cache and res_cache_key is not None and resolution.resolution_status in {"resolved", "ambiguous"}:
        _WEB_LOOKUP_CACHE.set(res_cache_key, resolution)
    return resolution


async def resolve_product_by_name_with_openrouter(
    *,
    query: str,
    category_hint: Optional[str],
    catalog_records: list[dict[str, Any]],
    web_snippets: Sequence[Mapping[str, Any]],
    api_key: Optional[str],
    primary_model: str = DEFAULT_GROQ_MODEL,
    fallback_model: Optional[str] = None,
    base_url: str = DEFAULT_GROQ_BASE_URL,
    selected_candidate: Optional[Mapping[str, Any]] = None,
    primary_timeout_seconds: float = 15.0,
    fallback_timeout_seconds: float = 15.0,
    max_retries: int = 1,
    backoff_base_seconds: float = 0.5,
    require_provider_params: bool = False,
    budget: Optional[ScanCallBudget] = None,
    **kwargs: Any,
) -> Optional[NameSearchResolution]:
    """Backwards-compatible alias for resolve_product_by_name_with_llm."""
    return await resolve_product_by_name_with_llm(
        query=query,
        category_hint=category_hint,
        catalog_records=catalog_records,
        web_snippets=web_snippets,
        api_key=api_key,
        primary_model=primary_model,
        fallback_model=fallback_model,
        base_url=base_url,
        selected_candidate=selected_candidate,
        primary_timeout_seconds=primary_timeout_seconds,
        fallback_timeout_seconds=fallback_timeout_seconds,
        max_retries=max_retries,
        backoff_base_seconds=backoff_base_seconds,
        require_provider_params=require_provider_params,
        budget=budget,
        **kwargs,
    )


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
            "added_sugars_g": "added-sugars_100g",
            "saturated_fat_g": "saturated-fat_100g",
            "trans_fat_g": "trans-fat_100g",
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
    is_cosmetic = normalize_product_type(ext.category.value) == "cosmetics"
    effective_nutriments = {} if is_cosmetic else nutriments
    cosm_comp = ext.cosmetic_compliance if isinstance(ext.cosmetic_compliance, Mapping) else None
    food_comp = ext.food_compliance if isinstance(ext.food_compliance, Mapping) else None
    cdsco_lic = (ext.cdsco_license_number.value or (cosm_comp or {}).get("cdsco_license")) if is_cosmetic else None
    payload: dict[str, Any] = {
        "code": ext.barcode.value,
        "product_name": ext.product_name.value,
        "brands": ext.brand.value,
        "category": "cosmetic" if is_cosmetic else "food",
        "sub_category": ext.sub_category.value,
        "variant": ext.variant.value,
        "quantity": ext.net_quantity.value,
        "serving_size": None if is_cosmetic else ext.serving_size.value,
        "listed_price": resolution.listed_price,
        "_safescan_listed_price": resolution.listed_price,
        "ingredients_text": ", ".join(ingredients_list) if ingredients_list else ext.ingredients_raw,
        "ingredients_confidence": ext.ingredients.confidence,
        "nutriments": effective_nutriments,
        "nutrition_per_serving": None if is_cosmetic else (ext.nutrition_per_serving.value or None),
        "veg_non_veg_mark": None if is_cosmetic else ext.veg_non_veg_mark.value,
        "allergens_tags": [] if is_cosmetic else (ext.allergens.value or []),
        "_safescan_ingredients_raw": ext.ingredients_raw,
        "_safescan_allergens": [] if is_cosmetic else (ext.allergens.value or []),
        "_safescan_fssai_license": None if is_cosmetic else ext.fssai_license_number.value,
        "_safescan_food_compliance": None if is_cosmetic else food_comp,
        "_safescan_active_ingredients": (ext.active_ingredients.value or []) if is_cosmetic else [],
        "_safescan_fragrance_and_allergens": (ext.fragrance_and_allergens.value or []) if is_cosmetic else [],
        "_safescan_skin_or_hair_type": ext.skin_or_hair_type.value if is_cosmetic else None,
        "_safescan_spf_or_pa_rating": ext.spf_or_pa_rating.value if is_cosmetic else None,
        "_safescan_cdsco_license": cdsco_lic,
        "_safescan_pao_months": ext.pao_months.value if is_cosmetic else None,
        "_safescan_directions_for_use": ext.directions_for_use.value if is_cosmetic else None,
        "_safescan_warnings_and_precautions": (ext.warnings.value or []) if is_cosmetic else [],
        "_safescan_cosmetic_compliance": cosm_comp if is_cosmetic else None,
        "_safescan_extraction_notes": ext.extraction_notes or [],
        "_safescan_score_assumptions": (ext.score_assumptions or []) if not is_cosmetic else [],
        "_safescan_source": source_val,
        "_safescan_source_urls": resolution.sources,
        "_safescan_match_confidence": resolution.match_confidence,
        "_safescan_inferred_category": ext.sub_category.value or ext.category.value,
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
