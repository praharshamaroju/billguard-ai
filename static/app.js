"use strict";

(() => {
  const MAX_FILE_BYTES = 8 * 1024 * 1024;
  const VENDOR_CONTACTS_STORAGE_KEY = "billguard_vendor_contacts_v1";
  const ALLOWED_TYPES = new Set([
    "image/png",
    "image/jpeg",
    "image/jpg",
    "image/webp",
    "application/pdf",
  ]);

  const state = {
    files: {
      invoice: null,
      po: null,
      dn: null,
    },
    objectUrls: {
      invoice: null,
      po: null,
      dn: null,
    },
    recordPreviews: new Map(),
    allRecords: [],
    filteredRecords: [],
    activeRecord: null,
    activeJsonTab: "invoice",
    auditFilter: "",
    auditSearch: "",
    isVerifying: false,
    progressTimerId: null,
    progressStartMs: 0,
  };

  // Topbar & KPI Ledger Strip
  const healthPill = document.getElementById("healthPill");
  const healthText = document.getElementById("healthText");
  const footerProject = document.getElementById("footerProject");
  const resetDemoBtn = document.getElementById("resetDemoBtn");

  const cfoCashProtected = document.getElementById("cfoCashProtected");
  const cfoProtectedSub = document.getElementById("cfoProtectedSub");
  const cfoApprovedPayable = document.getElementById("cfoApprovedPayable");
  const cfoApprovedSub = document.getElementById("cfoApprovedSub");
  const cfoTotalAudited = document.getElementById("cfoTotalAudited");
  const cfoAuditedSub = document.getElementById("cfoAuditedSub");
  const cfoQueueCard = document.getElementById("cfoQueueCard");
  const cfoActionQueue = document.getElementById("cfoActionQueue");
  const cfoQueueSub = document.getElementById("cfoQueueSub");

  // Upload & Progress Stepper
  const clearFilesBtn = document.getElementById("clearFilesBtn");
  const verifyForm = document.getElementById("verifyForm");
  const verifyBtn = document.getElementById("verifyBtn");
  const verifySpinner = document.getElementById("verifySpinner");
  const verifyBtnText = document.getElementById("verifyBtnText");
  const uploadError = document.getElementById("uploadError");
  const verifyProgressPanel = document.getElementById("verifyProgressPanel");
  const progressHeadline = document.getElementById("progressHeadline");
  const progressElapsed = document.getElementById("progressElapsed");
  const progressSubNote = document.getElementById("progressSubNote");

  // Result Card & Printable Voucher
  const resultSection = document.getElementById("resultSection");
  const printTimestamp = document.getElementById("printTimestamp");
  const printCompositeKey = document.getElementById("printCompositeKey");
  const printVoucherBtn = document.getElementById("printVoucherBtn");
  const resultBanner = document.getElementById("resultBanner");
  const statusBadge = document.getElementById("statusBadge");
  const matchingModePill = document.getElementById("matchingModePill");
  const sheetsSyncBadge = document.getElementById("sheetsSyncBadge");
  const resultReasonTags = document.getElementById("resultReasonTags");
  const resultHeading = document.getElementById("resultHeading");
  const resultCompositeKey = document.getElementById("resultCompositeKey");
  const resultRecordId = document.getElementById("resultRecordId");
  const docMetaStrip = document.getElementById("docMetaStrip");
  const manualApprovalBanner = document.getElementById("manualApprovalBanner");
  const duplicateBanner = document.getElementById("duplicateBanner");

  const kpiBilled = document.getElementById("kpiBilled");
  const kpiPayable = document.getElementById("kpiPayable");
  const kpiOverbilled = document.getElementById("kpiOverbilled");
  const kpiOverbilledCard = document.getElementById("kpiOverbilledCard");

  // Short-Pay / Credit Note Box
  const shortPayBox = document.getElementById("shortPayBox");
  const spPayableNow = document.getElementById("spPayableNow");
  const spHoldDelta = document.getElementById("spHoldDelta");
  const copyManagerNoteBtn = document.getElementById("copyManagerNoteBtn");

  const taxBreakdownStrip = document.getElementById("taxBreakdownStrip");
  const auditChecklistGrid = document.getElementById("auditChecklistGrid");
  const docEvidenceGrid = document.getElementById("docEvidenceGrid");
  const rawJsonPre = document.getElementById("rawJsonPre");
  const copyJsonBtn = document.getElementById("copyJsonBtn");

  const lineComparisonBlock = document.getElementById("lineComparisonBlock");
  const lineComparisonBody = document.getElementById("lineComparisonBody");
  const findingsBlock = document.getElementById("findingsBlock");
  const findingsCount = document.getElementById("findingsCount");
  const findingsList = document.getElementById("findingsList");

  // Multi-Channel Dispute Hub + Saved Contacts
  const disputePanel = document.getElementById("disputePanel");
  const disputeVendor = document.getElementById("disputeVendor");
  const disputeSourceTag = document.getElementById("disputeSourceTag");
  const contactSavedHint = document.getElementById("contactSavedHint");
  const disputeRecipientEmail = document.getElementById("disputeRecipientEmail");
  const disputeVendorPhone = document.getElementById("disputeVendorPhone");
  const disputeSubject = document.getElementById("disputeSubject");
  const disputeBody = document.getElementById("disputeBody");
  const copyDraftBtn = document.getElementById("copyDraftBtn");
  const copyWhatsappBtn = document.getElementById("copyWhatsappBtn");
  const gmailDraftLink = document.getElementById("gmailDraftLink");
  const whatsappDraftLink = document.getElementById("whatsappDraftLink");
  const mailtoDraftLink = document.getElementById("mailtoDraftLink");
  const whatsappPreviewPre = document.getElementById("whatsappPreviewPre");

  // Manual Approve & Duplicate Guardrail
  const manualApprovePanel = document.getElementById("manualApprovePanel");
  const duplicateApproveWarning = document.getElementById("duplicateApproveWarning");
  const duplicateGuardText = document.getElementById("duplicateGuardText");
  const confirmDuplicateOverride = document.getElementById("confirmDuplicateOverride");
  const manualApproveForm = document.getElementById("manualApproveForm");
  const approverName = document.getElementById("approverName");
  const overridePayable = document.getElementById("overridePayable");
  const approvalNote = document.getElementById("approvalNote");
  const correctedVendor = document.getElementById("correctedVendor");
  const correctedInvoiceNo = document.getElementById("correctedInvoiceNo");
  const correctedGrandTotal = document.getElementById("correctedGrandTotal");
  const correctionDetails = document.getElementById("correctionDetails");
  const approveError = document.getElementById("approveError");
  const confirmApproveBtn = document.getElementById("confirmApproveBtn");
  const approveSpinner = document.getElementById("approveSpinner");

  // Audit Log & Vendor Risk Rollup
  const auditSection = document.getElementById("auditSection");
  const auditCountPill = document.getElementById("auditCountPill");
  const auditSearchInput = document.getElementById("auditSearchInput");
  const exportFilteredCsvBtn = document.getElementById("exportFilteredCsvBtn");
  const refreshAuditBtn = document.getElementById("refreshAuditBtn");
  const auditTableBody = document.getElementById("auditTableBody");

  const vendorRollupCount = document.getElementById("vendorRollupCount");
  const vendorRollupBody = document.getElementById("vendorRollupBody");

  const toastContainer = document.getElementById("toastContainer");

  // Modals
  const lightboxModal = document.getElementById("lightboxModal");
  const lightboxTitle = document.getElementById("lightboxTitle");
  const lightboxImg = document.getElementById("lightboxImg");
  const closeLightboxBtn = document.getElementById("closeLightboxBtn");

  const resetModal = document.getElementById("resetModal");
  const closeResetModalBtn = document.getElementById("closeResetModalBtn");
  const cancelResetBtn = document.getElementById("cancelResetBtn");
  const confirmResetBtn = document.getElementById("confirmResetBtn");
  const resetSpinner = document.getElementById("resetSpinner");

  const slotInputs = {
    invoice: document.getElementById("invoiceInput"),
    po: document.getElementById("poInput"),
    dn: document.getElementById("dnInput"),
  };

  // --- Utilities ---
  function showToast(message, type = "info") {
    const el = document.createElement("div");
    el.className = `toast toast-${type}`;
    el.textContent = message;
    toastContainer.appendChild(el);
    window.setTimeout(() => {
      el.remove();
    }, 3800);
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function parseNumeric(val) {
    const n = Number(val);
    return Number.isFinite(n) ? n : 0;
  }

  function formatInrAmount(amountStr) {
    if (amountStr === null || amountStr === undefined || amountStr === "") {
      return "—";
    }
    const num = Number(amountStr);
    if (!Number.isFinite(num)) {
      return `Rs ${amountStr}`;
    }
    return `Rs ${num.toLocaleString("en-IN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}`;
  }

  function formatInrCompact(amountNum) {
    if (!Number.isFinite(amountNum)) return "Rs 0";
    const isWhole = Math.abs(amountNum - Math.round(amountNum)) < 0.005;
    return `Rs ${amountNum.toLocaleString("en-IN", {
      minimumFractionDigits: isWhole ? 0 : 2,
      maximumFractionDigits: 2,
    })}`;
  }

  function formatTimestamp(isoStr) {
    if (!isoStr) return "—";
    const dt = new Date(isoStr);
    if (Number.isNaN(dt.getTime())) return isoStr;
    return dt.toLocaleString("en-IN", {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  // --- Feature: Match Scope Derivation from Extractions ---
  function getMatchScopeLabel(record) {
    const hasPo = Boolean(record?.po_extraction);
    const hasDn = Boolean(record?.delivery_note_extraction);
    if (hasPo && hasDn) return "3-Way Match";
    if (hasPo) return "2-Way (INV+PO)";
    if (hasDn) return "2-Way (INV+DN)";
    const fallback = {
      THREE_WAY: "3-Way Match",
      TWO_WAY_PO: "2-Way (INV+PO)",
      TWO_WAY_DN: "2-Way (INV+DN)",
      INVOICE_ONLY: "Invoice Only",
    };
    return fallback[record?.matching_mode] || "Invoice Only";
  }

  // --- Feature: Blunt 2-3 Word Reason Tags ---
  function extractReasonTags(record) {
    const tags = [];
    const seen = new Set();
    const add = (label, tone) => {
      if (!seen.has(label)) {
        seen.add(label);
        tags.push({ label, tone });
      }
    };

    if (record.is_duplicate || record.badge_label === "DUPLICATE") {
      add("Duplicate #", "danger");
    }

    const discrepancies = record.verification?.discrepancies || [];
    discrepancies.forEach((d) => {
      switch (d.code) {
        case "DUPLICATE_INVOICE":
          add("Duplicate #", "danger");
          break;
        case "QUANTITY_SHORT_DELIVERED":
          add("Qty Short", "danger");
          break;
        case "QUANTITY_EXCEEDS_PO":
          add("Qty > PO", "danger");
          break;
        case "UNIT_PRICE_EXCEEDS_PO":
          add("Price Variance", "danger");
          break;
        case "GST_MISMATCH":
        case "TAX_SPLIT_MISMATCH":
          add("GST Mismatch", "danger");
          break;
        case "LINE_AMOUNT_MISMATCH":
        case "SUBTOTAL_MISMATCH":
        case "GRAND_TOTAL_MISMATCH":
          add("Math Error", "danger");
          break;
        case "PO_REFERENCE_MISMATCH":
          add("PO Mismatch", "danger");
          break;
        case "VENDOR_MISMATCH":
          add("Vendor Mismatch", "danger");
          break;
        case "UNMATCHED_LINE_ITEM":
          add("Item Unmatched", "danger");
          break;
        case "LOW_LEGIBILITY":
        case "MISSING_REQUIRED_FIELDS":
        case "UNPARSEABLE_DECIMAL":
          add("Low Legibility", "warn");
          break;
        default:
          break;
      }
    });

    if (record.status === "NEEDS_REVIEW" && tags.length === 0) {
      add("Low Legibility", "warn");
    }

    if (record.status === "APPROVED") {
      if (record.manual_approval) {
        add("Manual Approval", "ok");
      } else if (tags.length === 0) {
        add("Clean Match", "ok");
      }
    }

    return tags;
  }

  function renderReasonTagsHtml(tags) {
    return tags
      .map(
        (t) => `<span class="reason-tag reason-tag-${escapeHtml(t.tone)}">${escapeHtml(t.label)}</span>`
      )
      .join("");
  }

  // --- Feature: Saved Vendor Contacts (localStorage) ---
  function normalizeVendorKey(recordOrName) {
    if (!recordOrName) return "";
    if (typeof recordOrName === "object") {
      if (recordOrName.vendor_slug) return recordOrName.vendor_slug.toLowerCase();
      recordOrName = recordOrName.vendor_name || "";
    }
    return String(recordOrName)
      .trim()
      .toLowerCase()
      .replace(/^(m\/s\.?|messrs\.?)\s+/i, "")
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "");
  }

  function loadAllVendorContacts() {
    try {
      const raw = window.localStorage.getItem(VENDOR_CONTACTS_STORAGE_KEY);
      if (!raw) return {};
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === "object" ? parsed : {};
    } catch {
      return {};
    }
  }

  function getSavedVendorContact(vendorKey) {
    if (!vendorKey) return { email: "", phone: "" };
    const all = loadAllVendorContacts();
    const entry = all[vendorKey];
    return {
      email: typeof entry?.email === "string" ? entry.email : "",
      phone: typeof entry?.phone === "string" ? entry.phone : "",
    };
  }

  function saveVendorContact(vendorKey, email, phone) {
    if (!vendorKey) return;
    try {
      const all = loadAllVendorContacts();
      const cleanEmail = (email || "").trim();
      const cleanPhone = (phone || "").trim();
      if (!cleanEmail && !cleanPhone) {
        delete all[vendorKey];
      } else {
        all[vendorKey] = { email: cleanEmail, phone: cleanPhone };
      }
      window.localStorage.setItem(VENDOR_CONTACTS_STORAGE_KEY, JSON.stringify(all));
      contactSavedHint.classList.toggle("hidden", !cleanEmail && !cleanPhone);
    } catch {
      // Ignore storage quota / private mode failures
    }
  }

  // --- Upload Error & Dropzones ---
  function setUploadError(msg, retryable = false) {
    if (!msg) {
      uploadError.classList.add("hidden");
      uploadError.innerHTML = "";
      return;
    }
    const retryBtnHtml = retryable
      ? `<button type="button" class="btn btn-secondary btn-xs" id="retryVerifyBtn">Retry</button>`
      : "";
    uploadError.innerHTML = `<span>${escapeHtml(msg)}</span>${retryBtnHtml}`;
    uploadError.classList.remove("hidden");
    const retryBtn = document.getElementById("retryVerifyBtn");
    if (retryBtn) {
      retryBtn.addEventListener("click", () => {
        if (state.files.invoice && !state.isVerifying) {
          verifyForm.requestSubmit();
        }
      });
    }
  }

  function updateVerifyButtonState() {
    verifyBtn.disabled = state.isVerifying || !state.files.invoice;
  }

  function openLightbox(title, imgUrl) {
    if (!imgUrl) return;
    lightboxTitle.textContent = title || "Document Preview";
    lightboxImg.src = imgUrl;
    lightboxModal.classList.remove("hidden");
  }

  function closeLightbox() {
    lightboxModal.classList.add("hidden");
    lightboxImg.removeAttribute("src");
  }

  function setSlotFile(slot, file) {
    setUploadError("");
    const dropzone = document.querySelector(`.dropzone[data-slot="${slot}"]`);
    const emptyEl = dropzone.querySelector(".dropzone-empty");
    const selectedEl = dropzone.querySelector(".dropzone-selected");
    const thumbEl = dropzone.querySelector(".file-thumb");
    const nameEl = dropzone.querySelector(".file-name");
    const sizeEl = dropzone.querySelector(".file-size");

    if (state.objectUrls[slot]) {
      URL.revokeObjectURL(state.objectUrls[slot]);
      state.objectUrls[slot] = null;
    }

    if (!file) {
      state.files[slot] = null;
      slotInputs[slot].value = "";
      dropzone.classList.remove("has-file");
      emptyEl.classList.remove("hidden");
      selectedEl.classList.add("hidden");
      thumbEl.classList.add("hidden");
      thumbEl.removeAttribute("src");
      updateVerifyButtonState();
      return;
    }

    const mime = (file.type || "").toLowerCase();
    if (mime && !ALLOWED_TYPES.has(mime)) {
      setUploadError(
        `Unsupported file format for "${file.name}" (${mime}). Upload PNG, JPEG, WEBP, or PDF.`
      );
      slotInputs[slot].value = "";
      return;
    }
    if (file.size === 0) {
      setUploadError(`File "${file.name}" is empty.`);
      slotInputs[slot].value = "";
      return;
    }
    if (file.size > MAX_FILE_BYTES) {
      setUploadError(
        `File "${file.name}" (${formatBytes(file.size)}) exceeds the 8 MB limit.`
      );
      slotInputs[slot].value = "";
      return;
    }

    state.files[slot] = file;
    dropzone.classList.add("has-file");
    emptyEl.classList.add("hidden");
    selectedEl.classList.remove("hidden");
    nameEl.textContent = file.name;
    sizeEl.textContent = formatBytes(file.size);

    if (mime.startsWith("image/")) {
      const url = URL.createObjectURL(file);
      state.objectUrls[slot] = url;
      thumbEl.src = url;
      thumbEl.classList.remove("hidden");
    } else {
      thumbEl.classList.add("hidden");
      thumbEl.removeAttribute("src");
    }

    updateVerifyButtonState();
  }

  function setupDropzones() {
    document.querySelectorAll(".dropzone").forEach((zone) => {
      const slot = zone.dataset.slot;
      const input = slotInputs[slot];

      zone.addEventListener("click", (evt) => {
        if (evt.target.closest(".btn-remove-file")) return;
        const thumb = evt.target.closest(".file-thumb");
        if (thumb && state.objectUrls[slot]) {
          evt.stopPropagation();
          const slotNames = { invoice: "Tax Invoice", po: "Purchase Order", dn: "Delivery Note" };
          openLightbox(`${slotNames[slot]} — ${state.files[slot]?.name || ""}`, state.objectUrls[slot]);
          return;
        }
        input.click();
      });

      zone.addEventListener("keydown", (evt) => {
        if (evt.key === "Enter" || evt.key === " ") {
          evt.preventDefault();
          input.click();
        }
      });

      input.addEventListener("change", () => {
        if (input.files && input.files.length > 0) {
          setSlotFile(slot, input.files[0]);
        }
      });

      zone.addEventListener("dragover", (evt) => {
        evt.preventDefault();
        zone.classList.add("drag-over");
      });

      zone.addEventListener("dragleave", () => {
        zone.classList.remove("drag-over");
      });

      zone.addEventListener("drop", (evt) => {
        evt.preventDefault();
        zone.classList.remove("drag-over");
        if (evt.dataTransfer?.files?.length) {
          setSlotFile(slot, evt.dataTransfer.files[0]);
        }
      });
    });

    document.querySelectorAll(".btn-remove-file").forEach((btn) => {
      btn.addEventListener("click", (evt) => {
        evt.stopPropagation();
        setSlotFile(btn.dataset.remove, null);
      });
    });

    clearFilesBtn.addEventListener("click", () => {
      setSlotFile("invoice", null);
      setSlotFile("po", null);
      setSlotFile("dn", null);
    });
  }

  // --- 4-Step Staged Loading Stepper ---
  function setProgressStage(activeIndex, allDone = false) {
    document.querySelectorAll(".progress-step").forEach((stepEl) => {
      const idx = Number(stepEl.dataset.step);
      stepEl.classList.remove("step-active", "step-done");
      const dot = stepEl.querySelector(".step-dot");
      if (allDone || idx < activeIndex) {
        stepEl.classList.add("step-done");
        if (dot) dot.textContent = "✓";
      } else if (idx === activeIndex) {
        stepEl.classList.add("step-active");
        if (dot) dot.textContent = String(idx + 1);
      } else {
        if (dot) dot.textContent = String(idx + 1);
      }
    });
  }

  function startVerificationProgress(docCount) {
    stopVerificationProgress(false);
    state.progressStartMs = performance.now();
    verifyProgressPanel.classList.remove("hidden");
    progressSubNote.classList.add("hidden");
    progressSubNote.textContent = "";
    progressHeadline.textContent = `Verifying ${docCount} document${docCount === 1 ? "" : "s"}...`;
    progressElapsed.textContent = "0.0s";
    setProgressStage(0, false);

    state.progressTimerId = window.setInterval(() => {
      const elapsedSec = (performance.now() - state.progressStartMs) / 1000;
      progressElapsed.textContent = `${elapsedSec.toFixed(1)}s`;

      if (elapsedSec < 0.7) {
        setProgressStage(0, false);
      } else if (elapsedSec < 7.5) {
        setProgressStage(1, false);
      } else if (elapsedSec < 14.0) {
        setProgressStage(2, false);
      } else {
        setProgressStage(2, false);
        progressSubNote.textContent =
          "Multimodal extraction is running (with automatic retry on Gemini demand spikes)...";
        progressSubNote.classList.remove("hidden");
      }
    }, 150);
  }

  function stopVerificationProgress(succeeded) {
    if (state.progressTimerId !== null) {
      window.clearInterval(state.progressTimerId);
      state.progressTimerId = null;
    }
    if (succeeded) {
      setProgressStage(4, true);
      const elapsedSec = (performance.now() - state.progressStartMs) / 1000;
      progressElapsed.textContent = `${elapsedSec.toFixed(1)}s`;
      progressHeadline.textContent = "Verification complete — saved to Firestore.";
      window.setTimeout(() => {
        if (!state.isVerifying) {
          verifyProgressPanel.classList.add("hidden");
        }
      }, 1000);
    } else {
      verifyProgressPanel.classList.add("hidden");
    }
  }

  // --- KPI Ledger Strip & Vendor Risk Rollup ---
  function renderKpiLedger(records) {
    let cashProtected = 0;
    let approvedPayable = 0;
    let approvedCount = 0;
    let sheetsSyncedCount = 0;
    let mismatchCount = 0;
    let duplicateCount = 0;
    let needsReviewCount = 0;

    records.forEach((rec) => {
      if (rec.status === "APPROVED") {
        approvedCount += 1;
        approvedPayable += parseNumeric(rec.payable_total ?? rec.grand_total);
        if (rec.sheet_sync_status === "SYNCED") {
          sheetsSyncedCount += 1;
        }
      } else if (rec.status === "FLAGGED") {
        const overbilled = parseNumeric(rec.verification?.total_overbilled);
        if (rec.is_duplicate) {
          duplicateCount += 1;
          cashProtected += overbilled > 0 ? overbilled : parseNumeric(rec.grand_total);
        } else {
          mismatchCount += 1;
          cashProtected += overbilled;
        }
      } else if (rec.status === "NEEDS_REVIEW") {
        needsReviewCount += 1;
      }
    });

    const total = records.length;
    const passRate = total > 0 ? Math.round((approvedCount / total) * 100) : 0;
    const queueCount = mismatchCount + duplicateCount + needsReviewCount;

    cfoCashProtected.textContent = formatInrCompact(cashProtected);
    cfoProtectedSub.textContent = `${mismatchCount} mismatch${mismatchCount === 1 ? "" : "es"} • ${duplicateCount} duplicate${duplicateCount === 1 ? "" : "s"}`;

    cfoApprovedPayable.textContent = formatInrCompact(approvedPayable);
    cfoApprovedSub.textContent = `${approvedCount} bill${approvedCount === 1 ? "" : "s"} • ${sheetsSyncedCount} synced to Sheets`;

    cfoTotalAudited.textContent = String(total);
    cfoAuditedSub.textContent = `${passRate}% clean approval rate`;

    cfoActionQueue.textContent = String(queueCount);
    cfoActionQueue.classList.toggle("text-crimson", queueCount > 0);
    cfoQueueSub.textContent = `${mismatchCount + duplicateCount} flagged • ${needsReviewCount} needs review`;
    cfoQueueCard.dataset.cfoFilter = needsReviewCount > 0 ? "NEEDS_REVIEW" : "FLAGGED";

    // Update filter pill counts for clarity
    const counts = {
      "": total,
      APPROVED: approvedCount,
      FLAGGED: mismatchCount + duplicateCount,
      DUPLICATE: duplicateCount,
      NEEDS_REVIEW: needsReviewCount,
    };
    const labels = {
      "": "All",
      APPROVED: "Approved",
      FLAGGED: "Flagged",
      DUPLICATE: "Duplicate",
      NEEDS_REVIEW: "Needs Review",
    };
    document.querySelectorAll(".filter-pill").forEach((pill) => {
      const key = pill.dataset.filter || "";
      pill.textContent = `${labels[key]} (${counts[key] ?? 0})`;
    });
  }

  function renderVendorRollup(records) {
    const byVendor = new Map();

    records.forEach((rec) => {
      const key = normalizeVendorKey(rec) || "unknown-vendor";
      const displayName = rec.vendor_name || "Unknown Vendor";
      if (!byVendor.has(key)) {
        byVendor.set(key, {
          key,
          name: displayName,
          totalBills: 0,
          approvedSpend: 0,
          overbillingBlocked: 0,
          duplicates: 0,
          mismatches: 0,
        });
      }
      const agg = byVendor.get(key);
      agg.totalBills += 1;
      if (rec.status === "APPROVED") {
        agg.approvedSpend += parseNumeric(rec.payable_total ?? rec.grand_total);
      } else if (rec.status === "FLAGGED") {
        const over = parseNumeric(rec.verification?.total_overbilled);
        if (rec.is_duplicate) {
          agg.duplicates += 1;
          agg.overbillingBlocked += over > 0 ? over : parseNumeric(rec.grand_total);
        } else {
          agg.mismatches += 1;
          agg.overbillingBlocked += over;
        }
      }
    });

    const rows = Array.from(byVendor.values()).sort(
      (a, b) => b.overbillingBlocked - a.overbillingBlocked || b.approvedSpend - a.approvedSpend
    );
    vendorRollupCount.textContent = `${rows.length} vendor${rows.length === 1 ? "" : "s"}`;

    if (rows.length === 0) {
      vendorRollupBody.innerHTML = `<tr><td colspan="6" class="empty-row">No vendor data yet.</td></tr>`;
      return;
    }

    vendorRollupBody.innerHTML = rows
      .map((v) => {
        const issues = v.mismatches + v.duplicates;
        const riskBadge =
          issues >= 2 || v.overbillingBlocked >= 1000
            ? `<span class="reason-tag reason-tag-danger">High Variance</span>`
            : issues === 1
            ? `<span class="reason-tag reason-tag-warn">Watch</span>`
            : `<span class="reason-tag reason-tag-ok">Clean</span>`;

        return `
          <tr data-vendor-name="${escapeHtml(v.name)}">
            <td><strong>${escapeHtml(v.name)}</strong></td>
            <td class="num">${v.totalBills}</td>
            <td class="num">${escapeHtml(formatInrAmount(v.approvedSpend.toFixed(2)))}</td>
            <td class="num ${v.overbillingBlocked > 0 ? "text-crimson" : ""}">${escapeHtml(
          formatInrAmount(v.overbillingBlocked.toFixed(2))
        )}</td>
            <td class="num ${v.duplicates > 0 ? "text-crimson" : ""}">${v.duplicates}</td>
            <td>${riskBadge}</td>
          </tr>
        `;
      })
      .join("");

    vendorRollupBody.querySelectorAll("tr[data-vendor-name]").forEach((tr) => {
      tr.addEventListener("click", () => {
        auditSearchInput.value = tr.dataset.vendorName || "";
        state.auditSearch = auditSearchInput.value.trim().toLowerCase();
        applyAuditFilter("", true);
      });
    });
  }

  // --- Explainability & Zero-Trust Proof Panel ---
  function renderExplainabilityPanel(record) {
    const verification = record.verification || {};
    const discrepancies = verification.discrepancies || [];
    const discByCode = new Map(discrepancies.map((d) => [d.code, d]));

    const invDoc = record.invoice_extraction || null;
    const poDoc = record.po_extraction || null;
    const dnDoc = record.delivery_note_extraction || null;

    const confScores = [invDoc, poDoc, dnDoc]
      .filter((d) => d && typeof d.legibility_confidence === "number")
      .map((d) => d.legibility_confidence);
    const minConf = confScores.length ? Math.min(...confScores) : 1.0;
    const hasLegibilityIssue =
      record.status === "NEEDS_REVIEW" ||
      discByCode.has("LOW_LEGIBILITY") ||
      discByCode.has("MISSING_REQUIRED_FIELDS");
    const sigText = dnDoc?.received_by_signature ? ` • Signed: ${dnDoc.received_by_signature}` : "";

    const mathIssue =
      discByCode.get("LINE_AMOUNT_MISMATCH") ||
      discByCode.get("SUBTOTAL_MISMATCH") ||
      discByCode.get("GRAND_TOTAL_MISMATCH") ||
      discByCode.get("UNPARSEABLE_DECIMAL");

    const gstIssue = discByCode.get("GST_MISMATCH") || discByCode.get("TAX_SPLIT_MISMATCH");

    const threeWayIssue =
      discByCode.get("QUANTITY_SHORT_DELIVERED") ||
      discByCode.get("QUANTITY_EXCEEDS_PO") ||
      discByCode.get("UNIT_PRICE_EXCEEDS_PO") ||
      discByCode.get("PO_REFERENCE_MISMATCH") ||
      discByCode.get("VENDOR_MISMATCH") ||
      discByCode.get("UNMATCHED_LINE_ITEM");

    const isInvoiceOnly = !poDoc && !dnDoc && record.matching_mode === "INVOICE_ONLY";

    const checks = [
      {
        title: "Optical & Signatures",
        state: hasLegibilityIssue ? "REVIEW" : "PASS",
        cls: hasLegibilityIssue ? "check-warn" : "check-pass",
        detail: hasLegibilityIssue
          ? `Min OCR ${Math.round(minConf * 100)}% — manual review`
          : `Min OCR ${Math.round(minConf * 100)}%${sigText}`,
      },
      {
        title: "Line & Subtotal",
        state: record.is_duplicate ? "SKIP" : mathIssue ? "FAIL" : hasLegibilityIssue ? "HOLD" : "PASS",
        cls: record.is_duplicate
          ? "check-na"
          : mathIssue
          ? "check-fail"
          : hasLegibilityIssue
          ? "check-warn"
          : "check-pass",
        detail: record.is_duplicate
          ? "Blocked by duplicate guard"
          : mathIssue
          ? mathIssue.message
          : verification.stated_subtotal
          ? `Qty × price = ${formatInrAmount(verification.stated_subtotal)}`
          : "Decimal line math verified",
      },
      {
        title: "GST Tax Math",
        state: record.is_duplicate ? "SKIP" : gstIssue ? "FAIL" : hasLegibilityIssue ? "HOLD" : "PASS",
        cls: record.is_duplicate
          ? "check-na"
          : gstIssue
          ? "check-fail"
          : hasLegibilityIssue
          ? "check-warn"
          : "check-pass",
        detail: record.is_duplicate
          ? "Blocked by duplicate guard"
          : gstIssue
          ? `${gstIssue.actual ?? "?"} vs ${gstIssue.expected ?? "?"} (+${formatInrCompact(parseNumeric(gstIssue.financial_impact))})`
          : verification.gst_rate_percent && verification.stated_gst
          ? `${verification.gst_rate_percent}% GST = ${formatInrAmount(verification.stated_gst)}`
          : "Tax calculation verified",
      },
      {
        title: "PO / Challan Match",
        state: isInvoiceOnly
          ? "N/A"
          : record.is_duplicate
          ? "SKIP"
          : threeWayIssue
          ? "FAIL"
          : hasLegibilityIssue
          ? "HOLD"
          : "PASS",
        cls:
          isInvoiceOnly || record.is_duplicate
            ? "check-na"
            : threeWayIssue
            ? "check-fail"
            : hasLegibilityIssue
            ? "check-warn"
            : "check-pass",
        detail: isInvoiceOnly
          ? "Only invoice provided"
          : record.is_duplicate
          ? "Blocked before payout"
          : threeWayIssue
          ? threeWayIssue.message
          : "PO price & delivered qty aligned",
      },
      {
        title: "Duplicate Guard",
        state: record.is_duplicate ? "BLOCKED" : "PASS",
        cls: record.is_duplicate ? "check-fail" : "check-pass",
        detail: record.is_duplicate
          ? `Matches ${record.duplicate_of_id || "prior record"}`
          : "Unique composite invoice key",
      },
    ];

    auditChecklistGrid.innerHTML = checks
      .map(
        (c) => `
        <div class="check-pill ${c.cls}">
          <div class="check-top">
            <span class="check-title">${escapeHtml(c.title)}</span>
            <span class="check-state">${escapeHtml(c.state)}</span>
          </div>
          <span class="check-detail">${escapeHtml(c.detail)}</span>
        </div>
      `
      )
      .join("");

    // Per-Document Optical Evidence Cards
    const previews = state.recordPreviews.get(record.id) || {};
    const docCards = [
      { key: "invoice", label: "Tax Invoice", doc: invDoc },
      { key: "po", label: "Purchase Order", doc: poDoc },
      { key: "dn", label: "Delivery Note", doc: dnDoc },
    ].filter((entry) => entry.doc !== null);

    docEvidenceGrid.innerHTML = docCards
      .map(({ key, label, doc }) => {
        const pct = Math.round((doc.legibility_confidence ?? 0) * 100);
        const confCls = pct >= 80 && !doc.is_blurry_or_illegible ? "conf-high" : "conf-low";
        const overrideLine = (doc.line_items || []).find((li) => li.has_handwritten_override);
        const previewUrl = previews[key] || null;
        return `
          <div class="evidence-card">
            <div class="evidence-card-top">
              <span class="evidence-role">${escapeHtml(label)}</span>
              <span class="confidence-pill ${confCls}">OCR ${pct}%</span>
            </div>
            <div class="evidence-meta">
              <span>Ref: <strong class="mono">${escapeHtml(doc.document_number || "—")}</strong>${
          doc.document_date ? ` &bull; <span class="mono">${escapeHtml(doc.document_date)}</span>` : ""
        }</span>
              ${
                doc.received_by_signature
                  ? `<span>Signed: <strong>${escapeHtml(doc.received_by_signature)}</strong></span>`
                  : `<span>Lines: <strong class="mono">${(doc.line_items || []).length}</strong></span>`
              }
              ${
                overrideLine
                  ? `<span>Override: <span class="handwritten-badge">${escapeHtml(
                      overrideLine.printed_quantity_if_overridden || "?"
                    )} &rarr; ${escapeHtml(overrideLine.quantity)}</span></span>`
                  : ""
              }
            </div>
            ${
              previewUrl
                ? `<button type="button" class="evidence-thumb-btn" data-record-zoom="${escapeHtml(key)}">Zoom ${escapeHtml(label)}</button>`
                : ""
            }
          </div>
        `;
      })
      .join("");

    docEvidenceGrid.querySelectorAll("[data-record-zoom]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const slotKey = btn.dataset.recordZoom;
        const url = previews[slotKey];
        const titles = { invoice: "Tax Invoice", po: "Purchase Order", dn: "Delivery Note" };
        if (url) {
          openLightbox(`${titles[slotKey]} — ${record.invoice_number || record.id}`, url);
        }
      });
    });

    state.activeJsonTab = "invoice";
    renderJsonTab(record);
  }

  function renderJsonTab(record) {
    if (!record) return;
    const map = {
      invoice: record.invoice_extraction || null,
      po: record.po_extraction || null,
      dn: record.delivery_note_extraction || null,
    };

    document.querySelectorAll(".json-tab").forEach((tab) => {
      const key = tab.dataset.jsonTab;
      tab.disabled = map[key] === null;
      tab.classList.toggle("active", key === state.activeJsonTab);
    });

    const selected = map[state.activeJsonTab] || map.invoice;
    rawJsonPre.textContent = JSON.stringify(selected, null, 2);
  }

  // --- Manager Note & Multi-Channel Dispute Helpers ---
  function buildManagerNote(record) {
    if (!record) return "";
    const verification = record.verification || {};
    const vendor = record.vendor_name || "Vendor";
    const inv = record.invoice_number || "Invoice";
    const refs = [record.po_reference, record.challan_number].filter(Boolean).join(" / ");
    const refPart = refs ? ` (${refs})` : "";
    const billed = formatInrCompact(parseNumeric(verification.billed_total ?? record.grand_total));
    const payable = formatInrCompact(parseNumeric(record.payable_total ?? verification.payable_total));
    const hold = formatInrCompact(parseNumeric(verification.total_overbilled));
    const tagList = extractReasonTags(record)
      .map((t) => t.label)
      .join(", ");

    return `AP Hold — ${vendor} ${inv}${refPart}: Billed ${billed} | Payable Now ${payable} | Hold ${hold} pending credit note. Reasons: ${tagList || "Variance"}.`;
  }

  function buildWhatsappText(record) {
    if (!record) return "";
    const verification = record.verification || {};
    const vendor = record.dispute_draft?.to_vendor || record.vendor_name || "Team";
    const inv = record.invoice_number || "Invoice";
    const po = record.po_reference ? ` | PO: ${record.po_reference}` : "";
    const dc = record.challan_number ? ` | Challan: ${record.challan_number}` : "";
    const billed = formatInrCompact(parseNumeric(verification.billed_total ?? record.grand_total));
    const payable = formatInrCompact(parseNumeric(record.payable_total ?? verification.payable_total));
    const overbilled = formatInrCompact(parseNumeric(verification.total_overbilled));

    if (record.is_duplicate) {
      return [
        `Hello ${vendor},`,
        `Duplicate Invoice Hold:`,
        `• Invoice: ${inv}${po}${dc}`,
        `• Amount: ${billed}`,
        `• Already recorded in AP ledger (Ref: ${record.duplicate_of_id || "prior record"}).`,
        `Please confirm if this was resent in error.`,
      ].join("\n");
    }

    const lines = [
      `Hello ${vendor},`,
      `Payment Hold on Invoice ${inv}${po}${dc}:`,
    ];
    (verification.discrepancies || []).forEach((d) => {
      lines.push(`• ${d.message}`);
    });
    lines.push(`Billed: ${billed} | Verified Payable: ${payable} | Hold: ${overbilled}`);
    lines.push(`Kindly share a revised invoice or credit note for ${overbilled} so we can release ${payable}.`);
    return lines.join("\n");
  }

  function updateDisputeChannelLinks() {
    const toEmail = (disputeRecipientEmail.value || "").trim();
    const subject = disputeSubject.value || "";
    const body = disputeBody.value || "";

    mailtoDraftLink.href = `mailto:${encodeURIComponent(toEmail)}?subject=${encodeURIComponent(
      subject
    )}&body=${encodeURIComponent(body)}`;

    const gmailParams = new URLSearchParams({
      view: "cm",
      fs: "1",
      su: subject,
      body: body,
    });
    if (toEmail) {
      gmailParams.set("to", toEmail);
    }
    gmailDraftLink.href = `https://mail.google.com/mail/?${gmailParams.toString()}`;

    const waText = buildWhatsappText(state.activeRecord);
    whatsappPreviewPre.textContent = waText;
    const rawDigits = (disputeVendorPhone.value || "").replace(/\D+/g, "");
    const waBase = rawDigits ? `https://wa.me/${rawDigits}` : "https://wa.me/";
    whatsappDraftLink.href = `${waBase}?text=${encodeURIComponent(waText)}`;
  }

  function updateManualApproveButtonGuard() {
    const isDup = Boolean(state.activeRecord && state.activeRecord.is_duplicate);
    confirmApproveBtn.disabled = isDup ? !confirmDuplicateOverride.checked : false;
  }

  // --- Health Check ---
  async function loadHealth() {
    try {
      const res = await fetch("/health");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      healthPill.classList.remove("health-loading", "health-error");
      healthPill.classList.add("health-ok");
      const geminiTag = data.gemini_configured ? "Gemini" : "No Gemini Key";
      const sheetsTag = data.sheets_configured ? "Sheets" : "CSV";
      healthText.textContent = `Live • ${geminiTag} • ${sheetsTag}`;
      healthPill.title = `Firestore: ${data.project_id}/${data.firestore_collection}`;
      footerProject.textContent = `${data.project_id} / ${data.firestore_collection}`;
      if (!data.demo_reset_enabled) {
        resetDemoBtn.classList.add("hidden");
      }
    } catch {
      healthPill.classList.remove("health-loading", "health-ok");
      healthPill.classList.add("health-error");
      healthText.textContent = "Backend Offline";
    }
  }

  // --- Render Verification Record ---
  function renderRecord(record, shouldScroll = false) {
    state.activeRecord = record;
    resultSection.classList.remove("hidden");

    const badge = record.badge_label || record.status || "NEEDS_REVIEW";
    const verification = record.verification || {};
    const scopeLabel = getMatchScopeLabel(record);
    const reasonTags = extractReasonTags(record);

    printTimestamp.textContent = new Date().toLocaleString("en-IN");
    printCompositeKey.textContent = record.composite_key || record.id || "—";

    resultBanner.className = `result-banner theme-${badge}`;
    statusBadge.className = `status-badge badge-${badge}`;
    statusBadge.textContent = badge;
    matchingModePill.textContent = scopeLabel;

    const syncStatus = record.sheet_sync_status || "NOT_APPLICABLE";
    sheetsSyncBadge.className = `sync-pill mono sync-${syncStatus}`;
    sheetsSyncBadge.textContent = `Sheets: ${syncStatus === "NOT_APPLICABLE" ? "N/A" : syncStatus}`;
    sheetsSyncBadge.title = record.sheet_sync_error || `Google Sheets: ${syncStatus}`;

    resultReasonTags.innerHTML = renderReasonTagsHtml(reasonTags);

    resultHeading.textContent = record.summary_message || "";
    resultCompositeKey.textContent = record.composite_key || "—";
    resultRecordId.textContent = record.id || "—";

    // Metadata strip
    const gstin = record.invoice_extraction?.vendor_gstin || null;
    const metaItems = [
      ["Vendor", record.vendor_name || "Unknown", false],
      ...(gstin ? [["GSTIN", gstin, true]] : []),
      ["Invoice #", record.invoice_number || "—", true],
      ["PO Ref", record.po_reference || "—", true],
      ["Challan #", record.challan_number || "—", true],
      ["Date", record.invoice_date || "—", true],
      ["Audited", formatTimestamp(record.created_at), false],
    ];
    docMetaStrip.innerHTML = metaItems
      .map(
        ([k, v, isMono]) =>
          `<span>${escapeHtml(k)}: <strong class="${isMono ? "mono" : ""}">${escapeHtml(v)}</strong></span>`
      )
      .join("");

    // Manual approval banner
    if (record.manual_approval) {
      const ma = record.manual_approval;
      manualApprovalBanner.innerHTML = `
        <strong>Manually Approved</strong> by ${escapeHtml(ma.approved_by)} on ${escapeHtml(
        formatTimestamp(ma.approved_at)
      )} for <strong class="mono">${escapeHtml(formatInrAmount(ma.approved_amount))}</strong>
        (was ${escapeHtml(ma.previous_status)}) &mdash; "${escapeHtml(ma.approval_note)}"
      `;
      manualApprovalBanner.classList.remove("hidden");
    } else {
      manualApprovalBanner.classList.add("hidden");
    }

    // Duplicate banner
    if (record.is_duplicate && record.duplicate_of_id) {
      duplicateBanner.innerHTML = `
        <span><strong>Duplicate Blocked:</strong> Matches original record <code class="mono">${escapeHtml(
          record.duplicate_of_id
        )}</code>. Original ledger row untouched.</span>
        <button type="button" class="btn btn-secondary btn-xs no-print" id="viewOriginalBtn">Inspect Original</button>
      `;
      duplicateBanner.classList.remove("hidden");
      const origBtn = document.getElementById("viewOriginalBtn");
      if (origBtn) {
        origBtn.addEventListener("click", () => loadVerificationDetail(record.duplicate_of_id));
      }
    } else {
      duplicateBanner.classList.add("hidden");
    }

    // Financial Reconciliation Strip
    const billedVal = verification.billed_total ?? record.grand_total;
    const payableVal = record.payable_total ?? verification.payable_total ?? "0.00";
    const overbilledVal = verification.total_overbilled ?? "0.00";

    kpiBilled.textContent = formatInrAmount(billedVal);
    kpiPayable.textContent = formatInrAmount(payableVal);
    kpiOverbilled.textContent = formatInrAmount(overbilledVal);

    const overNum = parseNumeric(overbilledVal);
    kpiOverbilledCard.classList.toggle("has-savings", overNum > 0);

    // Feature: Short-Pay / Credit Note Box (FLAGGED non-duplicate bills with variance)
    if (record.status === "FLAGGED" && !record.is_duplicate && overNum > 0) {
      spPayableNow.textContent = formatInrAmount(payableVal);
      spHoldDelta.textContent = formatInrAmount(overbilledVal);
      shortPayBox.classList.remove("hidden");
    } else {
      shortPayBox.classList.add("hidden");
    }

    // Tax breakdown strip
    const taxParts = [];
    if (verification.stated_subtotal) {
      taxParts.push(`<span>Subtotal: <strong class="mono">${escapeHtml(formatInrAmount(verification.stated_subtotal))}</strong></span>`);
    }
    if (verification.expected_subtotal && verification.expected_subtotal !== verification.stated_subtotal) {
      taxParts.push(`<span>Expected Subtotal: <strong class="mono">${escapeHtml(formatInrAmount(verification.expected_subtotal))}</strong></span>`);
    }
    if (verification.gst_rate_percent) {
      taxParts.push(`<span>GST Rate: <strong class="mono">${escapeHtml(verification.gst_rate_percent)}%</strong></span>`);
    }
    const gstMismatch =
      verification.stated_gst &&
      verification.expected_gst_on_invoiced &&
      verification.stated_gst !== verification.expected_gst_on_invoiced;
    if (gstMismatch) {
      const gstDelta = parseNumeric(verification.stated_gst) - parseNumeric(verification.expected_gst_on_invoiced);
      const deltaSign = gstDelta >= 0 ? "+" : "-";
      taxParts.push(
        `<span class="tax-alert-pill mono">GST Variance: Billed ${escapeHtml(
          formatInrAmount(verification.stated_gst)
        )} vs Expected ${escapeHtml(
          formatInrAmount(verification.expected_gst_on_invoiced)
        )} (${deltaSign}${escapeHtml(formatInrCompact(Math.abs(gstDelta)))})</span>`
      );
    } else if (verification.stated_gst) {
      taxParts.push(`<span>Billed GST: <strong class="mono">${escapeHtml(formatInrAmount(verification.stated_gst))}</strong></span>`);
    }
    if (verification.payable_gst) {
      taxParts.push(`<span>Payable GST: <strong class="mono">${escapeHtml(formatInrAmount(verification.payable_gst))}</strong></span>`);
    }
    if (taxParts.length > 0) {
      taxBreakdownStrip.innerHTML = taxParts.join("");
      taxBreakdownStrip.classList.remove("hidden");
    } else {
      taxBreakdownStrip.classList.add("hidden");
    }

    renderExplainabilityPanel(record);

    // Line-Level 3-Way Table
    const lines = verification.line_comparisons || [];
    if (lines.length > 0) {
      lineComparisonBody.innerHTML = lines
        .map((line) => {
          let deliveredCell = escapeHtml(line.delivered_qty ?? "—");
          if (line.has_handwritten_override) {
            const struck = line.printed_delivered_qty_if_overridden
              ? `<span class="struck-qty">${escapeHtml(line.printed_delivered_qty_if_overridden)}</span>&rarr; `
              : "";
            deliveredCell = `${struck}<strong>${escapeHtml(line.delivered_qty ?? "")}</strong><span class="handwritten-badge">Handwritten</span>`;
          }

          const priceCell =
            line.po_unit_price && line.po_unit_price !== line.invoiced_unit_price
              ? `<span class="struck-qty">${escapeHtml(line.po_unit_price)}</span> <strong>${escapeHtml(line.invoiced_unit_price)}</strong>`
              : escapeHtml(line.invoiced_unit_price);

          const notesHtml =
            line.notes && line.notes.length
              ? `<div class="line-notes">${line.notes.map(escapeHtml).join(" &bull; ")}</div>`
              : "";

          return `
            <tr class="${line.has_mismatch ? "row-mismatch" : ""}">
              <td class="mono">${escapeHtml(line.line_index + 1)}</td>
              <td>
                <strong>${escapeHtml(line.item_description)}</strong>
                ${notesHtml}
              </td>
              <td class="num">${escapeHtml(line.po_qty ?? "—")}</td>
              <td class="num">${deliveredCell}</td>
              <td class="num">${escapeHtml(line.invoiced_qty)}</td>
              <td class="num">${priceCell}</td>
              <td class="num">${escapeHtml(formatInrAmount(line.stated_line_amount))}</td>
              <td class="num"><strong>${escapeHtml(formatInrAmount(line.payable_line_amount))}</strong></td>
              <td class="num ${parseNumeric(line.line_overbilled_with_gst) > 0 ? "text-crimson" : ""}">${escapeHtml(formatInrAmount(line.line_overbilled_with_gst))}</td>
            </tr>
          `;
        })
        .join("");
      lineComparisonBlock.classList.remove("hidden");
    } else {
      lineComparisonBlock.classList.add("hidden");
    }

    // Audit Findings
    const discrepancies = verification.discrepancies || [];
    const reviewReasons = verification.review_reasons || [];
    const totalFindings = discrepancies.length + reviewReasons.length;
    if (totalFindings > 0) {
      findingsCount.textContent = String(totalFindings);
      const itemsHtml = [];
      discrepancies.forEach((d) => {
        const expAct =
          d.expected || d.actual
            ? `<div class="finding-detail">Field: <code class="mono">${escapeHtml(d.field)}</code>${
                d.expected ? ` &bull; Expected: <strong class="mono">${escapeHtml(d.expected)}</strong>` : ""
              }${d.actual ? ` &bull; Billed: <strong class="mono">${escapeHtml(d.actual)}</strong>` : ""}</div>`
            : "";
        const impactVal = parseNumeric(d.financial_impact);
        const impactHtml =
          impactVal > 0
            ? `<div class="finding-impact">-${escapeHtml(formatInrAmount(d.financial_impact))}</div>`
            : "";
        itemsHtml.push(`
          <li class="finding-item">
            <div class="finding-left">
              <span class="finding-code">${escapeHtml(d.code)}</span>
              <span class="finding-msg">${escapeHtml(d.message)}</span>
              ${expAct}
            </div>
            ${impactHtml}
          </li>
        `);
      });
      reviewReasons.forEach((reason) => {
        itemsHtml.push(`
          <li class="finding-item finding-review">
            <div class="finding-left">
              <span class="finding-code">NEEDS_REVIEW</span>
              <span class="finding-msg">${escapeHtml(reason)}</span>
            </div>
          </li>
        `);
      });
      findingsList.innerHTML = itemsHtml.join("");
      findingsBlock.classList.remove("hidden");
    } else {
      findingsBlock.classList.add("hidden");
    }

    // Dispute Hub + Saved Vendor Contacts auto-fill
    if (record.dispute_draft) {
      disputeVendor.textContent = record.dispute_draft.to_vendor || record.vendor_name || "Vendor";
      disputeSourceTag.textContent =
        record.dispute_draft.generated_by === "gemini" ? "Gemini Draft" : "Template";
      disputeSubject.value = record.dispute_draft.subject || "";
      disputeBody.value = record.dispute_draft.body || "";

      const vendorKey = normalizeVendorKey(record);
      const savedContact = getSavedVendorContact(vendorKey);
      disputeRecipientEmail.value = savedContact.email;
      disputeVendorPhone.value = savedContact.phone;
      contactSavedHint.classList.toggle("hidden", !savedContact.email && !savedContact.phone);

      updateDisputeChannelLinks();
      disputePanel.classList.remove("hidden");
    } else {
      disputePanel.classList.add("hidden");
    }

    // Manual Approve Panel + Duplicate Guardrail
    if (record.status === "NEEDS_REVIEW" || record.status === "FLAGGED") {
      approveError.classList.add("hidden");
      approveError.textContent = "";
      confirmDuplicateOverride.checked = false;

      if (record.is_duplicate) {
        duplicateGuardText.innerHTML = `This submission duplicates <code class="mono">${escapeHtml(
          record.duplicate_of_id || record.composite_key
        )}</code>. Approving risks double-paying <strong class="mono">${escapeHtml(
          record.invoice_number || "this invoice"
        )}</strong>.`;
        duplicateApproveWarning.classList.remove("hidden");
        overridePayable.value = "0.00";
      } else {
        duplicateApproveWarning.classList.add("hidden");
        const suggested =
          record.payable_total && parseNumeric(record.payable_total) > 0
            ? record.payable_total
            : record.grand_total || "";
        overridePayable.value = suggested;
      }

      correctedVendor.value = "";
      correctedInvoiceNo.value = "";
      correctedGrandTotal.value = "";
      correctionDetails.open = record.status === "NEEDS_REVIEW";
      manualApprovePanel.classList.remove("hidden");
      updateManualApproveButtonGuard();
    } else {
      manualApprovePanel.classList.add("hidden");
    }

    highlightAuditRow(record.id);

    if (shouldScroll) {
      resultSection.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  function highlightAuditRow(recordId) {
    auditTableBody.querySelectorAll("tr").forEach((tr) => {
      tr.classList.toggle("active-row", tr.dataset.id === recordId);
    });
  }

  // --- Audit Log Filtering (Search + Dedicated DUPLICATE Tab) ---
  function computeFilteredRecords() {
    const q = state.auditSearch;
    return state.allRecords.filter((item) => {
      if (state.auditFilter === "DUPLICATE") {
        if (!item.is_duplicate && item.badge_label !== "DUPLICATE") return false;
      } else if (state.auditFilter) {
        if (item.status !== state.auditFilter) return false;
      }

      if (!q) return true;
      const reasonStr = extractReasonTags(item)
        .map((t) => t.label)
        .join(" ");
      const haystack = [
        item.vendor_name,
        item.invoice_number,
        item.po_reference,
        item.challan_number,
        item.composite_key,
        item.badge_label,
        reasonStr,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }

  function renderAuditTable() {
    state.filteredRecords = computeFilteredRecords();
    const filtered = state.filteredRecords;
    auditCountPill.textContent = String(filtered.length);
    exportFilteredCsvBtn.disabled = filtered.length === 0;

    if (filtered.length === 0) {
      auditTableBody.innerHTML = `
        <tr>
          <td colspan="9" class="empty-row">No matching verification records${
            state.auditFilter || state.auditSearch ? " for the current filter/search" : ""
          }.</td>
        </tr>
      `;
      return;
    }

    auditTableBody.innerHTML = filtered
      .map((item) => {
        const badge = item.badge_label || item.status;
        const scope = getMatchScopeLabel(item);
        const refs = [item.po_reference, item.challan_number].filter(Boolean).join(" / ");
        const tagsHtml = renderReasonTagsHtml(extractReasonTags(item));
        const activeCls =
          state.activeRecord && state.activeRecord.id === item.id ? "active-row" : "";
        const syncStatus = item.sheet_sync_status || "NOT_APPLICABLE";
        const syncLabel = syncStatus === "NOT_APPLICABLE" ? "—" : syncStatus;
        return `
          <tr data-id="${escapeHtml(item.id)}" class="${activeCls}">
            <td><span class="status-badge badge-${escapeHtml(badge)}">${escapeHtml(badge)}</span></td>
            <td><strong>${escapeHtml(item.vendor_name || "Unknown")}</strong></td>
            <td class="mono">${escapeHtml(item.invoice_number || "—")}</td>
            <td>
              <span class="scope-pill mono">${escapeHtml(scope)}</span>
              ${refs ? `<span class="cell-sub mono">${escapeHtml(refs)}</span>` : ""}
            </td>
            <td><div class="reason-tag-group">${tagsHtml}</div></td>
            <td class="num">${escapeHtml(formatInrAmount(item.grand_total))}</td>
            <td class="num">${escapeHtml(formatInrAmount(item.payable_total))}</td>
            <td><span class="sync-pill mono sync-${escapeHtml(syncStatus)}">${escapeHtml(syncLabel)}</span></td>
            <td class="mono">${escapeHtml(formatTimestamp(item.created_at))}</td>
          </tr>
        `;
      })
      .join("");

    auditTableBody.querySelectorAll("tr[data-id]").forEach((row) => {
      row.addEventListener("click", () => {
        loadVerificationDetail(row.dataset.id);
      });
    });
  }

  function applyAuditFilter(filterStatus, scrollToTable = false) {
    state.auditFilter = filterStatus || "";
    document.querySelectorAll(".filter-pill").forEach((p) => {
      p.classList.toggle("active", (p.dataset.filter || "") === state.auditFilter);
    });
    renderAuditTable();
    if (scrollToTable && auditSection) {
      auditSection.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  // --- Feature: Filtered CSV Export ---
  function csvCell(value) {
    const str = String(value ?? "");
    if (/[",\r\n]/.test(str)) {
      return `"${str.replaceAll('"', '""')}"`;
    }
    return str;
  }

  function downloadFilteredCsv() {
    const rows = state.filteredRecords;
    if (!rows.length) {
      showToast("No filtered rows to export.", "warning");
      return;
    }

    const header = [
      "id",
      "timestamp",
      "status",
      "badge",
      "match_scope",
      "reason_tags",
      "vendor_name",
      "invoice_number",
      "po_reference",
      "challan_number",
      "invoice_date",
      "billed_total",
      "payable_total",
      "overbilled_total",
      "sheet_sync_status",
    ];

    const lines = [header.join(",")];
    rows.forEach((rec) => {
      const reasonStr = extractReasonTags(rec)
        .map((t) => t.label)
        .join("; ");
      lines.push(
        [
          rec.id,
          rec.created_at,
          rec.status,
          rec.badge_label || rec.status,
          getMatchScopeLabel(rec),
          reasonStr,
          rec.vendor_name || "",
          rec.invoice_number || "",
          rec.po_reference || "",
          rec.challan_number || "",
          rec.invoice_date || "",
          rec.grand_total || "0.00",
          rec.payable_total || "0.00",
          rec.verification?.total_overbilled || "0.00",
          rec.sheet_sync_status || "NOT_APPLICABLE",
        ]
          .map(csvCell)
          .join(",")
      );
    });

    const blob = new Blob([lines.join("\r\n") + "\r\n"], {
      type: "text/csv;charset=utf-8;",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    const tag = (state.auditFilter || "all").toLowerCase();
    link.href = url;
    link.download = `billguard_audit_${tag}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    showToast(`Exported ${rows.length} filtered row(s) to CSV.`, "success");
  }

  // --- API Calls ---
  async function loadAuditLog() {
    try {
      const res = await fetch("/api/verifications?limit=200", { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      state.allRecords = data.items || [];
      renderKpiLedger(state.allRecords);
      renderAuditTable();
      renderVendorRollup(state.allRecords);
    } catch (err) {
      auditTableBody.innerHTML = `
        <tr>
          <td colspan="9" class="empty-row">Failed to load audit log: ${escapeHtml(err.message)}</td>
        </tr>
      `;
    }
  }

  async function loadVerificationDetail(verificationId) {
    try {
      const res = await fetch(`/api/verifications/${encodeURIComponent(verificationId)}`);
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `HTTP ${res.status}`);
      }
      const record = await res.json();
      renderRecord(record, true);
    } catch (err) {
      showToast(`Could not load record: ${err.message}`, "error");
    }
  }

  function snapshotUploadedPreviews() {
    const snap = {};
    ["invoice", "po", "dn"].forEach((slot) => {
      const file = state.files[slot];
      if (file && (file.type || "").toLowerCase().startsWith("image/")) {
        snap[slot] = URL.createObjectURL(file);
      }
    });
    return snap;
  }

  // --- Event Wiring ---
  verifyForm.addEventListener("submit", async (evt) => {
    evt.preventDefault();
    if (!state.files.invoice) {
      setUploadError("Attach a Tax Invoice before running verification.");
      return;
    }

    setUploadError("");
    state.isVerifying = true;
    updateVerifyButtonState();
    verifySpinner.classList.remove("hidden");
    verifyBtnText.textContent = "Verifying...";

    const docCount = 1 + (state.files.po ? 1 : 0) + (state.files.dn ? 1 : 0);
    const localPreviewSnap = snapshotUploadedPreviews();
    startVerificationProgress(docCount);

    try {
      const formData = new FormData();
      formData.append("invoice_file", state.files.invoice);
      if (state.files.po) formData.append("po_file", state.files.po);
      if (state.files.dn) formData.append("delivery_note_file", state.files.dn);

      const res = await fetch("/api/verify", {
        method: "POST",
        body: formData,
      });

      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        const isTransient = res.status >= 500 || res.status === 429;
        const friendlyMsg =
          res.status === 413
            ? "Uploaded file exceeds the 8 MB limit. Resize and retry."
            : res.status === 415
            ? body.detail || "Unsupported file format. Upload PNG, JPEG, WEBP, or PDF."
            : isTransient
            ? body.detail || `Temporary backend/Gemini error (HTTP ${res.status}). Click Retry.`
            : body.detail || `Verification failed (HTTP ${res.status})`;
        const err = new Error(friendlyMsg);
        err.retryable = isTransient;
        throw err;
      }

      if (body.id) {
        const prev = state.recordPreviews.get(body.id);
        if (prev) Object.values(prev).forEach((u) => URL.revokeObjectURL(u));
        state.recordPreviews.set(body.id, localPreviewSnap);
      }

      stopVerificationProgress(true);
      renderRecord(body, true);
      await loadAuditLog();

      const toastType =
        body.status === "APPROVED"
          ? "success"
          : body.status === "NEEDS_REVIEW"
          ? "warning"
          : "error";
      showToast(`${body.badge_label}: ${body.summary_message}`, toastType);
    } catch (err) {
      Object.values(localPreviewSnap).forEach((u) => URL.revokeObjectURL(u));
      stopVerificationProgress(false);
      const retryable = Boolean(err.retryable || err.name === "TypeError");
      const msg =
        err.name === "TypeError"
          ? "Network error reaching server. Check connection and retry."
          : err.message || "Unexpected verification error.";
      setUploadError(msg, retryable);
      showToast(msg, "error");
    } finally {
      state.isVerifying = false;
      verifySpinner.classList.add("hidden");
      verifyBtnText.textContent = "Run Verification";
      updateVerifyButtonState();
    }
  });

  printVoucherBtn.addEventListener("click", () => {
    if (!state.activeRecord) return;
    printTimestamp.textContent = new Date().toLocaleString("en-IN");
    window.print();
  });

  copyManagerNoteBtn.addEventListener("click", async () => {
    const note = buildManagerNote(state.activeRecord);
    if (!note) return;
    try {
      await navigator.clipboard.writeText(note);
      const orig = copyManagerNoteBtn.textContent;
      copyManagerNoteBtn.textContent = "Copied";
      showToast("Internal manager hold note copied.", "success");
      window.setTimeout(() => {
        copyManagerNoteBtn.textContent = orig;
      }, 1600);
    } catch {
      showToast("Clipboard permission denied.", "warning");
    }
  });

  function handleContactInput() {
    if (state.activeRecord) {
      saveVendorContact(
        normalizeVendorKey(state.activeRecord),
        disputeRecipientEmail.value,
        disputeVendorPhone.value
      );
    }
    updateDisputeChannelLinks();
  }

  disputeRecipientEmail.addEventListener("input", handleContactInput);
  disputeVendorPhone.addEventListener("input", handleContactInput);
  disputeSubject.addEventListener("input", updateDisputeChannelLinks);
  disputeBody.addEventListener("input", updateDisputeChannelLinks);

  copyDraftBtn.addEventListener("click", async () => {
    const fullText = `Subject: ${disputeSubject.value}\n\n${disputeBody.value}`;
    try {
      await navigator.clipboard.writeText(fullText);
      const orig = copyDraftBtn.textContent;
      copyDraftBtn.textContent = "Copied";
      showToast("Dispute email copied.", "success");
      window.setTimeout(() => {
        copyDraftBtn.textContent = orig;
      }, 1600);
    } catch {
      showToast("Clipboard permission denied.", "warning");
    }
  });

  copyWhatsappBtn.addEventListener("click", async () => {
    const waText = buildWhatsappText(state.activeRecord);
    try {
      await navigator.clipboard.writeText(waText);
      const orig = copyWhatsappBtn.textContent;
      copyWhatsappBtn.textContent = "Copied";
      showToast("WhatsApp dispute notice copied.", "success");
      window.setTimeout(() => {
        copyWhatsappBtn.textContent = orig;
      }, 1600);
    } catch {
      showToast("Clipboard permission denied.", "warning");
    }
  });

  document.querySelectorAll(".json-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      if (tab.disabled || !state.activeRecord) return;
      state.activeJsonTab = tab.dataset.jsonTab;
      renderJsonTab(state.activeRecord);
    });
  });

  copyJsonBtn.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(rawJsonPre.textContent || "{}");
      const orig = copyJsonBtn.textContent;
      copyJsonBtn.textContent = "Copied";
      showToast("Extracted JSON copied.", "success");
      window.setTimeout(() => {
        copyJsonBtn.textContent = orig;
      }, 1600);
    } catch {
      showToast("Clipboard permission denied.", "warning");
    }
  });

  confirmDuplicateOverride.addEventListener("change", updateManualApproveButtonGuard);

  manualApproveForm.addEventListener("submit", async (evt) => {
    evt.preventDefault();
    if (!state.activeRecord) return;
    if (state.activeRecord.is_duplicate && !confirmDuplicateOverride.checked) {
      approveError.textContent = "Confirm the double-payment override checkbox before approving a duplicate.";
      approveError.classList.remove("hidden");
      return;
    }

    approveError.classList.add("hidden");
    approveError.textContent = "";
    confirmApproveBtn.disabled = true;
    approveSpinner.classList.remove("hidden");

    const payload = {
      approved_by: approverName.value.trim() || "Finance Reviewer",
      approval_note: approvalNote.value.trim() || "Manually reviewed and approved for payment.",
    };
    if (overridePayable.value.trim()) payload.override_payable_amount = overridePayable.value.trim();
    if (correctedVendor.value.trim()) payload.corrected_vendor_name = correctedVendor.value.trim();
    if (correctedInvoiceNo.value.trim()) payload.corrected_invoice_number = correctedInvoiceNo.value.trim();
    if (correctedGrandTotal.value.trim()) payload.corrected_grand_total = correctedGrandTotal.value.trim();

    try {
      const res = await fetch(
        `/api/approve/${encodeURIComponent(state.activeRecord.id)}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        }
      );
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `Manual approval failed (HTTP ${res.status})`);
      }

      renderRecord(data, false);
      await loadAuditLog();
      showToast(`Record ${data.id} manually approved.`, "success");
    } catch (err) {
      approveError.textContent = err.message;
      approveError.classList.remove("hidden");
      showToast(err.message, "error");
    } finally {
      approveSpinner.classList.add("hidden");
      updateManualApproveButtonGuard();
    }
  });

  // Reset Demo Modal
  function openResetModal() {
    resetModal.classList.remove("hidden");
  }

  function closeResetModal() {
    resetModal.classList.add("hidden");
  }

  resetDemoBtn.addEventListener("click", openResetModal);
  closeResetModalBtn.addEventListener("click", closeResetModal);
  cancelResetBtn.addEventListener("click", closeResetModal);
  resetModal.addEventListener("click", (evt) => {
    if (evt.target === resetModal) closeResetModal();
  });

  confirmResetBtn.addEventListener("click", async () => {
    confirmResetBtn.disabled = true;
    resetSpinner.classList.remove("hidden");
    try {
      const res = await fetch("/api/demo/reset", {
        method: "POST",
        cache: "no-store",
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `Reset failed (HTTP ${res.status})`);
      }
      state.activeRecord = null;
      state.allRecords = [];
      state.filteredRecords = [];
      resultSection.classList.add("hidden");
      closeResetModal();
      await loadAuditLog();
      const rem = typeof data.remaining === "number" ? ` (${data.remaining} remaining)` : "";
      showToast(`Demo reset complete: ${data.count ?? 0} record(s) removed${rem}.`, "success");
    } catch (err) {
      showToast(err.message || "Could not reset demo records.", "error");
    } finally {
      confirmResetBtn.disabled = false;
      resetSpinner.classList.add("hidden");
    }
  });

  // Lightbox Modal
  closeLightboxBtn.addEventListener("click", closeLightbox);
  lightboxModal.addEventListener("click", (evt) => {
    if (evt.target === lightboxModal) closeLightbox();
  });
  document.addEventListener("keydown", (evt) => {
    if (evt.key === "Escape") {
      if (!lightboxModal.classList.contains("hidden")) closeLightbox();
      if (!resetModal.classList.contains("hidden")) closeResetModal();
    }
  });

  // KPI Strip, Audit Search, Filter Pills & Filtered CSV
  document.querySelectorAll("[data-cfo-filter]").forEach((card) => {
    card.addEventListener("click", () => {
      applyAuditFilter(card.dataset.cfoFilter || "", true);
    });
  });

  document.querySelectorAll(".filter-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      applyAuditFilter(pill.dataset.filter || "", false);
    });
  });

  auditSearchInput.addEventListener("input", () => {
    state.auditSearch = auditSearchInput.value.trim().toLowerCase();
    renderAuditTable();
  });

  exportFilteredCsvBtn.addEventListener("click", downloadFilteredCsv);
  refreshAuditBtn.addEventListener("click", loadAuditLog);

  setupDropzones();
  loadHealth();
  loadAuditLog();
})();
