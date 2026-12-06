import uuid
from sqlalchemy import Column, String, Float, Boolean, Integer, ForeignKey, Text, DateTime, func, Uuid
from sqlalchemy.orm import relationship

from app.db.base import Base


class Result(Base):
    __tablename__ = "results"

    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    scan_id = Column(Uuid, ForeignKey("scans.id", ondelete="CASCADE"), unique=True, nullable=False)

    # Scores
    health_score = Column(Float, nullable=True)
    rating_tier = Column(String(20), nullable=True)      # excellent|good|mediocre|poor
    nutri_score = Column(String(2), nullable=True)
    safety_score = Column(Float, nullable=True)
    score_status = Column(String(32), nullable=True)
    score_confidence = Column(String(16), nullable=True)
    score_assumptions_json = Column(Text, nullable=True)

    # Legal Metrology
    is_compliant = Column(Boolean, default=False, nullable=False)
    overall_status = Column(String(32), nullable=True)
    compliance_score = Column(Float, nullable=True)
    missing_fields = Column(Text, nullable=True)   # JSON array as text

    # Alternatives snapshot summary
    alternatives_status = Column(String(32), nullable=True)
    alternatives_reason = Column(Text, nullable=True)
    alternatives_count = Column(Integer, nullable=True)

    # Structured snapshots & full report as JSON
    extraction_snapshot_json = Column(Text, nullable=True)
    alternatives_snapshot_json = Column(Text, nullable=True)
    report_json = Column(Text, nullable=True)

    generated_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationship
    scan = relationship("Scan", back_populates="result")
