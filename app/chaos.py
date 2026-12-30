"""Chaos Mode state and bounded retry/backoff simulator.

Supports the 2 fixed test orders required by OpsLedger:
- ORD-CHAOS-503: temporary 503 outage on attempts 1 and 2, recovers on attempt 3
  (or escalates cleanly if max_retries is exhausted).
- ORD-CHAOS-TIMEOUT: shipment cancels first, then refund gateway times out on
  every attempt, leaving an explicit 'partial_failure' / 'pending_reconciliation'
  record with an escalation alert (never a silent half-finished state).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

# Global toggle controlled by the UI switch (requests can also override per call).
_chaos_mode_enabled: bool = False


def is_chaos_mode_enabled() -> bool:
    return _chaos_mode_enabled


def set_chaos_mode(enabled: bool) -> bool:
    global _chaos_mode_enabled
    _chaos_mode_enabled = bool(enabled)
    return _chaos_mode_enabled


@dataclass
class RetryAttempt:
    attempt: int
    status: str
    detail: str
    backoff_seconds: float = 0.0

    def to_dict(self) -> dict:
        return {
            "attempt": self.attempt,
            "status": self.status,
            "detail": self.detail,
            "backoff_seconds": self.backoff_seconds,
        }


@dataclass
class GatewayResult:
    ok: bool
    status_code: int
    message: str
    attempts: list[RetryAttempt] = field(default_factory=list)


class TransientGatewayError(RuntimeError):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


def call_with_retry_backoff(
    operation: Callable[[int], str],
    max_retries: int = 2,
    base_delay_seconds: float = 0.15,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> GatewayResult:
    """Run a gateway call with bounded retries and exponential backoff."""
    attempts: list[RetryAttempt] = []
    total_attempts = max_retries + 1

    for attempt_num in range(1, total_attempts + 1):
        try:
            msg = operation(attempt_num)
            attempts.append(RetryAttempt(attempt=attempt_num, status="ok", detail=msg))
            return GatewayResult(ok=True, status_code=200, message=msg, attempts=attempts)
        except TransientGatewayError as exc:
            has_more = attempt_num < total_attempts
            delay = round(base_delay_seconds * (2 ** (attempt_num - 1)), 2) if has_more else 0.0
            attempts.append(
                RetryAttempt(
                    attempt=attempt_num,
                    status=f"error_{exc.status_code}",
                    detail=str(exc),
                    backoff_seconds=delay,
                )
            )
            if has_more:
                sleep_fn(delay)
            else:
                return GatewayResult(
                    ok=False,
                    status_code=exc.status_code,
                    message=str(exc),
                    attempts=attempts,
                )

    return GatewayResult(ok=False, status_code=500, message="Unexpected retry exit", attempts=attempts)


def simulate_refund_gateway(
    chaos_profile: str,
    chaos_enabled: bool,
    attempt_num: int,
) -> str:
    """Simulated downstream payment refund API."""
    if not chaos_enabled or chaos_profile == "none":
        return "Payment gateway accepted refund."

    if chaos_profile == "transient_503":
        if attempt_num <= 2:
            raise TransientGatewayError(
                503,
                f"503 Service Unavailable from payment gateway (attempt {attempt_num}).",
            )
        return f"Payment gateway recovered on attempt {attempt_num} and settled refund."

    if chaos_profile == "cancel_then_timeout":
        raise TransientGatewayError(
            504,
            f"504 Gateway Timeout on refund call after shipment cancel (attempt {attempt_num}).",
        )

    return "Payment gateway accepted refund."
