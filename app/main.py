from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover - optional in minimal test envs
    pass

from fastapi import (
    Body,
    Depends,
    FastAPI,
    File,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.schemas import (
    DemoResetResponse,
    DiscrepancyCode,
    DiscrepancyItem,
    ExtractedDocument,
    ManualApprovalMetadata,
    ManualApproveRequest,
    MatchingMode,
    SheetSyncStatus,
    VerificationListResponse,
    VerificationRecord,
    VerificationStatus,
    VerificationSummary,
    build_composite_key,
    format_decimal_2dp,
    normalize_invoice_number,
    normalize_vendor_slug,
)
from services.dispute_service import generate_dispute_draft
from services.extractor import check_legibility_gate, extract_bundle
from services.firestore_service import FirestoreService
from services.sheets_service import SheetsService, generate_approved_csv
from services.verifier import parse_decimal, verify_documents

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

ALLOWED_MIME_TYPES: set[str] = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "application/pdf",
}
MAX_FILE_SIZE_BYTES: int = 8 * 1024 * 1024

app = FastAPI(
    title="BillGuard AI",
    version="1.0.0",
    description="Zero-trust 3-way invoice verification and AP guardrail engine.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR), check_dir=False), name="static")

_firestore_service: FirestoreService | None = None
_sheets_service: SheetsService | None = None


def get_firestore_service() -> FirestoreService:
    global _firestore_service
    if _firestore_service is None:
        _firestore_service = FirestoreService()
    return _firestore_service


def get_sheets_service() -> SheetsService:
    global _sheets_service
    if _sheets_service is None:
        _sheets_service = SheetsService()
    return _sheets_service


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _decimal_to_paise(value: Decimal) -> int:
    return int((value * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _determine_matching_mode(
    po_doc: ExtractedDocument | None,
    dn_doc: ExtractedDocument | None,
) -> MatchingMode:
    if po_doc is not None and dn_doc is not None:
        return MatchingMode.THREE_WAY
    if po_doc is not None:
        return MatchingMode.TWO_WAY_PO
    if dn_doc is not None:
        return MatchingMode.TWO_WAY_DN
    return MatchingMode.INVOICE_ONLY


async def _read_and_validate_upload(upload: UploadFile, field_label: str) -> tuple[bytes, str]:
    raw_mime = (upload.content_type or "").split(";")[0].strip().lower()
    if raw_mime == "image/jpg":
        raw_mime = "image/jpeg"

    if raw_mime not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=415,
            detail=(
                f"Unsupported media type for {field_label}: '{upload.content_type}'. "
                "Allowed types: image/png, image/jpeg, image/webp, application/pdf."
            ),
        )

    data = await upload.read(MAX_FILE_SIZE_BYTES + 1)
    if len(data) == 0:
        raise HTTPException(
            status_code=400,
            detail=f"Uploaded {field_label} is empty.",
        )
    if len(data) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded {field_label} exceeds the maximum allowed size of 8 MB.",
        )
    return data, raw_mime


def _safe_parse_decimal(raw: str | None) -> tuple[Decimal | None, str | None]:
    try:
        return parse_decimal(raw), None
    except (ValueError, ArithmeticError) as exc:
        return None, str(exc)


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
async def health() -> dict[str, object]:
    return {
        "status": "ok",
        "service": "billguard-ai",
        "project_id": os.getenv("GCP_PROJECT_ID", "gemini-sprints26hyd-1245"),
        "firestore_collection": os.getenv("FIRESTORE_COLLECTION", "verifications"),
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY")),
        "sheets_configured": bool(os.getenv("GOOGLE_SHEET_ID")),
        "demo_reset_enabled": os.getenv("ENABLE_DEMO_RESET", "true").lower() == "true",
    }


@app.post("/api/verify", response_model=VerificationRecord)
async def verify_bill(
    invoice_file: UploadFile = File(...),
    po_file: UploadFile | None = File(default=None),
    delivery_note_file: UploadFile | None = File(default=None),
    firestore_service: FirestoreService = Depends(get_firestore_service),
    sheets_service: SheetsService = Depends(get_sheets_service),
) -> VerificationRecord:
    invoice_tuple = await _read_and_validate_upload(invoice_file, "invoice_file")
    po_tuple = (
        await _read_and_validate_upload(po_file, "po_file")
        if po_file is not None
        else None
    )
    dn_tuple = (
        await _read_and_validate_upload(delivery_note_file, "delivery_note_file")
        if delivery_note_file is not None
        else None
    )

    invoice_doc, po_doc, dn_doc = await extract_bundle(invoice_tuple, po_tuple, dn_tuple)
    legibility_issues = list(check_legibility_gate(invoice_doc, po_doc, dn_doc))
    matching_mode = _determine_matching_mode(po_doc, dn_doc)

    now = _utc_now_iso()
    vendor_slug = normalize_vendor_slug(invoice_doc.vendor_name or "")
    inv_norm = normalize_invoice_number(invoice_doc.document_number or "")
    po_ref = invoice_doc.po_reference or (po_doc.document_number if po_doc else None)
    challan_no = dn_doc.document_number if dn_doc else None

    grand_total_dec, parse_err = _safe_parse_decimal(invoice_doc.grand_total)

    if legibility_issues or grand_total_dec is None:
        review_issues = list(legibility_issues)
        if grand_total_dec is None:
            reason = (
                f"Invoice grand_total could not be parsed ({parse_err})"
                if parse_err
                else "Invoice grand_total is missing or unreadable."
            )
            if reason not in review_issues:
                review_issues.append(reason)

        summary = verify_documents(
            invoice_doc,
            po_doc,
            dn_doc,
            legibility_issues=review_issues,
        )
        review_id = f"review_{uuid.uuid4().hex[:12]}"
        if (
            invoice_doc.vendor_name
            and invoice_doc.document_number
            and grand_total_dec is not None
        ):
            composite_key = build_composite_key(
                invoice_doc.vendor_name,
                invoice_doc.document_number,
                grand_total_dec,
            )
        else:
            composite_key = review_id

        gt_val = grand_total_dec if grand_total_dec is not None else Decimal("0.00")
        record = VerificationRecord(
            id=review_id,
            composite_key=composite_key,
            vendor_name=invoice_doc.vendor_name,
            vendor_slug=vendor_slug,
            invoice_number=invoice_doc.document_number,
            invoice_number_norm=inv_norm,
            po_reference=po_ref,
            challan_number=challan_no,
            invoice_date=invoice_doc.document_date,
            grand_total=format_decimal_2dp(gt_val),
            grand_total_paise=_decimal_to_paise(gt_val),
            payable_total=summary.payable_total,
            status=VerificationStatus.NEEDS_REVIEW,
            badge_label="NEEDS_REVIEW",
            is_duplicate=False,
            duplicate_of_id=None,
            summary_message=summary.summary_message,
            matching_mode=summary.matching_mode,
            invoice_extraction=invoice_doc,
            po_extraction=po_doc,
            delivery_note_extraction=dn_doc,
            verification=summary,
            dispute_draft=None,
            sheet_sync_status=SheetSyncStatus.NOT_APPLICABLE,
            sheet_sync_error=None,
            created_at=now,
            updated_at=now,
        )
        return firestore_service.save_verification(record)

    composite_key = build_composite_key(
        invoice_doc.vendor_name or "",
        invoice_doc.document_number or "",
        grand_total_dec,
    )
    billed_str = format_decimal_2dp(grand_total_dec)
    gt_paise = _decimal_to_paise(grand_total_dec)

    existing = firestore_service.find_existing_duplicate(
        composite_key,
        vendor_slug,
        inv_norm,
    )
    if existing is not None:
        inv_display = invoice_doc.document_number or inv_norm
        dup_message = f"DUPLICATE: {inv_display} already seen"
        dup_summary = VerificationSummary(
            status=VerificationStatus.FLAGGED,
            badge_label="DUPLICATE",
            is_duplicate=True,
            summary_message=dup_message,
            matching_mode=matching_mode,
            billed_total=billed_str,
            payable_total="0.00",
            total_overbilled=billed_str,
            discrepancies=[
                DiscrepancyItem(
                    code=DiscrepancyCode.DUPLICATE_INVOICE,
                    field="invoice_number",
                    expected="Unique invoice",
                    actual=inv_display,
                    financial_impact=billed_str,
                    message=f"DUPLICATE: {inv_display} already seen (original record: {existing.id})",
                )
            ],
        )
        dispute_draft = await generate_dispute_draft(
            invoice_doc.vendor_name or "Vendor",
            inv_display,
            po_ref,
            challan_no,
            dup_summary,
        )
        dup_record = VerificationRecord(
            id=f"{composite_key}_dup_{uuid.uuid4().hex[:8]}",
            composite_key=composite_key,
            vendor_name=invoice_doc.vendor_name,
            vendor_slug=vendor_slug,
            invoice_number=invoice_doc.document_number,
            invoice_number_norm=inv_norm,
            po_reference=po_ref,
            challan_number=challan_no,
            invoice_date=invoice_doc.document_date,
            grand_total=billed_str,
            grand_total_paise=gt_paise,
            payable_total="0.00",
            status=VerificationStatus.FLAGGED,
            badge_label="DUPLICATE",
            is_duplicate=True,
            duplicate_of_id=existing.id,
            summary_message=dup_message,
            matching_mode=matching_mode,
            invoice_extraction=invoice_doc,
            po_extraction=po_doc,
            delivery_note_extraction=dn_doc,
            verification=dup_summary,
            dispute_draft=dispute_draft,
            sheet_sync_status=SheetSyncStatus.NOT_APPLICABLE,
            sheet_sync_error=None,
            created_at=now,
            updated_at=now,
        )
        return firestore_service.save_verification(dup_record)

    summary = verify_documents(invoice_doc, po_doc, dn_doc)

    if summary.status == VerificationStatus.NEEDS_REVIEW:
        review_record = VerificationRecord(
            id=f"review_{uuid.uuid4().hex[:12]}",
            composite_key=composite_key,
            vendor_name=invoice_doc.vendor_name,
            vendor_slug=vendor_slug,
            invoice_number=invoice_doc.document_number,
            invoice_number_norm=inv_norm,
            po_reference=po_ref,
            challan_number=challan_no,
            invoice_date=invoice_doc.document_date,
            grand_total=billed_str,
            grand_total_paise=gt_paise,
            payable_total=summary.payable_total,
            status=VerificationStatus.NEEDS_REVIEW,
            badge_label="NEEDS_REVIEW",
            is_duplicate=False,
            duplicate_of_id=None,
            summary_message=summary.summary_message,
            matching_mode=summary.matching_mode,
            invoice_extraction=invoice_doc,
            po_extraction=po_doc,
            delivery_note_extraction=dn_doc,
            verification=summary,
            dispute_draft=None,
            sheet_sync_status=SheetSyncStatus.NOT_APPLICABLE,
            sheet_sync_error=None,
            created_at=now,
            updated_at=now,
        )
        return firestore_service.save_verification(review_record)

    if summary.status == VerificationStatus.APPROVED:
        approved_record = VerificationRecord(
            id=composite_key,
            composite_key=composite_key,
            vendor_name=invoice_doc.vendor_name,
            vendor_slug=vendor_slug,
            invoice_number=invoice_doc.document_number,
            invoice_number_norm=inv_norm,
            po_reference=po_ref,
            challan_number=challan_no,
            invoice_date=invoice_doc.document_date,
            grand_total=billed_str,
            grand_total_paise=gt_paise,
            payable_total=summary.payable_total or billed_str,
            status=VerificationStatus.APPROVED,
            badge_label="APPROVED",
            is_duplicate=False,
            duplicate_of_id=None,
            summary_message=summary.summary_message,
            matching_mode=summary.matching_mode,
            invoice_extraction=invoice_doc,
            po_extraction=po_doc,
            delivery_note_extraction=dn_doc,
            verification=summary,
            dispute_draft=None,
            sheet_sync_status=SheetSyncStatus.NOT_APPLICABLE,
            sheet_sync_error=None,
            created_at=now,
            updated_at=now,
        )
        saved = firestore_service.save_verification(approved_record)
        if not saved.is_duplicate:
            sync_status, sync_err = sheets_service.append_approved_bill(saved)
            saved.sheet_sync_status = sync_status
            saved.sheet_sync_error = sync_err
            saved.updated_at = _utc_now_iso()
            saved = firestore_service.update_verification(saved)
        return saved

    draft = await generate_dispute_draft(
        invoice_doc.vendor_name or "Vendor",
        invoice_doc.document_number or inv_norm,
        po_ref,
        challan_no,
        summary,
    )
    flagged_record = VerificationRecord(
        id=composite_key,
        composite_key=composite_key,
        vendor_name=invoice_doc.vendor_name,
        vendor_slug=vendor_slug,
        invoice_number=invoice_doc.document_number,
        invoice_number_norm=inv_norm,
        po_reference=po_ref,
        challan_number=challan_no,
        invoice_date=invoice_doc.document_date,
        grand_total=billed_str,
        grand_total_paise=gt_paise,
        payable_total=summary.payable_total,
        status=VerificationStatus.FLAGGED,
        badge_label=summary.badge_label,
        is_duplicate=False,
        duplicate_of_id=None,
        summary_message=summary.summary_message,
        matching_mode=summary.matching_mode,
        invoice_extraction=invoice_doc,
        po_extraction=po_doc,
        delivery_note_extraction=dn_doc,
        verification=summary,
        dispute_draft=draft,
        sheet_sync_status=SheetSyncStatus.NOT_APPLICABLE,
        sheet_sync_error=None,
        created_at=now,
        updated_at=now,
    )
    return firestore_service.save_verification(flagged_record)


@app.get("/api/verifications", response_model=VerificationListResponse)
async def list_verifications(
    limit: int = Query(default=50, ge=1, le=200),
    status: VerificationStatus | None = Query(default=None),
    firestore_service: FirestoreService = Depends(get_firestore_service),
) -> VerificationListResponse:
    items = firestore_service.list_verifications(limit=limit, status=status)
    return VerificationListResponse(items=items, count=len(items))


@app.get("/api/verifications/export.csv")
async def export_approved_csv(
    firestore_service: FirestoreService = Depends(get_firestore_service),
) -> Response:
    approved = firestore_service.list_approved_for_export()
    csv_content = generate_approved_csv(approved)
    return Response(
        content=csv_content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="billguard_approved_bills.csv"'
        },
    )


@app.get("/api/verifications/{verification_id}", response_model=VerificationRecord)
async def get_verification(
    verification_id: str,
    firestore_service: FirestoreService = Depends(get_firestore_service),
) -> VerificationRecord:
    record = firestore_service.get_verification(verification_id)
    if record is None:
        raise HTTPException(
            status_code=404,
            detail=f"Verification '{verification_id}' not found.",
        )
    return record


@app.post("/api/approve/{verification_id}", response_model=VerificationRecord)
async def manual_approve_verification(
    verification_id: str,
    payload: ManualApproveRequest = Body(default_factory=ManualApproveRequest),
    firestore_service: FirestoreService = Depends(get_firestore_service),
    sheets_service: SheetsService = Depends(get_sheets_service),
) -> VerificationRecord:
    record = firestore_service.get_verification(verification_id)
    if record is None:
        raise HTTPException(
            status_code=404,
            detail=f"Verification '{verification_id}' not found.",
        )
    if record.status == VerificationStatus.APPROVED:
        raise HTTPException(
            status_code=409,
            detail=f"Verification '{verification_id}' is already APPROVED.",
        )

    override_dec: Decimal | None = None
    if payload.override_payable_amount is not None and payload.override_payable_amount.strip() != "":
        override_dec, err = _safe_parse_decimal(payload.override_payable_amount)
        if override_dec is None or err is not None or override_dec < Decimal("0"):
            raise HTTPException(
                status_code=422,
                detail=f"Invalid override_payable_amount: '{payload.override_payable_amount}'.",
            )

    corrected_gt_dec: Decimal | None = None
    if payload.corrected_grand_total is not None and payload.corrected_grand_total.strip() != "":
        corrected_gt_dec, err = _safe_parse_decimal(payload.corrected_grand_total)
        if corrected_gt_dec is None or err is not None or corrected_gt_dec < Decimal("0"):
            raise HTTPException(
                status_code=422,
                detail=f"Invalid corrected_grand_total: '{payload.corrected_grand_total}'.",
            )

    if payload.corrected_vendor_name and payload.corrected_vendor_name.strip():
        record.vendor_name = payload.corrected_vendor_name.strip()
        record.vendor_slug = normalize_vendor_slug(record.vendor_name)

    if payload.corrected_invoice_number and payload.corrected_invoice_number.strip():
        record.invoice_number = payload.corrected_invoice_number.strip()
        record.invoice_number_norm = normalize_invoice_number(record.invoice_number)

    if corrected_gt_dec is not None:
        record.grand_total = format_decimal_2dp(corrected_gt_dec)
        record.grand_total_paise = _decimal_to_paise(corrected_gt_dec)
        record.verification.billed_total = record.grand_total

    if override_dec is not None:
        approved_amount = format_decimal_2dp(override_dec)
    elif record.payable_total is not None:
        approved_amount = record.payable_total
    else:
        approved_amount = record.grand_total

    now = _utc_now_iso()
    previous_status = record.status

    record.payable_total = approved_amount
    record.verification.payable_total = approved_amount
    record.status = VerificationStatus.APPROVED
    record.badge_label = "APPROVED"
    record.verification.status = VerificationStatus.APPROVED
    record.verification.badge_label = "APPROVED"
    record.summary_message = (
        f"MANUALLY APPROVED by {payload.approved_by} for Rs {approved_amount}"
    )
    record.verification.summary_message = record.summary_message
    record.manual_approval = ManualApprovalMetadata(
        approved_by=payload.approved_by,
        approval_note=payload.approval_note,
        approved_amount=approved_amount,
        approved_at=now,
        previous_status=previous_status,
    )

    sync_status, sync_err = sheets_service.append_approved_bill(record)
    record.sheet_sync_status = sync_status
    record.sheet_sync_error = sync_err
    record.updated_at = now

    return firestore_service.update_verification(record)


@app.post("/api/demo/reset", response_model=DemoResetResponse)
async def reset_demo(
    x_demo_reset_token: str | None = Header(default=None, alias="X-Demo-Reset-Token"),
    firestore_service: FirestoreService = Depends(get_firestore_service),
) -> DemoResetResponse:
    if os.getenv("ENABLE_DEMO_RESET", "true").lower() != "true":
        raise HTTPException(
            status_code=403,
            detail="Demo reset endpoint is disabled.",
        )

    configured_token = os.getenv("DEMO_RESET_TOKEN", "").strip()
    if configured_token and (x_demo_reset_token or "").strip() != configured_token:
        raise HTTPException(
            status_code=403,
            detail="Invalid or missing X-Demo-Reset-Token header.",
        )

    deleted_ids = firestore_service.reset_demo_records()
    remaining = firestore_service.count_verifications()
    return DemoResetResponse(
        deleted_ids=deleted_ids,
        count=len(deleted_ids),
        remaining=remaining,
    )
