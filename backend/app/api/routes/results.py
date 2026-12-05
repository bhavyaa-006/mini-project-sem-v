import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.scan import Scan
from app.models.user import User
from app.schemas.analysis import ProductAnalysisResponse
from app.services.analysis_service import get_persisted_analysis

router = APIRouter(prefix="/results", tags=["results"])


@router.get("/{scan_id}", response_model=ProductAnalysisResponse)
def get_result(
    scan_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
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

    result = get_persisted_analysis(db, scan)
    if result is None:
        raise HTTPException(status_code=404, detail="Analysis result not found")
    return result
