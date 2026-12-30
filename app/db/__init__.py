"""SQLite database layer and seed script for OpsLedger."""

from app.db.database import get_connection, init_db

__all__ = ["get_connection", "init_db"]
