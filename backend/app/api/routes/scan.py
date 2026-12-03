import io
import logging
import os
import uuid
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException
from PIL import Image, ImageOps
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_current_user
from app.schemas.analysis import ProductAnalysisResponse
from app.schemas.scan import LegalMetrologyFieldConfirmation
from app.models.scan import Scan
from app.models.user import User
from app.services.analysis_service import (
    confirm_legal_metrology_field,
    get_persisted_analysis,
    persist_unidentified_analysis,
    update_existing_scan_analysis,
)
from app.services.engine_adapter import extract_text_from_image

router = APIRouter(prefix="/scan", tags=["scan"])
logger = logging.getLogger(__name__)

UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)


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


@router.post("/upload", response_model=ProductAnalysisResponse)
async def scan_label(
    file: UploadFile = File(...),
    scan_id: str | None = Form(None),
    barcode: str | None = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Analyze a label image or merge it into an existing product scan."""
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=422, detail="Uploaded image is empty")

    dimensions = _image_dimensions(raw_bytes)
    logger.info(
        "POST /scan/upload received scan_id=%s barcode=%s bytes=%d dimensions=%s",
        scan_id,
        barcode,
        len(raw_bytes),
        dimensions,
    )

    # Save image
    ext = os.path.splitext(os.path.basename(file.filename or "label.jpg"))[1].lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        ext = ".jpg"
    filename = f"{uuid.uuid4().hex}{ext}"
    image_path = os.path.join(UPLOAD_DIR, filename)
    with open(image_path, "wb") as f:
        f.write(raw_bytes)

    ocr_text = extract_text_from_image(raw_bytes) or ""
    logger.info(
        "POST /scan/upload OCR extracted dimensions=%s len=%d preview=%r",
        dimensions,
        len(ocr_text),
        ocr_text[:200],
    )
    if not ocr_text.strip():
        logger.warning(
            "POST /scan/upload extracted empty OCR text for scan_id=%s barcode=%s",
            scan_id,
            barcode,
        )
        raise HTTPException(
            status_code=422,
            detail="Could not read text from image — try closer lighting",
        )

    if scan_id or barcode:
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
        updated = update_existing_scan_analysis(
            db,
            current_user,
            scan,
            ocr_text=ocr_text,
            image_path=image_path,
        )
        logger.info(
            "POST /scan/upload merged scan_id=%s compliant=%s missing=%s",
            updated.scan_id,
            updated.legal_metrology.compliant,
            updated.legal_metrology.missing_fields,
        )
        return updated

    created = persist_unidentified_analysis(
        db,
        current_user,
        ocr_text=ocr_text,
        image_path=image_path,
    )
    logger.info(
        "POST /scan/upload created unidentified scan_id=%s",
        created.scan_id,
    )
    return created
