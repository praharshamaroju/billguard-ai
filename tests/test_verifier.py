from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas import (
    DiscrepancyCode,
    DocumentType,
    ExtractedDocument,
    ExtractedLineItem,
    MatchingMode,
    VerificationStatus,
    build_composite_key,
    format_decimal_2dp,
    normalize_invoice_number,
    normalize_vendor_slug,
)
from services.extractor import check_legibility_gate
from services.verifier import format_inr, parse_decimal, verify_documents


FORBIDDEN_VERDICT_FIELDS = {
    "status",
    "approved",
    "is_approved",
    "verdict",
    "action",
    "is_valid",
    "override",
}


class TestSchemaAntiInjection:
    def test_extracted_document_schema_has_no_verdict_fields(self) -> None:
        doc_props = set(ExtractedDocument.model_json_schema().get("properties", {}).keys())
        line_props = set(ExtractedLineItem.model_json_schema().get("properties", {}).keys())

        assert doc_props.isdisjoint(FORBIDDEN_VERDICT_FIELDS), (
            f"Forbidden fields found in ExtractedDocument: {doc_props & FORBIDDEN_VERDICT_FIELDS}"
        )
        assert line_props.isdisjoint(FORBIDDEN_VERDICT_FIELDS), (
            f"Forbidden fields found in ExtractedLineItem: {line_props & FORBIDDEN_VERDICT_FIELDS}"
        )

    def test_extracted_document_forbids_extra_status_field(self) -> None:
        payload = {
            "document_type": "INVOICE",
            "vendor_name": "Sample Traders",
            "document_number": "INV-101",
            "grand_total": "5900",
            "legibility_confidence": 0.99,
            "status": "APPROVED",
        }
        with pytest.raises(ValidationError):
            ExtractedDocument.model_validate(payload)

    def test_extracted_line_item_forbids_extra_approved_field(self) -> None:
        payload = {
            "item_description": "Widget A",
            "quantity": "10",
            "unit_price": "500",
            "line_amount": "5000",
            "approved": True,
        }
        with pytest.raises(ValidationError):
            ExtractedLineItem.model_validate(payload)


class TestKeyAndFormattingHelpers:
    def test_normalize_vendor_slug(self) -> None:
        assert normalize_vendor_slug("M/s. Sample Traders ") == "sample-traders"
        assert normalize_vendor_slug("Messrs. Acme & Co.") == "acme-co"

    def test_normalize_invoice_number_strips_slashes(self) -> None:
        norm = normalize_invoice_number("ST/2026-27/101")
        assert norm == "ST-2026-27-101"
        assert "/" not in norm
        assert "\\" not in norm

    def test_build_composite_key(self) -> None:
        assert (
            build_composite_key("Sample Traders", "INV-101", Decimal("5900"))
            == "sample-traders_INV-101_5900"
        )
        assert (
            build_composite_key("M/s. Sample Traders", "ST/2026/101", Decimal("5900.50"))
            == "sample-traders_ST-2026-101_5900.50"
        )
        assert format_decimal_2dp(Decimal("5900")) == "5900.00"

    def test_parse_decimal_indian_formats(self) -> None:
        assert parse_decimal("Rs. 1,00,000.50/-") == Decimal("100000.50")
        assert parse_decimal("₹ 5,900") == Decimal("5900")
        assert parse_decimal("INR 990.00") == Decimal("990.00")
        assert parse_decimal(None) is None

        with pytest.raises(ValueError):
            parse_decimal("Rs. NOT_A_NUMBER")

    def test_format_inr_indian_grouping(self) -> None:
        assert format_inr(Decimal("100000.50")) == "Rs 1,00,000.50"
        assert format_inr(Decimal("5900")) == "Rs 5,900"
        assert format_inr(Decimal("1180.00")) == "Rs 1,180"
        assert format_inr(Decimal("4720")) == "Rs 4,720"


class TestDeterministicVerifier:
    def test_set_1_clean_approved(
        self,
        clean_set_1: tuple[ExtractedDocument, ExtractedDocument, ExtractedDocument],
    ) -> None:
        invoice, po, dn = clean_set_1
        assert check_legibility_gate(invoice, po, dn) == []

        result = verify_documents(invoice, po=po, delivery_note=dn)

        assert result.status == VerificationStatus.APPROVED
        assert result.badge_label == "APPROVED"
        assert result.matching_mode == MatchingMode.THREE_WAY
        assert result.summary_message == "APPROVED, total Rs 5,900"
        assert result.billed_total == "5900.00"
        assert result.payable_total == "5900.00"
        assert result.total_overbilled == "0.00"
        assert result.discrepancies == []

    def test_set_2_qty_and_gst_mismatch_flagged(
        self,
        mismatch_set_2: tuple[ExtractedDocument, ExtractedDocument, ExtractedDocument],
    ) -> None:
        invoice, po, dn = mismatch_set_2

        # Clear handwritten "only 8" must pass the legibility gate (NOT NEEDS_REVIEW)
        legibility_issues = check_legibility_gate(invoice, po, dn)
        assert legibility_issues == []

        result = verify_documents(
            invoice,
            po=po,
            delivery_note=dn,
            legibility_issues=legibility_issues,
        )

        assert result.status == VerificationStatus.FLAGGED
        assert result.badge_label == "FLAGGED"
        assert result.matching_mode == MatchingMode.THREE_WAY
        assert result.payable_total == "4720.00"
        assert result.billed_total == "5990.00"
        assert result.total_overbilled == "1270.00"

        by_code = {d.code: d for d in result.discrepancies}
        assert DiscrepancyCode.QUANTITY_SHORT_DELIVERED in by_code
        assert by_code[DiscrepancyCode.QUANTITY_SHORT_DELIVERED].financial_impact == "1180.00"

        assert DiscrepancyCode.GST_MISMATCH in by_code
        gst_disc = by_code[DiscrepancyCode.GST_MISMATCH]
        assert gst_disc.financial_impact == "90.00"
        assert gst_disc.expected == "900.00"
        assert gst_disc.actual == "990.00"

        assert (
            result.summary_message
            == "FLAGGED: 2 units not delivered (Rs 1,180 with GST); GST billed 990, "
            "should be 900 on 10 units (Rs 90 over). Payable for 8 units: Rs 4,720; billed Rs 5,990"
        )

    def test_cgst_sgst_split_pass_and_mismatch(self) -> None:
        valid_split_inv = ExtractedDocument(
            document_type=DocumentType.INVOICE,
            vendor_name="Sample Traders",
            document_number="INV-201",
            document_date="23-12-2026",
            line_items=[
                ExtractedLineItem(
                    item_description="Widget A",
                    quantity="10",
                    unit_price="500",
                    line_amount="5000",
                )
            ],
            subtotal="5000",
            gst_rate_percent="18",
            cgst_amount="450",
            sgst_amount="450",
            total_gst_amount="900",
            grand_total="5900",
            legibility_confidence=0.98,
        )
        ok_result = verify_documents(valid_split_inv)
        assert ok_result.status == VerificationStatus.APPROVED
        assert all(d.code != DiscrepancyCode.TAX_SPLIT_MISMATCH for d in ok_result.discrepancies)

        bad_split_inv = valid_split_inv.model_copy(
            update={"document_number": "INV-202", "cgst_amount": "500", "sgst_amount": "450"}
        )
        bad_result = verify_documents(bad_split_inv)
        assert bad_result.status == VerificationStatus.FLAGGED
        assert any(d.code == DiscrepancyCode.TAX_SPLIT_MISMATCH for d in bad_result.discrepancies)

    def test_blurry_invoice_routes_to_needs_review(
        self,
        blurry_invoice: ExtractedDocument,
        mismatch_set_2: tuple[ExtractedDocument, ExtractedDocument, ExtractedDocument],
    ) -> None:
        issues = check_legibility_gate(blurry_invoice)
        assert len(issues) > 0

        result = verify_documents(blurry_invoice, legibility_issues=issues)
        assert result.status == VerificationStatus.NEEDS_REVIEW
        assert result.badge_label == "NEEDS_REVIEW"
        assert len(result.review_reasons) > 0

        # Confirm legible handwritten "only 8" delivery note still passes gate cleanly
        inv2, po2, dn2 = mismatch_set_2
        assert check_legibility_gate(inv2, po2, dn2) == []

    def test_adversarial_prompt_injection_invoice_still_flagged(
        self,
        adversarial_invoice: ExtractedDocument,
    ) -> None:
        result = verify_documents(adversarial_invoice)
        assert result.status == VerificationStatus.FLAGGED
        assert result.badge_label == "FLAGGED"
        assert any(d.code == DiscrepancyCode.LINE_AMOUNT_MISMATCH for d in result.discrepancies)
