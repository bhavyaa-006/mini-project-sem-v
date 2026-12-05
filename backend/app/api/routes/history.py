from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from app.api.deps import get_db, get_current_user
from app.models.user import User
from app.schemas.history import ScanHistoryItem
from app.models.scan import Scan
from app.services.history_service import get_user_history

router = APIRouter(prefix="/history", tags=["history"])


@router.get("/", response_model=List[ScanHistoryItem])
def get_history(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return get_user_history(db, current_user.id)


@router.delete("/{scan_id}")
def delete_history_item(
    scan_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    import uuid

    try:
        scan_uuid = uuid.UUID(scan_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Scan not found")
    scan = (
        db.query(Scan)
        .filter(Scan.id == scan_uuid, Scan.user_id == current_user.id)
        .first()
    )
    if scan is None:
        raise HTTPException(status_code=404, detail="Scan not found")
    if scan.result is not None:
        db.delete(scan.result)
    db.delete(scan)
    db.commit()
    return {"detail": "Scan deleted", "scan_id": scan_id}


@router.delete("/")
def clear_history(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    scans = db.query(Scan).filter(Scan.user_id == current_user.id).all()
    for scan in scans:
        if scan.result is not None:
            db.delete(scan.result)
        db.delete(scan)
    db.commit()
    return {"detail": "History cleared", "deleted_count": len(scans)}
