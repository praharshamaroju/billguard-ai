from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DocumentType(str, Enum):
    PURCHASE_ORDER = "PURCHASE_ORDER"
    DELIVERY_NOTE = "DELIVERY_NOTE"
    INVOICE = "INVOICE"
    UNKNOWN = "UNKNOWN"


class ExtractedLineItem(BaseModel):
    """Fact-only line item extracted from PO, Delivery Note, or Invoice."""

    model_config = ConfigDict(extra="forbid")

    item_description: str = Field(
        description="Raw item name/description as printed on the document."
    )
    quantity: str = Field(
        description=(
            "Effective numeric quantity as a plain string (e.g. '10' or '8'). "
            "CRITICAL: If a printed quantity is crossed/struck out and replaced by a legible "
            "handwritten correction (e.g. '10' struck through with 'only 8'), extract '8' here."
        )
    )
    printed_quantity_if_overridden: str | None = Field(
        default=None,
        description="Original struck-through printed quantity if overridden by handwriting (e.g. '10'), else null.",
    )
    has_handwritten_override: bool = Field(
        default=False,
        description="True ONLY if a printed value on this line was visibly crossed out or altered by handwriting.",
    )
    unit_price: str | None = Field(
        default=None,
        description="Stated unit price as numeric string without currency symbols/commas (e.g. '500'), or null on delivery notes.",
    )
    line_amount: str | None = Field(
        default=None,
        description="Stated line total amount as numeric string without currency symbols/commas (e.g. '5000'), or null on delivery notes.",
    )
    hsn_sac: str | None = Field(
        default=None,
        description="Optional HSN/SAC tax code if printed, else null.",
    )
    gst_rate_percent: str | None = Field(
        default=None,
        description="Optional per-line GST percentage without '%' sign (e.g. '18'), else null.",
    )


class ExtractedDocument(BaseModel):
    """
    Fact-only multimodal optical extraction schema for Gemini.
    SECURITY INVARIANT: NO approval, status, verdict, or math-validity fields allowed.
    """

    model_config = ConfigDict(extra="forbid")

    document_type: DocumentType = Field(
        description="Classify strictly as PURCHASE_ORDER, DELIVERY_NOTE, INVOICE, or UNKNOWN."
    )
    vendor_name: str | None = Field(
        default=None,
        description="Supplier/vendor business name (e.g. 'Sample Traders').",
    )
    vendor_gstin: str | None = Field(
        default=None,
        description="Optional 15-character supplier GSTIN if printed, else null.",
    )
    document_number: str | None = Field(
        default=None,
        description="Primary identifier of THIS document: PO number (PO-101), Challan number (DC-55), or Invoice number (INV-101).",
    )
    po_reference: str | None = Field(
        default=None,
        description="Referenced Purchase Order number if shown (e.g. 'PO-101'). On a Purchase Order itself, repeat its PO number.",
    )
    document_date: str | None = Field(
        default=None,
        description="Document date string as printed (e.g. '23-12-2026').",
    )
    line_items: list[ExtractedLineItem] = Field(
        default_factory=list,
        description="All line items listed in the document table.",
    )
    subtotal: str | None = Field(
        default=None,
        description="Stated pre-tax subtotal as numeric string without currency symbols/commas (e.g. '5000'), else null.",
    )
    gst_rate_percent: str | None = Field(
        default=None,
        description="Document-level GST percentage without '%' sign (e.g. '18') if shown, else null.",
    )
    cgst_amount: str | None = Field(
        default=None, description="Stated CGST amount string if split, else null."
    )
    sgst_amount: str | None = Field(
        default=None, description="Stated SGST amount string if split, else null."
    )
    igst_amount: str | None = Field(
        default=None, description="Stated IGST amount string if split, else null."
    )
    total_gst_amount: str | None = Field(
        default=None,
        description="Total GST/tax amount billed as numeric string (e.g. '900' or '990'). If only CGST+SGST are shown, sum or extract stated total tax.",
    )
    discount_amount: str | None = Field(
        default=None, description="Stated discount amount string if any, else null."
    )
    shipping_amount: str | None = Field(
        default=None, description="Stated freight/shipping charge string if any, else null."
    )
    round_off_amount: str | None = Field(
        default=None,
        description="Explicit round-off adjustment string (e.g. '-0.40' or '0.50') if printed, else null.",
    )
    grand_total: str | None = Field(
        default=None,
        description="Stated final payable/billed grand total as numeric string without 'Rs'/commas (e.g. '5900' or '5990'), else null.",
    )
    received_by_signature: str | None = Field(
        default=None,
        description="Name/text in 'Received by' signature area if legible (e.g. 'Ravi'), else null.",
    )
    legibility_confidence: float = Field(
        description=(
            "Optical legibility score between 0.0 and 1.0 measuring ONLY visual clarity of text/handwriting. "
            "Clear printed text or clear legible handwriting ('only 8', 'Ravi') MUST be >= 0.90. "
            "Blurry, smudged, cut-off, or unreadable digits MUST be < 0.80."
        )
    )
    is_blurry_or_illegible: bool = Field(
        default=False,
        description="True ONLY if critical numbers/identifiers are visually blurry, smudged, occluded, or ambiguous to read.",
    )
    illegible_fields: list[str] = Field(
        default_factory=list,
        description="Names of specific fields that could not be read with certainty due to blur or illegible handwriting.",
    )


class VerificationStatus(str, Enum):
    APPROVED = "APPROVED"
    FLAGGED = "FLAGGED"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class MatchingMode(str, Enum):
    THREE_WAY = "THREE_WAY"
    TWO_WAY_PO = "TWO_WAY_PO"
    TWO_WAY_DN = "TWO_WAY_DN"
    INVOICE_ONLY = "INVOICE_ONLY"


class DiscrepancyCode(str, Enum):
    DUPLICATE_INVOICE = "DUPLICATE_INVOICE"
    LINE_AMOUNT_MISMATCH = "LINE_AMOUNT_MISMATCH"
    SUBTOTAL_MISMATCH = "SUBTOTAL_MISMATCH"
    GST_MISMATCH = "GST_MISMATCH"
    TAX_SPLIT_MISMATCH = "TAX_SPLIT_MISMATCH"
    GRAND_TOTAL_MISMATCH = "GRAND_TOTAL_MISMATCH"
    QUANTITY_SHORT_DELIVERED = "QUANTITY_SHORT_DELIVERED"
    QUANTITY_EXCEEDS_PO = "QUANTITY_EXCEEDS_PO"
    UNIT_PRICE_EXCEEDS_PO = "UNIT_PRICE_EXCEEDS_PO"
    PO_REFERENCE_MISMATCH = "PO_REFERENCE_MISMATCH"
    VENDOR_MISMATCH = "VENDOR_MISMATCH"
    UNMATCHED_LINE_ITEM = "UNMATCHED_LINE_ITEM"
    LOW_LEGIBILITY = "LOW_LEGIBILITY"
    MISSING_REQUIRED_FIELDS = "MISSING_REQUIRED_FIELDS"
    UNPARSEABLE_DECIMAL = "UNPARSEABLE_DECIMAL"


class SheetSyncStatus(str, Enum):
    SYNCED = "SYNCED"
    SKIPPED = "SKIPPED"
    FAILED = "FAILED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class LineComparisonItem(BaseModel):
    line_index: int
    item_description: str
    po_qty: str | None = None
    delivered_qty: str | None = None
    printed_delivered_qty_if_overridden: str | None = None
    has_handwritten_override: bool = False
    invoiced_qty: str
    payable_qty: str
    po_unit_price: str | None = None
    invoiced_unit_price: str
    verified_unit_price: str
    stated_line_amount: str
    expected_invoiced_line_amount: str
    payable_line_amount: str
    line_overbilled_base: str = "0.00"
    line_overbilled_with_gst: str = "0.00"
    has_mismatch: bool = False
    notes: list[str] = Field(default_factory=list)


class DiscrepancyItem(BaseModel):
    code: DiscrepancyCode
    field: str
    expected: str | None = None
    actual: str | None = None
    financial_impact: str = "0.00"
    message: str


class VerificationSummary(BaseModel):
    status: VerificationStatus
    badge_label: Literal["APPROVED", "FLAGGED", "DUPLICATE", "NEEDS_REVIEW"]
    is_duplicate: bool = False
    summary_message: str
    matching_mode: MatchingMode
    stated_subtotal: str | None = None
    expected_subtotal: str | None = None
    gst_rate_percent: str | None = None
    stated_gst: str | None = None
    expected_gst_on_invoiced: str | None = None
    billed_total: str | None = None
    payable_subtotal: str | None = None
    payable_gst: str | None = None
    payable_total: str | None = None
    total_overbilled: str = "0.00"
    line_comparisons: list[LineComparisonItem] = Field(default_factory=list)
    discrepancies: list[DiscrepancyItem] = Field(default_factory=list)
    review_reasons: list[str] = Field(default_factory=list)


class DisputeEmailDraftContent(BaseModel):
    """Strict schema passed to Gemini for dispute draft generation."""

    model_config = ConfigDict(extra="forbid")
    subject: str
    body: str


class DisputeEmailDraft(BaseModel):
    to_vendor: str
    subject: str
    body: str
    generated_by: Literal["gemini", "template_fallback"] = "gemini"
    requires_human_confirmation: bool = True


class ManualApprovalMetadata(BaseModel):
    approved_by: str
    approval_note: str
    approved_amount: str
    approved_at: str
    previous_status: VerificationStatus


class VerificationRecord(BaseModel):
    """Exact document stored in Firestore collection `verifications` and returned by API."""

    id: str
    composite_key: str
    vendor_name: str | None = None
    vendor_slug: str
    invoice_number: str | None = None
    invoice_number_norm: str
    po_reference: str | None = None
    challan_number: str | None = None
    invoice_date: str | None = None
    grand_total: str                     # Canonical 2-decimal string e.g. "5900.00"
    grand_total_paise: int               # Exact integer paise e.g. 590000 (no float drift in Firestore)
    payable_total: str | None = None
    status: VerificationStatus
    badge_label: str                     # "APPROVED", "FLAGGED", "DUPLICATE", "NEEDS_REVIEW"
    is_duplicate: bool = False
    duplicate_of_id: str | None = None
    summary_message: str
    matching_mode: MatchingMode
    invoice_extraction: ExtractedDocument
    po_extraction: ExtractedDocument | None = None
    delivery_note_extraction: ExtractedDocument | None = None
    verification: VerificationSummary
    dispute_draft: DisputeEmailDraft | None = None
    sheet_sync_status: SheetSyncStatus = SheetSyncStatus.NOT_APPLICABLE
    sheet_sync_error: str | None = None
    manual_approval: ManualApprovalMetadata | None = None
    created_at: str                      # UTC ISO-8601
    updated_at: str                      # UTC ISO-8601


class ManualApproveRequest(BaseModel):
    approved_by: str = Field(default="Finance Reviewer", min_length=1, max_length=100)
    approval_note: str = Field(
        default="Manually reviewed and approved for payment.", max_length=500
    )
    override_payable_amount: str | None = Field(
        default=None,
        description="Optional exact Decimal string (e.g. '4720.00') if approving partial delivered payable amount.",
    )
    corrected_vendor_name: str | None = None
    corrected_invoice_number: str | None = None
    corrected_grand_total: str | None = None


class VerificationListResponse(BaseModel):
    items: list[VerificationRecord]
    count: int


class DemoResetResponse(BaseModel):
    deleted_ids: list[str]
    count: int
    remaining: int = 0


QUANTIZE_2DP = Decimal("0.01")


def normalize_vendor_slug(vendor_name: str) -> str:
    """'M/s. Sample Traders ' -> 'sample-traders'"""
    cleaned = re.sub(
        r"^(m/s\.?|messrs\.?)\s+", "", (vendor_name or "").strip(), flags=re.IGNORECASE
    )
    slug = re.sub(r"[^a-z0-9]+", "-", cleaned.lower()).strip("-")
    return slug or "unknown-vendor"


def normalize_invoice_number(invoice_number: str) -> str:
    """'INV/2026/101' -> 'INV-2026-101' (replaces '/' and '\\' which are illegal in Firestore doc IDs)."""
    cleaned = re.sub(r"[/\\\s]+", "-", (invoice_number or "").strip().upper())
    cleaned = re.sub(r"[^A-Z0-9\-]", "", cleaned).strip("-")
    return cleaned or "UNKNOWN-INV"


def format_decimal_2dp(value: Decimal) -> str:
    """Decimal('5900') -> '5900.00'"""
    return str(value.quantize(QUANTIZE_2DP, rounding=ROUND_HALF_UP))


def format_key_amount(value: Decimal) -> str:
    """Canonical grand_total token for {vendor_slug}_{invoice_number}_{grand_total}:
    Whole rupees -> '5900'; fractional paise -> '5900.50'."""
    q = value.quantize(QUANTIZE_2DP, rounding=ROUND_HALF_UP)
    return str(q.to_integral_value()) if q == q.to_integral_value() else str(q)


def build_composite_key(
    vendor_name: str, invoice_number: str, grand_total: Decimal
) -> str:
    """
    Produces exact `{vendor_slug}_{invoice_number}_{grand_total}`:
    - Set 1: 'sample-traders_INV-101_5900'
    - Set 2: 'sample-traders_INV-102_5990'
    - Set 3: 'sample-traders_INV-101_5900' (100% collision with Set 1)
    """
    return (
        f"{normalize_vendor_slug(vendor_name)}_"
        f"{normalize_invoice_number(invoice_number)}_"
        f"{format_key_amount(grand_total)}"
    )
