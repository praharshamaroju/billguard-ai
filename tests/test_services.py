from __future__ import annotations

import asyncio
import csv
import io
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.schemas import (
    DiscrepancyCode,
    DiscrepancyItem,
    ExtractedDocument,
    MatchingMode,
    SheetSyncStatus,
    VerificationRecord,
    VerificationStatus,
    VerificationSummary,
    build_composite_key,
    normalize_invoice_number,
    normalize_vendor_slug,
)
from services.dispute_service import generate_dispute_draft
from services.firestore_service import FirestoreService
from services.sheets_service import SheetsService, generate_approved_csv
from services.verifier import verify_documents


def _make_record(
    invoice: ExtractedDocument,
    po: ExtractedDocument | None = None,
    dn: ExtractedDocument | None = None,
    *,
    status_override: VerificationStatus | None = None,
    badge_override: str | None = None,
    is_duplicate: bool = False,
    record_id: str | None = None,
) -> VerificationRecord:
    summary = verify_documents(invoice, po=po, delivery_note=dn)
    status = status_override or summary.status
    badge = badge_override or summary.badge_label
    grand_dec = Decimal(summary.billed_total or invoice.grand_total or "0")
    vendor_name = invoice.vendor_name or "Unknown Vendor"
    inv_no = invoice.document_number or "UNKNOWN-INV"
    comp_key = build_composite_key(vendor_name, inv_no, grand_dec)
    now = datetime.now(timezone.utc).isoformat()

    return VerificationRecord(
        id=record_id or comp_key,
        composite_key=comp_key,
        vendor_name=vendor_name,
        vendor_slug=normalize_vendor_slug(vendor_name),
        invoice_number=inv_no,
        invoice_number_norm=normalize_invoice_number(inv_no),
        po_reference=invoice.po_reference,
        challan_number=dn.document_number if dn else None,
        invoice_date=invoice.document_date,
        grand_total=f"{grand_dec:.2f}",
        grand_total_paise=int((grand_dec * 100).to_integral_value()),
        payable_total=summary.payable_total,
        status=status,
        badge_label=badge,
        is_duplicate=is_duplicate,
        summary_message=summary.summary_message,
        matching_mode=summary.matching_mode,
        invoice_extraction=invoice,
        po_extraction=po,
        delivery_note_extraction=dn,
        verification=summary,
        created_at=now,
        updated_at=now,
    )


class TestFirestoreServiceInMemory:
    def test_primary_duplicate_atomic_non_overwrite_and_secondary_tamper_lookup(
        self,
        clean_set_1: tuple[ExtractedDocument, ExtractedDocument, ExtractedDocument],
        mismatch_set_2: tuple[ExtractedDocument, ExtractedDocument, ExtractedDocument],
    ) -> None:
        fs = FirestoreService(use_in_memory=True)
        inv1, po1, dn1 = clean_set_1
        rec1 = _make_record(inv1, po1, dn1)

        # Primary lookup before save -> None
        assert (
            fs.find_existing_duplicate(rec1.composite_key, rec1.vendor_slug, rec1.invoice_number_norm)
            is None
        )

        # Save original APPROVED record
        saved_primary = fs.save_verification(rec1)
        assert saved_primary.id == "sample-traders_INV-101_5900"
        assert saved_primary.status == VerificationStatus.APPROVED

        # Primary O(1) duplicate lookup finds original
        found_primary = fs.find_existing_duplicate(
            "sample-traders_INV-101_5900", "sample-traders", "INV-101"
        )
        assert found_primary is not None
        assert found_primary.id == "sample-traders_INV-101_5900"

        # Secondary (vendor_slug, invoice_number_norm) lookup catches modified-total resubmission
        found_tampered = fs.find_existing_duplicate(
            "sample-traders_INV-101_5950", "sample-traders", "INV-101"
        )
        assert found_tampered is not None
        assert found_tampered.id == "sample-traders_INV-101_5900"
        assert found_tampered.grand_total == "5900.00"

        # Atomic .create() collision must NOT overwrite original APPROVED doc
        colliding_attempt = rec1.model_copy(
            update={
                "status": VerificationStatus.FLAGGED,
                "badge_label": "DUPLICATE",
                "summary_message": "DUPLICATE: INV-101 already seen",
            }
        )
        saved_dup = fs.save_verification(colliding_attempt)
        assert "_dup_" in saved_dup.id
        assert saved_dup.is_duplicate is True

        # Original APPROVED record remains untouched
        original_after = fs.get_verification("sample-traders_INV-101_5900")
        assert original_after is not None
        assert original_after.status == VerificationStatus.APPROVED
        assert original_after.is_duplicate is False

        # Save flagged Set 2 record and verify list_approved_for_export excludes it & duplicates
        inv2, po2, dn2 = mismatch_set_2
        rec2 = _make_record(inv2, po2, dn2)
        fs.save_verification(rec2)

        approved_rows = fs.list_approved_for_export()
        approved_ids = [r.id for r in approved_rows]
        assert approved_ids == ["sample-traders_INV-101_5900"]

    def test_reset_demo_records_deletes_all_records(
        self,
        clean_set_1: tuple[ExtractedDocument, ExtractedDocument, ExtractedDocument],
    ) -> None:
        fs = FirestoreService(use_in_memory=True)
        inv1, po1, dn1 = clean_set_1
        rec_demo = _make_record(inv1, po1, dn1)
        fs.save_verification(rec_demo)

        other_inv = inv1.model_copy(
            update={"vendor_name": "Apex Industrial Supplies", "document_number": "APX-01"}
        )
        rec_other = _make_record(other_inv)
        fs.save_verification(rec_other)

        deleted = fs.reset_demo_records()
        assert "sample-traders_INV-101_5900" in deleted
        assert rec_other.id in deleted
        assert len(deleted) == 2
        assert fs.get_verification("sample-traders_INV-101_5900") is None
        assert fs.get_verification(rec_other.id) is None
        assert fs.list_verifications() == []


class TestSheetsServiceAndCsv:
    def test_empty_sheet_id_returns_skipped(
        self,
        monkeypatch: pytest.MonkeyPatch,
        clean_set_1: tuple[ExtractedDocument, ExtractedDocument, ExtractedDocument],
    ) -> None:
        monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
        inv1, po1, dn1 = clean_set_1
        rec = _make_record(inv1, po1, dn1)

        sheets = SheetsService(sheet_id="")
        status, err = sheets.append_approved_bill(rec)
        assert status == SheetSyncStatus.SKIPPED
        assert err is None

    def test_broken_credentials_returns_failed_non_fatally(
        self,
        clean_set_1: tuple[ExtractedDocument, ExtractedDocument, ExtractedDocument],
    ) -> None:
        inv1, po1, dn1 = clean_set_1
        rec = _make_record(inv1, po1, dn1)

        sheets = SheetsService(sheet_id="fake-sheet-id", credentials=object())
        status, err = sheets.append_approved_bill(rec)
        assert status == SheetSyncStatus.FAILED
        assert err is not None and len(err) > 0

    def test_generate_approved_csv_valid_rfc4180(
        self,
        clean_set_1: tuple[ExtractedDocument, ExtractedDocument, ExtractedDocument],
    ) -> None:
        inv1, po1, dn1 = clean_set_1
        rec = _make_record(inv1, po1, dn1)

        csv_text = generate_approved_csv([rec])
        reader = csv.reader(io.StringIO(csv_text))
        rows = list(reader)

        assert len(rows) == 2
        header, data_row = rows[0], rows[1]
        assert len(header) == len(data_row)
        assert any("vendor" in col.lower() for col in header)
        assert any("invoice" in col.lower() for col in header)
        assert "Sample Traders" in data_row
        assert "INV-101" in data_row
        assert "5900.00" in data_row


class TestDisputeService:
    def test_template_fallback_cites_verified_numbers_and_sanitizes_vendor(
        self,
        monkeypatch: pytest.MonkeyPatch,
        mismatch_set_2: tuple[ExtractedDocument, ExtractedDocument, ExtractedDocument],
    ) -> None:
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        inv2, po2, dn2 = mismatch_set_2
        summary = verify_documents(inv2, po=po2, delivery_note=dn2)

        dirty_vendor = "Sample Traders\r\nBcc: attacker@evil.example\x00"
        draft = asyncio.run(
            generate_dispute_draft(
                vendor_name=dirty_vendor,
                invoice_number="INV-102",
                po_reference="PO-101",
                challan_number="DC-55",
                verification=summary,
            )
        )

        assert draft.generated_by == "template_fallback"
        assert draft.requires_human_confirmation is True
        assert "\n" not in draft.to_vendor
        assert "\r" not in draft.to_vendor
        assert "\x00" not in draft.to_vendor
        assert "\n" not in draft.subject
        assert "\r" not in draft.subject

        combined = f"{draft.subject}\n{draft.body}"
        assert "INV-102" in combined
        assert "Rs 4,720" in combined
        assert "Rs 5,990" in combined

    def test_duplicate_notice_draft(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        dup_summary = VerificationSummary(
            status=VerificationStatus.FLAGGED,
            badge_label="DUPLICATE",
            is_duplicate=True,
            summary_message="DUPLICATE: INV-101 already seen",
            matching_mode=MatchingMode.THREE_WAY,
            billed_total="5900.00",
            payable_total="0.00",
            total_overbilled="5900.00",
            discrepancies=[
                DiscrepancyItem(
                    code=DiscrepancyCode.DUPLICATE_INVOICE,
                    field="invoice_number",
                    expected="Unique invoice",
                    actual="INV-101",
                    financial_impact="5900.00",
                    message="DUPLICATE: INV-101 already seen",
                )
            ],
        )

        draft = asyncio.run(
            generate_dispute_draft(
                vendor_name="Sample Traders",
                invoice_number="INV-101",
                po_reference="PO-101",
                challan_number="DC-55",
                verification=dup_summary,
            )
        )

        assert draft.requires_human_confirmation is True
        combined = f"{draft.subject}\n{draft.body}"
        assert "INV-101" in combined
        assert "duplicate" in combined.lower()
