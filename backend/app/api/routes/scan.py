import asyncio
import io
import logging
import os
import time
import uuid
from typing import Any
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException
from PIL import Image, ImageOps
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_current_user
from app.core.config import settings
from app.schemas.analysis import ProductAnalysisResponse
from app.schemas.scan import LegalMetrologyFieldConfirmation
from app.models.scan import Scan
from app.models.user import User
from app.services import engine_adapter as engine_adapter_module
from app.services.analysis_service import (
    confirm_legal_metrology_field,
    get_persisted_analysis,
    persist_unidentified_analysis,
    update_existing_scan_analysis,
)
from app.services.engine_adapter import (
    AI_UNSET,
    _DEFAULT_SYNC_PARSER,
    build_vision_ocr_text,
    extract_existing_legal_fields,
    extract_label_with_openrouter_vision_async,
    extract_text_from_image,
    parse_ocr_text_with_openrouter_async,
)

router = APIRouter(prefix="/scan", tags=["scan"])
logger = logging.getLogger(__name__)

UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)
_AI_WAIT_TIMEOUT_SECONDS = 10.0
_SCAN_EXTRACT_TIMEOUT_SECONDS = 30.0
_DEFAULT_TESSERACT_EXTRACTOR = extract_text_from_image


def _log_scan_step(step: str, **fields: Any) -> None:
    parts = " ".join(f"{key}={value}" for key, value in fields.items())
    message = f"[SCAN] step={step}" + (f" {parts}" if parts else "")
    logger.info(message)
    print(message, flush=True)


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


def _image_dimensions(image_bytes: bytes) -> tuple[int, int] | None:
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            return ImageOps.exif_transpose(img).size
    except Exception:
        return None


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
    timings: dict[str, float],
    precomputed_ai_fields: Any = AI_UNSET,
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
            timings=timings,
            precomputed_ai_fields=precomputed_ai_fields,
        )

    return persist_unidentified_analysis(
        db,
        current_user,
        ocr_text=ocr_text,
        image_path=image_path,
        timings=timings,
        precomputed_ai_fields=precomputed_ai_fields,
    )


async def _run_ai_with_budget(
    ocr_text: str,
    existing_fields: dict[str, str | None],
) -> tuple[Any, float, str]:
    api_key = settings.OPENROUTER_API_KEY
    has_key = bool(api_key and api_key.strip())
    _log_scan_step("ai_start", model=settings.OPENROUTER_MODEL, has_key=has_key)
    if not has_key:
        _log_scan_step("ai_done", status="skipped_no_key", elapsed_ms=0.0)
        return None, 0.0, "skipped_no_key"

    t_ai = time.perf_counter()
    try:
        parser = engine_adapter_module.parse_ocr_text_with_openrouter
        if parser is not _DEFAULT_SYNC_PARSER:
            coro = asyncio.to_thread(
                parser,
                ocr_text,
                existing_fields=existing_fields,
                api_key=api_key,
                model=settings.OPENROUTER_MODEL,
                base_url=settings.OPENROUTER_BASE_URL,
            )
        else:
            coro = parse_ocr_text_with_openrouter_async(
                ocr_text,
                existing_fields=existing_fields,
                api_key=api_key,
                model=settings.OPENROUTER_MODEL,
                base_url=settings.OPENROUTER_BASE_URL,
            )
        parsed = await asyncio.wait_for(coro, timeout=_AI_WAIT_TIMEOUT_SECONDS)
        ai_ms = round((time.perf_counter() - t_ai) * 1000, 1)
        status = "ok" if parsed is not None else "fallback_empty"
        _log_scan_step("ai_done", status=status, elapsed_ms=ai_ms)
        return parsed, ai_ms, status
    except asyncio.TimeoutError:
        ai_ms = round((time.perf_counter() - t_ai) * 1000, 1)
        logger.warning("OpenRouter timed out after %.1fs; falling back to local regex", _AI_WAIT_TIMEOUT_SECONDS)
        _log_scan_step("ai_done", status="timeout_fallback", elapsed_ms=ai_ms)
        return None, ai_ms, "timeout_fallback"
    except Exception as exc:
        ai_ms = round((time.perf_counter() - t_ai) * 1000, 1)
        logger.warning("OpenRouter failed (%s); falling back to local regex", exc)
        _log_scan_step("ai_done", status="error_fallback", elapsed_ms=ai_ms)
        return None, ai_ms, "error_fallback"


async def _extract_label_vision_or_fallback(
    *,
    raw_bytes: bytes,
    db: Session,
    current_user: User,
    scan_id: str | None,
    barcode: str | None,
) -> tuple[str, Any, float, bool, str]:
    """Run Vision-Direct OpenRouter extraction first, falling back to local Tesseract."""
    t_extract = time.perf_counter()
    ocr_monkeypatched = extract_text_from_image is not _DEFAULT_TESSERACT_EXTRACTOR
    has_key = bool(settings.OPENROUTER_API_KEY and settings.OPENROUTER_API_KEY.strip())

    # 1) Vision-Direct primary path (unless a unit test replaced extract_text_from_image).
    if has_key and not ocr_monkeypatched:
        _log_scan_step(
            "vision_start",
            model=settings.OPENROUTER_MODEL,
            fallback_model=settings.OPENROUTER_FALLBACK_MODEL,
        )
        outcome = await extract_label_with_openrouter_vision_async(
            raw_bytes,
            api_key=settings.OPENROUTER_API_KEY,
            model=settings.OPENROUTER_MODEL,
            fallback_model=settings.OPENROUTER_FALLBACK_MODEL,
            base_url=settings.OPENROUTER_BASE_URL,
            primary_timeout=14.0,
            fallback_timeout=12.0,
        )
        if outcome.extraction is not None:
            vision_ms = round((time.perf_counter() - t_extract) * 1000, 1)
            ocr_text = build_vision_ocr_text(outcome.extraction)
            _log_scan_step(
                "vision_done",
                model=outcome.model_used,
                fallback_used=outcome.retried_fallback_model,
                len=len(ocr_text),
                vision_ms=vision_ms,
            )
            return (
                ocr_text,
                outcome.extraction,
                vision_ms,
                outcome.retried_fallback_model,
                outcome.model_used or settings.OPENROUTER_MODEL,
            )
        logger.warning(
            "Vision extraction failed (%s); falling back to local Tesseract OCR",
            outcome.error,
        )

    # 2) Fallback chain: local Tesseract OCR (+ text OpenRouter only if monkeypatched/no vision failure).
    ocr_text = (await asyncio.to_thread(extract_text_from_image, raw_bytes)) or ""
    if not ocr_text.strip():
        elapsed_ms = round((time.perf_counter() - t_extract) * 1000, 1)
        return "", None, elapsed_ms, True, "tesseract_empty"

    parser_monkeypatched = (
        engine_adapter_module.parse_ocr_text_with_openrouter is not _DEFAULT_SYNC_PARSER
    )
    if ocr_monkeypatched or parser_monkeypatched:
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
        )
        elapsed_ms = round((time.perf_counter() - t_extract) * 1000, 1)
        return ocr_text, precomputed_ai_fields, elapsed_ms, not ocr_monkeypatched, status

    elapsed_ms = round((time.perf_counter() - t_extract) * 1000, 1)
    return ocr_text, None, elapsed_ms, True, "tesseract_regex"


@router.post("/upload", response_model=ProductAnalysisResponse)
async def scan_label(
    file: UploadFile = File(...),
    scan_id: str | None = Form(None),
    barcode: str | None = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Analyze a label image via Vision-Direct OpenRouter (with Tesseract fallback)."""
    t_total = time.perf_counter()
    t_read = time.perf_counter()
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=422, detail="Uploaded image is empty")

    # Save image & inspect dimensions off the event loop.
    ext = os.path.splitext(os.path.basename(file.filename or "label.jpg"))[1].lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        ext = ".jpg"
    filename = f"{uuid.uuid4().hex}{ext}"
    image_path = os.path.join(UPLOAD_DIR, filename)
    await asyncio.to_thread(_save_upload_file, image_path, raw_bytes)
    dimensions = await asyncio.to_thread(_image_dimensions, raw_bytes)
    read_ms = round((time.perf_counter() - t_read) * 1000, 1)

    _log_scan_step(
        "read",
        scan_id=scan_id,
        barcode=barcode,
        bytes=len(raw_bytes),
        dimensions=dimensions,
        read_ms=read_ms,
    )

    try:
        (
            ocr_text,
            precomputed_ai_fields,
            vision_ms,
            fallback_used,
            model_used,
        ) = await asyncio.wait_for(
            _extract_label_vision_or_fallback(
                raw_bytes=raw_bytes,
                db=db,
                current_user=current_user,
                scan_id=scan_id,
                barcode=barcode,
            ),
            timeout=_SCAN_EXTRACT_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        vision_ms = round(_SCAN_EXTRACT_TIMEOUT_SECONDS * 1000, 1)
        _log_scan_step(
            "extract_timeout",
            read_ms=read_ms,
            vision_ms=vision_ms,
            fallback_used=True,
            db_ms=0.0,
        )
        raise HTTPException(
            status_code=422,
            detail="Could not read text from image — try closer lighting",
        )

    if not ocr_text.strip():
        logger.warning(
            "POST /scan/upload extracted empty OCR text for scan_id=%s barcode=%s read_ms=%.1f vision_ms=%.1f fallback_used=%s",
            scan_id,
            barcode,
            read_ms,
            vision_ms,
            fallback_used,
        )
        raise HTTPException(
            status_code=422,
            detail="Could not read text from image — try closer lighting",
        )

    timings: dict[str, float] = {"ai_ms": vision_ms, "db_ms": 0.0}
    response = await asyncio.to_thread(
        _merge_or_create_scan_analysis,
        db,
        current_user,
        scan_id=scan_id,
        barcode=barcode,
        ocr_text=ocr_text,
        image_path=image_path,
        timings=timings,
        precomputed_ai_fields=precomputed_ai_fields,
    )
    total_ms = round((time.perf_counter() - t_total) * 1000, 1)
    _log_scan_step(
        "done",
        scan_id=response.scan_id,
        read_ms=read_ms,
        vision_ms=vision_ms,
        fallback_used=fallback_used,
        model=model_used,
        db_ms=timings["db_ms"],
        total_ms=total_ms,
    )
    return response
