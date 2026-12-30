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

from app.db.database import get_connection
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
        untrusted_customer_notes=row["customer_notes"] or "",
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

    # 2. Re-run eligibility rules in backend code (never trust caller-supplied amounts).
    eligibility = check_eligibility(
        CheckEligibilityInput(order_id=order_id, reason=params.reason),
        db_path=db_path,
    )
    if not eligibility.eligible:
        return ExecuteRefundOutput(
            executed=False,
            status="blocked",
            order_id=order_id,
            idempotency_key=idem_key,
            message="Refund blocked by backend policy engine: " + " ".join(eligibility.reasons),
            citations=eligibility.citations,
        )

    refund_id = f"REF-{uuid.uuid4().hex[:8].upper()}"
    now = _utc_now_iso()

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
            if params.action_type == "cancel_and_refund":
                conn.execute(
                    "UPDATE shipments SET status = 'canceled' WHERE order_id = ?",
                    (order_id,),
                )
                conn.execute(
                    "UPDATE orders SET order_status = 'canceled' WHERE order_id = ?",
                    (order_id,),
                )
            elif eligibility.total_refund_amount >= eligibility.remaining_refundable:
                conn.execute(
                    "UPDATE orders SET order_status = 'refunded' WHERE order_id = ?",
                    (order_id,),
                )
            conn.commit()
    except sqlite3.IntegrityError:
        # Handles concurrent double-click race hitting UNIQUE(idempotency_key)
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
            message="Duplicate request blocked by database UNIQUE idempotency key.",
            citations=["POL-01 §3.2"],
        )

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
        message=(
            f"Refund {refund_id} settled for ${eligibility.total_refund_amount:.2f} "
            f"(SLA: {eligibility.processing_sla_days})."
        ),
        citations=eligibility.citations,
    )
