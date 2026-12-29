"""Pure decimal.Decimal invoice & 3-way matching verification engine.

SECURITY & PRECISION INVARIANTS:
- Zero float arithmetic anywhere in this module (pure decimal.Decimal with ROUND_HALF_UP).
- Deterministic Python verification only; LLM extraction outputs are treated as untrusted facts.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from app.schemas import (
    DiscrepancyCode,
    DiscrepancyItem,
    ExtractedDocument,
    ExtractedLineItem,
    LineComparisonItem,
    MatchingMode,
    QUANTIZE_2DP,
    VerificationStatus,
    VerificationSummary,
    format_decimal_2dp,
    normalize_vendor_slug,
)

ZERO = Decimal("0.00")
HUNDRED = Decimal("100")

_TRAILING_SLASH_DASH_RE = re.compile(r"/-\s*$")
_CURRENCY_RE = re.compile(r"(?i)(?:₹|(?<![a-z])(?:rs\.?|inr)(?=\s|\d|[+-]|$))")
_SIGN_SPACE_RE = re.compile(r"^([+-])\s+")


def _q2(value: Decimal) -> Decimal:
    """Quantize a Decimal to 2 decimal places using ROUND_HALF_UP."""
    return value.quantize(QUANTIZE_2DP, rounding=ROUND_HALF_UP)


def _fmt_qty(value: Decimal) -> str:
    """Format a Decimal quantity cleanly without trailing zeros or scientific notation."""
    if value == value.to_integral_value():
        return str(value.to_integral_value())
    return format(value.normalize(), "f")


def _fmt_amount_plain(value: Decimal) -> str:
    """Format a currency amount without prefix/commas, dropping .00 on exact whole rupees."""
    q = _q2(value)
    if q == q.to_integral_value():
        return str(q.to_integral_value())
    return f"{q:.2f}"


def _norm_ref(ref: str | None) -> str | None:
    """Normalize a PO or document reference for cross-document comparison."""
    if not ref or not ref.strip():
        return None
    cleaned = re.sub(r"[/\\\s]+", "-", ref.strip().upper())
    cleaned = re.sub(r"[^A-Z0-9\-]", "", cleaned).strip("-")
    return cleaned or None


def _norm_desc(description: str) -> str:
    """Normalize an item description by trimming, lowercasing, and collapsing whitespace."""
    return re.sub(r"\s+", " ", (description or "").strip().lower())


def _descriptions_similar(desc_a: str, desc_b: str) -> bool:
    """Pure integer heuristic checking whether two item descriptions differ only slightly."""
    norm_a = _norm_desc(desc_a)
    norm_b = _norm_desc(desc_b)
    if not norm_a or not norm_b:
        return False
    if norm_a == norm_b:
        return True

    alnum_a = re.sub(r"[^a-z0-9]", "", norm_a)
    alnum_b = re.sub(r"[^a-z0-9]", "", norm_b)
    if not alnum_a or not alnum_b:
        return False
    if alnum_a == alnum_b:
        return True
    if min(len(alnum_a), len(alnum_b)) >= 3 and (alnum_a in alnum_b or alnum_b in alnum_a):
        return True

    tokens_a = {t for t in re.split(r"[^a-z0-9]+", norm_a) if t}
    tokens_b = {t for t in re.split(r"[^a-z0-9]+", norm_b) if t}
    if tokens_a and tokens_b:
        common_tokens = len(tokens_a & tokens_b)
        if common_tokens > 0 and common_tokens * 2 >= min(len(tokens_a), len(tokens_b)):
            return True

    if len(alnum_a) >= 2 and len(alnum_b) >= 2:
        bigrams_a = {alnum_a[i : i + 2] for i in range(len(alnum_a) - 1)}
        bigrams_b = {alnum_b[i : i + 2] for i in range(len(alnum_b) - 1)}
        common_bg = len(bigrams_a & bigrams_b)
        if common_bg * 5 >= 3 * max(len(bigrams_a), len(bigrams_b)):
            return True

    return False


def _match_reference_lines(
    invoice_lines: list[ExtractedLineItem],
    ref_lines: list[ExtractedLineItem],
) -> dict[int, ExtractedLineItem]:
    """Match invoice line indices to reference (PO or Delivery Note) line items."""
    matched: dict[int, ExtractedLineItem] = {}
    used_ref_indices: set[int] = set()

    # Pass 1: exact normalized description match
    for inv_idx, inv_item in enumerate(invoice_lines):
        inv_norm = _norm_desc(inv_item.item_description)
        for ref_idx, ref_item in enumerate(ref_lines):
            if ref_idx in used_ref_indices:
                continue
            if _norm_desc(ref_item.item_description) == inv_norm:
                matched[inv_idx] = ref_item
                used_ref_indices.add(ref_idx)
                break

    # Pass 2: fallback by index when 1-to-1 line count matches and descriptions differ slightly
    if len(invoice_lines) == len(ref_lines):
        for inv_idx, inv_item in enumerate(invoice_lines):
            if inv_idx in matched or inv_idx in used_ref_indices:
                continue
            ref_item = ref_lines[inv_idx]
            if _descriptions_similar(inv_item.item_description, ref_item.item_description):
                matched[inv_idx] = ref_item
                used_ref_indices.add(inv_idx)

    # Pass 3: similarity match among any remaining unmatched items
    for inv_idx, inv_item in enumerate(invoice_lines):
        if inv_idx in matched:
            continue
        for ref_idx, ref_item in enumerate(ref_lines):
            if ref_idx in used_ref_indices:
                continue
            if _descriptions_similar(inv_item.item_description, ref_item.item_description):
                matched[inv_idx] = ref_item
                used_ref_indices.add(ref_idx)
                break

    return matched


def parse_decimal(raw: str | None) -> Decimal | None:
    """Parse a currency/numeric string into an exact Decimal.

    Returns None when raw is None or empty/whitespace.
    Strips currency markers (Rs., Rs, INR, ₹), trailing /-, %, whitespace,
    and Indian/Western grouping commas. Raises ValueError on invalid input, NaN, or Infinity.
    """
    if raw is None:
        return None
    if isinstance(raw, Decimal):
        if not raw.is_finite():
            raise ValueError(f"Invalid decimal value: {raw!r}")
        return raw

    text = str(raw).strip()
    if not text:
        return None

    cleaned = _TRAILING_SLASH_DASH_RE.sub("", text)
    cleaned = _CURRENCY_RE.sub("", cleaned)
    cleaned = cleaned.replace("%", "")
    cleaned = cleaned.replace(",", "").strip()
    cleaned = _SIGN_SPACE_RE.sub(r"\1", cleaned)

    if not cleaned:
        raise ValueError(f"Invalid decimal value: {raw!r}")

    try:
        value = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal value: {raw!r}") from exc

    if not value.is_finite():
        raise ValueError(f"Invalid decimal value: {raw!r}")

    return value


def format_inr(value: Decimal) -> str:
    """Format a Decimal in Indian Rupee comma grouping.

    Drops '.00' on exact whole rupees and preserves 2 decimal places when paise exist.
    Examples:
        Decimal('5900') -> 'Rs 5,900'
        Decimal('100000') -> 'Rs 1,00,000'
        Decimal('100000.50') -> 'Rs 1,00,000.50'
        Decimal('-90') -> '-Rs 90'
    """
    q = _q2(value)
    if q == ZERO:
        return "Rs 0"

    negative = q < Decimal("0")
    q = abs(q)

    if q == q.to_integral_value():
        int_part = str(q.to_integral_value())
        frac_part = ""
    else:
        int_part, frac = f"{q:.2f}".split(".")
        frac_part = f".{frac}"

    if len(int_part) > 3:
        last_three = int_part[-3:]
        rest = int_part[:-3]
        groups: list[str] = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        grouped = ",".join(reversed(groups)) + "," + last_three
    else:
        grouped = int_part

    sign = "-" if negative else ""
    return f"{sign}Rs {grouped}{frac_part}"


def _parse_optional_decimal(
    raw: str | None,
    field: str,
    discrepancies: list[DiscrepancyItem],
    review_reasons: list[str],
) -> Decimal | None:
    """Parse an optional numeric string, recording UNPARSEABLE_DECIMAL on failure."""
    try:
        return parse_decimal(raw)
    except ValueError:
        msg = f"Unparseable numeric value for {field}: {raw!r}"
        review_reasons.append(msg)
        discrepancies.append(
            DiscrepancyItem(
                code=DiscrepancyCode.UNPARSEABLE_DECIMAL,
                field=field,
                actual=str(raw),
                message=msg,
            )
        )
        return None


def _parse_required_decimal(
    raw: str | None,
    field: str,
    discrepancies: list[DiscrepancyItem],
    review_reasons: list[str],
) -> Decimal | None:
    """Parse a required numeric string, recording MISSING_REQUIRED_FIELDS or UNPARSEABLE_DECIMAL."""
    if raw is None or not str(raw).strip():
        msg = f"Missing required field: {field}"
        review_reasons.append(msg)
        discrepancies.append(
            DiscrepancyItem(
                code=DiscrepancyCode.MISSING_REQUIRED_FIELDS,
                field=field,
                message=msg,
            )
        )
        return None
    return _parse_optional_decimal(raw, field, discrepancies, review_reasons)


def verify_documents(
    invoice: ExtractedDocument,
    po: ExtractedDocument | None = None,
    delivery_note: ExtractedDocument | None = None,
    legibility_issues: list[str] | None = None,
) -> VerificationSummary:
    """Run deterministic pure-Decimal invoice math and optional 2-way/3-way verification."""
    if po is not None and delivery_note is not None:
        mode = MatchingMode.THREE_WAY
    elif po is not None:
        mode = MatchingMode.TWO_WAY_PO
    elif delivery_note is not None:
        mode = MatchingMode.TWO_WAY_DN
    else:
        mode = MatchingMode.INVOICE_ONLY

    # Gate 1: Optical legibility / confidence issues -> NEEDS_REVIEW
    if legibility_issues:
        reasons = [r.strip() for r in legibility_issues if r and r.strip()]
        if reasons:
            return VerificationSummary(
                status=VerificationStatus.NEEDS_REVIEW,
                badge_label="NEEDS_REVIEW",
                summary_message="NEEDS_REVIEW: " + "; ".join(reasons),
                matching_mode=mode,
                review_reasons=reasons,
                discrepancies=[
                    DiscrepancyItem(
                        code=DiscrepancyCode.LOW_LEGIBILITY,
                        field="document",
                        message=reason,
                    )
                    for reason in reasons
                ],
            )

    # Gate 2: Validate required core invoice fields & parse all numeric fields safely
    gate2_discrepancies: list[DiscrepancyItem] = []
    gate2_reasons: list[str] = []

    if not invoice.vendor_name or not invoice.vendor_name.strip():
        msg = "Missing required field: invoice.vendor_name"
        gate2_reasons.append(msg)
        gate2_discrepancies.append(
            DiscrepancyItem(
                code=DiscrepancyCode.MISSING_REQUIRED_FIELDS,
                field="vendor_name",
                message=msg,
            )
        )

    if not invoice.document_number or not invoice.document_number.strip():
        msg = "Missing required field: invoice.document_number"
        gate2_reasons.append(msg)
        gate2_discrepancies.append(
            DiscrepancyItem(
                code=DiscrepancyCode.MISSING_REQUIRED_FIELDS,
                field="document_number",
                message=msg,
            )
        )

    billed_total_raw = _parse_required_decimal(
        invoice.grand_total,
        "grand_total",
        gate2_discrepancies,
        gate2_reasons,
    )

    if not invoice.line_items:
        msg = "Missing required field: invoice.line_items"
        gate2_reasons.append(msg)
        gate2_discrepancies.append(
            DiscrepancyItem(
                code=DiscrepancyCode.MISSING_REQUIRED_FIELDS,
                field="line_items",
                message=msg,
            )
        )

    # Parse invoice document-level optional numerics
    stated_subtotal_raw = _parse_optional_decimal(
        invoice.subtotal, "subtotal", gate2_discrepancies, gate2_reasons
    )
    inv_doc_gst_rate = _parse_optional_decimal(
        invoice.gst_rate_percent, "gst_rate_percent", gate2_discrepancies, gate2_reasons
    )
    cgst_raw = _parse_optional_decimal(
        invoice.cgst_amount, "cgst_amount", gate2_discrepancies, gate2_reasons
    )
    sgst_raw = _parse_optional_decimal(
        invoice.sgst_amount, "sgst_amount", gate2_discrepancies, gate2_reasons
    )
    igst_raw = _parse_optional_decimal(
        invoice.igst_amount, "igst_amount", gate2_discrepancies, gate2_reasons
    )
    total_gst_raw = _parse_optional_decimal(
        invoice.total_gst_amount, "total_gst_amount", gate2_discrepancies, gate2_reasons
    )
    discount_raw = _parse_optional_decimal(
        invoice.discount_amount, "discount_amount", gate2_discrepancies, gate2_reasons
    )
    shipping_raw = _parse_optional_decimal(
        invoice.shipping_amount, "shipping_amount", gate2_discrepancies, gate2_reasons
    )
    round_off_raw = _parse_optional_decimal(
        invoice.round_off_amount, "round_off_amount", gate2_discrepancies, gate2_reasons
    )

    # Parse invoice line items
    parsed_inv_lines: list[dict[str, Decimal | None]] = []
    for idx, item in enumerate(invoice.line_items):
        qty = _parse_required_decimal(
            item.quantity, f"line_items[{idx}].quantity", gate2_discrepancies, gate2_reasons
        )
        unit_price = _parse_required_decimal(
            item.unit_price, f"line_items[{idx}].unit_price", gate2_discrepancies, gate2_reasons
        )
        line_amount = _parse_optional_decimal(
            item.line_amount, f"line_items[{idx}].line_amount", gate2_discrepancies, gate2_reasons
        )
        line_gst_rate = _parse_optional_decimal(
            item.gst_rate_percent,
            f"line_items[{idx}].gst_rate_percent",
            gate2_discrepancies,
            gate2_reasons,
        )
        parsed_inv_lines.append(
            {
                "quantity": qty,
                "unit_price": unit_price,
                "line_amount": line_amount,
                "gst_rate_percent": line_gst_rate,
            }
        )

    # Parse PO numerics if PO provided
    po_doc_gst_rate: Decimal | None = None
    parsed_po_lines: dict[int, dict[str, Decimal | None]] = {}
    if po is not None:
        po_doc_gst_rate = _parse_optional_decimal(
            po.gst_rate_percent, "po.gst_rate_percent", gate2_discrepancies, gate2_reasons
        )
        for idx, item in enumerate(po.line_items):
            po_qty = _parse_required_decimal(
                item.quantity, f"po.line_items[{idx}].quantity", gate2_discrepancies, gate2_reasons
            )
            po_unit_price = _parse_optional_decimal(
                item.unit_price,
                f"po.line_items[{idx}].unit_price",
                gate2_discrepancies,
                gate2_reasons,
            )
            po_line_gst = _parse_optional_decimal(
                item.gst_rate_percent,
                f"po.line_items[{idx}].gst_rate_percent",
                gate2_discrepancies,
                gate2_reasons,
            )
            parsed_po_lines[id(item)] = {
                "quantity": po_qty,
                "unit_price": po_unit_price,
                "gst_rate_percent": po_line_gst,
            }

    # Parse Delivery Note numerics if Delivery Note provided
    parsed_dn_lines: dict[int, dict[str, Decimal | None]] = {}
    if delivery_note is not None:
        for idx, item in enumerate(delivery_note.line_items):
            dn_qty = _parse_required_decimal(
                item.quantity,
                f"delivery_note.line_items[{idx}].quantity",
                gate2_discrepancies,
                gate2_reasons,
            )
            parsed_dn_lines[id(item)] = {"quantity": dn_qty}

    if gate2_discrepancies:
        return VerificationSummary(
            status=VerificationStatus.NEEDS_REVIEW,
            badge_label="NEEDS_REVIEW",
            summary_message="NEEDS_REVIEW: " + "; ".join(gate2_reasons),
            matching_mode=mode,
            review_reasons=gate2_reasons,
            discrepancies=gate2_discrepancies,
        )

    assert billed_total_raw is not None
    billed_total = _q2(billed_total_raw)
    stated_subtotal = _q2(stated_subtotal_raw) if stated_subtotal_raw is not None else None
    discount = _q2(discount_raw) if discount_raw is not None else ZERO
    shipping = _q2(shipping_raw) if shipping_raw is not None else ZERO
    round_off = _q2(round_off_raw) if round_off_raw is not None else ZERO
    doc_gst_rate = inv_doc_gst_rate if inv_doc_gst_rate is not None else po_doc_gst_rate

    discrepancies: list[DiscrepancyItem] = []

    # Cross-document header checks (vendor & PO reference)
    inv_vendor_slug = normalize_vendor_slug(invoice.vendor_name or "")
    if po is not None and po.vendor_name and po.vendor_name.strip():
        po_vendor_slug = normalize_vendor_slug(po.vendor_name)
        if po_vendor_slug != inv_vendor_slug:
            discrepancies.append(
                DiscrepancyItem(
                    code=DiscrepancyCode.VENDOR_MISMATCH,
                    field="vendor_name",
                    expected=po.vendor_name,
                    actual=invoice.vendor_name,
                    message=f"Invoice vendor '{invoice.vendor_name}' does not match PO vendor '{po.vendor_name}'",
                )
            )
    if delivery_note is not None and delivery_note.vendor_name and delivery_note.vendor_name.strip():
        dn_vendor_slug = normalize_vendor_slug(delivery_note.vendor_name)
        if dn_vendor_slug != inv_vendor_slug:
            discrepancies.append(
                DiscrepancyItem(
                    code=DiscrepancyCode.VENDOR_MISMATCH,
                    field="delivery_note.vendor_name",
                    expected=delivery_note.vendor_name,
                    actual=invoice.vendor_name,
                    message=(
                        f"Invoice vendor '{invoice.vendor_name}' does not match "
                        f"Delivery Note vendor '{delivery_note.vendor_name}'"
                    ),
                )
            )

    po_ref_canonical = _norm_ref(po.document_number or po.po_reference) if po is not None else None
    inv_po_ref = _norm_ref(invoice.po_reference)
    dn_po_ref = _norm_ref(delivery_note.po_reference) if delivery_note is not None else None

    if po_ref_canonical is not None:
        if inv_po_ref is not None and inv_po_ref != po_ref_canonical:
            discrepancies.append(
                DiscrepancyItem(
                    code=DiscrepancyCode.PO_REFERENCE_MISMATCH,
                    field="po_reference",
                    expected=po.document_number or po.po_reference,
                    actual=invoice.po_reference,
                    message=(
                        f"Invoice PO reference '{invoice.po_reference}' does not match "
                        f"PO '{po.document_number or po.po_reference}'"
                    ),
                )
            )
        if dn_po_ref is not None and dn_po_ref != po_ref_canonical:
            discrepancies.append(
                DiscrepancyItem(
                    code=DiscrepancyCode.PO_REFERENCE_MISMATCH,
                    field="delivery_note.po_reference",
                    expected=po.document_number or po.po_reference,
                    actual=delivery_note.po_reference,
                    message=(
                        f"Delivery Note PO reference '{delivery_note.po_reference}' does not match "
                        f"PO '{po.document_number or po.po_reference}'"
                    ),
                )
            )
    elif inv_po_ref is not None and dn_po_ref is not None and inv_po_ref != dn_po_ref:
        discrepancies.append(
            DiscrepancyItem(
                code=DiscrepancyCode.PO_REFERENCE_MISMATCH,
                field="delivery_note.po_reference",
                expected=invoice.po_reference,
                actual=delivery_note.po_reference,
                message=(
                    f"Delivery Note PO reference '{delivery_note.po_reference}' does not match "
                    f"Invoice PO reference '{invoice.po_reference}'"
                ),
            )
        )

    # Match line items across PO and Delivery Note
    po_matches: dict[int, ExtractedLineItem] = (
        _match_reference_lines(invoice.line_items, po.line_items) if po is not None else {}
    )
    dn_matches: dict[int, ExtractedLineItem] = (
        _match_reference_lines(invoice.line_items, delivery_note.line_items)
        if delivery_note is not None
        else {}
    )

    # Pre-check if split taxes / stated GST exist to derive fallback effective GST rate if rate omitted
    has_split_tax = any(v is not None for v in (cgst_raw, sgst_raw, igst_raw))
    split_sum = _q2(
        (cgst_raw if cgst_raw is not None else ZERO)
        + (sgst_raw if sgst_raw is not None else ZERO)
        + (igst_raw if igst_raw is not None else ZERO)
    )
    if has_split_tax:
        stated_gst: Decimal | None = _q2(total_gst_raw) if total_gst_raw is not None else split_sum
    else:
        stated_gst = _q2(total_gst_raw) if total_gst_raw is not None else None

    # Pre-compute expected subtotal so fallback effective GST rate is available for line impacts
    pre_expected_line_amounts: list[Decimal] = []
    for parsed in parsed_inv_lines:
        qty = parsed["quantity"]
        unit_price = parsed["unit_price"]
        assert qty is not None and unit_price is not None
        pre_expected_line_amounts.append(_q2(qty * unit_price))
    expected_subtotal = _q2(sum(pre_expected_line_amounts, ZERO))

    # Determine per-line GST mode vs document-level GST rate
    has_per_line_gst = any(
        parsed["gst_rate_percent"] is not None
        or (
            idx in po_matches
            and parsed_po_lines[id(po_matches[idx])]["gst_rate_percent"] is not None
        )
        for idx, parsed in enumerate(parsed_inv_lines)
    )

    fallback_rate = Decimal("0")
    if doc_gst_rate is not None:
        fallback_rate = doc_gst_rate
    elif stated_gst is not None and stated_gst > ZERO and expected_subtotal > ZERO:
        fallback_rate = (stated_gst * HUNDRED) / expected_subtotal

    line_comparisons: list[LineComparisonItem] = []
    payable_line_amounts: list[Decimal] = []
    line_gst_rates: list[Decimal] = []
    total_invoiced_qty = Decimal("0")
    total_payable_qty = Decimal("0")
    has_short_delivery = False

    # Line-by-line verification (3-way checks + standalone line math)
    for idx, inv_item in enumerate(invoice.line_items):
        parsed = parsed_inv_lines[idx]
        inv_qty = parsed["quantity"]
        inv_unit_price = parsed["unit_price"]
        stated_line_raw = parsed["line_amount"]
        inv_line_gst = parsed["gst_rate_percent"]
        assert inv_qty is not None and inv_unit_price is not None

        total_invoiced_qty += inv_qty
        expected_line_amt = pre_expected_line_amounts[idx]
        stated_line_amt = _q2(stated_line_raw) if stated_line_raw is not None else expected_line_amt

        po_item = po_matches.get(idx)
        dn_item = dn_matches.get(idx)

        po_qty: Decimal | None = None
        po_unit_price: Decimal | None = None
        po_line_gst: Decimal | None = None
        if po_item is not None:
            po_parsed = parsed_po_lines[id(po_item)]
            po_qty = po_parsed["quantity"]
            po_unit_price = po_parsed["unit_price"]
            po_line_gst = po_parsed["gst_rate_percent"]

        dn_qty: Decimal | None = None
        if dn_item is not None:
            dn_qty = parsed_dn_lines[id(dn_item)]["quantity"]

        effective_line_gst_rate = (
            inv_line_gst
            if inv_line_gst is not None
            else (po_line_gst if po_line_gst is not None else fallback_rate)
        )
        line_gst_rates.append(effective_line_gst_rate)

        verified_unit_price = (
            min(inv_unit_price, po_unit_price) if po_unit_price is not None else inv_unit_price
        )

        # Compute payable quantity for this line
        payable_qty = inv_qty
        if dn_qty is not None:
            payable_qty = min(payable_qty, dn_qty)
        elif delivery_note is not None and delivery_note.line_items:
            payable_qty = Decimal("0")

        if po_qty is not None:
            payable_qty = min(payable_qty, po_qty)
        elif po is not None and po.line_items:
            payable_qty = Decimal("0")

        payable_line_amt = _q2(payable_qty * verified_unit_price)
        payable_line_amounts.append(payable_line_amt)
        total_payable_qty += payable_qty

        line_mismatch = False
        notes: list[str] = []

        if dn_item is not None and dn_item.has_handwritten_override:
            if dn_item.printed_quantity_if_overridden:
                notes.append(
                    f"Handwritten override on Delivery Note: "
                    f"{dn_item.printed_quantity_if_overridden} -> {_fmt_qty(dn_qty)}"
                    if dn_qty is not None
                    else "Handwritten override on Delivery Note"
                )
            else:
                notes.append("Handwritten override on Delivery Note")

        # Unmatched line item checks
        if po is not None and po.line_items and po_item is None:
            line_mismatch = True
            unmatched_with_gst = _q2(
                stated_line_amt * (Decimal("1") + effective_line_gst_rate / HUNDRED)
            )
            msg = f"Invoice line '{inv_item.item_description}' not found on Purchase Order"
            notes.append(msg)
            discrepancies.append(
                DiscrepancyItem(
                    code=DiscrepancyCode.UNMATCHED_LINE_ITEM,
                    field=f"line_items[{idx}].item_description",
                    actual=inv_item.item_description,
                    financial_impact=format_decimal_2dp(unmatched_with_gst),
                    message=msg,
                )
            )

        if delivery_note is not None and delivery_note.line_items and dn_item is None:
            line_mismatch = True
            unmatched_with_gst = _q2(
                stated_line_amt * (Decimal("1") + effective_line_gst_rate / HUNDRED)
            )
            msg = f"Invoice line '{inv_item.item_description}' not found on Delivery Note"
            notes.append(msg)
            discrepancies.append(
                DiscrepancyItem(
                    code=DiscrepancyCode.UNMATCHED_LINE_ITEM,
                    field=f"line_items[{idx}].item_description",
                    actual=inv_item.item_description,
                    financial_impact=format_decimal_2dp(unmatched_with_gst),
                    message=msg,
                )
            )

        # Delivery Note short-delivery check
        if dn_qty is not None and inv_qty > dn_qty:
            line_mismatch = True
            has_short_delivery = True
            short_qty = inv_qty - dn_qty
            over_base = _q2(short_qty * verified_unit_price)
            over_with_gst = _q2(over_base * (Decimal("1") + effective_line_gst_rate / HUNDRED))
            unit_word = "unit" if short_qty == Decimal("1") else "units"
            msg = f"{_fmt_qty(short_qty)} {unit_word} not delivered ({format_inr(over_with_gst)} with GST)"
            notes.append(msg)
            discrepancies.append(
                DiscrepancyItem(
                    code=DiscrepancyCode.QUANTITY_SHORT_DELIVERED,
                    field=f"line_items[{idx}].quantity",
                    expected=_fmt_qty(dn_qty),
                    actual=_fmt_qty(inv_qty),
                    financial_impact=format_decimal_2dp(over_with_gst),
                    message=msg,
                )
            )

        # PO quantity check
        if po_qty is not None and inv_qty > po_qty:
            line_mismatch = True
            excess_qty = inv_qty - po_qty
            excess_base = _q2(excess_qty * verified_unit_price)
            excess_with_gst = _q2(excess_base * (Decimal("1") + effective_line_gst_rate / HUNDRED))
            msg = (
                f"Invoiced qty {_fmt_qty(inv_qty)} exceeds PO qty {_fmt_qty(po_qty)} "
                f"({format_inr(excess_with_gst)} with GST)"
            )
            notes.append(msg)
            discrepancies.append(
                DiscrepancyItem(
                    code=DiscrepancyCode.QUANTITY_EXCEEDS_PO,
                    field=f"line_items[{idx}].quantity",
                    expected=_fmt_qty(po_qty),
                    actual=_fmt_qty(inv_qty),
                    financial_impact=format_decimal_2dp(excess_with_gst),
                    message=msg,
                )
            )

        # PO unit price check
        if po_unit_price is not None and inv_unit_price > po_unit_price:
            line_mismatch = True
            price_diff = inv_unit_price - po_unit_price
            qty_for_price = payable_qty if payable_qty > Decimal("0") else inv_qty
            price_over_base = _q2(qty_for_price * price_diff)
            price_over_with_gst = _q2(
                price_over_base * (Decimal("1") + effective_line_gst_rate / HUNDRED)
            )
            msg = (
                f"Unit price {format_inr(inv_unit_price)} exceeds PO price "
                f"{format_inr(po_unit_price)} ({format_inr(price_over_with_gst)} with GST)"
            )
            notes.append(msg)
            discrepancies.append(
                DiscrepancyItem(
                    code=DiscrepancyCode.UNIT_PRICE_EXCEEDS_PO,
                    field=f"line_items[{idx}].unit_price",
                    expected=format_decimal_2dp(po_unit_price),
                    actual=format_decimal_2dp(inv_unit_price),
                    financial_impact=format_decimal_2dp(price_over_with_gst),
                    message=msg,
                )
            )

        # Standalone invoice line math check
        if stated_line_raw is not None and stated_line_amt != expected_line_amt:
            line_mismatch = True
            line_diff = abs(stated_line_amt - expected_line_amt)
            msg = (
                f"Line {idx + 1} ('{inv_item.item_description}') amount billed "
                f"{format_inr(stated_line_amt)}, expected {format_inr(expected_line_amt)}"
            )
            notes.append(msg)
            discrepancies.append(
                DiscrepancyItem(
                    code=DiscrepancyCode.LINE_AMOUNT_MISMATCH,
                    field=f"line_items[{idx}].line_amount",
                    expected=format_decimal_2dp(expected_line_amt),
                    actual=format_decimal_2dp(stated_line_amt),
                    financial_impact=format_decimal_2dp(line_diff),
                    message=msg,
                )
            )

        line_over_base = max(ZERO, _q2(stated_line_amt - payable_line_amt))
        line_over_with_gst = _q2(
            line_over_base * (Decimal("1") + effective_line_gst_rate / HUNDRED)
        )

        line_comparisons.append(
            LineComparisonItem(
                line_index=idx,
                item_description=inv_item.item_description,
                po_qty=_fmt_qty(po_qty) if po_qty is not None else None,
                delivered_qty=_fmt_qty(dn_qty) if dn_qty is not None else None,
                printed_delivered_qty_if_overridden=(
                    dn_item.printed_quantity_if_overridden if dn_item is not None else None
                ),
                has_handwritten_override=(
                    bool(dn_item.has_handwritten_override)
                    if dn_item is not None
                    else bool(inv_item.has_handwritten_override)
                ),
                invoiced_qty=_fmt_qty(inv_qty),
                payable_qty=_fmt_qty(payable_qty),
                po_unit_price=format_decimal_2dp(po_unit_price) if po_unit_price is not None else None,
                invoiced_unit_price=format_decimal_2dp(inv_unit_price),
                verified_unit_price=format_decimal_2dp(verified_unit_price),
                stated_line_amount=format_decimal_2dp(stated_line_amt),
                expected_invoiced_line_amount=format_decimal_2dp(expected_line_amt),
                payable_line_amount=format_decimal_2dp(payable_line_amt),
                line_overbilled_base=format_decimal_2dp(line_over_base),
                line_overbilled_with_gst=format_decimal_2dp(line_over_with_gst),
                has_mismatch=line_mismatch,
                notes=notes,
            )
        )

    # Document-level standalone subtotal check
    has_subtotal_discrepancy = False
    if stated_subtotal is not None and stated_subtotal != expected_subtotal:
        has_subtotal_discrepancy = True
        sub_diff = abs(stated_subtotal - expected_subtotal)
        discrepancies.append(
            DiscrepancyItem(
                code=DiscrepancyCode.SUBTOTAL_MISMATCH,
                field="subtotal",
                expected=format_decimal_2dp(expected_subtotal),
                actual=format_decimal_2dp(stated_subtotal),
                financial_impact=format_decimal_2dp(sub_diff),
                message=(
                    f"Subtotal billed {format_inr(stated_subtotal)}, "
                    f"expected {format_inr(expected_subtotal)}"
                ),
            )
        )

    # Split GST checks (CGST / SGST / IGST)
    if has_split_tax:
        if cgst_raw is not None and sgst_raw is not None and _q2(cgst_raw) != _q2(sgst_raw):
            cgst_q = _q2(cgst_raw)
            sgst_q = _q2(sgst_raw)
            discrepancies.append(
                DiscrepancyItem(
                    code=DiscrepancyCode.TAX_SPLIT_MISMATCH,
                    field="cgst_amount/sgst_amount",
                    expected=format_decimal_2dp(cgst_q),
                    actual=format_decimal_2dp(sgst_q),
                    financial_impact=format_decimal_2dp(abs(cgst_q - sgst_q)),
                    message=f"CGST ({format_inr(cgst_q)}) does not equal SGST ({format_inr(sgst_q)})",
                )
            )
        if total_gst_raw is not None and split_sum != _q2(total_gst_raw):
            total_gst_q = _q2(total_gst_raw)
            discrepancies.append(
                DiscrepancyItem(
                    code=DiscrepancyCode.TAX_SPLIT_MISMATCH,
                    field="total_gst_amount",
                    expected=format_decimal_2dp(split_sum),
                    actual=format_decimal_2dp(total_gst_q),
                    financial_impact=format_decimal_2dp(abs(total_gst_q - split_sum)),
                    message=(
                        f"Tax split sum ({format_inr(split_sum)}) does not match "
                        f"total GST ({format_inr(total_gst_q)})"
                    ),
                )
            )

    # Expected GST on invoiced amounts
    expected_gst_on_invoiced: Decimal | None
    if has_per_line_gst and doc_gst_rate is None:
        expected_gst_on_invoiced = _q2(
            sum(
                (
                    _q2(amt * rate / HUNDRED)
                    for amt, rate in zip(pre_expected_line_amounts, line_gst_rates)
                ),
                ZERO,
            )
        )
    elif has_per_line_gst and any(
        parsed["gst_rate_percent"] is not None for parsed in parsed_inv_lines
    ):
        expected_gst_on_invoiced = _q2(
            sum(
                (
                    _q2(amt * rate / HUNDRED)
                    for amt, rate in zip(pre_expected_line_amounts, line_gst_rates)
                ),
                ZERO,
            )
        )
    elif doc_gst_rate is not None:
        expected_gst_on_invoiced = _q2(expected_subtotal * doc_gst_rate / HUNDRED)
    elif stated_gst is not None:
        expected_gst_on_invoiced = stated_gst
    else:
        expected_gst_on_invoiced = ZERO

    # GST mismatch check
    has_gst_discrepancy = False
    if stated_gst is not None and expected_gst_on_invoiced is not None:
        if stated_gst != expected_gst_on_invoiced:
            has_gst_discrepancy = True
            gst_diff = stated_gst - expected_gst_on_invoiced
            direction = "over" if gst_diff > ZERO else "under"
            unit_word = "unit" if total_invoiced_qty == Decimal("1") else "units"
            discrepancies.append(
                DiscrepancyItem(
                    code=DiscrepancyCode.GST_MISMATCH,
                    field="total_gst_amount",
                    expected=format_decimal_2dp(expected_gst_on_invoiced),
                    actual=format_decimal_2dp(stated_gst),
                    financial_impact=format_decimal_2dp(abs(gst_diff)),
                    message=(
                        f"GST billed {_fmt_amount_plain(stated_gst)}, should be "
                        f"{_fmt_amount_plain(expected_gst_on_invoiced)} on "
                        f"{_fmt_qty(total_invoiced_qty)} {unit_word} "
                        f"({format_inr(abs(gst_diff))} {direction})"
                    ),
                )
            )

    # Grand total math check
    effective_stated_subtotal = stated_subtotal if stated_subtotal is not None else expected_subtotal
    effective_stated_gst = stated_gst if stated_gst is not None else expected_gst_on_invoiced
    computed_from_stated = _q2(
        effective_stated_subtotal + effective_stated_gst - discount + shipping + round_off
    )
    computed_from_expected = _q2(
        expected_subtotal + expected_gst_on_invoiced - discount + shipping + round_off
    )

    if billed_total != computed_from_stated:
        gt_diff = abs(billed_total - computed_from_expected)
        discrepancies.append(
            DiscrepancyItem(
                code=DiscrepancyCode.GRAND_TOTAL_MISMATCH,
                field="grand_total",
                expected=format_decimal_2dp(computed_from_expected),
                actual=format_decimal_2dp(billed_total),
                financial_impact=format_decimal_2dp(gt_diff),
                message=(
                    f"Grand total billed {format_inr(billed_total)}, "
                    f"expected {format_inr(computed_from_expected)}"
                ),
            )
        )
    elif billed_total != computed_from_expected and not (
        has_subtotal_discrepancy or has_gst_discrepancy
    ):
        gt_diff = abs(billed_total - computed_from_expected)
        discrepancies.append(
            DiscrepancyItem(
                code=DiscrepancyCode.GRAND_TOTAL_MISMATCH,
                field="grand_total",
                expected=format_decimal_2dp(computed_from_expected),
                actual=format_decimal_2dp(billed_total),
                financial_impact=format_decimal_2dp(gt_diff),
                message=(
                    f"Grand total billed {format_inr(billed_total)}, "
                    f"expected {format_inr(computed_from_expected)}"
                ),
            )
        )

    # True payable computation
    payable_subtotal = _q2(sum(payable_line_amounts, ZERO))
    if has_per_line_gst and (
        doc_gst_rate is None
        or any(parsed["gst_rate_percent"] is not None for parsed in parsed_inv_lines)
    ):
        payable_gst = _q2(
            sum(
                (
                    _q2(amt * rate / HUNDRED)
                    for amt, rate in zip(payable_line_amounts, line_gst_rates)
                ),
                ZERO,
            )
        )
    elif doc_gst_rate is not None:
        payable_gst = _q2(payable_subtotal * doc_gst_rate / HUNDRED)
    elif stated_gst is not None and expected_subtotal > ZERO:
        payable_gst = _q2(payable_subtotal * stated_gst / expected_subtotal)
    else:
        payable_gst = ZERO

    payable_total = max(
        ZERO,
        _q2(payable_subtotal + payable_gst - discount + shipping + round_off),
    )
    total_overbilled = max(ZERO, _q2(billed_total - payable_total))

    # Build final status & EXPECTED.md-aligned summary_message
    if not discrepancies:
        status = VerificationStatus.APPROVED
        badge_label = "APPROVED"
        summary_message = f"APPROVED, total {format_inr(payable_total)}"
    else:
        status = VerificationStatus.FLAGGED
        badge_label = "FLAGGED"
        joined = "; ".join(d.message for d in discrepancies)
        if has_short_delivery:
            unit_word = "unit" if total_payable_qty == Decimal("1") else "units"
            summary_message = (
                f"FLAGGED: {joined}. Payable for {_fmt_qty(total_payable_qty)} {unit_word}: "
                f"{format_inr(payable_total)}; billed {format_inr(billed_total)}"
            )
        else:
            summary_message = (
                f"FLAGGED: {joined}. Payable: {format_inr(payable_total)}; "
                f"billed {format_inr(billed_total)}"
            )

    return VerificationSummary(
        status=status,
        badge_label=badge_label,
        is_duplicate=False,
        summary_message=summary_message,
        matching_mode=mode,
        stated_subtotal=(
            format_decimal_2dp(stated_subtotal) if stated_subtotal is not None else None
        ),
        expected_subtotal=format_decimal_2dp(expected_subtotal),
        gst_rate_percent=_fmt_qty(doc_gst_rate) if doc_gst_rate is not None else None,
        stated_gst=format_decimal_2dp(stated_gst) if stated_gst is not None else None,
        expected_gst_on_invoiced=format_decimal_2dp(expected_gst_on_invoiced),
        billed_total=format_decimal_2dp(billed_total),
        payable_subtotal=format_decimal_2dp(payable_subtotal),
        payable_gst=format_decimal_2dp(payable_gst),
        payable_total=format_decimal_2dp(payable_total),
        total_overbilled=format_decimal_2dp(total_overbilled),
        line_comparisons=line_comparisons,
        discrepancies=discrepancies,
        review_reasons=[],
    )
