from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import app, get_firestore_service, get_sheets_service
from app.schemas import ExtractedDocument
from services.firestore_service import FirestoreService
from services.sheets_service import SheetsService
from tests.conftest import SAMPLE_DOCS_DIR, VALID_1X1_PNG_BYTES


@pytest.fixture
def api_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, FirestoreService]]:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.setenv("ENABLE_DEMO_RESET", "true")
    monkeypatch.delenv("DEMO_RESET_TOKEN", raising=False)

    in_memory_fs = FirestoreService(use_in_memory=True)
    noop_sheets = SheetsService(sheet_id="")

    app.dependency_overrides[get_firestore_service] = lambda: in_memory_fs
    app.dependency_overrides[get_sheets_service] = lambda: noop_sheets
    try:
        with TestClient(app) as client:
            yield client, in_memory_fs
    finally:
        app.dependency_overrides.clear()


def _upload_bundle_files(png_bytes: bytes) -> dict[str, tuple[str, bytes, str]]:
    return {
        "invoice_file": ("invoice.png", png_bytes, "image/png"),
        "po_file": ("purchase_order.png", png_bytes, "image/png"),
        "delivery_note_file": ("delivery_note.png", png_bytes, "image/png"),
    }


def test_root_and_health_endpoints(
    api_client: tuple[TestClient, FirestoreService],
) -> None:
    client, _ = api_client

    root_res = client.get("/")
    assert root_res.status_code == 200
    assert "text/html" in root_res.headers.get("content-type", "")
    assert "BillGuard" in root_res.text

    health_res = client.get("/health")
    assert health_res.status_code == 200
    payload = health_res.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "billguard-ai"
    assert payload["firestore_collection"] == "verifications"


def test_sequential_expected_md_flow_and_csv_export(
    api_client: tuple[TestClient, FirestoreService],
    monkeypatch: pytest.MonkeyPatch,
    clean_set_1: tuple[ExtractedDocument, ExtractedDocument, ExtractedDocument],
    mismatch_set_2: tuple[ExtractedDocument, ExtractedDocument, ExtractedDocument],
    duplicate_set_3: tuple[ExtractedDocument, ExtractedDocument, ExtractedDocument],
    sample_png_bytes: bytes,
) -> None:
    client, _ = api_client

    # --- Step 1: 1_clean -> APPROVED ---
    async def mock_extract_set_1(*args, **kwargs):
        return clean_set_1

    monkeypatch.setattr(main_module, "extract_bundle", mock_extract_set_1)
    r1 = client.post("/api/verify", files=_upload_bundle_files(sample_png_bytes))
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["status"] == "APPROVED"
    assert d1["badge_label"] == "APPROVED"
    assert d1["composite_key"] == "sample-traders_INV-101_5900"
    assert d1["grand_total"] == "5900.00"
    assert d1["payable_total"] == "5900.00"
    assert d1["verification"]["total_overbilled"] == "0.00"
    assert d1["summary_message"] == "APPROVED, total Rs 5,900"
    assert d1["dispute_draft"] is None

    # --- Step 2: 2_qty_gst_mismatch -> FLAGGED ---
    async def mock_extract_set_2(*args, **kwargs):
        return mismatch_set_2

    monkeypatch.setattr(main_module, "extract_bundle", mock_extract_set_2)
    r2 = client.post("/api/verify", files=_upload_bundle_files(sample_png_bytes))
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["status"] == "FLAGGED"
    assert d2["badge_label"] == "FLAGGED"
    assert d2["is_duplicate"] is False
    assert d2["composite_key"] == "sample-traders_INV-102_5990"
    assert d2["grand_total"] == "5990.00"
    assert d2["payable_total"] == "4720.00"
    assert d2["verification"]["total_overbilled"] == "1270.00"
    assert (
        d2["summary_message"]
        == "FLAGGED: 2 units not delivered (Rs 1,180 with GST); GST billed 990, "
        "should be 900 on 10 units (Rs 90 over). Payable for 8 units: Rs 4,720; billed Rs 5,990"
    )
    assert d2["dispute_draft"] is not None
    assert d2["dispute_draft"]["requires_human_confirmation"] is True
    assert "INV-102" in (d2["dispute_draft"]["subject"] + d2["dispute_draft"]["body"])

    # --- Step 3: 3_duplicate -> DUPLICATE ---
    async def mock_extract_set_3(*args, **kwargs):
        return duplicate_set_3

    monkeypatch.setattr(main_module, "extract_bundle", mock_extract_set_3)
    r3 = client.post("/api/verify", files=_upload_bundle_files(sample_png_bytes))
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["status"] == "FLAGGED"
    assert d3["badge_label"] == "DUPLICATE"
    assert d3["is_duplicate"] is True
    assert d3["duplicate_of_id"] == "sample-traders_INV-101_5900"
    assert d3["summary_message"] == "DUPLICATE: INV-101 already seen"
    assert "_dup_" in d3["id"]

    # --- CSV export contains ONLY INV-101 once ---
    csv_res = client.get("/api/verifications/export.csv")
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res.headers.get("content-type", "")
    rows = list(csv.reader(io.StringIO(csv_res.text)))
    assert len(rows) == 2  # Header + 1 approved bill
    inv_col = rows[0].index("invoice_number")
    assert [row[inv_col] for row in rows[1:]] == ["INV-101"]
    assert rows[1][0] == "sample-traders_INV-101_5900"
    csv_body = csv_res.text
    assert "INV-102" not in csv_body
    assert "_dup_" not in csv_body

    # --- List & detail endpoints ---
    list_res = client.get("/api/verifications")
    assert list_res.status_code == 200
    list_data = list_res.json()
    assert list_data["count"] == 3
    assert len(list_data["items"]) == 3

    get_res = client.get("/api/verifications/sample-traders_INV-101_5900")
    assert get_res.status_code == 200
    assert get_res.json()["status"] == "APPROVED"
    assert get_res.json()["is_duplicate"] is False

    missing_res = client.get("/api/verifications/nonexistent-record-id")
    assert missing_res.status_code == 404


def test_needs_review_and_manual_approve_workflow(
    api_client: tuple[TestClient, FirestoreService],
    monkeypatch: pytest.MonkeyPatch,
    blurry_invoice: ExtractedDocument,
    sample_png_bytes: bytes,
) -> None:
    client, _ = api_client

    async def mock_extract_blurry(*args, **kwargs):
        return blurry_invoice, None, None

    monkeypatch.setattr(main_module, "extract_bundle", mock_extract_blurry)

    res = client.post(
        "/api/verify",
        files={"invoice_file": ("blurry.png", sample_png_bytes, "image/png")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "NEEDS_REVIEW"
    assert data["badge_label"] == "NEEDS_REVIEW"
    record_id = data["id"]

    # Not in CSV prior to manual approval
    csv_before = client.get("/api/verifications/export.csv")
    assert "INV-103" not in csv_before.text

    # Manual approve transitions to APPROVED
    approve_res = client.post(
        f"/api/approve/{record_id}",
        json={
            "approved_by": "Priya CFO",
            "approval_note": "Verified against physical paper bill.",
        },
    )
    assert approve_res.status_code == 200
    approved = approve_res.json()
    assert approved["status"] == "APPROVED"
    assert approved["manual_approval"]["approved_by"] == "Priya CFO"

    # Now appears in CSV
    csv_after = client.get("/api/verifications/export.csv")
    assert "INV-103" in csv_after.text

    # Second approve returns 409 Conflict
    second_approve = client.post(
        f"/api/approve/{record_id}",
        json={"approved_by": "Priya CFO", "approval_note": "Double click"},
    )
    assert second_approve.status_code == 409

    # Missing record approve returns 404
    not_found_approve = client.post(
        "/api/approve/missing-id-404",
        json={"approved_by": "Priya CFO", "approval_note": "Test"},
    )
    assert not_found_approve.status_code == 404


def test_demo_reset_endpoint_and_guards(
    api_client: tuple[TestClient, FirestoreService],
    monkeypatch: pytest.MonkeyPatch,
    clean_set_1: tuple[ExtractedDocument, ExtractedDocument, ExtractedDocument],
    sample_png_bytes: bytes,
) -> None:
    client, _ = api_client

    async def mock_extract_set_1(*args, **kwargs):
        return clean_set_1

    monkeypatch.setattr(main_module, "extract_bundle", mock_extract_set_1)
    assert client.post("/api/verify", files=_upload_bundle_files(sample_png_bytes)).status_code == 200

    # Also upload a non-sample vendor (e.g., Apex Industrial Supplies)
    inv1, _, _ = clean_set_1
    apex_inv = inv1.model_copy(
        update={"vendor_name": "Apex Industrial Supplies", "document_number": "APX-99"}
    )

    async def mock_extract_apex(*args, **kwargs):
        return (apex_inv, None, None)

    monkeypatch.setattr(main_module, "extract_bundle", mock_extract_apex)
    assert (
        client.post(
            "/api/verify",
            files={"invoice_file": ("invoice.png", sample_png_bytes, "image/png")},
        ).status_code
        == 200
    )

    # Disabled guard -> 403
    monkeypatch.setenv("ENABLE_DEMO_RESET", "false")
    assert client.post("/api/demo/reset").status_code == 403

    # Token guard -> 403 without/wrong token, 200 with valid token
    monkeypatch.setenv("ENABLE_DEMO_RESET", "true")
    monkeypatch.setenv("DEMO_RESET_TOKEN", "sprint-secret")
    assert client.post("/api/demo/reset").status_code == 403
    assert (
        client.post("/api/demo/reset", headers={"X-Demo-Reset-Token": "wrong"}).status_code == 403
    )

    reset_ok = client.post("/api/demo/reset", headers={"X-Demo-Reset-Token": "sprint-secret"})
    assert reset_ok.status_code == 200
    reset_body = reset_ok.json()
    assert reset_body["count"] == 2
    assert reset_body["remaining"] == 0
    assert "sample-traders_INV-101_5900" in reset_body["deleted_ids"]
    assert "apex-industrial-supplies_APX-99_5900" in reset_body["deleted_ids"]

    # Confirm cleared
    assert client.get("/api/verifications").json()["count"] == 0


def test_demo_reset_clears_sample_and_needs_review_apex_record(
    api_client: tuple[TestClient, FirestoreService],
    monkeypatch: pytest.MonkeyPatch,
    clean_set_1: tuple[ExtractedDocument, ExtractedDocument, ExtractedDocument],
    blurry_invoice: ExtractedDocument,
    sample_png_bytes: bytes,
) -> None:
    client, _ = api_client

    # 1. Insert normal APPROVED sample-traders record
    async def mock_extract_set_1(*args, **kwargs):
        return clean_set_1

    monkeypatch.setattr(main_module, "extract_bundle", mock_extract_set_1)
    r1 = client.post("/api/verify", files=_upload_bundle_files(sample_png_bytes))
    assert r1.status_code == 200
    assert r1.json()["status"] == "APPROVED"

    # 2. Insert NEEDS_REVIEW Apex Industrial Supplies record (review_* doc ID)
    apex_needs_review = blurry_invoice.model_copy(
        update={
            "vendor_name": "Apex Industrial Supplies",
            "document_number": "DN-2026-002",
        }
    )

    async def mock_extract_apex_review(*args, **kwargs):
        return (apex_needs_review, None, None)

    monkeypatch.setattr(main_module, "extract_bundle", mock_extract_apex_review)
    r2 = client.post(
        "/api/verify",
        files={"invoice_file": ("apex.png", sample_png_bytes, "image/png")},
    )
    assert r2.status_code == 200
    apex_data = r2.json()
    assert apex_data["status"] == "NEEDS_REVIEW"
    assert apex_data["id"].startswith("review_")
    assert apex_data["vendor_name"] == "Apex Industrial Supplies"

    # Confirm both records are present before reset
    before = client.get("/api/verifications").json()
    assert before["count"] == 2

    # 3. Call Reset Demo and assert 0 records remain
    reset_res = client.post("/api/demo/reset")
    assert reset_res.status_code == 200
    body = reset_res.json()
    assert body["count"] == 2
    assert body["remaining"] == 0
    assert "sample-traders_INV-101_5900" in body["deleted_ids"]
    assert apex_data["id"] in body["deleted_ids"]

    after = client.get("/api/verifications").json()
    assert after["count"] == 0
    assert after["items"] == []


def test_upload_validation_415_400_413(
    api_client: tuple[TestClient, FirestoreService],
) -> None:
    client, _ = api_client

    # 415 Unsupported Media Type
    res_415 = client.post(
        "/api/verify",
        files={"invoice_file": ("notes.txt", b"hello world", "text/plain")},
    )
    assert res_415.status_code == 415

    # 400 Empty File
    res_400 = client.post(
        "/api/verify",
        files={"invoice_file": ("empty.png", b"", "image/png")},
    )
    assert res_400.status_code == 400

    # 413 Oversized (> 8 MB)
    oversized = VALID_1X1_PNG_BYTES + (b"\x00" * (8 * 1024 * 1024 + 1024))
    res_413 = client.post(
        "/api/verify",
        files={"invoice_file": ("huge.png", oversized, "image/png")},
    )
    assert res_413.status_code == 413


def test_sample_docs_integrity_untouched() -> None:
    expected_files = [
        SAMPLE_DOCS_DIR / "EXPECTED.md",
        SAMPLE_DOCS_DIR / "1_clean" / "purchase_order.png",
        SAMPLE_DOCS_DIR / "1_clean" / "delivery_note.png",
        SAMPLE_DOCS_DIR / "1_clean" / "invoice.png",
        SAMPLE_DOCS_DIR / "2_qty_gst_mismatch" / "purchase_order.png",
        SAMPLE_DOCS_DIR / "2_qty_gst_mismatch" / "delivery_note.png",
        SAMPLE_DOCS_DIR / "2_qty_gst_mismatch" / "invoice.png",
        SAMPLE_DOCS_DIR / "3_duplicate" / "purchase_order.png",
        SAMPLE_DOCS_DIR / "3_duplicate" / "delivery_note.png",
        SAMPLE_DOCS_DIR / "3_duplicate" / "invoice.png",
    ]
    assert len(expected_files) == 10

    for path in expected_files:
        assert isinstance(path, Path) and path.is_file(), f"Missing sample_docs file: {path}"
        content = path.read_bytes()
        assert len(content) > 0, f"Empty sample_docs file: {path}"
        if path.suffix == ".png":
            assert content.startswith(b"\x89PNG\r\n\x1a\n"), f"Invalid PNG header: {path}"

    expected_md = (SAMPLE_DOCS_DIR / "EXPECTED.md").read_text(encoding="utf-8")
    assert "APPROVED, total Rs 5,900" in expected_md
    assert "Payable for 8 units: Rs 4,720; billed Rs 5,990" in expected_md
    assert "DUPLICATE: INV-101 already seen" in expected_md
