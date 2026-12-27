# BillGuard AI

Three-way document verification tool for small businesses and finance teams, built for **Gemini 4 Sprints (Hyderabad Edition)**.

## How It Works
1. **Multimodal Extraction (Gemini API):** Extracts Purchase Order, Delivery Note (including handwritten edits), and Invoice into a strict JSON schema with confidence flags and line-level citations.
2. **Deterministic Verification Engine (Pure Code - No LLM Math):** Checks quantity, unit price, fixed-decimal GST arithmetic, and composite-key duplicate detection in Firestore.
3. **Action Layer:**
   - APPROVED -> Logs to Firestore and appends a row to Google Sheets (with CSV export fallback).
   - FLAGGED -> Flags mismatches with line-level proof and drafts a dispute email via Gemini (human-in-the-loop).
   - NEEDS_REVIEW -> Routes blurry/low-confidence edits for manual approval.

## Project Structure
- app/ - FastAPI routes (/health, /api/verify, /api/verifications, /api/approve/{id})
- services/ - Gemini extraction, deterministic matcher, Firestore & Sheets helpers
- sample_docs/ - Mock test sets (Clean Match, Handwritten Mismatch, Duplicate Invoice)

