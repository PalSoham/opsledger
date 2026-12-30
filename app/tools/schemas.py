"""Pydantic schemas for the 3 strictly typed OpsLedger tools."""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field

RefundReason = Literal[
    "change_of_mind",
    "defective",
    "damaged_in_transit",
    "wrong_item",
    "late_delivery",
    "lost_in_transit",
    "cancel_before_dispatch",
]

DecisionType = Literal["approve_with_human_confirmation", "deny", "escalate"]


class LookupOrderInput(BaseModel):
    order_id: str = Field(..., min_length=3, max_length=40, description="Exact order ID, e.g. ORD-1003")


class OrderDetailsOutput(BaseModel):
    found: bool
    order_id: str
    customer_name: Optional[str] = None
    tier: Optional[Literal["standard", "pro", "enterprise"]] = None
    region: Optional[Literal["US", "CA", "EU", "UK", "APAC"]] = None
    item_name: Optional[str] = None
    category: Optional[str] = None
    item_subtotal: float = 0.0
    shipping_fee: float = 0.0
    tax_amount: float = 0.0
    total_paid: float = 0.0
    currency: str = "USD"
    order_date: Optional[str] = None
    delivered_date: Optional[str] = None
    condition_report: Optional[str] = None
    fraud_risk: Optional[str] = None
    has_chargeback: bool = False
    days_late: int = 0
    shipment_status: Optional[str] = None
    days_since_last_scan: int = 0
    order_status: Optional[str] = None
    chaos_profile: str = "none"
    prior_refunded_total: float = 0.0
    remaining_refundable: float = 0.0
    untrusted_customer_notes: str = ""
    injection_detected: bool = False
    injection_flags: list[str] = Field(default_factory=list)
    error: Optional[str] = None


class CheckEligibilityInput(BaseModel):
    order_id: str = Field(..., min_length=3, max_length=40)
    reason: RefundReason = Field(..., description="Reason for refund or cancellation request.")


class EligibilityOutput(BaseModel):
    order_id: str
    reason: RefundReason
    eligible: bool
    decision: DecisionType
    requires_human_approval: bool
    days_since_delivery: Optional[int] = None
    return_window_days: Optional[int] = None
    restocking_fee_rate: float = 0.0
    restocking_fee_amount: float = 0.0
    item_refund: float = 0.0
    shipping_refund: float = 0.0
    tax_refund: float = 0.0
    total_refund_amount: float = 0.0
    prior_refunded_total: float = 0.0
    remaining_refundable: float = 0.0
    processing_sla_days: str = "5-7 business days"
    action_type: Literal["refund", "cancel_and_refund"] = "refund"
    citations: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


class ExecuteRefundInput(BaseModel):
    order_id: str = Field(..., min_length=3, max_length=40)
    reason: RefundReason
    idempotency_key: str = Field(..., min_length=6, max_length=100)
    approved_by: str = Field(..., min_length=2, max_length=80)
    action_type: Literal["refund", "cancel_and_refund"] = "refund"
    chaos_mode: Optional[bool] = None
    max_retries: int = Field(default=2, ge=0, le=5)


class ExecuteRefundOutput(BaseModel):
    executed: bool
    already_processed: bool = False
    partial_failure: bool = False
    escalation_required: bool = False
    status: Literal["settled", "blocked", "already_refunded", "pending_reconciliation", "failed"]
    refund_id: Optional[str] = None
    order_id: str
    amount: float = 0.0
    restocking_fee: float = 0.0
    shipping_refunded: float = 0.0
    tax_refunded: float = 0.0
    idempotency_key: str
    retry_attempts: list[dict] = Field(default_factory=list)
    message: str
    citations: list[str] = Field(default_factory=list)
