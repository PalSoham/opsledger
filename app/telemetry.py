"""Latency percentiles (p50/p95), token accounting, and USD cost estimation."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

# Standard public API pricing per 1,000,000 tokens (USD).
# Fallback uses gemini-3.5-flash-lite rates conservatively if a model isn't listed.
MODEL_PRICING_PER_1M: dict[str, dict[str, float]] = {
    "gemini-3.5-flash-lite": {"input_usd": 0.30, "output_usd": 2.50},
    "gemini-2.5-flash-lite": {"input_usd": 0.10, "output_usd": 0.40},
}

DEFAULT_PRICING = MODEL_PRICING_PER_1M["gemini-3.5-flash-lite"]


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimate USD cost for one Gemini call or ticket."""
    rates = MODEL_PRICING_PER_1M.get(model, DEFAULT_PRICING)
    in_cost = (max(0, input_tokens) / 1_000_000) * rates["input_usd"]
    out_cost = (max(0, output_tokens) / 1_000_000) * rates["output_usd"]
    return round(in_cost + out_cost, 6)


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile over a list of numbers (e.g. pct=50 or 95)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil((pct / 100.0) * len(ordered)))
    idx = min(len(ordered) - 1, rank - 1)
    return round(ordered[idx], 1)


@dataclass(frozen=True)
class TicketMetric:
    session_id: str
    model: str
    latency_ms: float
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cost_usd: float


class MetricsTracker:
    """In-memory rolling tracker of ticket latencies, tokens, and estimated USD cost."""

    def __init__(self) -> None:
        self._records: list[TicketMetric] = []

    def record(
        self,
        session_id: str,
        model: str,
        latency_ms: float,
        input_tokens: int,
        output_tokens: int,
        total_tokens: int,
        cost_usd: float,
    ) -> None:
        self._records.append(
            TicketMetric(
                session_id=session_id,
                model=model,
                latency_ms=round(latency_ms, 1),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                cost_usd=round(cost_usd, 6),
            )
        )

    def summary(self) -> dict:
        if not self._records:
            return {
                "count": 0,
                "p50_latency_ms": 0.0,
                "p95_latency_ms": 0.0,
                "avg_latency_ms": 0.0,
                "total_tokens": 0,
                "avg_tokens": 0.0,
                "total_cost_usd": 0.0,
                "avg_cost_usd": 0.0,
                "pricing_per_1m": MODEL_PRICING_PER_1M,
            }

        latencies = [r.latency_ms for r in self._records]
        total_tokens = sum(r.total_tokens for r in self._records)
        total_cost = sum(r.cost_usd for r in self._records)
        count = len(self._records)

        return {
            "count": count,
            "p50_latency_ms": percentile(latencies, 50),
            "p95_latency_ms": percentile(latencies, 95),
            "avg_latency_ms": round(sum(latencies) / count, 1),
            "total_tokens": total_tokens,
            "avg_tokens": round(total_tokens / count, 1),
            "total_cost_usd": round(total_cost, 6),
            "avg_cost_usd": round(total_cost / count, 6),
            "pricing_per_1m": MODEL_PRICING_PER_1M,
        }


_tracker_instance: Optional[MetricsTracker] = None


def get_metrics_tracker() -> MetricsTracker:
    global _tracker_instance
    if _tracker_instance is None:
        _tracker_instance = MetricsTracker()
    return _tracker_instance
