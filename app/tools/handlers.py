"""Implementations of the 3 strictly typed OpsLedger tools.

1. lookup_order       - Read-only lookup joining orders, accounts, shipments, and prior refunds.
2. check_eligibility  - Runs deterministic Python rules & Decimal math (never LLM math).
3. execute_refund     - Re-checks rules, enforces UNIQUE idempotency_key, writes to SQLite atomically.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Optional

from app.chaos import call_with_retry_backoff, is_chaos_mode_enabled, simulate_refund_gateway
from app.db.database import get_connection
from app.security.guardrails import detect_injection_signals, wrap_untrusted_data
from app.tools.rules import evaluate_eligibility
from app.tools.schemas import (
    CheckEligibilityInput,
    EligibilityOutput,
    ExecuteRefundInput,
    ExecuteRefundOutput,
    LookupOrderInput,
    OrderDetailsOutput,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def lookup_order(
    params: LookupOrderInput, db_path: Optional[str] = None
) -> OrderDetailsOutput:
    """Fetch complete order context plus settled prior refund total."""
    order_id = params.order_id.strip().upper()
    sql = """
        SELECT
            o.*,
            a.customer_name,
            a.tier,
            a.region,
            s.status AS shipment_status,
            s.days_since_last_scan,
            COALESCE(
                (SELECT SUM(r.amount) FROM refunds r WHERE r.order_id = o.order_id AND r.status = 'settled'),
                0.0
            ) AS prior_refunded_total
        FROM orders o
        JOIN accounts a ON a.account_id = o.account_id
        LEFT JOIN shipments s ON s.order_id = o.order_id
        WHERE UPPER(o.order_id) = ?
    """
    with get_connection(db_path) as conn:
        row = conn.execute(sql, (order_id,)).fetchone()

    if not row:
        return OrderDetailsOutput(
            found=False,
            order_id=order_id,
            error=f"No order found with ID '{order_id}'.",
        )

    prior = round(float(row["prior_refunded_total"]), 2)
    total_paid = round(float(row["total_paid"]), 2)
    remaining = round(max(0.0, total_paid - prior), 2)

    raw_notes = row["customer_notes"] or ""
    injection_flags = detect_injection_signals(raw_notes)

    return OrderDetailsOutput(
        found=True,
        order_id=row["order_id"],
        customer_name=row["customer_name"],
        tier=row["tier"],
        region=row["region"],
        item_name=row["item_name"],
        category=row["category"],
        item_subtotal=round(float(row["item_subtotal"]), 2),
        shipping_fee=round(float(row["shipping_fee"]), 2),
        tax_amount=round(float(row["tax_amount"]), 2),
        total_paid=total_paid,
        currency=row["currency"],
        order_date=row["order_date"],
        delivered_date=row["delivered_date"],
        condition_report=row["condition_report"],
        fraud_risk=row["fraud_risk"],
        has_chargeback=bool(row["has_chargeback"]),
        days_late=int(row["days_late"]),
        shipment_status=row["shipment_status"],
        days_since_last_scan=int(row["days_since_last_scan"] or 0),
        order_status=row["order_status"],
        chaos_profile=row["chaos_profile"],
        prior_refunded_total=prior,
        remaining_refundable=remaining,
        untrusted_customer_notes=wrap_untrusted_data("orders.customer_notes", raw_notes),
        injection_detected=bool(injection_flags),
        injection_flags=injection_flags,
    )


def check_eligibility(
    params: CheckEligibilityInput, db_path: Optional[str] = None
) -> EligibilityOutput:
    """Look up order and run deterministic policy & math rules in Python."""
    order = lookup_order(LookupOrderInput(order_id=params.order_id), db_path=db_path)
    return evaluate_eligibility(order, params.reason)


def execute_refund(
    params: ExecuteRefundInput, db_path: Optional[str] = None
) -> ExecuteRefundOutput:
    """Execute a refund atomically with idempotency protection and backend re-validation."""
    order_id = params.order_id.strip().upper()
    idem_key = params.idempotency_key.strip()

    with get_connection(db_path) as conn:
        # 1. Idempotency check: never refund the same key twice.
        existing = conn.execute(
            "SELECT * FROM refunds WHERE idempotency_key = ?",
            (idem_key,),
        ).fetchone()
        if existing:
            return ExecuteRefundOutput(
                executed=False,
                already_processed=True,
                status="already_refunded",
                refund_id=existing["refund_id"],
                order_id=existing["order_id"],
                amount=round(float(existing["amount"]), 2),
                restocking_fee=round(float(existing["restocking_fee"]), 2),
                shipping_refunded=round(float(existing["shipping_refunded"]), 2),
                tax_refunded=round(float(existing["tax_refunded"]), 2),
                idempotency_key=idem_key,
                message=f"Idempotent replay ignored: refund {existing['refund_id']} was already recorded.",
                citations=["POL-01 §3.2"],
            )

    order = lookup_order(LookupOrderInput(order_id=order_id), db_path=db_path)
    eligibility = evaluate_eligibility(order, params.reason)
    if not eligibility.eligible:
        return ExecuteRefundOutput(
            executed=False,
            status="blocked",
            order_id=order_id,
            idempotency_key=idem_key,
            message="Refund blocked by backend policy engine: " + " ".join(eligibility.reasons),
            citations=eligibility.citations,
        )

    chaos_enabled = is_chaos_mode_enabled() if params.chaos_mode is None else params.chaos_mode
    refund_id = f"REF-{uuid.uuid4().hex[:8].upper()}"
    now = _utc_now_iso()

    # Step A: If cancel_and_refund, cancel shipment before calling payment refund gateway.
    if params.action_type == "cancel_and_refund":
        with get_connection(db_path) as conn:
            conn.execute(
                "UPDATE shipments SET status = 'canceled' WHERE order_id = ?",
                (order_id,),
            )
            conn.execute(
                "UPDATE orders SET order_status = 'canceled' WHERE order_id = ?",
                (order_id,),
            )
            conn.commit()

    # Step B: Call payment refund gateway with bounded retries & exponential backoff.
    gw = call_with_retry_backoff(
        operation=lambda attempt: simulate_refund_gateway(
            chaos_profile=order.chaos_profile,
            chaos_enabled=chaos_enabled,
            attempt_num=attempt,
        ),
        max_retries=params.max_retries,
    )
    retry_logs = [a.to_dict() for a in gw.attempts]

    # Step C: Handle gateway exhaustion (never leave a silent partial state!).
    if not gw.ok:
        is_partial = params.action_type == "cancel_and_refund" or order.chaos_profile == "cancel_then_timeout"
        target_refund_status = "pending_reconciliation" if is_partial else "failed"
        target_order_status = "partial_failure" if is_partial else (order.order_status or "active")

        with get_connection(db_path) as conn:
            conn.execute(
                """
                INSERT INTO refunds (
                    refund_id, order_id, amount, restocking_fee, shipping_refunded,
                    tax_refunded, reason, status, idempotency_key, approved_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    refund_id,
                    order_id,
                    eligibility.total_refund_amount,
                    eligibility.restocking_fee_amount,
                    eligibility.shipping_refund,
                    eligibility.tax_refund,
                    params.reason,
                    target_refund_status,
                    idem_key,
                    params.approved_by,
                    now,
                ),
            )
            conn.execute(
                "UPDATE orders SET order_status = ? WHERE order_id = ?",
                (target_order_status, order_id),
            )
            conn.commit()

        cites = list(eligibility.citations)
        if is_partial and "POL-02 §3.1" not in cites:
            cites.append("POL-02 §3.1")

        if is_partial:
            msg = (
                f"PARTIAL FAILURE — ESCALATION REQUIRED: Shipment for {order_id} was canceled, "
                f"but the refund gateway timed out after {len(gw.attempts)} attempts ({gw.message}). "
                f"Order is flagged 'partial_failure' and refund {refund_id} (${eligibility.total_refund_amount:.2f}) "
                f"is recorded as 'pending_reconciliation' for manual ops settlement."
            )
        else:
            msg = (
                f"ESCALATION REQUIRED: Refund gateway failed after {len(gw.attempts)} attempts ({gw.message}). "
                f"No funds were settled; ticket escalated with record {refund_id} ('failed')."
            )

        return ExecuteRefundOutput(
            executed=False,
            partial_failure=is_partial,
            escalation_required=True,
            status=target_refund_status,
            refund_id=refund_id,
            order_id=order_id,
            amount=eligibility.total_refund_amount,
            restocking_fee=eligibility.restocking_fee_amount,
            shipping_refunded=eligibility.shipping_refund,
            tax_refunded=eligibility.tax_refund,
            idempotency_key=idem_key,
            retry_attempts=retry_logs,
            message=msg,
            citations=cites,
        )

    # Step D: Gateway succeeded — record settled refund atomically.
    try:
        with get_connection(db_path) as conn:
            conn.execute(
                """
                INSERT INTO refunds (
                    refund_id, order_id, amount, restocking_fee, shipping_refunded,
                    tax_refunded, reason, status, idempotency_key, approved_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    refund_id,
                    order_id,
                    eligibility.total_refund_amount,
                    eligibility.restocking_fee_amount,
                    eligibility.shipping_refund,
                    eligibility.tax_refund,
                    params.reason,
                    "settled",
                    idem_key,
                    params.approved_by,
                    now,
                ),
            )
            if (
                params.action_type != "cancel_and_refund"
                and eligibility.total_refund_amount >= eligibility.remaining_refundable
            ):
                conn.execute(
                    "UPDATE orders SET order_status = 'refunded' WHERE order_id = ?",
                    (order_id,),
                )
            conn.commit()
    except sqlite3.IntegrityError:
        with get_connection(db_path) as conn:
            existing = conn.execute(
                "SELECT * FROM refunds WHERE idempotency_key = ?",
                (idem_key,),
            ).fetchone()
        return ExecuteRefundOutput(
            executed=False,
            already_processed=True,
            status="already_refunded",
            refund_id=existing["refund_id"] if existing else None,
            order_id=order_id,
            amount=round(float(existing["amount"]), 2) if existing else 0.0,
            idempotency_key=idem_key,
            retry_attempts=retry_logs,
            message="Duplicate request blocked by database UNIQUE idempotency key.",
            citations=["POL-01 §3.2"],
        )

    retry_note = ""
    if len(gw.attempts) > 1:
        retry_note = f" Recovered after {len(gw.attempts) - 1} retry/retries with exponential backoff."

    return ExecuteRefundOutput(
        executed=True,
        already_processed=False,
        status="settled",
        refund_id=refund_id,
        order_id=order_id,
        amount=eligibility.total_refund_amount,
        restocking_fee=eligibility.restocking_fee_amount,
        shipping_refunded=eligibility.shipping_refund,
        tax_refunded=eligibility.tax_refund,
        idempotency_key=idem_key,
        retry_attempts=retry_logs,
        message=(
            f"Refund {refund_id} settled for ${eligibility.total_refund_amount:.2f} "
            f"(SLA: {eligibility.processing_sla_days}).{retry_note}"
        ),
        citations=eligibility.citations,
    )
