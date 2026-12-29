from __future__ import annotations

import copy
import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

from app.schemas import VerificationRecord, VerificationStatus

logger = logging.getLogger(__name__)


def _now_utc_iso() -> str:
    """Return a fixed-width UTC ISO-8601 timestamp for consistent sorting."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _is_already_exists_error(exc: Exception) -> bool:
    """Detect Firestore AlreadyExists exceptions across real SDK and mock clients."""
    if exc.__class__.__name__ == "AlreadyExists":
        return True
    try:
        from google.api_core.exceptions import AlreadyExists

        return isinstance(exc, AlreadyExists)
    except Exception:
        return False


def _apply_where(query: Any, field: str, op: str, value: Any) -> Any:
    """Apply a Firestore where filter using FieldFilter when available, with mock fallback."""
    field_filter_cls: Any = None
    try:
        from google.cloud.firestore_v1.base_query import FieldFilter

        field_filter_cls = FieldFilter
    except Exception:
        field_filter_cls = None

    if field_filter_cls is not None:
        try:
            return query.where(filter=field_filter_cls(field, op, value))
        except TypeError:
            pass
    return query.where(field, op, value)


class FirestoreService:
    """Persistence service for BillGuard AI verification audit records."""

    def __init__(
        self,
        project_id: str | None = None,
        collection_name: str | None = None,
        client: Any | None = None,
        use_in_memory: bool | None = None,
    ) -> None:
        self.project_id = project_id or os.getenv(
            "GCP_PROJECT_ID", "gemini-sprints26hyd-1245"
        )
        self.collection_name = collection_name or os.getenv(
            "FIRESTORE_COLLECTION", "verifications"
        )

        if use_in_memory is not None:
            self._use_in_memory = use_in_memory
        elif client is not None:
            self._use_in_memory = False
        else:
            self._use_in_memory = (
                os.getenv("USE_IN_MEMORY_STORE", "false").strip().lower() == "true"
            )

        self._client: Any | None = None if self._use_in_memory else client
        self._memory_store: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    def _get_client(self) -> Any:
        if self._client is None:
            from google.cloud import firestore

            self._client = firestore.Client(project=self.project_id)
        return self._client

    def _collection(self) -> Any:
        return self._get_client().collection(self.collection_name)

    @staticmethod
    def _build_duplicate_audit_record(
        record: VerificationRecord,
    ) -> VerificationRecord:
        dup_id = f"{record.composite_key}_dup_{uuid.uuid4().hex[:8]}"
        inv_label = record.invoice_number or record.invoice_number_norm
        summary_msg = f"DUPLICATE: {inv_label} already seen"
        now_iso = _now_utc_iso()

        updated_verification = record.verification.model_copy(
            update={
                "status": VerificationStatus.FLAGGED,
                "badge_label": "DUPLICATE",
                "is_duplicate": True,
                "summary_message": summary_msg,
            }
        )
        return record.model_copy(
            update={
                "id": dup_id,
                "is_duplicate": True,
                "duplicate_of_id": record.composite_key,
                "status": VerificationStatus.FLAGGED,
                "badge_label": "DUPLICATE",
                "summary_message": summary_msg,
                "verification": updated_verification,
                "updated_at": now_iso,
            }
        )

    def find_existing_duplicate(
        self,
        composite_key: str,
        vendor_slug: str,
        invoice_number_norm: str,
    ) -> VerificationRecord | None:
        """
        Check whether an invoice has already been seen.
        1. Primary O(1) lookup by composite_key document ID.
        2. Secondary query on (vendor_slug, invoice_number_norm) excluding is_duplicate records
           to catch resubmissions with tampered totals.
        """
        if self._use_in_memory:
            with self._lock:
                primary = self._memory_store.get(composite_key)
                if primary is not None:
                    return VerificationRecord.model_validate(copy.deepcopy(primary))

                matches = [
                    doc
                    for doc in self._memory_store.values()
                    if doc.get("vendor_slug") == vendor_slug
                    and doc.get("invoice_number_norm") == invoice_number_norm
                    and not doc.get("is_duplicate", False)
                ]
                if not matches:
                    return None
                matches.sort(key=lambda d: str(d.get("created_at", "")))
                return VerificationRecord.model_validate(copy.deepcopy(matches[0]))

        collection = self._collection()

        # 1. Primary O(1) lookup by document ID
        doc_snap = collection.document(composite_key).get()
        if getattr(doc_snap, "exists", False):
            data = doc_snap.to_dict()
            if data:
                return VerificationRecord.model_validate(data)

        # 2. Secondary lookup on (vendor_slug, invoice_number_norm), skipping duplicate audit entries
        query = _apply_where(collection, "vendor_slug", "==", vendor_slug)
        query = _apply_where(query, "invoice_number_norm", "==", invoice_number_norm)

        candidates: list[dict[str, Any]] = []
        for snap in query.stream():
            data = snap.to_dict()
            if data and not data.get("is_duplicate", False):
                candidates.append(data)

        if not candidates:
            return None
        candidates.sort(key=lambda d: str(d.get("created_at", "")))
        return VerificationRecord.model_validate(candidates[0])

    def save_verification(self, record: VerificationRecord) -> VerificationRecord:
        """
        Persist a VerificationRecord.
        Primary records use atomic create so an existing original record is NEVER overwritten
        on concurrent collision; colliding writes are automatically saved as `_dup_` audit records.
        """
        data = record.model_dump(mode="json")

        if self._use_in_memory:
            with self._lock:
                if not record.is_duplicate:
                    if record.id in self._memory_store:
                        dup_record = self._build_duplicate_audit_record(record)
                        self._memory_store[dup_record.id] = copy.deepcopy(
                            dup_record.model_dump(mode="json")
                        )
                        return dup_record
                    self._memory_store[record.id] = copy.deepcopy(data)
                    return record

                self._memory_store[record.id] = copy.deepcopy(data)
                return record

        collection = self._collection()
        doc_ref = collection.document(record.id)

        if not record.is_duplicate:
            try:
                doc_ref.create(data)
                return record
            except Exception as exc:
                if not _is_already_exists_error(exc):
                    raise
                logger.info(
                    "Concurrent duplicate collision on document %s; saving duplicate audit record.",
                    record.id,
                )
                dup_record = self._build_duplicate_audit_record(record)
                dup_data = dup_record.model_dump(mode="json")
                collection.document(dup_record.id).create(dup_data)
                return dup_record

        # Already marked is_duplicate=True (with _dup_ ID)
        try:
            doc_ref.create(data)
        except Exception as exc:
            if _is_already_exists_error(exc):
                doc_ref.set(data)
            else:
                raise
        return record

    def get_verification(self, verification_id: str) -> VerificationRecord | None:
        """Fetch a single verification record by its Firestore document ID."""
        if self._use_in_memory:
            with self._lock:
                data = self._memory_store.get(verification_id)
                if data is None:
                    return None
                return VerificationRecord.model_validate(copy.deepcopy(data))

        snap = self._collection().document(verification_id).get()
        if not getattr(snap, "exists", False):
            return None
        data = snap.to_dict()
        if not data:
            return None
        return VerificationRecord.model_validate(data)

    def list_verifications(
        self,
        limit: int = 50,
        status: VerificationStatus | None = None,
    ) -> list[VerificationRecord]:
        """List verification records ordered newest-first by created_at descending."""
        if limit <= 0:
            return []

        status_value = (
            status.value
            if isinstance(status, VerificationStatus)
            else (str(status) if status is not None else None)
        )

        if self._use_in_memory:
            with self._lock:
                docs = list(self._memory_store.values())
                if status_value is not None:
                    docs = [d for d in docs if d.get("status") == status_value]
                docs.sort(key=lambda d: str(d.get("created_at", "")), reverse=True)
                return [
                    VerificationRecord.model_validate(copy.deepcopy(d))
                    for d in docs[:limit]
                ]

        collection = self._collection()
        records: list[VerificationRecord] = []

        if status_value is not None:
            # Avoid requiring a custom composite Firestore index on (status, created_at)
            query = _apply_where(collection, "status", "==", status_value)
            for snap in query.stream():
                data = snap.to_dict()
                if data:
                    records.append(VerificationRecord.model_validate(data))
            records.sort(key=lambda r: r.created_at, reverse=True)
            return records[:limit]

        query = collection
        try:
            direction: Any = "DESCENDING"
            try:
                from google.cloud.firestore import Query

                direction = Query.DESCENDING
            except Exception:
                direction = "DESCENDING"
            query = query.order_by("created_at", direction=direction).limit(limit)
        except Exception:
            query = collection

        for snap in query.stream():
            data = snap.to_dict()
            if data:
                records.append(VerificationRecord.model_validate(data))

        records.sort(key=lambda r: r.created_at, reverse=True)
        return records[:limit]

    def list_approved_for_export(self) -> list[VerificationRecord]:
        """Return all APPROVED verification records ordered by created_at ascending."""
        approved_value = VerificationStatus.APPROVED.value

        if self._use_in_memory:
            with self._lock:
                docs = [
                    d
                    for d in self._memory_store.values()
                    if d.get("status") == approved_value
                ]
                docs.sort(key=lambda d: str(d.get("created_at", "")))
                return [
                    VerificationRecord.model_validate(copy.deepcopy(d)) for d in docs
                ]

        query = _apply_where(self._collection(), "status", "==", approved_value)
        records: list[VerificationRecord] = []
        for snap in query.stream():
            data = snap.to_dict()
            if data:
                records.append(VerificationRecord.model_validate(data))
        records.sort(key=lambda r: r.created_at)
        return records

    def update_verification(self, record: VerificationRecord) -> VerificationRecord:
        """Update an existing verification record and refresh updated_at."""
        updated = record.model_copy(update={"updated_at": _now_utc_iso()})
        data = updated.model_dump(mode="json")

        if self._use_in_memory:
            with self._lock:
                self._memory_store[updated.id] = copy.deepcopy(data)
                return updated

        self._collection().document(updated.id).set(data)
        return updated

    def count_verifications(self) -> int:
        """Return exact count of all documents currently in the verifications collection."""
        if self._use_in_memory:
            with self._lock:
                return len(self._memory_store)

        collection = self._collection()
        seen_ids: set[str] = set()
        if hasattr(collection, "list_documents"):
            try:
                for doc_ref in collection.list_documents():
                    seen_ids.add(doc_ref.id)
            except Exception:
                pass
        for snap in collection.stream():
            seen_ids.add(snap.id)
        return len(seen_ids)

    def reset_demo_records(self) -> list[str]:
        """Delete every document in the verifications collection (all statuses & ID prefixes) and return sorted IDs."""
        if self._use_in_memory:
            with self._lock:
                to_delete = list(self._memory_store.keys())
                self._memory_store.clear()
                return sorted(to_delete)

        collection = self._collection()
        refs_by_id: dict[str, Any] = {}

        if hasattr(collection, "list_documents"):
            try:
                for doc_ref in collection.list_documents():
                    refs_by_id[doc_ref.id] = doc_ref
            except Exception as exc:
                logger.warning("list_documents fallback to stream during reset: %s", exc)

        for snap in collection.stream():
            doc_id = snap.id
            if doc_id not in refs_by_id:
                ref = getattr(snap, "reference", None)
                refs_by_id[doc_id] = ref if ref is not None else collection.document(doc_id)

        deleted_ids: list[str] = []
        for doc_id, ref in refs_by_id.items():
            if ref is not None and hasattr(ref, "delete"):
                ref.delete()
            else:
                collection.document(doc_id).delete()
            deleted_ids.append(doc_id)
        return sorted(deleted_ids)
