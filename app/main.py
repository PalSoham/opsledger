"""FastAPI entrypoint for OpsLedger."""

from fastapi import FastAPI
from app.config import settings

app = FastAPI(
    title="OpsLedger",
    description="Policy-grounded e-commerce support agent with deterministic rules in code.",
    version="0.1.0",
)


@app.get("/health")
def health_check() -> dict:
    """Simple liveness endpoint for local checks and deployment health probes."""
    return {
        "status": "ok",
        "service": "opsledger",
        "model": settings.gemini_model,
        "gemini_configured": bool(settings.gemini_api_key),
    }
