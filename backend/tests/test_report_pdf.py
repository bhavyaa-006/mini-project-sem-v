import json
import shutil
import subprocess
import uuid
from types import SimpleNamespace

import pytest

from app.services.report_service import generate_pdf_report


@pytest.mark.skipif(
    shutil.which("pdftotext") is None,
    reason="pdftotext is required to verify rendered PDF text",
)
def test_pdf_includes_persisted_analysis_details(monkeypatch, tmp_path):
    scan_id = uuid.uuid4()
    product = SimpleNamespace(
        name="Indian & Co. Snack",
        brand="A&B Foods",
        category="food",
        barcode="8900000000000",
        nutri_score="B",
    )
    report = {
        "summary": "Rule-based summary includes the label compliance result.",
        "flagged_ingredients": [
            {
                "name": "Tartrazine",
                "hazard_level": "high",
                "data_source": "FSSAI",
                "reason": "FSSAI INS 102 hazard.",
            }
        ],
        "legal_metrology": {
            "compliant": False,
            "mrp": "MRP Rs. 50.00",
            "net_quantity": "100 g",
            "manufacturer_name": "ABC Foods",
            "manufacturer_address": "Bengaluru - 560064",
            "missing_fields": ["expiry_date"],
            "notes": "Expiry declaration was not verified.",
        },
        "alternatives": [],
    }
    result = SimpleNamespace(
        health_score=72.0,
        rating_tier="good",
        is_compliant=False,
        compliance_score=75.0,
        missing_fields=json.dumps(["expiry_date"]),
        report_json=json.dumps(report),
    )
    scan = SimpleNamespace(id=scan_id, product=product, result=result)
    monkeypatch.setattr("app.services.report_service.REPORTS_DIR", str(tmp_path))

    pdf_path = generate_pdf_report(scan)
    text = subprocess.run(
        ["pdftotext", pdf_path, "-"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout

    assert "Indian & Co. Snack" in text
    assert "Health Score" in text
    assert "Tartrazine" in text
    assert "MRP Rs. 50.00" in text
    assert "Bengaluru - 560064" in text
    assert "Rule-based summary includes the label compliance result." in text
    assert "Expiry declaration was not verified." in text
