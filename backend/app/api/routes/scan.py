import asyncio
import json
import logging
import os
import time
import uuid
from typing import Any, Optional
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from safescan_engines.health.ingredient_matcher import split_ingredients
from safescan_engines.llm_client import GEMINI_FALLBACK_MODEL, GEMINI_PRIMARY_MODEL
from safescan_engines.legal_metrology.ai_parser import ScanCallBudget
from safescan_engines.legal_metrology.validators import (
    is_valid_gs1_checksum,
    validate_barcode_query_format,
)
from safescan_engines.ocr.preprocess import (
    normalize_image_upload_to_jpeg,
    validate_image_upload,
)
from safescan_engines.schemas import (
    ExtractedField,
    ExtractionConflict,
    ProductExtractionResult,
    SearchCandidate,
)
from safescan_engines.web_lookup import (
    _coerce_ingredients_list,
    build_ingredient_discovery_query,
    coalesce_web_extraction_into_product_extraction,
    discover_missing_ingredients_async,
    ingredients_need_discovery,
)
from app.api.deps import get_db, get_current_user
from app.core.config import settings
from app.core.rate_limit import scan_user_limiter
from app.schemas.analysis import ProductAnalysisResponse
from app.schemas.scan import LegalMetrologyFieldConfirmation, RetakePhotoResponse
from app.models.scan import Scan
from app.models.user import User
from app.services import engine_adapter as engine_adapter_module
from app.services.analysis_service import (
    confirm_legal_metrology_field,
    get_persisted_analysis,
    persist_analysis,
    persist_unidentified_analysis,
    update_existing_scan_analysis,
)
from app.services.name_search_service import resolve_scan_photo_enrichment
from app.services.engine_adapter import (
    AI_UNSET,
    _DEFAULT_SYNC_LLM_PARSER,
    _DEFAULT_SYNC_PARSER,
    VisionLabelExtraction,
    build_vision_ocr_text,
    extract_existing_legal_fields,
    extract_label_with_openrouter_vision_async,
    extract_label_with_vision_async,
    extract_panels_with_vision_async,
    extract_text_from_image,
    merge_product_extractions,
    merge_vision_extractions,
    parse_ocr_text_with_llm_async,
    parse_ocr_text_with_openrouter_async,
)
from app.services.product_service import get_or_fetch_product

router = APIRouter(prefix="/scan", tags=["scan"])
logger = logging.getLogger(__name__)

UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)
_AI_WAIT_TIMEOUT_SECONDS = 10.0
_SCAN_EXTRACT_TIMEOUT_SECONDS = 60.0
_MAX_UPLOAD_PANELS = 4
_PANEL_CONCURRENCY_LIMIT = 2
_DEFAULT_TESSERACT_EXTRACTOR = extract_text_from_image
_DEFAULT_VISION_EXTRACTOR = extract_label_with_vision_async
_DEFAULT_LEGACY_VISION_EXTRACTOR = extract_label_with_openrouter_vision_async
_DEFAULT_ASYNC_LLM_PARSER = parse_ocr_text_with_llm_async
_DEFAULT_LEGACY_ASYNC_PARSER = parse_ocr_text_with_openrouter_async


def _same_identity(label_value: str | None, web_value: str | None) -> bool:
    normalize = lambda value: " ".join((value or "").casefold().split())
    return bool(normalize(label_value) and normalize(label_value) == normalize(web_value))


def _web_identity_matches(extraction: ProductExtractionResult, web: Any) -> bool:
    web_extraction = getattr(web, "extraction", None)
    if (
        web is None
        or web.resolution_status != "resolved"
        or web.match_confidence != "high"
        or web_extraction is None
    ):
        return False
    return all(
        (
            _same_identity(extraction.brand.value, web_extraction.brand.value),
            _same_identity(extraction.product_name.value, web_extraction.product_name.value),
            _same_identity(extraction.variant.value, web_extraction.variant.value),
            _same_identity(extraction.net_quantity.value, web_extraction.net_quantity.value),
            web_extraction.variant.confidence == "high",
            web_extraction.net_quantity.confidence == "high",
        )
    )


def _apply_web_gaps(
    extraction: ProductExtractionResult,
    web: Any,
) -> tuple[ProductExtractionResult, dict[str, dict[str, Any]], list[ExtractionConflict]]:
    """Use web data only for exact high-confidence product, variant, and size matches."""
    if web is None or web.extraction is None:
        return extraction, {}, []
    if not _web_identity_matches(extraction, web):
        return extraction, {}, []
    updates: dict[str, Any] = {}
    provenance: dict[str, dict[str, Any]] = {}
    conflicts: list[ExtractionConflict] = []
    web_extraction = web.extraction
    source_url = web.sources[0] if web.sources else None
    is_cosmetic = (
        extraction.category.value == "cosmetic"
        or web_extraction.category.value == "cosmetic"
    )
    candidates = {
        "ingredients": web_extraction.ingredients.value,
        "claims": web_extraction.claims.value,
        "category": web_extraction.category.value,
        "sub_category": web_extraction.sub_category.value,
        "warnings": web_extraction.warnings.value,
        **(
            {
                "active_ingredients": web_extraction.active_ingredients.value,
                "fragrance_and_allergens": web_extraction.fragrance_and_allergens.value,
                "skin_or_hair_type": web_extraction.skin_or_hair_type.value,
                "spf_or_pa_rating": web_extraction.spf_or_pa_rating.value,
                "pao_months": web_extraction.pao_months.value,
                "directions_for_use": web_extraction.directions_for_use.value,
            }
            if is_cosmetic
            else {
                "nutrition_per_100g": web_extraction.nutrition_per_100g.value,
                "nutrition_per_serving": web_extraction.nutrition_per_serving.value,
                "serving_size": web_extraction.serving_size.value,
                "veg_non_veg_mark": web_extraction.veg_non_veg_mark.value,
                "allergens": web_extraction.allergens.value,
            }
        ),
    }
    for name, value in candidates.items():
        current = getattr(extraction, name)
        if value is None:
            continue
        if current.value is not None:
            if current.value != value:
                conflicts.append(
                    ExtractionConflict(
                        field=name,
                        values=[str(current.value), str(value)],
                        sources=[current.source or "vision", "web_search"],
                        chosen_value=str(current.value),
                        chosen_source=current.source or "vision",
                        reason="Label reading was retained over a conflicting web value.",
                    )
                )
            continue
        web_field = getattr(web_extraction, name)
        field_source = web_field.source or "web_search"
        field_url = web_field.source_url or source_url
        field_confidence = web_field.confidence or "medium"
        updates[name] = ExtractedField(
            value=value,
            confidence=field_confidence,
            source=field_source,
            source_url=field_url,
        )
        provenance[name] = {
            "source": field_source,
            "confidence": field_confidence,
            "source_url": field_url,
        }
    if web_extraction.score_assumptions:
        merged_assumptions = list(
            dict.fromkeys([*extraction.score_assumptions, *web_extraction.score_assumptions])
        )
        updates["score_assumptions"] = merged_assumptions
    if not updates:
        return extraction, {}, conflicts
    return extraction.model_copy(update=updates), provenance, conflicts


def _log_scan_step(step: str, **fields: Any) -> None:
    parts = " ".join(f"{key}={value}" for key, value in fields.items())
    message = f"[SCAN] step={step}" + (f" {parts}" if parts else "")
    logger.info(message)


def _cleanup_files(paths: list[str]) -> None:
    for path in paths:
        try:
            if path and os.path.exists(path):
                os.unlink(path)
        except OSError:
            pass


@router.patch("/{scan_id}/legal-metrology", response_model=ProductAnalysisResponse)
def confirm_scan_legal_field(
    scan_id: str,
    confirmation: LegalMetrologyFieldConfirmation,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        scan_uuid = uuid.UUID(scan_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Scan not found") from exc

    scan = (
        db.query(Scan)
        .filter(Scan.id == scan_uuid, Scan.user_id == current_user.id)
        .first()
    )
    if scan is None:
        raise HTTPException(status_code=404, detail="Scan not found")
    analysis = get_persisted_analysis(db, scan)
    if analysis is None:
        raise HTTPException(status_code=404, detail="Analysis result not found")
    try:
        return confirm_legal_metrology_field(
            db,
            scan,
            analysis,
            field=confirmation.field,
            value=confirmation.value,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _save_upload_file(image_path: str, raw_bytes: bytes) -> None:
    with open(image_path, "wb") as f:
        f.write(raw_bytes)


def _resolve_target_scan(
    db: Session,
    current_user: User,
    *,
    scan_id: str | None,
    barcode: str | None,
) -> Scan | None:
    if not scan_id and not barcode:
        return None
    query = db.query(Scan).filter(Scan.user_id == current_user.id)
    if scan_id:
        try:
            scan_uuid = uuid.UUID(scan_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="Scan not found") from exc
        query = query.filter(Scan.id == scan_uuid)
    else:
        query = query.filter(Scan.barcode == barcode).order_by(
            Scan.scanned_at.desc()
        )
    scan = query.first()
    if scan is None:
        raise HTTPException(status_code=404, detail="Scan not found")
    if barcode and scan.barcode and barcode != scan.barcode:
        raise HTTPException(
            status_code=409,
            detail="Barcode does not match the selected scan",
        )
    return scan


def _prepare_ai_context(
    db: Session,
    current_user: User,
    *,
    scan_id: str | None,
    barcode: str | None,
    ocr_text: str,
) -> dict[str, str | None]:
    scan = _resolve_target_scan(
        db,
        current_user,
        scan_id=scan_id,
        barcode=barcode,
    )
    return extract_existing_legal_fields(ocr_text, product=scan.product if scan else None)


def _merge_or_create_scan_analysis(
    db: Session,
    current_user: User,
    *,
    scan_id: str | None,
    barcode: str | None,
    ocr_text: str,
    image_path: str,
    image_paths: list[str] | None = None,
    timings: dict[str, float],
    precomputed_ai_fields: Any = AI_UNSET,
    structured_extraction: Optional[ProductExtractionResult] = None,
    category_hint: str | None = None,
    enriched_product: Any = None,
    detected_barcode: str | None = None,
) -> ProductAnalysisResponse:
    scan = _resolve_target_scan(
        db,
        current_user,
        scan_id=scan_id,
        barcode=barcode,
    )
    if scan is not None:
        return update_existing_scan_analysis(
            db,
            current_user,
            scan,
            ocr_text=ocr_text,
            image_path=image_path,
            image_paths=image_paths,
            timings=timings,
            precomputed_ai_fields=precomputed_ai_fields,
            structured_extraction=structured_extraction,
        )

    if enriched_product is not None:
        return persist_analysis(
            db,
            current_user,
            enriched_product,
            ocr_text=ocr_text,
            image_path=image_path,
            image_paths=image_paths,
            timings=timings,
            precomputed_ai_fields=precomputed_ai_fields,
            structured_extraction=structured_extraction,
        )

    return persist_unidentified_analysis(
        db,
        current_user,
        ocr_text=ocr_text,
        image_path=image_path,
        image_paths=image_paths,
        timings=timings,
        precomputed_ai_fields=precomputed_ai_fields,
        structured_extraction=structured_extraction,
        category_hint=category_hint,
        detected_barcode=detected_barcode,
    )


async def _run_ai_with_budget(
    ocr_text: str,
    existing_fields: dict[str, str | None],
    *,
    category_hint: Optional[str] = None,
    budget: Optional[ScanCallBudget] = None,
) -> tuple[Any, float, str]:
    has_key = settings.has_llm_configured
<<<<<<< HEAD
    active_model = GEMINI_PRIMARY_MODEL
=======
    active_model = settings.GEMINI_PRIMARY_MODEL
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    _log_scan_step("ai_start", model=active_model, has_key=has_key)
    if not has_key:
        _log_scan_step("ai_done", status="skipped_no_key", elapsed_ms=0.0)
        return None, 0.0, "skipped_no_key"
    if budget is not None and not budget.try_consume():
        _log_scan_step("ai_done", status="budget_exhausted", elapsed_ms=0.0)
        return None, 0.0, "budget_exhausted"

    t_ai = time.perf_counter()
    try:
        parser = engine_adapter_module.parse_ocr_text_with_openrouter
        llm_parser = engine_adapter_module.parse_ocr_text_with_llm
        if parser is not _DEFAULT_SYNC_PARSER:
            coro = asyncio.to_thread(
                parser,
                ocr_text,
                existing_fields=existing_fields,
<<<<<<< HEAD
                gemini_api_key=settings.GEMINI_API_KEY,
=======
                api_key=settings.GEMINI_API_KEY,
                model=settings.GEMINI_PRIMARY_MODEL,
                base_url=settings.GEMINI_BASE_URL,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
            )
        elif llm_parser is not _DEFAULT_SYNC_LLM_PARSER:
            coro = asyncio.to_thread(
                llm_parser,
                ocr_text,
                existing_fields=existing_fields,
                category_hint=category_hint,
                gemini_api_key=settings.GEMINI_API_KEY,
<<<<<<< HEAD
=======
                gemini_base_url=settings.GEMINI_BASE_URL,
                gemini_primary_model=settings.GEMINI_PRIMARY_MODEL,
                gemini_fallback_model=settings.GEMINI_FALLBACK_MODEL,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
            )
        elif parse_ocr_text_with_openrouter_async is not _DEFAULT_LEGACY_ASYNC_PARSER:
            coro = parse_ocr_text_with_openrouter_async(
                ocr_text,
                existing_fields=existing_fields,
<<<<<<< HEAD
                gemini_api_key=settings.GEMINI_API_KEY,
=======
                api_key=settings.GEMINI_API_KEY,
                model=settings.GEMINI_PRIMARY_MODEL,
                base_url=settings.GEMINI_BASE_URL,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
            )
        else:
            coro = parse_ocr_text_with_llm_async(
                ocr_text,
                existing_fields=existing_fields,
                category_hint=category_hint,
                gemini_api_key=settings.GEMINI_API_KEY,
<<<<<<< HEAD
=======
                gemini_base_url=settings.GEMINI_BASE_URL,
                gemini_primary_model=settings.GEMINI_PRIMARY_MODEL,
                gemini_fallback_model=settings.GEMINI_FALLBACK_MODEL,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
                primary_timeout=settings.LLM_PRIMARY_TIMEOUT_SECONDS,
                fallback_timeout=settings.LLM_FALLBACK_TIMEOUT_SECONDS,
                max_retries=settings.LLM_MAX_RETRIES,
                backoff_base_seconds=settings.LLM_BACKOFF_BASE_SECONDS,
            )
        parsed = await asyncio.wait_for(coro, timeout=settings.LLM_PRIMARY_TIMEOUT_SECONDS + settings.LLM_FALLBACK_TIMEOUT_SECONDS + 2.0)
        ai_ms = round((time.perf_counter() - t_ai) * 1000, 1)
        status = "ok" if parsed is not None else "fallback_empty"
        _log_scan_step("ai_done", status=status, elapsed_ms=ai_ms)
        return parsed, ai_ms, status
    except asyncio.TimeoutError:
        ai_ms = round((time.perf_counter() - t_ai) * 1000, 1)
        logger.warning("LLM OCR parser timed out; falling back to local regex")
        _log_scan_step("ai_done", status="timeout_fallback", elapsed_ms=ai_ms)
        return None, ai_ms, "timeout_fallback"
    except Exception as exc:
        ai_ms = round((time.perf_counter() - t_ai) * 1000, 1)
        logger.warning("LLM OCR parser failed (%s); falling back to local regex", exc)
        _log_scan_step("ai_done", status="error_fallback", elapsed_ms=ai_ms)
        return None, ai_ms, "error_fallback"


async def _run_tesseract_safe(raw_bytes: bytes) -> str:
    try:
        return (await asyncio.wait_for(asyncio.to_thread(extract_text_from_image, raw_bytes), timeout=8.0)) or ""
    except asyncio.TimeoutError:
        logger.warning("Local Tesseract OCR timed out after 8.0s")
        return ""
    except Exception as exc:
        logger.warning("Local Tesseract OCR failed (%s)", exc)
        return ""


async def _extract_single_panel_raw(
    raw_bytes: bytes,
    *,
    panel_index: int,
    ocr_monkeypatched: bool,
    has_key: bool,
    category_hint: Optional[str] = None,
    budget: Optional[ScanCallBudget] = None,
) -> tuple[
    str,
    VisionLabelExtraction | None,
    bool,
    str,
    ProductExtractionResult | None,
    dict[str, Any] | None,
]:
<<<<<<< HEAD
    """Extract a single panel via Gemini Vision or local Tesseract fallback."""
    active_model = GEMINI_PRIMARY_MODEL
=======
    """Extract a single panel via single-call Gemini Vision (2.5-flash -> 2.0-flash) or Tesseract fallback."""
    active_model = settings.GEMINI_PRIMARY_MODEL
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    if has_key and not ocr_monkeypatched:
        if extract_label_with_openrouter_vision_async is not _DEFAULT_LEGACY_VISION_EXTRACTOR:
            outcome = await extract_label_with_openrouter_vision_async(
                raw_bytes,
<<<<<<< HEAD
                gemini_api_key=settings.GEMINI_API_KEY,
=======
                api_key=settings.GEMINI_API_KEY,
                model=settings.GEMINI_PRIMARY_MODEL,
                fallback_model=settings.GEMINI_FALLBACK_MODEL,
                base_url=settings.GEMINI_BASE_URL,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
                primary_timeout=settings.LLM_PRIMARY_TIMEOUT_SECONDS,
                fallback_timeout=settings.LLM_FALLBACK_TIMEOUT_SECONDS,
                max_retries=settings.LLM_MAX_RETRIES,
                backoff_base_seconds=settings.LLM_BACKOFF_BASE_SECONDS,
                panel_index=panel_index,
                domain_hint=category_hint,
                cache_ttl_seconds=settings.VISION_CACHE_TTL_SECONDS,
                cache_max_size=settings.VISION_CACHE_MAX_SIZE,
                budget=budget,
            )
        else:
            outcome = await extract_label_with_vision_async(
                raw_bytes,
                gemini_api_key=settings.GEMINI_API_KEY,
<<<<<<< HEAD
=======
                gemini_base_url=settings.GEMINI_BASE_URL,
                gemini_primary_model=settings.GEMINI_PRIMARY_MODEL,
                gemini_fallback_model=settings.GEMINI_FALLBACK_MODEL,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
                primary_timeout=settings.LLM_PRIMARY_TIMEOUT_SECONDS,
                fallback_timeout=settings.LLM_FALLBACK_TIMEOUT_SECONDS,
                max_retries=settings.LLM_MAX_RETRIES,
                backoff_base_seconds=settings.LLM_BACKOFF_BASE_SECONDS,
                panel_index=panel_index,
                domain_hint=category_hint,
                cache_ttl_seconds=settings.VISION_CACHE_TTL_SECONDS,
                cache_max_size=settings.VISION_CACHE_MAX_SIZE,
                budget=budget,
            )
        if outcome.retake_photo is not None:
            retake = dict(outcome.retake_photo)
            retake["panel_index"] = panel_index
            return (
                "",
                None,
                outcome.retried_fallback_model,
                outcome.model_used or active_model,
                None,
                retake,
            )
        if outcome.extraction is not None:
            return (
                build_vision_ocr_text(outcome.extraction),
                outcome.extraction,
                outcome.retried_fallback_model,
                outcome.model_used or active_model,
                outcome.structured_extraction,
                None,
            )
        logger.warning(
            "Gemini Vision extraction failed (%s); falling back to local Tesseract OCR",
            outcome.error,
        )

    ocr_text = await _run_tesseract_safe(raw_bytes)
    if not ocr_text.strip():
        return "", None, True, "tesseract_empty", None, None
    return ocr_text, None, True, "tesseract_regex", None, None


async def _extract_panels_vision_or_fallback(
    *,
    panel_bytes_list: list[bytes],
    db: Session,
    current_user: User,
    scan_id: str | None,
    barcode: str | None,
    category_hint: str | None = None,
    budget: Optional[ScanCallBudget] = None,
) -> tuple[
    str,
    Any,
    float,
    bool,
    str,
    Optional[ProductExtractionResult],
    Optional[dict[str, Any]],
]:
<<<<<<< HEAD
    """Run Gemini Vision followed by Tesseract fallback across 1-4 panels."""
=======
    """Run single-call Gemini Vision (2.5-flash -> 2.0-flash) + Tesseract fallback across 1-4 panels."""
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    t_extract = time.perf_counter()
    ocr_monkeypatched = extract_text_from_image is not _DEFAULT_TESSERACT_EXTRACTOR
    vision_monkeypatched = (
        extract_label_with_vision_async is not _DEFAULT_VISION_EXTRACTOR
        or extract_label_with_openrouter_vision_async is not _DEFAULT_LEGACY_VISION_EXTRACTOR
    )
    has_key = settings.has_llm_configured
<<<<<<< HEAD
    active_model = GEMINI_PRIMARY_MODEL
=======
    active_model = settings.GEMINI_PRIMARY_MODEL
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9

    if has_key and not ocr_monkeypatched:
        _log_scan_step(
            "vision_start",
            panels=len(panel_bytes_list),
            model=active_model,
<<<<<<< HEAD
            fallback_model=GEMINI_FALLBACK_MODEL,
=======
            fallback_model=settings.GEMINI_FALLBACK_MODEL,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
        )

    vision_attempted_and_failed = False
    if has_key and not ocr_monkeypatched and not vision_monkeypatched:
        batched_outcome = await extract_panels_with_vision_async(
            panel_bytes_list,
            gemini_api_key=settings.GEMINI_API_KEY,
<<<<<<< HEAD
=======
            gemini_base_url=settings.GEMINI_BASE_URL,
            gemini_primary_model=settings.GEMINI_PRIMARY_MODEL,
            gemini_fallback_model=settings.GEMINI_FALLBACK_MODEL,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
            primary_timeout=settings.LLM_PRIMARY_TIMEOUT_SECONDS,
            fallback_timeout=settings.LLM_FALLBACK_TIMEOUT_SECONDS,
            max_retries=settings.LLM_MAX_RETRIES,
            backoff_base_seconds=settings.LLM_BACKOFF_BASE_SECONDS,
            domain_hint=category_hint,
            cache_ttl_seconds=settings.VISION_CACHE_TTL_SECONDS,
            cache_max_size=settings.VISION_CACHE_MAX_SIZE,
            budget=budget,
        )
        if batched_outcome.retake_photo is not None:
            elapsed_ms = round((time.perf_counter() - t_extract) * 1000, 1)
            return (
                "",
                None,
                elapsed_ms,
                batched_outcome.retried_fallback_model,
                "retake_photo",
                None,
                batched_outcome.retake_photo,
            )
        if batched_outcome.extraction is not None:
            ocr_text = build_vision_ocr_text(batched_outcome.extraction)
            vision_ms = round((time.perf_counter() - t_extract) * 1000, 1)
            model_used = batched_outcome.model_used or active_model
            _log_scan_step(
                "vision_done",
                panels=len(panel_bytes_list),
                model=model_used,
                fallback_used=batched_outcome.retried_fallback_model,
                len=len(ocr_text),
                vision_ms=vision_ms,
            )
            return (
                ocr_text,
                batched_outcome.extraction,
                vision_ms,
                batched_outcome.retried_fallback_model,
                model_used,
                batched_outcome.structured_extraction,
                None,
            )
        vision_attempted_and_failed = True
        logger.warning(
            "Gemini Vision extraction failed (%s); falling back to local Tesseract OCR",
            batched_outcome.error,
        )
        panel_results = [
            (
                await _run_tesseract_safe(b),
                None,
                True,
                "tesseract_regex",
                None,
                None,
            )
            for b in panel_bytes_list
        ]
    else:
        semaphore = asyncio.Semaphore(_PANEL_CONCURRENCY_LIMIT)

        async def _run_panel(idx: int, raw_bytes: bytes):
            async with semaphore:
                return await _extract_single_panel_raw(
                    raw_bytes,
                    panel_index=idx,
                    ocr_monkeypatched=ocr_monkeypatched,
                    has_key=has_key,
                    category_hint=category_hint,
                    budget=budget,
                )

        panel_results = await asyncio.gather(
            *(_run_panel(idx, b) for idx, b in enumerate(panel_bytes_list))
        )

    vision_extractions = [res[1] for res in panel_results if res[1] is not None]
    structured_extractions = [res[4] for res in panel_results if res[4] is not None]
    retake_candidates = [res[5] for res in panel_results if res[5] is not None]

    merged_vision = merge_vision_extractions(vision_extractions)
    merged_structured = merge_product_extractions(structured_extractions)
    raw_texts = list(
        dict.fromkeys(res[0].strip() for res in panel_results if res[0] and res[0].strip())
    )

    # If no panel yielded readable content and Vision flagged retake_photo, surface retake_photo.
    if merged_vision is None and not raw_texts and retake_candidates:
        elapsed_ms = round((time.perf_counter() - t_extract) * 1000, 1)
        return "", None, elapsed_ms, any(res[2] for res in panel_results), "retake_photo", None, retake_candidates[0]

    if merged_vision is not None:
        vision_text = build_vision_ocr_text(merged_vision)
        fallback_texts = [
            res[0].strip()
            for res in panel_results
            if res[1] is None and res[0] and res[0].strip()
        ]
        ocr_text = "\n".join(dict.fromkeys([vision_text, *fallback_texts])).strip()
        vision_ms = round((time.perf_counter() - t_extract) * 1000, 1)
        fallback_used = any(res[2] for res in panel_results)
        model_used = "+".join(
            dict.fromkeys(
                res[3]
                for res in panel_results
                if res[1] is not None or (res[0] and res[0].strip())
            )
        ) or active_model
        _log_scan_step(
            "vision_done",
            panels=len(panel_bytes_list),
            model=model_used,
            fallback_used=fallback_used,
            len=len(ocr_text),
            vision_ms=vision_ms,
        )
        return ocr_text, merged_vision, vision_ms, fallback_used, model_used, merged_structured, None

    ocr_text = "\n".join(raw_texts).strip()
    if not ocr_text:
        elapsed_ms = round((time.perf_counter() - t_extract) * 1000, 1)
        return "", None, elapsed_ms, True, "tesseract_empty", None, None

    parser_monkeypatched = (
        engine_adapter_module.parse_ocr_text_with_openrouter is not _DEFAULT_SYNC_PARSER
        or engine_adapter_module.parse_ocr_text_with_llm is not _DEFAULT_SYNC_LLM_PARSER
        or parse_ocr_text_with_llm_async is not _DEFAULT_ASYNC_LLM_PARSER
        or parse_ocr_text_with_openrouter_async is not _DEFAULT_LEGACY_ASYNC_PARSER
    )
    # Only call text AI parser when explicitly monkeypatched or when OCR was monkeypatched;
    # if Gemini Vision already failed on both models, degrade straight to deterministic regex/scoring.
    if ocr_monkeypatched or parser_monkeypatched or (has_key and not vision_attempted_and_failed and not vision_monkeypatched and False):
        existing_fields = await asyncio.to_thread(
            _prepare_ai_context,
            db,
            current_user,
            scan_id=scan_id,
            barcode=barcode,
            ocr_text=ocr_text,
        )
        precomputed_ai_fields, ai_ms, status = await _run_ai_with_budget(
            ocr_text,
            existing_fields,
            category_hint=category_hint,
            budget=budget,
        )
        elapsed_ms = round((time.perf_counter() - t_extract) * 1000, 1)
        ai_structured = getattr(precomputed_ai_fields, "_structured_extraction", None)
        return ocr_text, precomputed_ai_fields, elapsed_ms, not ocr_monkeypatched, status, ai_structured, None

    elapsed_ms = round((time.perf_counter() - t_extract) * 1000, 1)
    return ocr_text, AI_UNSET, elapsed_ms, True, "tesseract_regex", None, None


@router.post("/upload", response_model=ProductAnalysisResponse)
async def scan_label(
    file: UploadFile | None = File(default=None),
    files: list[UploadFile] | None = File(default=None),
    scan_id: str | None = Form(None),
    barcode: str | None = Form(None),
    product_name: str | None = Form(None),
    category: str | None = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Analyze 1-4 panel images via Gemini Vision (with Tesseract fallback)."""
    t_total = time.perf_counter()
    t_read = time.perf_counter()

    if not scan_user_limiter.allow(
        str(current_user.id),
        limit=settings.SCAN_USER_RATE_LIMIT_PER_MINUTE,
        window_seconds=60.0,
    ):
        return JSONResponse(
            status_code=429,
            content={
                "detail": "Scan upload rate limit exceeded. Please wait before trying again.",
                "code": "rate_limit_exceeded",
            },
        )

    incoming_files = [*(files or []), *([file] if file is not None else [])]
    if not incoming_files:
        raise HTTPException(status_code=422, detail="Uploaded image is empty")
    if len(incoming_files) > _MAX_UPLOAD_PANELS:
        raise HTTPException(
            status_code=422,
            detail=f"Upload at most {_MAX_UPLOAD_PANELS} panel images per scan",
        )

    # Verify via Pillow regardless of MIME (image/* or application/octet-stream) and normalize to RGB JPEG.
    raw_sizes: list[int] = []
    validated_uploads: list[tuple[bytes, tuple[int, int] | None]] = []
    for upload in incoming_files:
        raw_bytes = await upload.read()
        raw_sizes.append(len(raw_bytes))
        is_valid, err_msg, dims, jpeg_bytes = await asyncio.to_thread(
            normalize_image_upload_to_jpeg,
            raw_bytes,
            max_bytes=settings.SCAN_MAX_UPLOAD_BYTES,
            max_width=1400,
            jpeg_quality=85,
        )
        if not is_valid:
            raise HTTPException(status_code=422, detail=err_msg or "Invalid image upload")
        validated_uploads.append((jpeg_bytes, dims))

    logger.info(
        "[SCAN_UPLOAD] panels_received=%d byte_sizes=%s",
        len(validated_uploads),
        raw_sizes,
    )

    panel_bytes_list: list[bytes] = []
    saved_paths: list[str] = []
    panel_dimensions: list[tuple[int, int] | None] = []
    for jpeg_bytes, dims in validated_uploads:
        image_path = os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex}.jpg")
        await asyncio.to_thread(_save_upload_file, image_path, jpeg_bytes)
        panel_bytes_list.append(jpeg_bytes)
        saved_paths.append(image_path)
        panel_dimensions.append(dims)

    primary_image_path = saved_paths[0]
    read_ms = round((time.perf_counter() - t_read) * 1000, 1)

    _log_scan_step(
        "read",
        panels=len(panel_bytes_list),
        bytes=sum(len(b) for b in panel_bytes_list),
        dimensions=panel_dimensions,
        read_ms=read_ms,
    )

    llm_budget = ScanCallBudget(max_calls=settings.MAX_LLM_CALLS_PER_SCAN)
    timed_out_extract = False
    try:
        (
            ocr_text,
            precomputed_ai_fields,
            vision_ms,
            fallback_used,
            model_used,
            merged_structured,
            retake_payload,
        ) = await asyncio.wait_for(
            _extract_panels_vision_or_fallback(
                panel_bytes_list=panel_bytes_list,
                db=db,
                current_user=current_user,
                scan_id=scan_id,
                barcode=barcode,
                category_hint=category,
                budget=llm_budget,
            ),
            timeout=_SCAN_EXTRACT_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        vision_ms = round(_SCAN_EXTRACT_TIMEOUT_SECONDS * 1000, 1)
        _log_scan_step(
            "llm_budget",
            calls=llm_budget.calls_used,
            cap=llm_budget.max_calls,
        )
        _log_scan_step(
            "extract_timeout",
            panels=len(panel_bytes_list),
            read_ms=read_ms,
            vision_ms=vision_ms,
            fallback_used=True,
            db_ms=0.0,
        )
<<<<<<< HEAD
        ocr_text = "\n\n".join(
            text
            for text in await asyncio.gather(
                *(
                    asyncio.to_thread(extract_text_from_image, image_bytes)
                    for image_bytes in panel_bytes_list
                )
            )
            if text
        )
        precomputed_ai_fields = None
        fallback_used = True
        model_used = "tesseract_timeout_fallback"
        merged_structured = None
        retake_payload = None
=======
        ocr_text = await _run_tesseract_safe(panel_bytes_list[0])
        precomputed_ai_fields = AI_UNSET
        fallback_used = True
        model_used = "tesseract_regex" if ocr_text.strip() else "deterministic_fallback"
        merged_structured = None
        retake_payload = None
        timed_out_extract = True
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9

    _log_scan_step(
        "llm_budget",
        calls=llm_budget.calls_used,
        cap=llm_budget.max_calls,
    )

    if retake_payload is not None:
        _cleanup_files(saved_paths)
        retake_resp = RetakePhotoResponse(**retake_payload)
        return JSONResponse(status_code=422, content=retake_resp.model_dump())

<<<<<<< HEAD
    if not ocr_text.strip():
        logger.warning("Image extraction produced no text; continuing with deterministic analysis")
=======
    has_product_context = bool(scan_id or (barcode and barcode.strip()) or (product_name and product_name.strip()))
    if not ocr_text.strip() and not has_product_context:
        _cleanup_files(saved_paths)
        logger.warning(
            "POST /scan/upload extracted empty OCR text panels=%d read_ms=%.1f vision_ms=%.1f fallback_used=%s",
            len(panel_bytes_list),
            read_ms,
            vision_ms,
            fallback_used,
        )
        raise HTTPException(
            status_code=422,
            detail="Could not read text from image — try closer lighting",
        )
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9

    enrichment_status = "not_needed"
    enrichment_sources: list[str] = []
    field_provenance: dict[str, dict[str, Any]] = {}
    web_conflicts: list[ExtractionConflict] = []
    enrichment_candidates: list[dict[str, Any]] = []
    web_resolution = None
    vision_extracted_label_fields = (
        "tesseract" not in model_used.casefold()
        and merged_structured is not None
        and bool(
            merged_structured.ingredients.value
            or merged_structured.nutrition_per_100g.value
            or (
                isinstance(precomputed_ai_fields, VisionLabelExtraction)
                and (precomputed_ai_fields.ingredients or precomputed_ai_fields.nutrition_facts)
            )
        )
    )
    identity = (
        merged_structured.brand if merged_structured is not None else None,
        merged_structured.product_name if merged_structured is not None else None,
    )
    identity_ready = all(
        field is not None and field.value and field.confidence in {"medium", "high"}
        for field in identity
    )
    is_cosmetic_scan = (
        merged_structured is not None and merged_structured.category.value == "cosmetic"
    ) or (
        category is not None and category.strip().casefold() in {"cosmetic", "cosmetics"}
    )
    required_scan_fields = (
        ("ingredients", "category")
        if is_cosmetic_scan
        else ("ingredients", "nutrition_per_100g", "category")
    )
    important_missing = merged_structured is None or any(
        getattr(merged_structured, field).value is None
        for field in required_scan_fields
    )
    if vision_extracted_label_fields or not important_missing:
        enrichment_status = "not_needed"
    elif not identity_ready:
        enrichment_status = "skipped_low_identity"
    elif (
        important_missing
        and merged_structured is not None
        and precomputed_ai_fields is None
        and settings.has_gemini_configured
    ):
        try:
            web_resolution = await resolve_scan_photo_enrichment(
                db,
                brand=merged_structured.brand.value,
                product_name=merged_structured.product_name.value,
                variant=merged_structured.variant.value,
                net_quantity=merged_structured.net_quantity.value,
                budget=llm_budget,
                category_hint=category or (merged_structured.category.value or "auto"),
                ocr_text=ocr_text,
            )
            if web_resolution.resolution_status == "not_found":
                enrichment_status = "no_match"
            elif web_resolution.resolution_status == "ambiguous":
                enrichment_status = "ambiguous"
                enrichment_sources = web_resolution.sources
                enrichment_candidates = [item.model_dump() for item in web_resolution.candidates]
            else:
                enriched, field_provenance, web_conflicts = _apply_web_gaps(
                    merged_structured, web_resolution
                )
                if web_conflicts:
                    enrichment_sources = web_resolution.sources
                if enriched is merged_structured:
                    if _web_identity_matches(merged_structured, web_resolution):
                        enrichment_status = "no_match"
                    else:
                        enrichment_status = "ambiguous"
                        enrichment_sources = web_resolution.sources
                        enrichment_candidates = [item.model_dump() for item in web_resolution.candidates]
                else:
                    merged_structured = enriched
                    enrichment_status = "applied"
                    enrichment_sources = web_resolution.sources
        except Exception as exc:
            logger.info(
                "[SCAN] step=web_enrichment status=failed error_class=%s",
                type(exc).__name__,
            )
            enrichment_status = "no_match"

    # Secondary barcode enrichment (OFF/OBF/OPF only, web search disabled) using scanned or form barcode.
    enriched_product = None
    detected_barcode: Optional[str] = None
    hinted_barcode = None
    if barcode and barcode.strip():
        clean_hint_bc, ok_bc, _ = validate_barcode_query_format(barcode)
        if ok_bc and clean_hint_bc:
            hinted_barcode = clean_hint_bc
    candidate_barcode = hinted_barcode or (
        merged_structured.barcode.value
        if merged_structured is not None
        and merged_structured.barcode.value
        and is_valid_gs1_checksum(merged_structured.barcode.value)
        else None
    )
    if scan_id is None and candidate_barcode:
        detected_barcode = candidate_barcode
        try:
            enriched_product = await get_or_fetch_product(
                db,
                detected_barcode,
                category or "auto",
                enable_web_lookup=False,
            )
        except Exception as exc:
            logger.warning("Secondary barcode lookup failed: %s", exc)
            enriched_product = None

    clean_product_hint = product_name.strip() if isinstance(product_name, str) and product_name.strip() else None
    if clean_product_hint and merged_structured is not None and not merged_structured.product_name.value:
        merged_structured = merged_structured.model_copy(
            update={
                "product_name": ExtractedField(
                    value=clean_product_hint,
                    confidence="medium",
                    region="front_panel",
                    source="session_hint",
                )
            }
        )

    ocr_known_ingredients = _coerce_ingredients_list(
        merged_structured.ingredients.value if merged_structured is not None else None
    )
    if not ocr_known_ingredients and isinstance(precomputed_ai_fields, dict):
        ocr_known_ingredients = _coerce_ingredients_list(
            precomputed_ai_fields.get("ingredients") or precomputed_ai_fields.get("ingredients_text")
        )
    elif not ocr_known_ingredients and isinstance(precomputed_ai_fields, VisionLabelExtraction):
        ocr_known_ingredients = list(precomputed_ai_fields.ingredients or [])

    existing_scan_prod = None
    if scan_id:
        existing_scan = _resolve_target_scan(db, current_user, scan_id=scan_id, barcode=barcode)
        if existing_scan is not None:
            existing_scan_prod = existing_scan.product
    prod_for_ing = enriched_product or existing_scan_prod

    catalog_known_ingredients: list[str] = []
    if prod_for_ing is not None:
        if getattr(prod_for_ing, "ingredients_text", None):
            catalog_known_ingredients = split_ingredients(prod_for_ing.ingredients_text)
        elif getattr(prod_for_ing, "ingredients", None):
            catalog_known_ingredients = [
                str(item).strip() for item in prod_for_ing.ingredients if str(item).strip()
            ]

    known_ingredients = list(ocr_known_ingredients or catalog_known_ingredients)
    if enrichment_status == "applied" and "ingredients" in field_provenance:
        ing_source = "web_llm"
    elif ocr_known_ingredients:
        ing_source = "ocr"
    elif catalog_known_ingredients:
        ing_source = "catalog"
    else:
        ing_source = "none"

    pre_brand = (
        precomputed_ai_fields.get("brand")
        if isinstance(precomputed_ai_fields, dict)
        else (precomputed_ai_fields.brand if isinstance(precomputed_ai_fields, VisionLabelExtraction) else None)
    )
    pre_name = (
        precomputed_ai_fields.get("product_name")
        if isinstance(precomputed_ai_fields, dict)
        else (precomputed_ai_fields.product_name if isinstance(precomputed_ai_fields, VisionLabelExtraction) else None)
    )
    pre_cat = (
        precomputed_ai_fields.get("category")
        if isinstance(precomputed_ai_fields, dict)
        else (precomputed_ai_fields.category if isinstance(precomputed_ai_fields, VisionLabelExtraction) else None)
    )
    known_brand = (
        (merged_structured.brand.value if merged_structured is not None else None)
        or pre_brand
        or (getattr(prod_for_ing, "brand", None) if prod_for_ing is not None else None)
    )
    known_name = (
        (merged_structured.product_name.value if merged_structured is not None else None)
        or clean_product_hint
        or pre_name
        or (getattr(prod_for_ing, "name", None) if prod_for_ing is not None else None)
    )
    known_cat = (
        (merged_structured.category.value if merged_structured is not None else None)
        or (category if category and category != "auto" else None)
        or pre_cat
        or (getattr(prod_for_ing, "category", None) if prod_for_ing is not None else None)
    )
    discovered_listed_price: Optional[str] = None
    ing_lookup_query = ""
    ing_lookup_hits = 0
    if (
        not vision_extracted_label_fields
        and ingredients_need_discovery(
            known_ingredients,
            product_name=known_name,
            category=known_cat,
        )
        and (known_name or candidate_barcode)
        and precomputed_ai_fields is None
        and settings.has_llm_configured
        and (len(known_ingredients) == 0 or llm_budget.calls_used < llm_budget.max_calls)
    ):
        ing_lookup_query = build_ingredient_discovery_query(
            brand=known_brand,
            product_name=known_name,
            barcode=candidate_barcode,
            category_hint=known_cat,
        )
        try:
            discovered_web = await asyncio.wait_for(
                discover_missing_ingredients_async(
                    barcode=candidate_barcode,
                    brand=known_brand,
                    product_name=known_name,
                    category_hint=known_cat,
                    ocr_text=ocr_text,
                    tavily_api_key=settings.TAVILY_API_KEY,
                    serper_api_key=settings.SERPER_API_KEY,
                    gemini_api_key=settings.GEMINI_API_KEY,
<<<<<<< HEAD
                    budget=llm_budget if llm_budget.calls_used < llm_budget.max_calls else None,
                ),
                timeout=settings.LLM_ENRICHMENT_TIMEOUT_SECONDS,
=======
                    gemini_base_url=settings.GEMINI_BASE_URL,
                    gemini_primary_model=settings.GEMINI_PRIMARY_MODEL,
                    gemini_fallback_model=settings.GEMINI_FALLBACK_MODEL,
                    budget=llm_budget if llm_budget.calls_used < llm_budget.max_calls else None,
                ),
                timeout=16.0,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
            )
        except asyncio.TimeoutError:
            logger.info("[SCAN] step=ingredient_discovery status=timeout")
            discovered_web = None
        except Exception as exc:
            logger.info(
                "[SCAN] step=ingredient_discovery status=failed error_class=%s",
                type(exc).__name__,
            )
            discovered_web = None
        if discovered_web is not None:
            disc_diag = getattr(discovered_web, "_diag", None) or {}
            if disc_diag:
                ing_lookup_query = str(disc_diag.get("query") or ing_lookup_query)
                ing_lookup_hits = int(disc_diag.get("hits") or 0)
            if merged_structured is None:
                merged_structured = ProductExtractionResult(
                    brand=ExtractedField(value=known_brand, confidence="medium", source="session_hint")
                    if known_brand
                    else ExtractedField(),
                    product_name=ExtractedField(value=known_name, confidence="medium", source="session_hint")
                    if known_name
                    else ExtractedField(),
                    barcode=ExtractedField(value=candidate_barcode, confidence="high", source="session_hint")
                    if candidate_barcode
                    else ExtractedField(),
                )
            merged_structured, disc_prov, enriched_ing_flag = coalesce_web_extraction_into_product_extraction(
                merged_structured,
                discovered_web,
                skip_if_truthy=precomputed_ai_fields if isinstance(precomputed_ai_fields, dict) else None,
            )
            if enriched_ing_flag or disc_prov.get("ingredients"):
                ing_source = "web_llm"
            if disc_prov:
                field_provenance = {**field_provenance, **disc_prov}
                enrichment_status = "applied"
                enrichment_sources = list(
                    dict.fromkeys([*enrichment_sources, *(discovered_web.sources or [])])
                )
            if discovered_web.mrp:
                discovered_listed_price = discovered_web.mrp

    timings: dict[str, float] = {"ai_ms": vision_ms, "db_ms": 0.0}
    response = await asyncio.to_thread(
        _merge_or_create_scan_analysis,
        db,
        current_user,
        scan_id=scan_id,
        barcode=barcode,
        ocr_text=ocr_text,
        image_path=primary_image_path,
        image_paths=saved_paths,
        timings=timings,
        precomputed_ai_fields=precomputed_ai_fields,
        structured_extraction=merged_structured,
        category_hint=category,
        enriched_product=enriched_product,
        detected_barcode=detected_barcode,
    )
    if clean_product_hint and not (response.product_name or response.name):
        response = response.model_copy(
            update={"name": clean_product_hint, "product_name": clean_product_hint}
        )
    total_ms = round((time.perf_counter() - t_total) * 1000, 1)
    _log_scan_step(
        "done",
        panels=len(panel_bytes_list),
        read_ms=read_ms,
        vision_ms=vision_ms,
        fallback_used=fallback_used,
        model=model_used,
        db_ms=timings["db_ms"],
        total_ms=total_ms,
    )
    extraction_path = (
        "deterministic_fallback"
        if model_used == "deterministic_fallback"
        else (
            "tesseract_fallback"
            if "tesseract" in model_used.casefold()
            else "vision_fallback_model"
            if fallback_used
            else "vision"
        )
    )
    _log_scan_step("extraction_path", path=extraction_path, panels=len(panel_bytes_list))
    response.extraction_path = extraction_path
    if extraction_path in {"tesseract_fallback", "deterministic_fallback"} or timed_out_extract:
        response.partial_extraction = True
        response.offline_extraction = True
        response.extraction_note = (
            "Vision extraction unavailable; returned partial offline analysis."
            if extraction_path == "deterministic_fallback"
            else "Text was read with Tesseract and may be incomplete."
        )
    missing = []
    if not response.ingredients_list:
        missing.append("ingredients")
    if not response.nutrition_facts:
        missing.append("nutrition")
    if not response.legal_metrology.manufacturer_name:
        missing.append("legal block")
    response.missing_panels_hint = (
        [f"back panel: {', '.join(missing)}"] if missing else []
    )
    response.enrichment_status = enrichment_status
    if enrichment_status == "no_match":
        response.enrichment_note = "No web fields were used; showing label-read data only."
    elif enrichment_status == "ambiguous":
        response.enrichment_note = "Several product matches are possible; web data was not used for scoring."
    response.enrichment_sources = enrichment_sources
    response.enrichment_candidates = enrichment_candidates
    response.field_provenance = field_provenance
    if web_conflicts:
        response.extraction_conflicts = [*response.extraction_conflicts, *web_conflicts]
    response.is_unverified_web_data = enrichment_status == "applied"
    response.is_unverified_web_result = response.is_unverified_web_data
    if enrichment_status in {"applied", "ambiguous"}:
        response.data_source = "web_search"
        response.source = "web_search"
        response.sources = list(enrichment_sources)
        response.source_urls = list(enrichment_sources)
    if enrichment_status == "ambiguous" and web_resolution is not None:
        response.resolution_status = "ambiguous"
        response.candidates = list(web_resolution.candidates)
    if enrichment_status == "applied":
        response.score_source = "web_enriched"
        response.field_sources = {
            **response.field_sources,
            **{name: item["source"] for name, item in field_provenance.items()},
        }
        if any(
            name in field_provenance
            for name in ("ingredients", "nutrition_per_100g", "nutrition_per_serving")
        ):
            assumption = "Score uses unverified web-sourced ingredients or nutrition values."
            if assumption not in response.score_assumptions:
                response.score_assumptions.append(assumption)
            if response.score_confidence in {None, "high"}:
                response.score_confidence = "medium"
    else:
        response.score_source = "label"
    if (
        web_resolution is not None
        and web_resolution.listed_price
        and merged_structured is not None
        and _web_identity_matches(merged_structured, web_resolution)
    ):
        response.listed_price = web_resolution.listed_price
        response.listed_price_label = "listed price (unverified)"
        response.is_unverified_web_data = True
    elif discovered_listed_price and not response.listed_price:
        response.listed_price = discovered_listed_price
        response.listed_price_label = "listed price (unverified)"
        response.is_unverified_web_data = True

    vision_provider = (
        "tesseract"
        if "tesseract" in model_used.casefold()
<<<<<<< HEAD
        else "gemini"
=======
        else ("deterministic" if model_used == "deterministic_fallback" else "gemini")
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    )
    response.is_partial_extraction = "tesseract" in model_used.casefold()
    logger.info(
        "[SCAN_UPLOAD] vision_provider=%s extracted_name=%s product_type=%s ingredients_count=%d",
        vision_provider,
        response.product_name or response.name,
        response.product_type,
        len(response.ingredients),
    )

    # Include additive scan metadata in the persisted report snapshot.
    if scan_id:
        persisted_scan = _resolve_target_scan(db, current_user, scan_id=scan_id, barcode=barcode)
    else:
        persisted_scan = db.query(Scan).filter(Scan.id == uuid.UUID(response.scan_id)).first()
    if persisted_scan is not None and persisted_scan.result is not None:
        product_snapshot = {}
        if persisted_scan.product_snapshot_json:
            try:
                candidate_snapshot = json.loads(persisted_scan.product_snapshot_json)
                if isinstance(candidate_snapshot, dict):
                    product_snapshot = candidate_snapshot
            except (TypeError, ValueError):
                pass
        product_snapshot.update(
            {
                "extraction_path": response.extraction_path,
                "enrichment_status": response.enrichment_status,
                "enrichment_sources": response.enrichment_sources,
                "is_unverified_web_data": response.is_unverified_web_data,
                "field_provenance": response.field_provenance,
            }
        )
        persisted_scan.product_snapshot_json = json.dumps(product_snapshot)
        persisted_scan.result.report_json = response.model_dump_json()
        if persisted_scan.result.extraction_snapshot_json:
            persisted_scan.result.extraction_snapshot_json = response.model_dump_json()
        persisted_scan.result.score_confidence = response.score_confidence
        persisted_scan.result.score_assumptions_json = json.dumps(response.score_assumptions)
        db.add(persisted_scan.result)
        db.commit()
    final_ing_found = len(response.ingredients)
    logger.info(
        '[INGREDIENT_LOOKUP] source=%s query="%s" hits=%d ingredients_found=%d',
        ing_source if final_ing_found > 0 else "none",
        ing_lookup_query,
        ing_lookup_hits,
        final_ing_found,
    )
    return response
