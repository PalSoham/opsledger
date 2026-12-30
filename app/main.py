"""FastAPI entrypoint for OpsLedger."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.agent.gemini_agent import get_agent
from app.chaos import is_chaos_mode_enabled, set_chaos_mode
from app.config import settings
from app.telemetry import get_metrics_tracker
from app.db.database import list_orders_with_summary, list_pending_approvals, list_refunds
from app.db.seed import seed_database
from app.tools.approvals import confirm_approval, reject_approval
from app.tools.handlers import check_eligibility, execute_refund, lookup_order
from app.tools.schemas import CheckEligibilityInput, ExecuteRefundInput, LookupOrderInput


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Ensure database schema exists and demo data is seeded on first boot.
    seed_database(force=False)
    yield


app = FastAPI(
    title="OpsLedger",
    description="Policy-grounded e-commerce support agent with deterministic rules in code.",
    version="0.3.0",
    lifespan=lifespan,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_ui() -> FileResponse:
    """Serve the single-screen OpsLedger web interface."""
    return FileResponse(str(STATIC_DIR / "index.html"))


class ChatRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=80)
    message: str = Field(..., min_length=1, max_length=2000)


class ApprovalActionRequest(BaseModel):
    approved_by: str = Field(default="human_operator", min_length=2, max_length=80)
    chaos_mode: Optional[bool] = None
    max_retries: int = Field(default=2, ge=0, le=5)


class ChaosToggleRequest(BaseModel):
    enabled: bool


@app.get("/health")
def health_check() -> dict:
    """Simple liveness endpoint for local checks and deployment health probes."""
    return {
        "status": "ok",
        "service": "opsledger",
        "model": settings.gemini_model,
        "gemini_configured": bool(settings.gemini_api_key),
    }


@app.get("/api/chaos")
def api_get_chaos() -> dict:
    return {"enabled": is_chaos_mode_enabled()}


@app.post("/api/chaos")
def api_set_chaos(payload: ChaosToggleRequest) -> dict:
    return {"enabled": set_chaos_mode(payload.enabled)}


@app.get("/api/metrics")
def api_get_metrics() -> dict:
    return get_metrics_tracker().summary()


@app.get("/api/orders")
def api_list_orders() -> dict:
    return {"orders": list_orders_with_summary()}


@app.get("/api/refunds")
def api_list_refunds() -> dict:
    return {"refunds": list_refunds()}


@app.get("/api/approvals")
def api_list_approvals(status: Optional[str] = "pending") -> dict:
    return {"approvals": list_pending_approvals(status=status)}


@app.post("/api/tools/lookup_order")
def api_lookup_order(payload: LookupOrderInput) -> dict:
    return lookup_order(payload).model_dump()


@app.post("/api/tools/check_eligibility")
def api_check_eligibility(payload: CheckEligibilityInput) -> dict:
    return check_eligibility(payload).model_dump()


@app.post("/api/tools/execute_refund")
def api_execute_refund(payload: ExecuteRefundInput) -> dict:
    return execute_refund(payload).model_dump()


@app.post("/api/approvals/{approval_id}/confirm")
def api_confirm_approval(approval_id: str, body: ApprovalActionRequest = ApprovalActionRequest()) -> dict:
    return confirm_approval(
        approval_id,
        approved_by=body.approved_by,
        chaos_mode=body.chaos_mode,
        max_retries=body.max_retries,
    )


@app.post("/api/approvals/{approval_id}/reject")
def api_reject_approval(approval_id: str) -> dict:
    return reject_approval(approval_id)


@app.post("/api/chat")
def api_chat(payload: ChatRequest) -> dict:
    try:
        reply = get_agent().chat(session_id=payload.session_id, user_message=payload.message)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Upstream LLM error ({type(exc).__name__}): {exc}",
        ) from exc
    return {
        "session_id": reply.session_id,
        "reply": reply.reply,
        "pending_approval": reply.pending_approval,
        "tool_calls": reply.tool_calls,
        "trace": reply.trace,
        "metrics": reply.metrics,
        "steps_used": reply.steps_used,
    }


@app.post("/api/chat/{session_id}/reset")
def api_reset_chat(session_id: str) -> dict:
    get_agent().reset_session(session_id)
    return {"reset": True, "session_id": session_id}
