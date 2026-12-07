"""Stage 8 LLM-grounded product search by name, with TTL caching, disambiguation & deduplication."""

import asyncio
from collections import OrderedDict
from collections.abc import Mapping
from datetime import datetime, timezone
import json
import logging
import re
import threading
import time
from typing import Any, Literal, Optional
import uuid

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.product import Product
from app.models.user import User
from app.schemas.analysis import LegalMetrology, ProductAnalysisResponse
from app.schemas.scan import SelectedSearchCandidate
from app.services.analysis_service import persist_analysis
from app.services.engine_adapter import EngineAdapter
from app.services.off_client import normalize_category_value, search_products_by_name
from app.services.product_service import get_or_fetch_product
from safescan_engines.classifier import classify_product_type, to_internal_category
from safescan_engines.data_sources.normalizer import is_indian_market_product
from safescan_engines.extraction_schema import detect_domain_from_inputs
from safescan_engines.health.ingredient_matcher import split_ingredients
from safescan_engines.llm_client import GEMINI_FALLBACK_MODEL, GEMINI_PRIMARY_MODEL
from safescan_engines.legal_metrology import prompts as prompts_module
from safescan_engines.legal_metrology.ai_parser import ScanCallBudget
from safescan_engines.legal_metrology.validators import validate_barcode_query_format
from safescan_engines.schemas import ProductExtractionResult, SearchCandidate
from safescan_engines.web_lookup import (
    NameSearchResolution,
    build_web_search_queries,
    coalesce_web_extraction_into_product_extraction,
    discover_missing_ingredients_async,
    enrich_snippets_with_full_pages,
    ingredients_need_discovery,
    name_resolution_to_off_payload,
    resolve_product_by_name_with_llm,
    sanitize_snippet_text,
    search_web_snippets,
)

logger = logging.getLogger(__name__)


def normalize_name_query(query: str) -> str:
    """Normalize whitespace and casing for name-search caching and deduplication."""
    cleaned = re.sub(r"\s+", " ", str(query or "")).strip()
    return cleaned.casefold()


def _normalize_identity_key(
    name: Optional[str],
    brand: Optional[str],
    variant: Optional[str],
) -> str:
    parts = [normalize_name_query(p or "") for p in (name, brand, variant)]
    return "|".join(parts)


class _CacheEntry:
    __slots__ = ("expires_at", "status", "product_id", "candidates", "sources", "notes", "extraction", "match_confidence")

    def __init__(
        self,
        *,
        expires_at: float,
        status: Literal["resolved", "ambiguous", "not_found"],
        product_id: Optional[str] = None,
        candidates: Optional[list[SearchCandidate]] = None,
        sources: Optional[list[str]] = None,
        notes: Optional[list[str]] = None,
        extraction: Optional[ProductExtractionResult] = None,
        match_confidence: str = "medium",
    ) -> None:
        self.expires_at = expires_at
        self.status = status
        self.product_id = product_id
        self.candidates = candidates or []
        self.sources = sources or []
        self.notes = notes or []
        self.extraction = extraction
        self.match_confidence = match_confidence


class NameSearchCache:
    """Bounded in-process LRU + TTL cache keyed by (query, category, candidate, models, prompt_version)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[str, ...], _CacheEntry] = OrderedDict()

    def get(self, key: tuple[str, ...]) -> Optional[_CacheEntry]:
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if now >= entry.expires_at:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return entry

    def set(self, key: tuple[str, ...], entry: _CacheEntry, *, max_size: int) -> None:
        with self._lock:
            if max_size > 0:
                while len(self._entries) >= max_size and key not in self._entries:
                    self._entries.popitem(last=False)
            self._entries[key] = entry
            self._entries.move_to_end(key)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
        from safescan_engines.web_lookup import clear_web_lookup_cache

        clear_web_lookup_cache()


_NAME_SEARCH_CACHE = NameSearchCache()


def get_name_search_cache() -> NameSearchCache:
    return _NAME_SEARCH_CACHE


async def resolve_scan_photo_enrichment(
    db: Session,
    *,
    brand: str,
    product_name: str,
    variant: Optional[str],
    net_quantity: Optional[str],
    budget: ScanCallBudget,
    category_hint: str = "auto",
    ocr_text: Optional[str] = None,
) -> NameSearchResolution:
    """Resolve photo identity through the shared Stage 8 retrieval, cache, and grounded LLM path."""
    query = " ".join(
        part.strip()
        for part in (brand, product_name, variant or "", net_quantity or "")
        if part and part.strip()
    )
    norm_query = normalize_name_query(query)
    cache_key = _search_cache_key(norm_query=norm_query, category="auto", candidate=None)
    cache = get_name_search_cache()
    cached = cache.get(cache_key)
    if cached is not None:
        logger.info("[SEARCH] step=cache_hit status=%s calls=0", cached.status)
        return NameSearchResolution(
            resolution_status=("not_found" if cached.status == "not_found" else cached.status),
            match_confidence=cached.match_confidence,
            extraction=cached.extraction,
            candidates=cached.candidates,
            sources=cached.sources,
            data_source="web_search",
        )

    terms = [token for token in re.split(r"\W+", norm_query) if len(token) >= 2]
    local_records = _collect_local_catalog_matches(db, terms=terms, limit=4)
    off_records = await search_products_by_name(query, category="auto", limit=5)
    catalog_records = [*local_records, *[_compact_catalog_record(record) for record in off_records]]

    web_queries = [f'"{brand}" "{product_name}" {variant or ""} {net_quantity or ""} ingredients nutrition']
    max_tavily = max(1, min(int(settings.NAME_SEARCH_MAX_TAVILY_QUERIES), 2))
    if max_tavily >= 2:
        web_queries.append(f'"{brand}" "{product_name}" {variant or ""} {net_quantity or ""}')
    web_snippets = await search_web_snippets(
        web_queries,
        tavily_api_key=settings.TAVILY_API_KEY,
        serper_api_key=settings.SERPER_API_KEY,
        max_results=3,
        max_tavily_queries=max_tavily,
    )

    if not catalog_records and not web_snippets:
        resolution = NameSearchResolution(resolution_status="not_found", match_confidence="low")
    else:
        effective_catalog = list(catalog_records)
        if ocr_text and ocr_text.strip():
            effective_catalog.append(
                {
                    "source": "ocr",
                    "product_name": product_name,
                    "brand": brand,
                    "quantity": net_quantity,
                    "ingredients_text": sanitize_snippet_text(ocr_text, max_chars=700),
                }
            )
        resolution = await resolve_product_by_name_with_llm(
            query=query,
            category_hint=category_hint or "auto",
            catalog_records=effective_catalog,
            web_snippets=web_snippets,
            gemini_api_key=settings.GEMINI_API_KEY,
<<<<<<< HEAD
            primary_timeout_seconds=settings.NAME_SEARCH_LLM_TIMEOUT_SECONDS,
=======
            gemini_base_url=settings.GEMINI_BASE_URL,
            gemini_primary_model=settings.GEMINI_PRIMARY_MODEL,
            gemini_fallback_model=settings.GEMINI_FALLBACK_MODEL,
            primary_timeout_seconds=settings.LLM_PRIMARY_TIMEOUT_SECONDS,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
            fallback_timeout_seconds=settings.LLM_FALLBACK_TIMEOUT_SECONDS,
            max_retries=settings.LLM_MAX_RETRIES,
            backoff_base_seconds=settings.LLM_BACKOFF_BASE_SECONDS,
            budget=budget,
            use_cache=True,
        )
        if resolution is None:
            resolution = NameSearchResolution(resolution_status="not_found", match_confidence="low")

    cache_status = resolution.resolution_status
    if cache_status == "resolved" and resolution.match_confidence != "high":
        cache_status = "ambiguous"
    cache.set(
        cache_key,
        _CacheEntry(
            expires_at=time.monotonic() + float(settings.NAME_SEARCH_CACHE_TTL_SECONDS),
            status=cache_status,
            candidates=resolution.candidates,
            sources=resolution.sources,
            extraction=resolution.extraction,
            match_confidence=resolution.match_confidence,
        ),
        max_size=settings.NAME_SEARCH_CACHE_MAX_SIZE,
    )
    return resolution


def _candidate_cache_key(cand: Optional[SelectedSearchCandidate]) -> str:
    if cand is None:
        return ""
    return "|".join(
        [
            (cand.barcode or "").strip(),
            normalize_name_query(cand.name),
            normalize_name_query(cand.brand or ""),
            normalize_name_query(cand.variant or ""),
            normalize_name_query(cand.size or ""),
            (cand.source_url or "").strip(),
        ]
    )


def _search_cache_key(
    *,
    norm_query: str,
    category: str,
    candidate: Optional[SelectedSearchCandidate],
) -> tuple[str, ...]:
<<<<<<< HEAD
    primary_ns = f"gemini:{GEMINI_PRIMARY_MODEL}" if settings.has_gemini_configured else "none"
    fallback_ns = f"gemini:{GEMINI_FALLBACK_MODEL}" if settings.has_gemini_configured else ""
=======
    primary_ns = (
        f"gemini:{settings.GEMINI_PRIMARY_MODEL}"
        if settings.has_gemini_configured
        else "none"
    )
    fallback_ns = f"gemini:{settings.GEMINI_FALLBACK_MODEL}" if settings.has_gemini_configured else ""
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    return (
        norm_query,
        category,
        _candidate_cache_key(candidate),
        primary_ns,
        fallback_ns,
        prompts_module.PROMPT_VERSION,
    )


def _compact_catalog_record(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Build a compact sanitized representation of a catalog record for the LLM prompt."""
    nutr = raw.get("nutriments") if isinstance(raw.get("nutriments"), Mapping) else {}
    return {
        "source": raw.get("_safescan_source") or "off",
        "url": raw.get("url"),
        "barcode": raw.get("code") or raw.get("barcode"),
        "product_name": sanitize_snippet_text(raw.get("product_name") or raw.get("name"), max_chars=140),
        "brand": sanitize_snippet_text(raw.get("brands") or raw.get("brand"), max_chars=80),
        "category": raw.get("category"),
        "quantity": sanitize_snippet_text(raw.get("quantity"), max_chars=40),
        "ingredients_text": sanitize_snippet_text(raw.get("ingredients_text"), max_chars=500),
        "nutriments_100g": dict(nutr) if nutr else {},
    }


def _collect_local_catalog_matches(
    db: Session,
    *,
    terms: list[str],
    limit: int = 4,
) -> list[dict[str, Any]]:
    query = db.query(Product)
    rows = query.all()
    scored: list[tuple[int, Product]] = []
    for row in rows:
        hay = f"{row.name or ''} {row.brand or ''}".casefold()
        hits = sum(1 for t in terms if t in hay)
        if hits > 0:
            scored.append((hits, row))
    scored.sort(key=lambda item: (-item[0], str(item[1].id)))
    out: list[dict[str, Any]] = []
    for _, row in scored[:limit]:
        raw_off: dict[str, Any] = {}
        if row.off_data:
            try:
                parsed = json.loads(row.off_data)
                if isinstance(parsed, dict):
                    raw_off = parsed
            except (TypeError, ValueError):
                pass
        out.append(
            _compact_catalog_record(
                {
                    **raw_off,
                    "code": row.barcode,
                    "product_name": row.name,
                    "brands": row.brand,
                    "category": row.category,
                    "ingredients_text": row.ingredients_text or raw_off.get("ingredients_text"),
                    "_safescan_source": raw_off.get("_safescan_source") or "local_db",
                }
            )
        )
    return out


def _ambiguous_response(
    *,
    query: str,
    candidates: list[SearchCandidate],
    sources: list[str],
) -> ProductAnalysisResponse:
    unverified_legal = LegalMetrology(
        overall_status="insufficient_data",
        compliant=False,
        compliance_score=0.0,
        missing_fields=["MRP", "Net quantity", "Manufacturer", "Manufacture date", "Expiry date"],
        missing_required_fields=["MRP", "Net quantity", "Manufacturer", "Manufacture date", "Expiry date"],
        notes="Multiple matching products found — select a specific candidate to view detailed analysis.",
    )
    return ProductAnalysisResponse(
        scan_id="",
        id=None,
        name=query.strip(),
        category="food",
        score=None,
        rating_tier=None,
        rating_label=None,
        score_status="insufficient_data",
        score_reason="Multiple matching products found — choose a specific candidate to score.",
        resolution_status="ambiguous",
        candidates=candidates,
        summary="Multiple matching products found — please choose one.",
        legal_metrology=unverified_legal,
        alternatives=[],
        alternatives_status="insufficient_data",
        alternatives_reason="Select a candidate product to compute safer alternatives.",
        source="web_search",
        data_source="web_search",
        source_urls=sources,
        sources=sources,
        is_unverified_web_result=True,
        unverified_banner="unverified, from web sources",
        extraction_path="name_search_llm",
    )


def _upsert_deduplicated_web_product(
    db: Session,
    *,
    resolution: NameSearchResolution,
    fallback_query: str,
    category_hint: str,
) -> Product:
    """Store resolved web product once, deduplicating by barcode or normalized identity without overwriting OFF."""
    ext = resolution.extraction
    payload = name_resolution_to_off_payload(resolution)
    name = (ext.product_name.value if ext else None) or fallback_query
    brand = ext.brand.value if ext else None
    variant = ext.variant.value if ext else None
    cat = (ext.category.value if ext else None) or (
        to_internal_category(category_hint)
        or to_internal_category(classify_product_type(payload))
        or "food"
    )
    norm_id = _normalize_identity_key(name, brand, variant)
    barcode = ext.barcode.value if ext else None
    if barcode:
        cleaned_bc, ok_bc, _ = validate_barcode_query_format(barcode)
        barcode = cleaned_bc if ok_bc else None
        payload["code"] = barcode

    payload["_safescan_norm_identity"] = norm_id
    payload["_safescan_web_cached_at"] = datetime.now(timezone.utc).isoformat()
    payload["_safescan_name_search"] = True
    payload["_safescan_unverified_web"] = True

    existing: Optional[Product] = None
    if barcode:
        existing = db.query(Product).filter(Product.barcode == barcode).first()
    if existing is None:
        candidates_db = db.query(Product).filter(Product.name.ilike(name)).all()
        for row in candidates_db:
            raw_off: dict[str, Any] = {}
            if row.off_data:
                try:
                    raw_off = json.loads(row.off_data)
                except (TypeError, ValueError):
                    raw_off = {}
            if raw_off.get("_safescan_norm_identity") == norm_id:
                existing = row
                break
            row_var = str(raw_off.get("variant") or "").strip().casefold()
            if (
                normalize_name_query(row.name or "") == normalize_name_query(name)
                and normalize_name_query(row.brand or "") == normalize_name_query(brand or "")
                and row_var == normalize_name_query(variant or "")
            ):
                existing = row
                break

    if existing is not None:
        existing_off: dict[str, Any] = {}
        if existing.off_data:
            try:
                existing_off = json.loads(existing.off_data)
            except (TypeError, ValueError):
                existing_off = {}
        existing_src = str(existing_off.get("_safescan_source") or "").strip().casefold()
        # Never overwrite verified OFF/OBF/OPF identity/nutrients, but DO fill missing ingredients!
        if existing_src in {"off", "obf", "opf"} or existing_off.get("_safescan_has_off_base"):
            has_existing_ing = bool(
                split_ingredients(existing.ingredients_text)
                or getattr(existing, "ingredients", None)
            )
            if has_existing_ing or not payload.get("ingredients_text"):
                return existing
            existing.ingredients_text = str(payload["ingredients_text"])
            existing_off["ingredients_text"] = existing.ingredients_text
            if payload.get("_safescan_ingredients_raw") and not existing_off.get("_safescan_ingredients_raw"):
                existing_off["_safescan_ingredients_raw"] = payload["_safescan_ingredients_raw"]
            notes = list(existing_off.get("_safescan_extraction_notes") or [])
            if "Ingredients enriched via Indian product lookup" not in notes:
                notes.append("Ingredients enriched via Indian product lookup")
            existing_off["_safescan_extraction_notes"] = notes
            existing.off_data = json.dumps(existing_off)
            db.commit()
            db.refresh(existing)
            return existing

        existing.brand = brand or existing.brand
        existing.category = cat
        if cat == "cosmetic":
            existing.nutri_score = None
        if payload.get("ingredients_text"):
            existing.ingredients_text = str(payload["ingredients_text"])
        existing.off_data = json.dumps(payload)
        db.commit()
        db.refresh(existing)
        return existing

    new_prod = Product(
        barcode=barcode,
        name=name,
        brand=brand,
        category=cat,
        ingredients_text=payload.get("ingredients_text"),
        off_data=json.dumps(payload),
    )
    db.add(new_prod)
    db.commit()
    db.refresh(new_prod)
    return new_prod


def _find_structured_catalog_fast_path(
    catalog_records: list[dict[str, Any]],
    *,
    query: str,
    category_hint: str,
    candidate: Optional[SelectedSearchCandidate],
) -> Optional[dict[str, Any]]:
    """Return a matching catalog record when it already has structured product + ingredient data."""
    norm_q = normalize_name_query(query)
    if not norm_q or not catalog_records:
        return None
    for rec in catalog_records:
        pname = normalize_name_query(str(rec.get("product_name") or ""))
        pbrand = normalize_name_query(str(rec.get("brand") or ""))
        combined = normalize_name_query(f"{pbrand} {pname}".strip())
        name_matches = pname == norm_q or combined == norm_q
        if candidate is not None and not name_matches:
            cand_name = normalize_name_query(candidate.name)
            if cand_name and (cand_name == pname or cand_name == combined):
                name_matches = True
        if not name_matches:
            continue
        ing_text = str(rec.get("ingredients_text") or "").strip()
        ing_tokens = split_ingredients(ing_text)
        cat = str(rec.get("category") or category_hint or "auto")
        if ingredients_need_discovery(ing_tokens, product_name=pname, category=cat):
            continue
        resolved_cat = to_internal_category(cat) or to_internal_category(classify_product_type(rec)) or "food"
        if resolved_cat == "food" and not rec.get("nutriments_100g"):
            continue
        return rec
    return None


def _annotate_name_search_response(
    response: ProductAnalysisResponse,
    *,
    sources: list[str],
    notes: list[str],
    product: Optional[Product],
    extraction_path: str = "name_search_llm",
) -> ProductAnalysisResponse:
    existing_warnings = list(response.warnings or [])
    for note in notes:
        if note not in existing_warnings:
            existing_warnings.append(note)

    raw_off: dict[str, Any] = {}
    if product is not None and product.off_data:
        try:
            raw_off = json.loads(product.off_data)
        except (TypeError, ValueError):
            raw_off = {}

    merged_sources = list(dict.fromkeys([*(response.sources or []), *(response.source_urls or []), *sources]))
    src = response.data_source or response.source or raw_off.get("_safescan_source") or "web_search"
    is_unverified_web = bool(
        raw_off.get("_safescan_unverified_web")
        or str(raw_off.get("_safescan_source") or src).casefold() == "web_search"
    )
    return response.model_copy(
        update={
            "resolution_status": "resolved",
            "warnings": existing_warnings,
            "source": src,
            "data_source": src,
            "source_urls": merged_sources,
            "sources": merged_sources,
            "is_unverified_web_result": is_unverified_web,
            "unverified_banner": "unverified, from web sources" if is_unverified_web else None,
            "extraction_path": extraction_path,
        }
    )


def _forced_name_search_legal(response: ProductAnalysisResponse) -> ProductAnalysisResponse:
    """Guarantee legal_metrology stays insufficient_data when an OFF-verified product is fetched by name."""
    if response.legal_metrology.overall_status == "insufficient_data" and not response.legal_metrology.mrp:
        return response
    domain_missing = [
        "MRP",
        "Net quantity",
        "Manufacturer",
        "Manufacturer address",
        "Consumer care",
        "Country of origin",
        "Manufacture date",
        "Expiry date",
        "Batch number",
    ]
    if response.category == "food":
        domain_missing.append("FSSAI license")
    unverified_legal = response.legal_metrology.model_copy(
        update={
            "overall_status": "insufficient_data",
            "compliant": False,
            "compliance_score": 0.0,
            "mrp": None,
            "net_quantity": None,
            "manufacture_date": None,
            "expiry_date": None,
            "batch_number": None,
            "manufacturer_name": None,
            "manufacturer_address": None,
            "consumer_care_details": None,
            "country_of_origin": None,
            "fssai_license_number": None,
            "verified_fields": [],
            "verified_declarations": [],
            "missing_fields": domain_missing,
            "missing_required_fields": domain_missing,
            "notes": "Label declarations (MRP, dates, batch number, manufacturer details) are only verifiable from a photo of the pack.",
        }
    )
    return response.model_copy(
        update={"legal_metrology": unverified_legal, "pack_verified": False}
    )


async def resolve_and_analyze_by_name(
    db: Session,
    current_user: User,
    *,
    product_name: str,
    category: str = "auto",
    ocr_text: Optional[str] = None,
    candidate: Optional[SelectedSearchCandidate] = None,
) -> ProductAnalysisResponse:
    """Resolve a website name search through cache -> local/OFF + web -> 1 grounded LLM call -> deterministic score."""
    norm_cat = normalize_category_value(category) or "auto"
    effective_query = product_name.strip()
    if candidate is not None and candidate.name:
        effective_query = " ".join(
            part
            for part in (candidate.brand, candidate.name, candidate.variant, candidate.size)
            if part and str(part).strip()
        ).strip()

    # If user picked a candidate carrying a valid barcode, resolve via barcode waterfall (keeping name-search legal rule).
    if candidate is not None and candidate.barcode:
        cleaned_bc, ok_bc, _ = validate_barcode_query_format(candidate.barcode)
        if ok_bc and cleaned_bc:
            prod_bc = await get_or_fetch_product(db, cleaned_bc, norm_cat)
            if prod_bc is not None:
                resp_bc = persist_analysis(
                    db,
                    current_user,
                    prod_bc,
                    ocr_text=ocr_text,
                )
                resp_bc = _forced_name_search_legal(resp_bc)
                return _annotate_name_search_response(
                    resp_bc,
                    sources=([candidate.source_url] if candidate.source_url else []),
                    notes=[],
                    product=prod_bc,
                    extraction_path="candidate_barcode",
                )

    norm_query = normalize_name_query(product_name)
    cache_key = _search_cache_key(norm_query=norm_query, category=norm_cat, candidate=candidate)
    cache = get_name_search_cache()
    cached = cache.get(cache_key)
    if cached is not None:
        logger.info("[SEARCH] step=cache_hit status=%s calls=0", cached.status)
        if cached.status == "not_found":
            raise HTTPException(status_code=404, detail="No matching product found")
        if cached.status == "ambiguous":
            return _ambiguous_response(
                query=product_name,
                candidates=cached.candidates,
                sources=cached.sources,
            )
        if cached.product_id:
            try:
                prod_uuid = uuid.UUID(cached.product_id)
                stored_prod = db.query(Product).filter(Product.id == prod_uuid).first()
            except ValueError:
                stored_prod = None
            if stored_prod is not None:
                has_cached_ing = bool(
                    split_ingredients(stored_prod.ingredients_text)
                    or getattr(stored_prod, "ingredients", None)
                    or (cached.extraction and cached.extraction.ingredients.value)
                )
                if has_cached_ing:
                    resp = persist_analysis(
                        db,
                        current_user,
                        stored_prod,
                        ocr_text=ocr_text,
                        structured_extraction=cached.extraction,
                    )
                    resp = _forced_name_search_legal(resp)
                    logger.info(
                        '[INGREDIENT_LOOKUP] source=%s query="%s" hits=%d ingredients_found=%d',
                        "web_llm" if len(resp.ingredients) > 0 else "none",
                        product_name,
                        len(cached.sources),
                        len(resp.ingredients),
                    )
                    return _annotate_name_search_response(
                        resp,
                        sources=cached.sources,
                        notes=cached.notes,
                        product=stored_prod,
                        extraction_path="name_search_llm_cache",
                    )

    # Cache miss -> check raw retrieval cache (3600s TTL, maxsize=512) before running OFF/Tavily search.
    from safescan_engines.web_lookup import get_web_lookup_cache

    retrieval_key = ("retrieval", norm_query, norm_cat)
    web_cache = get_web_lookup_cache()
    cached_retrieval = web_cache.get(retrieval_key)
    fast_path_rec: Optional[dict[str, Any]] = None
    if cached_retrieval is not None:
        catalog_records, web_snippets = cached_retrieval
    else:
        terms = [t for t in re.split(r"\W+", normalize_name_query(effective_query)) if len(t) >= 2]
        local_records = _collect_local_catalog_matches(db, terms=terms, limit=4)
        off_raw_records = await search_products_by_name(
            effective_query,
            category=norm_cat,
            limit=5,
        )
        catalog_records = [*local_records, *[_compact_catalog_record(r) for r in off_raw_records]]
        fast_path_rec = _find_structured_catalog_fast_path(
            catalog_records,
            query=effective_query,
            category_hint=norm_cat,
            candidate=candidate,
        )

        if fast_path_rec is not None:
            web_snippets = []
        else:
            pre_domain = detect_domain_from_inputs(
                category_hint=norm_cat,
                query=effective_query,
                catalog_records=catalog_records,
            )
            indian_query = is_indian_market_product(
                brand=effective_query,
                record={"product_name": effective_query},
            ) or norm_cat in {"auto", "food", "cosmetic"}
            web_queries = build_web_search_queries(
                product_name=effective_query,
                domain=pre_domain,
                is_indian=indian_query,
                include_site_scope=bool(pre_domain in {"food", "cosmetics"}),
            )
            max_tavily = max(1, min(int(settings.NAME_SEARCH_MAX_TAVILY_QUERIES), 2))
            if max_tavily >= 2 and effective_query not in web_queries:
                web_queries.append(effective_query)

            web_snippets = await search_web_snippets(
                web_queries,
                tavily_api_key=settings.TAVILY_API_KEY,
                serper_api_key=settings.SERPER_API_KEY,
                max_results=3,
                max_tavily_queries=max_tavily,
            )
            if web_snippets:
                web_snippets = await enrich_snippets_with_full_pages(web_snippets)
        if catalog_records or web_snippets:
            web_cache.set(retrieval_key, (catalog_records, web_snippets))

    if fast_path_rec is None:
        fast_path_rec = _find_structured_catalog_fast_path(
            catalog_records,
            query=effective_query,
            category_hint=norm_cat,
            candidate=candidate,
        )

    extra_notes: list[str] = []
    if fast_path_rec is not None:
        # Fast-path: Neon DB or OFF/OBF/OPF already returned structured product + ingredients; skip LLM completely.
        fp_prod = None
        if fast_path_rec.get("barcode"):
            fp_prod = db.query(Product).filter(Product.barcode == fast_path_rec["barcode"]).first()
        if fp_prod is None and fast_path_rec.get("product_name"):
            fp_prod = db.query(Product).filter(Product.name == fast_path_rec.get("product_name")).first()
        if fp_prod is None and fast_path_rec.get("product_name"):
            cat_fp = (
                fast_path_rec.get("category")
                or to_internal_category(classify_product_type(fast_path_rec))
                or "food"
            )
            fp_prod = Product(
                barcode=fast_path_rec.get("barcode"),
                name=str(fast_path_rec["product_name"]),
                brand=fast_path_rec.get("brand"),
                category=cat_fp,
                ingredients_text=fast_path_rec.get("ingredients_text"),
                off_data=json.dumps(
                    {
                        "product_name": fast_path_rec.get("product_name"),
                        "brands": fast_path_rec.get("brand"),
                        "quantity": fast_path_rec.get("quantity"),
                        "ingredients_text": fast_path_rec.get("ingredients_text"),
                        "nutriments": fast_path_rec.get("nutriments_100g") or {},
                        "_safescan_source": fast_path_rec.get("source") or "off",
                        "_safescan_source_urls": [fast_path_rec["url"]] if fast_path_rec.get("url") else [],
                        "_safescan_name_search": True,
                    }
                ),
            )
            db.add(fp_prod)
            db.commit()
            db.refresh(fp_prod)
        if fp_prod is not None:
            resp_fp = persist_analysis(db, current_user, fp_prod, ocr_text=ocr_text)
            resp_fp = _forced_name_search_legal(resp_fp)
            return _annotate_name_search_response(
                resp_fp,
                sources=([str(fast_path_rec["url"])] if fast_path_rec.get("url") else []),
                notes=[],
                product=fp_prod,
                extraction_path="name_search_catalog_fast_path",
            )

    if not web_snippets and catalog_records:
        extra_notes.append(
            "Web search returned no results or was unavailable; analysis used retrieved catalog records."
        )

    search_llm_cap = min(3, max(1, int(settings.MAX_LLM_CALLS_PER_SCAN)))
    if not catalog_records and not web_snippets:
        logger.info("[SEARCH] step=llm_budget calls=0 cap=%d outcome=not_found", search_llm_cap)
        cache.set(
            cache_key,
            _CacheEntry(
                expires_at=time.monotonic() + float(settings.NAME_SEARCH_NEGATIVE_CACHE_TTL_SECONDS),
                status="not_found",
            ),
            max_size=settings.NAME_SEARCH_CACHE_MAX_SIZE,
        )
        raise HTTPException(status_code=404, detail="No matching product found")

    budget = ScanCallBudget(max_calls=search_llm_cap)
    cand_dict = candidate.model_dump() if candidate is not None else None
    resolution: Optional[NameSearchResolution] = None
    if settings.has_llm_configured:
        resolution = await resolve_product_by_name_with_llm(
            query=effective_query,
            category_hint=norm_cat,
            catalog_records=catalog_records,
            web_snippets=web_snippets,
            gemini_api_key=settings.GEMINI_API_KEY,
<<<<<<< HEAD
=======
            gemini_base_url=settings.GEMINI_BASE_URL,
            gemini_primary_model=settings.GEMINI_PRIMARY_MODEL,
            gemini_fallback_model=settings.GEMINI_FALLBACK_MODEL,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
            selected_candidate=cand_dict,
            primary_timeout_seconds=settings.LLM_PRIMARY_TIMEOUT_SECONDS,
            fallback_timeout_seconds=settings.LLM_FALLBACK_TIMEOUT_SECONDS,
            max_retries=settings.LLM_MAX_RETRIES,
            backoff_base_seconds=settings.LLM_BACKOFF_BASE_SECONDS,
            budget=budget,
            use_cache=True,
        )

    logger.info(
        "[SEARCH] step=llm_budget calls=%d cap=%d outcome=%s",
        budget.calls_used,
        budget.max_calls,
        resolution.resolution_status if resolution is not None else "fallback",
    )

    if resolution is None or (resolution.resolution_status == "not_found" and catalog_records):
        # Clean fallback when LLM key is unset, fails, or returns none/not_found despite catalog hit:
        # degrade cleanly to retrieved OFF/local record if available, never blanking identity.
        if catalog_records:
            top_rec = catalog_records[0]
            fallback_prod = db.query(Product).filter(Product.name == top_rec.get("product_name")).first()
            if fallback_prod is None and top_rec.get("product_name"):
                cat_fb = top_rec.get("category") or to_internal_category(classify_product_type(top_rec)) or "food"
                fallback_prod = Product(
                    barcode=top_rec.get("barcode"),
                    name=str(top_rec["product_name"]),
                    brand=top_rec.get("brand"),
                    category=cat_fb,
                    ingredients_text=top_rec.get("ingredients_text"),
                    off_data=json.dumps(
                        {
                            "product_name": top_rec.get("product_name"),
                            "brands": top_rec.get("brand"),
                            "quantity": top_rec.get("quantity"),
                            "ingredients_text": top_rec.get("ingredients_text"),
                            "nutriments": top_rec.get("nutriments_100g") or {},
                            "_safescan_source": top_rec.get("source") or "off",
                            "_safescan_source_urls": [top_rec["url"]] if top_rec.get("url") else [],
                            "_safescan_name_search": True,
                            "_safescan_unverified_web": (
                                str(top_rec.get("source") or "").casefold() == "web_search"
                            ),
                        }
                    ),
                )
                db.add(fallback_prod)
                db.commit()
                db.refresh(fallback_prod)
            if fallback_prod is not None:
                extra_notes.append(
                    "LLM structuring unavailable; analysis degraded cleanly to retrieved catalog record."
                )
                resp_fb = persist_analysis(db, current_user, fallback_prod, ocr_text=ocr_text)
                resp_fb = _forced_name_search_legal(resp_fb).model_copy(
                    update={"partial_extraction": True, "offline_extraction": True}
                )
                return _annotate_name_search_response(
                    resp_fb,
                    sources=([str(top_rec["url"])] if top_rec.get("url") else []),
                    notes=extra_notes,
                    product=fallback_prod,
                    extraction_path="name_search_catalog_fallback",
                )

        raise HTTPException(status_code=404, detail="No matching product found")

    if resolution.resolution_status == "not_found":
        cache.set(
            cache_key,
            _CacheEntry(
                expires_at=time.monotonic() + float(settings.NAME_SEARCH_NEGATIVE_CACHE_TTL_SECONDS),
                status="not_found",
            ),
            max_size=settings.NAME_SEARCH_CACHE_MAX_SIZE,
        )
        raise HTTPException(status_code=404, detail="No matching product found")

    if resolution.resolution_status == "ambiguous":
        cache.set(
            cache_key,
            _CacheEntry(
                expires_at=time.monotonic() + float(settings.NAME_SEARCH_CACHE_TTL_SECONDS),
                status="ambiguous",
                candidates=resolution.candidates,
                sources=resolution.sources,
            ),
            max_size=settings.NAME_SEARCH_CACHE_MAX_SIZE,
        )
        return _ambiguous_response(
            query=product_name,
            candidates=resolution.candidates,
            sources=resolution.sources,
        )

    disc_query = ""
    disc_hits = len(web_snippets)
    if resolution.extraction is not None:
        ext = resolution.extraction
        cur_ing = (
            list(ext.ingredients.value or [])
            if isinstance(ext.ingredients.value, list)
            else (split_ingredients(ext.ingredients_raw) if ext.ingredients_raw else [])
        )
        target_name = ext.product_name.value or effective_query
        target_cat = ext.category.value or norm_cat
        if (
            ingredients_need_discovery(cur_ing, product_name=target_name, category=target_cat)
            and settings.has_llm_configured
            and (not cur_ing or budget.calls_used < budget.max_calls)
        ):
            try:
                discovered_web = await asyncio.wait_for(
                    discover_missing_ingredients_async(
                        barcode=ext.barcode.value,
                        brand=ext.brand.value,
                        product_name=target_name,
                        category_hint=target_cat,
                        ocr_text=ocr_text,
                        tavily_api_key=settings.TAVILY_API_KEY,
                        serper_api_key=settings.SERPER_API_KEY,
                        gemini_api_key=settings.GEMINI_API_KEY,
<<<<<<< HEAD
=======
                        gemini_base_url=settings.GEMINI_BASE_URL,
                        gemini_primary_model=settings.GEMINI_PRIMARY_MODEL,
                        gemini_fallback_model=settings.GEMINI_FALLBACK_MODEL,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
                        budget=budget if budget.calls_used < budget.max_calls else None,
                    ),
                    timeout=settings.LLM_ENRICHMENT_TIMEOUT_SECONDS,
                )
            except asyncio.TimeoutError:
                discovered_web = None
            except Exception:
                discovered_web = None
            if discovered_web is not None:
                disc_diag = getattr(discovered_web, "_diag", None) or {}
                if disc_diag:
                    disc_query = str(disc_diag.get("query") or "")
                    disc_hits = int(disc_diag.get("hits") or disc_hits)
                updated_ext, _, enriched_ing = coalesce_web_extraction_into_product_extraction(
                    ext, discovered_web
                )
                if updated_ext is not ext:
                    resolution = resolution.model_copy(
                        update={
                            "extraction": updated_ext,
                            "sources": list(
                                dict.fromkeys([*resolution.sources, *(discovered_web.sources or [])])
                            ),
                            "listed_price": resolution.listed_price or discovered_web.mrp,
                        }
                    )
                    if (
                        enriched_ing
                        and "Ingredients enriched via Indian product lookup" not in extra_notes
                    ):
                        extra_notes.append("Ingredients enriched via Indian product lookup")

    stored_product = _upsert_deduplicated_web_product(
        db,
        resolution=resolution,
        fallback_query=effective_query,
        category_hint=norm_cat,
    )
    cache.set(
        cache_key,
        _CacheEntry(
            expires_at=time.monotonic() + float(settings.NAME_SEARCH_CACHE_TTL_SECONDS),
            status="resolved",
            product_id=str(stored_product.id),
            sources=resolution.sources,
            notes=extra_notes,
            extraction=resolution.extraction,
        ),
        max_size=settings.NAME_SEARCH_CACHE_MAX_SIZE,
    )
    resp = persist_analysis(
        db,
        current_user,
        stored_product,
        ocr_text=ocr_text,
        structured_extraction=resolution.extraction,
    )
    resp = _forced_name_search_legal(resp)
    final_ing_len = len(resp.ingredients)
    logger.info(
        '[INGREDIENT_LOOKUP] source=%s query="%s" hits=%d ingredients_found=%d',
        "web_llm" if final_ing_len > 0 else "none",
        disc_query or effective_query,
        disc_hits,
        final_ing_len,
    )
    return _annotate_name_search_response(
        resp,
        sources=resolution.sources,
        notes=extra_notes,
        product=stored_product,
        extraction_path="name_search_llm",
    )
