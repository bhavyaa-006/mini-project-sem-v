"""Idempotent baseline tables + Stage 6 scan/result snapshot columns and backfill."""
import json
from typing import Any

from alembic import op
import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    Uuid,
    func,
    inspect,
)

revision = "20261206_01"
down_revision = "20261203_01"
branch_labels = None
depends_on = None


def _ensure_index(inspector: Any, table_name: str, index_name: str, columns: list[str], *, unique: bool = False) -> None:
    existing = {idx["name"] for idx in inspector.get_indexes(table_name)}
    if index_name not in existing:
        op.create_index(index_name, table_name, columns, unique=unique)


def _add_column_if_missing(inspector: Any, table_name: str, column: Column) -> None:
    columns = {col["name"] for col in inspector.get_columns(table_name)}
    if column.name not in columns:
        op.add_column(table_name, column)


def _drop_column_if_present(inspector: Any, table_name: str, column_name: str) -> None:
    columns = {col["name"] for col in inspector.get_columns(table_name)}
    if column_name in columns:
        op.drop_column(table_name, column_name)


def _ensure_baseline_tables(inspector: Any) -> None:
    if not inspector.has_table("users"):
        op.create_table(
            "users",
            Column("id", Uuid, primary_key=True),
            Column("name", String(255), nullable=False),
            Column("email", String(255), nullable=False),
            Column("hashed_password", String(255), nullable=False),
            Column("role", String(20), nullable=False, server_default="user"),
            Column("skin_type", String(50), nullable=True),
            Column("dietary_preferences", JSON, nullable=False),
            Column("allergies", JSON, nullable=False),
            Column("ingredient_preferences", JSON, nullable=False),
            Column("is_active", Boolean, nullable=False, server_default=sa.true()),
            Column("created_at", DateTime(timezone=True), server_default=func.now()),
            Column("updated_at", DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_users_email", "users", ["email"], unique=True)
    else:
        _add_column_if_missing(
            inspector,
            "users",
            Column("ingredient_preferences", JSON, nullable=False, server_default="[]"),
        )
        _ensure_index(inspector, "users", "ix_users_email", ["email"], unique=True)

    if not inspector.has_table("products"):
        op.create_table(
            "products",
            Column("id", Uuid, primary_key=True),
            Column("barcode", String(50), nullable=True),
            Column("name", String(255), nullable=False),
            Column("brand", String(255), nullable=True),
            Column("category", String(20), nullable=False),
            Column("health_score", Float, nullable=True),
            Column("nutri_score", String(2), nullable=True),
            Column("safety_score", Float, nullable=True),
            Column("ingredients_text", Text, nullable=True),
            Column("image_url", String(500), nullable=True),
            Column("off_data", Text, nullable=True),
            Column("cached_at", DateTime(timezone=True), server_default=func.now()),
        )
        op.create_index("ix_products_barcode", "products", ["barcode"], unique=True)

    if not inspector.has_table("ingredients"):
        op.create_table(
            "ingredients",
            Column("id", Uuid, primary_key=True),
            Column("product_id", Uuid, ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
            Column("name", String(255), nullable=False),
            Column("hazard_level", String(20), nullable=True),
            Column("reason", String(500), nullable=True),
        )

    if not inspector.has_table("hazard_ingredients"):
        op.create_table(
            "hazard_ingredients",
            Column("id", Uuid, primary_key=True),
            Column("name", String(255), nullable=False),
            Column("aliases", JSON, nullable=False),
            Column("category", String(20), nullable=False),
            Column("hazard_level", String(20), nullable=False),
            Column("regulatory_source", String(50), nullable=False),
            Column("reason", String(500), nullable=False),
            Column("scientific_details", String(1000), nullable=True),
            Column("e_number", String(20), nullable=True),
        )
        op.create_index("ix_hazard_ingredients_name", "hazard_ingredients", ["name"], unique=False)

    if not inspector.has_table("scans"):
        op.create_table(
            "scans",
            Column("id", Uuid, primary_key=True),
            Column("user_id", Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            Column("product_id", Uuid, ForeignKey("products.id", ondelete="SET NULL"), nullable=True),
            Column("image_path", String(500), nullable=True),
            Column("image_paths_json", Text, nullable=True),
            Column("product_snapshot_json", Text, nullable=True),
            Column("barcode", String(50), nullable=True),
            Column("scanned_at", DateTime(timezone=True), server_default=func.now()),
        )

    if not inspector.has_table("results"):
        op.create_table(
            "results",
            Column("id", Uuid, primary_key=True),
            Column("scan_id", Uuid, ForeignKey("scans.id", ondelete="CASCADE"), unique=True, nullable=False),
            Column("health_score", Float, nullable=True),
            Column("rating_tier", String(20), nullable=True),
            Column("nutri_score", String(2), nullable=True),
            Column("safety_score", Float, nullable=True),
            Column("score_status", String(32), nullable=True),
            Column("score_confidence", String(16), nullable=True),
            Column("score_assumptions_json", Text, nullable=True),
            Column("is_compliant", Boolean, nullable=False, server_default=sa.false()),
            Column("overall_status", String(32), nullable=True),
            Column("compliance_score", Float, nullable=True),
            Column("missing_fields", Text, nullable=True),
            Column("alternatives_status", String(32), nullable=True),
            Column("alternatives_reason", Text, nullable=True),
            Column("alternatives_count", Integer, nullable=True),
            Column("extraction_snapshot_json", Text, nullable=True),
            Column("alternatives_snapshot_json", Text, nullable=True),
            Column("report_json", Text, nullable=True),
            Column("generated_at", DateTime(timezone=True), server_default=func.now()),
        )


def _safe_json_dict(raw: Any) -> dict[str, Any]:
    if not raw or not isinstance(raw, str):
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def _backfill_snapshots(bind: Any) -> None:
    scans_tbl = sa.table(
        "scans",
        sa.column("id", Uuid),
        sa.column("product_id", Uuid),
        sa.column("image_path", String),
        sa.column("image_paths_json", Text),
        sa.column("product_snapshot_json", Text),
        sa.column("barcode", String),
    )
    results_tbl = sa.table(
        "results",
        sa.column("id", Uuid),
        sa.column("scan_id", Uuid),
        sa.column("health_score", Float),
        sa.column("safety_score", Float),
        sa.column("is_compliant", Boolean),
        sa.column("overall_status", String),
        sa.column("score_status", String),
        sa.column("score_confidence", String),
        sa.column("score_assumptions_json", Text),
        sa.column("alternatives_status", String),
        sa.column("alternatives_reason", Text),
        sa.column("alternatives_count", Integer),
        sa.column("extraction_snapshot_json", Text),
        sa.column("alternatives_snapshot_json", Text),
        sa.column("report_json", Text),
    )
    products_tbl = sa.table(
        "products",
        sa.column("id", Uuid),
        sa.column("name", String),
        sa.column("brand", String),
        sa.column("category", String),
        sa.column("barcode", String),
        sa.column("image_url", String),
    )

    prod_by_id: dict[str, dict[str, Any]] = {}
    for prow in bind.execute(sa.select(products_tbl)).mappings():
        prod_by_id[str(prow["id"])] = dict(prow)

    scan_by_id: dict[str, dict[str, Any]] = {}
    for srow in bind.execute(sa.select(scans_tbl)).mappings():
        sid = str(srow["id"])
        scan_by_id[sid] = dict(srow)
        if srow["image_path"] and not srow["image_paths_json"]:
            bind.execute(
                scans_tbl.update()
                .where(scans_tbl.c.id == srow["id"])
                .values(image_paths_json=json.dumps([srow["image_path"]]))
            )

    report_by_scan: dict[str, dict[str, Any]] = {}
    for rrow in bind.execute(sa.select(results_tbl)).mappings():
        report = _safe_json_dict(rrow["report_json"])
        report_by_scan[str(rrow["scan_id"])] = report
        legal = report.get("legal_metrology") if isinstance(report.get("legal_metrology"), dict) else {}
        overall_status = (
            rrow["overall_status"]
            or legal.get("overall_status")
            or ("compliant" if rrow["is_compliant"] else "insufficient_data")
        )
        effective_score = rrow["health_score"] if rrow["health_score"] is not None else rrow["safety_score"]
        score_status = (
            rrow["score_status"]
            or report.get("score_status")
            or ("ok" if effective_score is not None else "insufficient_data")
        )
        score_conf = rrow["score_confidence"] or report.get("score_confidence")
        assumptions = rrow["score_assumptions_json"]
        if assumptions is None:
            assumptions = json.dumps(report.get("score_assumptions") or [])
        alts = report.get("alternatives") if isinstance(report.get("alternatives"), list) else []
        alt_status = rrow["alternatives_status"] or report.get("alternatives_status") or (
            "ok" if alts else "none_found"
        )
        alt_reason = rrow["alternatives_reason"] if rrow["alternatives_reason"] is not None else report.get("alternatives_reason")
        alt_count = rrow["alternatives_count"] if rrow["alternatives_count"] is not None else len(alts)
        extraction_snap = rrow["extraction_snapshot_json"]
        if extraction_snap is None and report:
            extraction_snap = json.dumps(
                {
                    "ingredients_text": report.get("ingredients_text"),
                    "ingredients_list": report.get("ingredients_list") or [],
                    "nutrition_facts": report.get("nutrition_facts") or {},
                    "flagged_ingredients": report.get("flagged_ingredients") or [],
                    "score_factors": report.get("score_factors") or [],
                    "legal_metrology": legal,
                    "raw_ocr_text": legal.get("raw_ocr_text"),
                }
            )
        alts_snap = rrow["alternatives_snapshot_json"]
        if alts_snap is None:
            alts_snap = json.dumps(alts)

        bind.execute(
            results_tbl.update()
            .where(results_tbl.c.id == rrow["id"])
            .values(
                overall_status=overall_status,
                score_status=score_status,
                score_confidence=score_conf,
                score_assumptions_json=assumptions,
                alternatives_status=alt_status,
                alternatives_reason=alt_reason,
                alternatives_count=alt_count,
                extraction_snapshot_json=extraction_snap,
                alternatives_snapshot_json=alts_snap,
            )
        )

    for sid, srow in scan_by_id.items():
        if srow["product_snapshot_json"]:
            continue
        report = report_by_scan.get(sid, {})
        prod = prod_by_id.get(str(srow["product_id"]), {}) if srow["product_id"] else {}
        snap = {
            "product_id": str(srow["product_id"]) if srow["product_id"] else None,
            "name": report.get("name") or prod.get("name"),
            "brand": report.get("brand") or prod.get("brand"),
            "category": report.get("category") or prod.get("category"),
            "sub_category": report.get("sub_category"),
            "variant": report.get("variant"),
            "barcode": srow["barcode"] or report.get("barcode") or prod.get("barcode"),
            "image_url": report.get("image_url") or prod.get("image_url"),
            "source": report.get("source"),
        }
        bind.execute(
            scans_tbl.update()
            .where(scans_tbl.c.id == srow["id"])
            .values(product_snapshot_json=json.dumps(snap))
        )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    _ensure_baseline_tables(inspector)

    # Refresh inspector after baseline creation
    inspector = inspect(bind)
    _add_column_if_missing(inspector, "scans", Column("image_paths_json", Text, nullable=True))
    _add_column_if_missing(inspector, "scans", Column("product_snapshot_json", Text, nullable=True))

    _add_column_if_missing(inspector, "results", Column("score_status", String(32), nullable=True))
    _add_column_if_missing(inspector, "results", Column("score_confidence", String(16), nullable=True))
    _add_column_if_missing(inspector, "results", Column("score_assumptions_json", Text, nullable=True))
    _add_column_if_missing(inspector, "results", Column("overall_status", String(32), nullable=True))
    _add_column_if_missing(inspector, "results", Column("alternatives_status", String(32), nullable=True))
    _add_column_if_missing(inspector, "results", Column("alternatives_reason", Text, nullable=True))
    _add_column_if_missing(inspector, "results", Column("alternatives_count", Integer, nullable=True))
    _add_column_if_missing(inspector, "results", Column("extraction_snapshot_json", Text, nullable=True))
    _add_column_if_missing(inspector, "results", Column("alternatives_snapshot_json", Text, nullable=True))

    _backfill_snapshots(bind)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    if inspector.has_table("results"):
        for col_name in (
            "alternatives_snapshot_json",
            "extraction_snapshot_json",
            "alternatives_count",
            "alternatives_reason",
            "alternatives_status",
            "overall_status",
            "score_assumptions_json",
            "score_confidence",
            "score_status",
        ):
            _drop_column_if_present(inspector, "results", col_name)

    if inspector.has_table("scans"):
        for col_name in ("product_snapshot_json", "image_paths_json"):
            _drop_column_if_present(inspector, "scans", col_name)
