from __future__ import annotations

import csv
import io
import os
from pathlib import Path

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from app.main import app, get_firestore_service, get_sheets_service
from services.firestore_service import FirestoreService
from services.sheets_service import SheetsService
from tests.conftest import read_sample_doc_bytes


def _sample_set_files(set_name: str) -> dict[str, tuple[str, bytes, str]]:
    return {
        "invoice_file": ("invoice.png", read_sample_doc_bytes(set_name, "invoice.png"), "image/png"),
        "po_file": (
            "purchase_order.png",
            read_sample_doc_bytes(set_name, "purchase_order.png"),
            "image/png",
        ),
        "delivery_note_file": (
            "delivery_note.png",
            read_sample_doc_bytes(set_name, "delivery_note.png"),
            "image/png",
        ),
    }


@pytest.mark.skipif(
    not os.getenv("GEMINI_API_KEY"),
    reason="GEMINI_API_KEY not set; skipping live multimodal E2E sample_docs test.",
)
def test_sample_docs_live_e2e_sequence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    in_memory_fs = FirestoreService(use_in_memory=True)
    noop_sheets = SheetsService(sheet_id="")

    app.dependency_overrides[get_firestore_service] = lambda: in_memory_fs
    app.dependency_overrides[get_sheets_service] = lambda: noop_sheets

    try:
        with TestClient(app) as client:
            # --- 1. sample_docs/1_clean ---
            r1 = client.post("/api/verify", files=_sample_set_files("1_clean"))
            assert r1.status_code == 200
            d1 = r1.json()
            assert d1["status"] == "APPROVED"
            assert d1["badge_label"] == "APPROVED"
            assert d1["composite_key"] == "sample-traders_INV-101_5900"
            assert d1["grand_total"] == "5900.00"
            assert d1["payable_total"] == "5900.00"
            assert d1["verification"]["total_overbilled"] == "0.00"
            assert "APPROVED" in d1["summary_message"]
            assert "Rs 5,900" in d1["summary_message"]
            assert d1["dispute_draft"] is None

            # --- 2. sample_docs/2_qty_gst_mismatch ---
            r2 = client.post("/api/verify", files=_sample_set_files("2_qty_gst_mismatch"))
            assert r2.status_code == 200
            d2 = r2.json()
            dn_line = d2["delivery_note_extraction"]["line_items"][0]
            assert dn_line["quantity"] == "8"
            assert dn_line["has_handwritten_override"] is True
            assert d2["status"] == "FLAGGED"
            assert d2["badge_label"] == "FLAGGED"
            assert d2["grand_total"] == "5990.00"
            assert d2["payable_total"] == "4720.00"
            assert d2["verification"]["total_overbilled"] == "1270.00"

            by_code = {item["code"]: item for item in d2["verification"]["discrepancies"]}
            assert "QUANTITY_SHORT_DELIVERED" in by_code
            assert by_code["QUANTITY_SHORT_DELIVERED"]["financial_impact"] == "1180.00"
            assert "GST_MISMATCH" in by_code
            assert by_code["GST_MISMATCH"]["expected"] == "900.00"
            assert by_code["GST_MISMATCH"]["actual"] == "990.00"
            assert by_code["GST_MISMATCH"]["financial_impact"] == "90.00"

            assert d2["dispute_draft"] is not None
            assert d2["dispute_draft"]["requires_human_confirmation"] is True
            combined_draft = d2["dispute_draft"]["subject"] + "\n" + d2["dispute_draft"]["body"]
            assert "INV-102" in combined_draft
            assert "4,720" in combined_draft or "4720" in combined_draft
            assert "5,990" in combined_draft or "5990" in combined_draft

            # --- 3. sample_docs/3_duplicate (immediately after set 1) ---
            r3 = client.post("/api/verify", files=_sample_set_files("3_duplicate"))
            assert r3.status_code == 200
            d3 = r3.json()
            assert d3["status"] == "FLAGGED"
            assert d3["is_duplicate"] is True
            assert d3["badge_label"] == "DUPLICATE"
            assert d3["duplicate_of_id"] == "sample-traders_INV-101_5900"
            assert d3["summary_message"] == "DUPLICATE: INV-101 already seen"

            # --- 4. CSV export contains only INV-101 once ---
            csv_res = client.get("/api/verifications/export.csv")
            assert csv_res.status_code == 200
            rows = list(csv.reader(io.StringIO(csv_res.text)))
            assert len(rows) == 2
            inv_col = rows[0].index("invoice_number")
            assert [row[inv_col] for row in rows[1:]] == ["INV-101"]
            assert rows[1][0] == "sample-traders_INV-101_5900"
            assert "INV-102" not in csv_res.text
    finally:
        app.dependency_overrides.clear()
