from __future__ import annotations

import csv
import io
import logging
import os
from typing import Any

from app.schemas import SheetSyncStatus, VerificationRecord

logger = logging.getLogger(__name__)

SHEETS_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

CSV_HEADERS = [
    "id",
    "timestamp",
    "vendor_name",
    "invoice_number",
    "po_reference",
    "challan_number",
    "invoice_date",
    "subtotal",
    "gst_amount",
    "grand_total",
    "payable_total",
    "approval_source",
    "sheet_sync_status",
]


class SheetsService:
    """Google Sheets ledger appender with graceful non-fatal fallback."""

    def __init__(
        self,
        sheet_id: str | None = None,
        credentials: Any | None = None,
    ) -> None:
        raw_sheet_id = (
            sheet_id if sheet_id is not None else os.getenv("GOOGLE_SHEET_ID", "")
        )
        self.sheet_id = raw_sheet_id.strip()
        self._credentials = credentials

    @property
    def is_configured(self) -> bool:
        return bool(self.sheet_id)

    def append_approved_bill(
        self,
        record: VerificationRecord,
    ) -> tuple[SheetSyncStatus, str | None]:
        """
        Append an APPROVED verification record to the configured Google Sheet.
        Never raises on external API/auth failures — returns (FAILED, error_str) instead.
        """
        if not self.sheet_id:
            return (SheetSyncStatus.SKIPPED, None)

        try:
            creds = self._credentials
            if creds is None:
                import google.auth

                creds, _ = google.auth.default(scopes=SHEETS_SCOPES)

            from googleapiclient.discovery import build

            service = build("sheets", "v4", credentials=creds, cache_discovery=False)
            spreadsheets = service.spreadsheets()

            sheet_title = "Sheet1"
            try:
                meta = (
                    spreadsheets.get(
                        spreadsheetId=self.sheet_id,
                        fields="sheets.properties.title",
                    ).execute()
                    or {}
                )
                sheets = meta.get("sheets") or []
                if sheets:
                    props = sheets[0].get("properties") or {}
                    resolved_title = props.get("title")
                    if resolved_title:
                        sheet_title = str(resolved_title)
            except Exception as title_exc:
                logger.warning(
                    "Could not resolve worksheet title for sheet %s; falling back to 'Sheet1': %s",
                    self.sheet_id,
                    title_exc,
                )

            escaped_title = sheet_title.replace("'", "''")
            target_range = f"'{escaped_title}'!A:L"

            row = [
                record.created_at,
                record.id,
                record.vendor_name or "",
                record.invoice_number or "",
                record.po_reference or "",
                record.challan_number or "",
                record.invoice_date or "",
                record.verification.stated_subtotal or "",
                record.verification.stated_gst or "",
                record.grand_total,
                record.payable_total or record.grand_total,
                "MANUAL" if record.manual_approval else "AUTO",
            ]

            spreadsheets.values().append(
                spreadsheetId=self.sheet_id,
                range=target_range,
                valueInputOption="USER_ENTERED",
                insertDataOption="INSERT_ROWS",
                body={"values": [row]},
            ).execute()

            return (SheetSyncStatus.SYNCED, None)
        except Exception as exc:
            logger.warning(
                "Failed to append approved bill %s to Google Sheet %s: %s",
                record.id,
                self.sheet_id,
                exc,
            )
            return (SheetSyncStatus.FAILED, str(exc))


def generate_approved_csv(records: list[VerificationRecord]) -> str:
    """Generate an RFC-4180 compliant CSV ledger of approved bills."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_HEADERS)

    for record in records:
        sync_status = (
            record.sheet_sync_status.value
            if isinstance(record.sheet_sync_status, SheetSyncStatus)
            else str(record.sheet_sync_status)
        )
        writer.writerow(
            [
                record.id,
                record.created_at,
                record.vendor_name or "",
                record.invoice_number or "",
                record.po_reference or "",
                record.challan_number or "",
                record.invoice_date or "",
                record.verification.stated_subtotal or "",
                record.verification.stated_gst or "",
                record.grand_total,
                record.payable_total or record.grand_total,
                "MANUAL" if record.manual_approval else "AUTO",
                sync_status,
            ]
        )

    return buffer.getvalue()
