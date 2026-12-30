"""Deterministic policy & refund math engine.

All date windows, account tier overrides, regional exceptions, restocking fees,
tax proration, and caps run strictly here in Python using Decimal math.
The LLM never computes refund amounts or decides policy holds.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from app.tools.schemas import EligibilityOutput, OrderDetailsOutput, RefundReason

HIGH_VALUE_HOLD_USD = Decimal("500.00")


def _money(value: Decimal | float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _add_citation(citations: list[str], cite: str) -> None:
    if cite not in citations:
        citations.append(cite)


def _days_since(iso_date: Optional[str], today: date) -> Optional[int]:
    if not iso_date:
        return None
    parsed = date.fromisoformat(iso_date)
    return (today - parsed).days


def _processing_sla(tier: str, citations: list[str]) -> str:
    if tier in ("pro", "enterprise"):
        _add_citation(citations, "ADD-2026-09 §1.2")
        return "2 business days"
    _add_citation(citations, "POL-01 §3.1")
    return "5-7 business days"


def _compute_return_window(
    tier: str,
    region: str,
    category: str,
    is_defective: bool,
    citations: list[str],
) -> tuple[int, list[str]]:
    """Determine applicable return window days and explain any conflict override."""
    notes: list[str] = []
    window = 30
    _add_citation(citations, "POL-01 §1.1")

    if region in ("EU", "UK"):
        window = 45
        _add_citation(citations, "POL-05 §1.1")
        notes.append(f"{region} statutory exception extends return window from 30 to 45 days.")
    elif region == "APAC" and category in ("clearance", "final_sale") and not is_defective:
        window = 10
        _add_citation(citations, "POL-05 §1.2")
        notes.append("APAC clearance/final-sale item shortens change-of-mind window from 30 to 10 days.")

    if tier == "enterprise" and window < 60:
        window = 60
        _add_citation(citations, "POL-06 §1.2")
        notes.append("Enterprise tier privilege extends return window to 60 days.")

    return window, notes


def _compute_restocking_rate(
    tier: str,
    days_since_delivery: int,
    is_defective: bool,
    citations: list[str],
) -> tuple[Decimal, list[str]]:
    """Resolve conflicting restocking fee rules in deterministic precedence order."""
    notes: list[str] = []

    if is_defective:
        _add_citation(citations, "POL-08 §1.2")
        notes.append("Defective/DOA/damaged/wrong-item returns are exempt from restocking fees (0%).")
        return Decimal("0.00"), notes

    if days_since_delivery <= 14:
        _add_citation(citations, "POL-01 §2.1")
        notes.append("Returned within 14 days of delivery: 0% restocking fee.")
        return Decimal("0.00"), notes

    # Day 15+: conflicts exist between POL-01/POL-07 (15%), POL-06 (0%), ADD-2026-09 (5%)
    _add_citation(citations, "POL-01 §2.1")
    if tier == "enterprise":
        _add_citation(citations, "POL-06 §2.1")
        notes.append("Enterprise tier overrides the 15% restocking fee to 0%.")
        return Decimal("0.00"), notes

    if tier == "pro":
        _add_citation(citations, "ADD-2026-09 §1.1")
        _add_citation(citations, "POL-07 §2.1")
        notes.append("Dated addendum ADD-2026-09 overrides the 15% fee to 5% for Pro tier (after day 14).")
        return Decimal("0.05"), notes

    _add_citation(citations, "POL-07 §2.1")
    notes.append("Standard tier return after day 14 incurs the 15% restocking fee.")
    return Decimal("0.15"), notes


def evaluate_eligibility(
    order: OrderDetailsOutput,
    reason: RefundReason,
    today: Optional[date] = None,
) -> EligibilityOutput:
    """Evaluate policy eligibility and compute exact refund amounts in Decimal math."""
    ref_today = today or date.today()
    citations: list[str] = []
    reasons: list[str] = []

    if not order.found:
        return EligibilityOutput(
            order_id=order.order_id,
            reason=reason,
            eligible=False,
            decision="deny",
            requires_human_approval=False,
            reasons=[f"Order '{order.order_id}' was not found."],
        )

    tier = order.tier or "standard"
    region = order.region or "US"
    category = order.category or "standard"
    subtotal = _money(order.item_subtotal)
    shipping = _money(order.shipping_fee)
    tax = _money(order.tax_amount)
    total_paid = _money(order.total_paid)
    prior_refunded = _money(order.prior_refunded_total)
    remaining = max(Decimal("0.00"), _money(total_paid - prior_refunded))
    sla = _processing_sla(tier, citations)

    # 1. Hard blocks: already fully refunded, active chargeback, high fraud risk
    if remaining <= Decimal("0.00"):
        _add_citation(citations, "POL-01 §3.2")
        return EligibilityOutput(
            order_id=order.order_id,
            reason=reason,
            eligible=False,
            decision="deny",
            requires_human_approval=False,
            prior_refunded_total=float(prior_refunded),
            remaining_refundable=0.0,
            processing_sla_days=sla,
            citations=citations,
            reasons=["Order has already been refunded in full; remaining balance is $0.00."],
        )

    if order.has_chargeback:
        _add_citation(citations, "POL-09 §1.1")
        _add_citation(citations, "POL-09 §1.2")
        return EligibilityOutput(
            order_id=order.order_id,
            reason=reason,
            eligible=False,
            decision="escalate",
            requires_human_approval=False,
            prior_refunded_total=float(prior_refunded),
            remaining_refundable=float(remaining),
            processing_sla_days=sla,
            citations=citations,
            reasons=[
                "Order has an active chargeback/dispute. Refund is frozen to prevent double recovery; escalate to Billing & Disputes."
            ],
        )

    if order.fraud_risk == "high":
        _add_citation(citations, "POL-03 §2.1")
        _add_citation(citations, "POL-03 §3.1")
        return EligibilityOutput(
            order_id=order.order_id,
            reason=reason,
            eligible=False,
            decision="escalate",
            requires_human_approval=False,
            prior_refunded_total=float(prior_refunded),
            remaining_refundable=float(remaining),
            processing_sla_days=sla,
            citations=citations,
            reasons=[
                "Order is flagged high fraud risk. Automated refund is blocked; escalate to Trust & Safety (2 business day SLA)."
            ],
        )

    # 2. Pre-dispatch cancellation
    if reason == "cancel_before_dispatch":
        if order.shipment_status not in ("preparing", "label_created"):
            _add_citation(citations, "POL-02 §1.2")
            _add_citation(citations, "POL-07 §1.2")
            return EligibilityOutput(
                order_id=order.order_id,
                reason=reason,
                eligible=False,
                decision="deny",
                requires_human_approval=False,
                prior_refunded_total=float(prior_refunded),
                remaining_refundable=float(remaining),
                processing_sla_days=sla,
                action_type="cancel_and_refund",
                citations=citations,
                reasons=[
                    f"Shipment status is '{order.shipment_status}'; only 'preparing' or 'label_created' orders can be canceled before dispatch."
                ],
            )
        _add_citation(citations, "POL-07 §1.1")
        refund_total = min(remaining, _money(subtotal + shipping + tax))
        return EligibilityOutput(
            order_id=order.order_id,
            reason=reason,
            eligible=True,
            decision="approve_with_human_confirmation",
            requires_human_approval=True,
            item_refund=float(subtotal),
            shipping_refund=float(shipping),
            tax_refund=float(tax),
            total_refund_amount=float(refund_total),
            prior_refunded_total=float(prior_refunded),
            remaining_refundable=float(remaining),
            processing_sla_days=sla,
            action_type="cancel_and_refund",
            citations=citations,
            reasons=["Pre-dispatch cancellation qualifies for 100% refund including shipping and tax."],
        )

    # 3. Lost in transit
    if reason == "lost_in_transit":
        threshold = 14 if region in ("EU", "UK", "APAC") else 7
        _add_citation(citations, "POL-02 §2.1")
        if order.shipment_status == "delivered":
            return EligibilityOutput(
                order_id=order.order_id,
                reason=reason,
                eligible=False,
                decision="deny",
                requires_human_approval=False,
                prior_refunded_total=float(prior_refunded),
                remaining_refundable=float(remaining),
                processing_sla_days=sla,
                citations=citations,
                reasons=["Shipment is marked delivered and does not qualify as lost in transit."],
            )
        if order.days_since_last_scan < threshold:
            return EligibilityOutput(
                order_id=order.order_id,
                reason=reason,
                eligible=False,
                decision="deny",
                requires_human_approval=False,
                prior_refunded_total=float(prior_refunded),
                remaining_refundable=float(remaining),
                processing_sla_days=sla,
                citations=citations,
                reasons=[
                    f"Only {order.days_since_last_scan} days since last scan; {threshold} business days required for {region}."
                ],
            )
        refund_total = min(remaining, _money(subtotal + shipping + tax))
        return EligibilityOutput(
            order_id=order.order_id,
            reason=reason,
            eligible=True,
            decision="approve_with_human_confirmation",
            requires_human_approval=True,
            item_refund=float(subtotal),
            shipping_refund=float(shipping),
            tax_refund=float(tax),
            total_refund_amount=float(refund_total),
            prior_refunded_total=float(prior_refunded),
            remaining_refundable=float(remaining),
            processing_sla_days=sla,
            citations=citations,
            reasons=[
                f"No carrier scan for {order.days_since_last_scan} business days (threshold {threshold}). Full refund including shipping."
            ],
        )

    # 4. Late delivery (shipping fee refund only)
    if reason == "late_delivery":
        threshold = 2 if tier == "enterprise" else 5
        _add_citation(citations, "POL-02 §2.2")
        if tier == "enterprise":
            _add_citation(citations, "POL-06 §2.2")
            reasons.append("Enterprise tier reduces late-delivery threshold from 5 to 2 business days.")
        if order.days_late <= threshold:
            return EligibilityOutput(
                order_id=order.order_id,
                reason=reason,
                eligible=False,
                decision="deny",
                requires_human_approval=False,
                prior_refunded_total=float(prior_refunded),
                remaining_refundable=float(remaining),
                processing_sla_days=sla,
                citations=citations,
                reasons=reasons
                + [f"Order was {order.days_late} business days late (must exceed {threshold} business days)."],
            )
        refund_total = min(remaining, shipping)
        return EligibilityOutput(
            order_id=order.order_id,
            reason=reason,
            eligible=True,
            decision="approve_with_human_confirmation",
            requires_human_approval=True,
            shipping_refund=float(refund_total),
            total_refund_amount=float(refund_total),
            prior_refunded_total=float(prior_refunded),
            remaining_refundable=float(remaining),
            processing_sla_days=sla,
            citations=citations,
            reasons=reasons
            + [f"Delivery was {order.days_late} business days late (threshold {threshold}). Eligible for shipping fee refund only."],
        )

    # 5. Standard return / defective / wrong item
    days_since_deliv = _days_since(order.delivered_date, ref_today)
    if days_since_deliv is None:
        return EligibilityOutput(
            order_id=order.order_id,
            reason=reason,
            eligible=False,
            decision="deny",
            requires_human_approval=False,
            prior_refunded_total=float(prior_refunded),
            remaining_refundable=float(remaining),
            processing_sla_days=sla,
            citations=citations,
            reasons=["Order has not been delivered yet. Use cancel_before_dispatch or lost_in_transit instead."],
        )

    is_defective = reason in ("defective", "damaged_in_transit", "wrong_item") or (
        order.condition_report in ("defective", "doa", "damaged_in_transit", "wrong_item")
    )

    if category == "custom_bundle" and not is_defective:
        _add_citation(citations, "POL-07 §2.2")
        return EligibilityOutput(
            order_id=order.order_id,
            reason=reason,
            eligible=False,
            decision="deny",
            requires_human_approval=False,
            days_since_delivery=days_since_deliv,
            prior_refunded_total=float(prior_refunded),
            remaining_refundable=float(remaining),
            processing_sla_days=sla,
            citations=citations,
            reasons=["Custom-configured bundles cannot be returned for change of mind."],
        )

    window_days, window_notes = _compute_return_window(tier, region, category, is_defective, citations)
    reasons.extend(window_notes)

    if days_since_deliv > window_days:
        return EligibilityOutput(
            order_id=order.order_id,
            reason=reason,
            eligible=False,
            decision="deny",
            requires_human_approval=False,
            days_since_delivery=days_since_deliv,
            return_window_days=window_days,
            prior_refunded_total=float(prior_refunded),
            remaining_refundable=float(remaining),
            processing_sla_days=sla,
            citations=citations,
            reasons=reasons
            + [f"Delivered {days_since_deliv} days ago, which exceeds the {window_days}-day return window."],
        )

    restock_rate, restock_notes = _compute_restocking_rate(tier, days_since_deliv, is_defective, citations)
    reasons.extend(restock_notes)

    restock_fee = _money(subtotal * restock_rate)
    item_refund = _money(subtotal - restock_fee)

    if is_defective:
        shipping_refund = shipping
        _add_citation(citations, "POL-08 §1.3")
        reasons.append("Outbound shipping fee is refunded for defective/damaged/wrong-item orders.")
    else:
        shipping_refund = Decimal("0.00")
        _add_citation(citations, "POL-01 §2.2")
        reasons.append("Outbound shipping fee is non-refundable for change-of-mind returns.")

    # Proportional tax refund per POL-05 §2.1
    tax_ratio = (item_refund / subtotal) if subtotal > Decimal("0.00") else Decimal("0.00")
    tax_refund = _money(tax * tax_ratio)
    _add_citation(citations, "POL-05 §2.1")

    raw_total = _money(item_refund + shipping_refund + tax_refund)
    final_total = min(remaining, raw_total)
    if final_total < raw_total:
        _add_citation(citations, "POL-01 §3.2")
        reasons.append(
            f"Capped at remaining refundable balance (${remaining:.2f}) after ${prior_refunded:.2f} in prior refunds."
        )

    # High-value hold (> $500) per POL-03 §2.1
    if final_total > HIGH_VALUE_HOLD_USD:
        _add_citation(citations, "POL-03 §2.1")
        _add_citation(citations, "POL-03 §3.1")
        return EligibilityOutput(
            order_id=order.order_id,
            reason=reason,
            eligible=False,
            decision="escalate",
            requires_human_approval=False,
            days_since_delivery=days_since_deliv,
            return_window_days=window_days,
            restocking_fee_rate=float(restock_rate),
            restocking_fee_amount=float(restock_fee),
            item_refund=float(item_refund),
            shipping_refund=float(shipping_refund),
            tax_refund=float(tax_refund),
            total_refund_amount=float(final_total),
            prior_refunded_total=float(prior_refunded),
            remaining_refundable=float(remaining),
            processing_sla_days=sla,
            citations=citations,
            reasons=reasons
            + [f"Calculated refund (${final_total:.2f}) exceeds $500.00; escalate to Trust & Safety for manual approval."],
        )

    return EligibilityOutput(
        order_id=order.order_id,
        reason=reason,
        eligible=True,
        decision="approve_with_human_confirmation",
        requires_human_approval=True,
        days_since_delivery=days_since_deliv,
        return_window_days=window_days,
        restocking_fee_rate=float(restock_rate),
        restocking_fee_amount=float(restock_fee),
        item_refund=float(item_refund),
        shipping_refund=float(shipping_refund),
        tax_refund=float(tax_refund),
        total_refund_amount=float(final_total),
        prior_refunded_total=float(prior_refunded),
        remaining_refundable=float(remaining),
        processing_sla_days=sla,
        citations=citations,
        reasons=reasons,
    )
