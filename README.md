# BillGuard AI

Zero-trust 3-way AP invoice verification (Purchase Order, Delivery Challan, and Tax Invoice) for Indian SMBs.

Built during **Gemini 4 Sprints, Hyderabad**.

---

## Live Links

- **Live App (Cloud Run):** https://billguard-ai-805758267668.asia-south1.run.app
- **Source Repository:** https://github.com/praharshamaroju/billguard-ai
- **Demo Video:** https://youtu.be/lQQghJaA5Fc

---

## Architecture — Zero-Trust AI / Deterministic Code Separation

BillGuard AI enforces a strict trust boundary so prompt injection or LLM arithmetic hallucination can never approve a fraudulent or inflated bill:

```text
Upload (Tax Invoice + optional PO & Delivery Challan)
   │
   ▼
1. Gemini Multimodal Extraction (google-genai)
   • Strictly constrained via JSON Schema (extra="forbid")
   • Fact-only optical fields (vendor, doc #, qty, handwritten overrides, unit price, GST, totals, legibility)
   • ZERO approval, status, or verdict fields exist in the schema
   │
   ▼
2. Pure Python Deterministic Verification (decimal.Decimal)
   • Exact ROUND_HALF_UP Decimal math (line totals, subtotals, GST %, CGST/SGST/IGST splits, grand total)
   • 3-way cross-check: invoiced qty <= delivered qty <= PO qty; invoiced unit price <= PO unit price
   • Computes exact Verified Payable vs. Overbilled Hold Delta
   • Routes blurry/illegible scans to NEEDS_REVIEW without auto-flagging crisp handwritten overrides
   │
   ▼
3. Cloud Firestore & Google Sheets Persistence (Cloud Run, asia-south1)
   • Atomic duplicate guard on composite key {vendor_slug}_{invoice_number}_{grand_total}
     plus secondary (vendor_slug, invoice_number_norm) tamper lookup
   • APPROVED bills sync in real time via Google Sheets API (+ streaming RFC-4180 CSV fallback)
   • FLAGGED bills generate grounded Human-in-the-Loop dispute drafts (never auto-sent)
```

---

## Key Features

- **CFO KPI Ledger Strip:** Portfolio-wide *Cash Protected*, *Approved Payable*, *Bills Audited*, and *Action Queue* metrics derived live from `/api/verifications` with click-to-filter audit navigation.
- **3-Way / 2-Way / 1-Way Match Scope Badges:** Automatically labels every audit record (`3-Way Match`, `2-Way (INV+PO)`, `2-Way (INV+DN)`, `Invoice Only`) alongside concise variance tags (`Qty Short`, `Price Variance`, `GST Mismatch`, `Duplicate #`, `Low Legibility`).
- **Short-Pay & Credit Note Calculator:** Splits flagged bills into exact *Verified Payable Now* vs. *Hold Pending Credit Note* with one-click internal *Copy Manager Note*.
- **Fact-Only JSON Proof Drawer & 5-Point Audit Checklist:** Inspectable per-document OCR confidence, handwritten override evidence (`10 -> 8`), zoomable document lightbox, and raw Gemini JSON proving zero verdict keys.
- **Double-Payment Guardrail:** Blocks duplicate invoice re-submissions without overwriting the original approved ledger entry and locks manual overrides behind an explicit double-payment risk confirmation.
- **Printable AP Payment / Hold Voucher:** Formal A4 `@media print` voucher with line-item reconciliation, GST variance comparison, and *Prepared By / Verified By / Approved By* sign-off lines ready for Tally/accounting archival.
- **WhatsApp & Gmail Web Dispute Hub:** Human-in-the-loop vendor escalation via Gmail Web compose, formatted WhatsApp messages, and locally remembered vendor contacts (`localStorage`).
- **Vendor Risk & Spend Rollup + Filtered CSV Export:** Per-vendor spend/variance aggregation plus instant search, dedicated `Duplicate` tab, and RFC-4180 CSV export of both approved ledgers and filtered dispute views.

---

## Sample Verification Suite (`sample_docs/`)

Test bundles in `sample_docs/` contain synthetic data for end-to-end 3-way verification (see `sample_docs/EXPECTED.md`):

| Run Order | Bundle | Expected Outcome |
| :---: | :--- | :--- |
| 1 | `sample_docs/1_clean/` | `APPROVED`, total `Rs 5,900` (`PO-101` / `DC-55` / `INV-101`) |
| 2 | `sample_docs/2_qty_gst_mismatch/` | `FLAGGED`: `2` units short-delivered (`only 8` handwritten override, `Rs 1,180` w/ GST) + GST billed `990` vs `900` (`Rs 90` over); payable `Rs 4,720` vs billed `Rs 5,990` |
| 3 | `sample_docs/3_duplicate/` | `DUPLICATE: INV-101 already seen` (blocked from double-payment & Sheets re-entry) |

---

## V2 Roadmap

- **Async Gmail & Google Drive Ingestion Worker:** Background worker watching a dedicated AP inbox / Drive folder to auto-group incoming POs, signed delivery challans, and GST invoices into verification queues.
- **Enterprise Java Engine Port (Spring Boot + PostgreSQL):** Porting the deterministic verification core to **Java (Spring Boot + PostgreSQL)** using `BigDecimal` currency arithmetic and `@Transactional` idempotency keys for high-throughput ERP integrations.

---

## Quick Start

### 1. Configure Environment Variables

Copy `.env.example` to `.env` and populate your keys (never commit real credentials):

```bash
cp .env.example .env
```

See [`.env.example`](.env.example) for all supported variables (`GEMINI_API_KEY`, `GCP_PROJECT_ID`, `FIRESTORE_COLLECTION`, `GOOGLE_SHEET_ID`, `PORT`, `ENABLE_DEMO_RESET`, `DEMO_RESET_TOKEN`, `GEMINI_MODEL`).

*(For offline local UI testing without GCP Application Default Credentials, you may optionally set `USE_IN_MEMORY_STORE=true` locally.)*

### 2. Run Locally

```bash
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8080 --reload
```

Open `http://127.0.0.1:8080`.

### 3. Run Tests

```bash
python -m pytest tests/test_verifier.py tests/test_services.py tests/test_api.py -v
# Live multimodal E2E against sample_docs/ (requires GEMINI_API_KEY):
python -m pytest tests/test_sample_docs_e2e.py -v
```

### 4. Deploy to Google Cloud Run (`asia-south1`)

```bash
gcloud run deploy billguard-ai --source . --project billguard-ai-hyd-2026 --region asia-south1 --platform managed --allow-unauthenticated
```
