import os
import uuid
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_current_user
from app.schemas.analysis import ProductAnalysisResponse
from app.models.user import User
from app.services.analysis_service import persist_unidentified_analysis
from app.services.engine_adapter import extract_text_from_image

router = APIRouter(prefix="/scan", tags=["scan"])

UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)


@router.post("/upload", response_model=ProductAnalysisResponse)
async def scan_label(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Accept a product label image, run OCR, then full analysis."""
    image_bytes = await file.read()
    if not image_bytes:
        raise HTTPException(status_code=422, detail="Uploaded image is empty")

    # Save image
    ext = os.path.splitext(os.path.basename(file.filename or "label.jpg"))[1].lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        ext = ".jpg"
    filename = f"{uuid.uuid4().hex}{ext}"
    image_path = os.path.join(UPLOAD_DIR, filename)
    with open(image_path, "wb") as f:
        f.write(image_bytes)

    ocr_text = extract_text_from_image(image_bytes) or ""

    return persist_unidentified_analysis(
        db,
        current_user,
        ocr_text=ocr_text,
        image_path=image_path,
    )
