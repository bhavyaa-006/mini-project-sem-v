"""
Report service – generates a PDF audit report using ReportLab.
"""
import os
import json
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from app.models.scan import Scan

REPORTS_DIR = "reports"
os.makedirs(REPORTS_DIR, exist_ok=True)


def _paragraph(value, style):
    from reportlab.platypus import Paragraph

    text = escape(str(value)).replace("\n", "<br/>")
    return Paragraph(text, style)


def generate_pdf_report(scan: Scan) -> str:
    """Generate a PDF audit report for the given scan and return its file path."""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib import colors
        from reportlab.lib.units import cm

        pdf_path = os.path.join(REPORTS_DIR, f"report_{scan.id}.pdf")
        doc = SimpleDocTemplate(pdf_path, pagesize=A4, leftMargin=2*cm, rightMargin=2*cm)
        styles = getSampleStyleSheet()
        story = []

        title_style = ParagraphStyle("title", fontSize=18, spaceAfter=10, fontName="Helvetica-Bold")
        heading_style = ParagraphStyle("heading", fontSize=13, spaceAfter=6, fontName="Helvetica-Bold")
        body_style = styles["BodyText"]

        story.append(_paragraph("SafeScan & PackCheck – Audit Report", title_style))
        story.append(Paragraph(f"Generated: {datetime.now(timezone.utc).strftime('%d %B %Y, %H:%M UTC')}", body_style))
        story.append(Spacer(1, 0.5*cm))

        result = scan.result
        product = scan.product
        analysis = {}
        if result and result.report_json:
            try:
                parsed = json.loads(result.report_json)
            except json.JSONDecodeError:
                parsed = {}
            if isinstance(parsed, dict):
                analysis = parsed

        snap = {}
        raw_snap = getattr(scan, "product_snapshot_json", None)
        if raw_snap:
            try:
                parsed_snap = json.loads(raw_snap)
                if isinstance(parsed_snap, dict):
                    snap = parsed_snap
            except json.JSONDecodeError:
                snap = {}

        prod_name = analysis.get("name") or snap.get("name") or getattr(product, "name", None)
        prod_brand = analysis.get("brand") or snap.get("brand") or getattr(product, "brand", None)
        prod_category = analysis.get("category") or snap.get("category") or getattr(product, "category", None)
        prod_barcode = (
            analysis.get("barcode")
            or snap.get("barcode")
            or getattr(scan, "barcode", None)
            or getattr(product, "barcode", None)
        )
        prod_nutri = (
            analysis.get("nutri_score")
            or getattr(result, "nutri_score", None)
            or getattr(product, "nutri_score", None)
        )

        if any((prod_name, prod_brand, prod_category, prod_barcode, prod_nutri)):
            story.append(Paragraph("Product Information", heading_style))
            data = [
                [_paragraph("Field", body_style), _paragraph("Value", body_style)],
                [_paragraph("Product Name", body_style), _paragraph(prod_name or "—", body_style)],
                [_paragraph("Brand", body_style), _paragraph(prod_brand or "—", body_style)],
                [_paragraph("Category", body_style), _paragraph(prod_category or "—", body_style)],
                [_paragraph("Barcode", body_style), _paragraph(prod_barcode or "—", body_style)],
                [_paragraph("Nutri-Score", body_style), _paragraph(prod_nutri or "—", body_style)],
            ]
            t = Table(data, colWidths=[6*cm, 11*cm])
            t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2C3E50")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#F8F9FA"), colors.white]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]))
            story.append(t)
            story.append(Spacer(1, 0.4*cm))

        if result:
            story.append(Paragraph("Health & Compliance Summary", heading_style))
            numeric_score = (
                result.health_score
                if result.health_score is not None
                else getattr(result, "safety_score", None)
            )
            if numeric_score is not None:
                score_display = f"{numeric_score:.1f} / 100"
            else:
                score_reason = analysis.get("score_reason")
                score_display = (
                    f"Insufficient data ({score_reason})"
                    if isinstance(score_reason, str) and score_reason.strip()
                    else "Insufficient data"
                )
            rating_display = result.rating_tier or "Insufficient data"
            legal_payload = analysis.get("legal_metrology") if isinstance(analysis.get("legal_metrology"), dict) else {}
            overall_legal_status = legal_payload.get("overall_status") or (
                "compliant" if result.is_compliant else "insufficient_data"
            )
            legal_display = {
                "compliant": "Compliant",
                "non_compliant": "Non-compliant",
                "insufficient_data": "Insufficient data",
            }.get(overall_legal_status, "Insufficient data")
            comp_score_display = (
                f"{result.compliance_score:.1f}%"
                if result.compliance_score is not None
                else "Insufficient data"
            )
            summary_data = [
                [_paragraph("Metric", body_style), _paragraph("Value", body_style)],
                [_paragraph("Health Score", body_style), _paragraph(score_display, body_style)],
                [_paragraph("Rating", body_style), _paragraph(rating_display, body_style)],
                [_paragraph("Score Confidence", body_style), _paragraph(analysis.get("score_confidence") or "Insufficient data", body_style)],
                [_paragraph("Legal Metrology Status", body_style), _paragraph(legal_display, body_style)],
                [_paragraph("Compliance Score", body_style), _paragraph(comp_score_display, body_style)],
            ]
            if analysis.get("product_expired") and analysis.get("expiry_warning"):
                summary_data.append(
                    [_paragraph("Expiry Warning", body_style), _paragraph(analysis["expiry_warning"], body_style)]
                )
            t2 = Table(summary_data, colWidths=[8*cm, 9*cm])
            t2.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#27AE60")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#F8F9FA"), colors.white]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]))
            story.append(t2)
            story.append(Spacer(1, 0.4*cm))

            if result.missing_fields:
                story.append(Paragraph("Missing Label Fields", heading_style))
                try:
                    missing = json.loads(result.missing_fields)
                    for field in missing:
                        story.append(_paragraph(f"• {field}", body_style))
                except Exception:
                    story.append(_paragraph(result.missing_fields, body_style))
                story.append(Spacer(1, 0.3*cm))

        summary = analysis.get("summary")
        if isinstance(summary, str) and summary.strip():
            story.append(Paragraph("Analysis Summary", heading_style))
            story.append(_paragraph(summary, body_style))
            story.append(Spacer(1, 0.3*cm))

        flagged = analysis.get("flagged_ingredients")
        if isinstance(flagged, list) and flagged:
            story.append(Paragraph("Flagged Ingredients", heading_style))
            hazard_rows = [[
                _paragraph("Ingredient", body_style),
                _paragraph("Severity", body_style),
                _paragraph("Source", body_style),
                _paragraph("Reason", body_style),
            ]]
            for item in flagged:
                if not isinstance(item, dict):
                    continue
                hazard_rows.append([
                    _paragraph(item.get("name") or "—", body_style),
                    _paragraph(item.get("hazard_level") or "—", body_style),
                    _paragraph(item.get("data_source") or "—", body_style),
                    _paragraph(item.get("reason") or "—", body_style),
                ])
            if len(hazard_rows) > 1:
                hazard_table = Table(hazard_rows, colWidths=[4*cm, 2.5*cm, 3*cm, 7.5*cm])
                hazard_table.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2C3E50")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]))
                story.append(hazard_table)
                story.append(Spacer(1, 0.3*cm))

        legal = analysis.get("legal_metrology")
        if isinstance(legal, dict):
            story.append(Paragraph("Legal Metrology Details", heading_style))
            legal_labels = (
                ("mrp", "MRP"),
                ("net_quantity", "Net quantity"),
                ("expiry_date", "Expiry / best before"),
                ("manufacture_date", "Manufacture date"),
                ("batch_number", "Batch number"),
                ("manufacturer_name", "Manufacturer"),
                ("manufacturer_address", "Manufacturer address"),
                ("consumer_care_details", "Consumer care"),
                ("country_of_origin", "Country of origin"),
                ("fssai_license_number", "FSSAI license"),
                ("notes", "Compliance notes"),
            )
            legal_rows = [[
                _paragraph("Declaration", body_style),
                _paragraph("Extracted value / status", body_style),
            ]]
            legal_rows.append([
                _paragraph("Compliance", body_style),
                _paragraph("Compliant" if legal.get("compliant") else "Not verified", body_style),
            ])
            for key, label in legal_labels:
                value = legal.get(key)
                if value:
                    legal_rows.append([
                        _paragraph(label, body_style),
                        _paragraph(value, body_style),
                    ])
            missing = legal.get("missing_fields")
            if isinstance(missing, list) and missing:
                legal_rows.append([
                    _paragraph("Missing / unverified fields", body_style),
                    _paragraph(", ".join(str(field) for field in missing), body_style),
                ])
            legal_table = Table(legal_rows, colWidths=[5*cm, 12*cm])
            legal_table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2C3E50")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]))
            story.append(legal_table)
            story.append(Spacer(1, 0.3*cm))

        alternatives = analysis.get("alternatives")
        if isinstance(alternatives, list) and alternatives:
            story.append(Paragraph("Recommended Alternatives", heading_style))
            for item in alternatives:
                if not isinstance(item, dict):
                    continue
                name = item.get("name") or item.get("brand") or "Alternative product"
                score = item.get("score")
                reason = item.get("highlight_reason")
                line = f"{name} — score {score if score is not None else 'N/A'}"
                if reason:
                    line += f": {reason}"
                story.append(_paragraph(line, body_style))

        story.append(Paragraph("Disclaimer", heading_style))
        story.append(Paragraph(
            "This report is generated automatically by SafeScan AI for educational purposes. "
            "It is not a substitute for professional regulatory advice.",
            body_style,
        ))

        doc.build(story)
        return pdf_path
    except Exception as e:
        print(f"[report_service] PDF generation failed: {e}")
        return None
