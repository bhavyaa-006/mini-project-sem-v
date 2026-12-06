import json
import os
from typing import List
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.api.routes import scan as scan_routes
from app.core.config import settings
from app.models.scan import Scan
from app.models.user import User
from app.schemas.history import ScanHistoryItem
from app.services import report_service
from app.services.history_service import (
    build_history_item_for_scan,
    get_user_history_page,
)

router = APIRouter(prefix="/history", tags=["history"])


def _safe_unlink_within_root(file_path: str | None, root_dir: str) -> None:
    if not file_path or not root_dir:
        return
    try:
        abs_root = os.path.realpath(root_dir)
        abs_target = os.path.realpath(file_path)
        if os.path.commonpath([abs_root, abs_target]) != abs_root:
            return
        if os.path.isfile(abs_target):
            os.unlink(abs_target)
    except OSError:
        pass


def _collect_scan_files(scan: Scan) -> tuple[list[str], str]:
    image_paths: list[str] = []
    if scan.image_path:
        image_paths.append(scan.image_path)
    raw_paths = getattr(scan, "image_paths_json", None)
    if raw_paths:
        try:
            parsed = json.loads(raw_paths)
            if isinstance(parsed, list):
                image_paths.extend(str(p) for p in parsed if p)
        except (TypeError, ValueError):
            pass
    deduped_images = list(dict.fromkeys(image_paths))
    pdf_path = os.path.join(report_service.REPORTS_DIR, f"report_{scan.id}.pdf")
    return deduped_images, pdf_path


def _cleanup_scan_files(file_bundles: list[tuple[list[str], str]]) -> None:
    upload_root = scan_routes.UPLOAD_DIR
    reports_root = report_service.REPORTS_DIR
    for image_paths, pdf_path in file_bundles:
        for img in image_paths:
            _safe_unlink_within_root(img, upload_root)
        _safe_unlink_within_root(pdf_path, reports_root)


@router.get("/", response_model=List[ScanHistoryItem])
def get_history(
    response: Response,
    page: int = Query(1, ge=1, description="1-based page number"),
    limit: int = Query(
        settings.HISTORY_DEFAULT_LIMIT,
        ge=1,
        le=settings.HISTORY_MAX_LIMIT,
        description="Page size (max 100)",
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    items, total = get_user_history_page(db, current_user.id, page=page, limit=limit)
    response.headers["X-Total-Count"] = str(total)
    return items


@router.get("/{scan_id}", response_model=ScanHistoryItem)
def get_history_item(
    scan_id: str,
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
    return build_history_item_for_scan(scan)


@router.delete("/{scan_id}")
def delete_history_item(
    scan_id: str,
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

    bundle = _collect_scan_files(scan)
    if scan.result is not None:
        db.delete(scan.result)
    db.delete(scan)
    db.commit()
    _cleanup_scan_files([bundle])
    return {"detail": "Scan deleted", "scan_id": scan_id}


@router.delete("/")
def clear_history(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    scans = db.query(Scan).filter(Scan.user_id == current_user.id).all()
    bundles = [_collect_scan_files(scan) for scan in scans]
    for scan in scans:
        if scan.result is not None:
            db.delete(scan.result)
        db.delete(scan)
    db.commit()
    _cleanup_scan_files(bundles)
    return {"detail": "History cleared", "deleted_count": len(scans)}
