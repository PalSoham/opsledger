"""Human-in-the-loop pending approval workflow for data-changing actions."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Optional

from app.db.database import get_connection
from app.tools.handlers import check_eligibility, execute_refund
from app.tools.schemas import CheckEligibilityInput, ExecuteRefundInput, RefundReason


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def create_pending_approval(
    session_id: str,
    order_id: str,
    reason: RefundReason,
    db_path: Optional[str] = None,
) -> dict:
    """Create a pending approval row using backend-computed amounts and a fresh idempotency key."""
    eligibility = check_eligibility(
        CheckEligibilityInput(order_id=order_id, reason=reason),
        db_path=db_path,
    )
    if not eligibility.eligible:
        return {
            "created": False,
            "decision": eligibility.decision,
            "message": "Action cannot be queued for approval: " + " ".join(eligibility.reasons),
            "citations": eligibility.citations,
        }

    approval_id = f"APR-{uuid.uuid4().hex[:8].upper()}"
    idem_key = f"idem-{order_id.upper()}-{reason}-{uuid.uuid4().hex[:8]}"
    now = _utc_now_iso()

    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO pending_approvals (
                approval_id, session_id, order_id, action_type, reason,
                calculated_amount, restocking_fee, shipping_refunded, tax_refunded,
                idempotency_key, policy_citations_json, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
            """,
            (
                approval_id,
                session_id,
                order_id.upper(),
                eligibility.action_type,
                reason,
                eligibility.total_refund_amount,
                eligibility.restocking_fee_amount,
                eligibility.shipping_refund,
                eligibility.tax_refund,
                idem_key,
                json.dumps(eligibility.citations),
                now,
            ),
        )
        conn.commit()

    return {
        "created": True,
        "approval_id": approval_id,
        "order_id": order_id.upper(),
        "action_type": eligibility.action_type,
        "reason": reason,
        "calculated_amount": eligibility.total_refund_amount,
        "restocking_fee": eligibility.restocking_fee_amount,
        "shipping_refunded": eligibility.shipping_refund,
        "tax_refunded": eligibility.tax_refund,
        "idempotency_key": idem_key,
        "policy_citations": eligibility.citations,
        "status": "pending",
    }


def confirm_approval(
    approval_id: str,
    approved_by: str = "human_operator",
    chaos_mode: Optional[bool] = None,
    max_retries: int = 2,
    db_path: Optional[str] = None,
) -> dict:
    """Confirm a pending approval and execute the refund with its stored idempotency key."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM pending_approvals WHERE approval_id = ?",
            (approval_id,),
        ).fetchone()
    if not row:
        return {"ok": False, "error": f"Approval '{approval_id}' not found."}
    if row["status"] == "rejected":
        return {"ok": False, "error": f"Approval '{approval_id}' was already rejected."}

    # Even if clicked twice after execution, execute_refund returns idempotent replay safely.
    result = execute_refund(
        ExecuteRefundInput(
            order_id=row["order_id"],
            reason=row["reason"],
            idempotency_key=row["idempotency_key"],
            approved_by=approved_by,
            action_type=row["action_type"],
            chaos_mode=chaos_mode,
            max_retries=max_retries,
        ),
        db_path=db_path,
    )

    new_status = "executed" if (result.executed or result.already_processed) else "failed"
    with get_connection(db_path) as conn:
        conn.execute(
            "UPDATE pending_approvals SET status = ? WHERE approval_id = ?",
            (new_status, approval_id),
        )
        conn.commit()

    return {
        "ok": result.executed or result.already_processed,
        "approval_id": approval_id,
        "result": result.model_dump(),
    }


def reject_approval(approval_id: str, db_path: Optional[str] = None) -> dict:
    """Reject a pending approval without changing any order or refund records."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT status FROM pending_approvals WHERE approval_id = ?",
            (approval_id,),
        ).fetchone()
        if not row:
            return {"ok": False, "error": f"Approval '{approval_id}' not found."}
        if row["status"] == "executed":
            return {"ok": False, "error": "Cannot reject an approval that was already executed."}
        conn.execute(
            "UPDATE pending_approvals SET status = 'rejected' WHERE approval_id = ?",
            (approval_id,),
        )
        conn.commit()
    return {"ok": True, "approval_id": approval_id, "status": "rejected"}
