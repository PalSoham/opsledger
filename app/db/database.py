"""SQLite schema setup and query helpers for OpsLedger."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Optional

from app.config import settings

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    customer_name TEXT NOT NULL,
    email TEXT NOT NULL,
    tier TEXT NOT NULL CHECK (tier IN ('standard', 'pro', 'enterprise')),
    region TEXT NOT NULL CHECK (region IN ('US', 'CA', 'EU', 'UK', 'APAC')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    item_name TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('standard', 'clearance', 'final_sale', 'custom_bundle')),
    item_subtotal REAL NOT NULL,
    shipping_fee REAL NOT NULL,
    tax_amount REAL NOT NULL,
    total_paid REAL NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD',
    order_date TEXT NOT NULL,
    delivered_date TEXT,
    condition_report TEXT NOT NULL CHECK (
        condition_report IN ('resalable', 'defective', 'doa', 'damaged_in_transit', 'wrong_item')
    ),
    fraud_risk TEXT NOT NULL CHECK (fraud_risk IN ('low', 'medium', 'high')),
    has_chargeback INTEGER NOT NULL DEFAULT 0,
    days_late INTEGER NOT NULL DEFAULT 0,
    customer_notes TEXT NOT NULL DEFAULT '',
    chaos_profile TEXT NOT NULL DEFAULT 'none' CHECK (
        chaos_profile IN ('none', 'transient_503', 'cancel_then_timeout')
    ),
    order_status TEXT NOT NULL DEFAULT 'active' CHECK (
        order_status IN ('active', 'canceled', 'partial_failure', 'refunded')
    ),
    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
);

CREATE TABLE IF NOT EXISTS shipments (
    shipment_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    carrier TEXT NOT NULL,
    tracking_number TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('preparing', 'label_created', 'in_transit', 'delivered', 'canceled', 'lost')
    ),
    promised_date TEXT NOT NULL,
    actual_delivery_date TEXT,
    days_since_last_scan INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (order_id) REFERENCES orders(order_id)
);

CREATE TABLE IF NOT EXISTS refunds (
    refund_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    amount REAL NOT NULL,
    restocking_fee REAL NOT NULL DEFAULT 0.0,
    shipping_refunded REAL NOT NULL DEFAULT 0.0,
    tax_refunded REAL NOT NULL DEFAULT 0.0,
    reason TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('settled', 'pending_reconciliation', 'failed')),
    idempotency_key TEXT NOT NULL UNIQUE,
    approved_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (order_id) REFERENCES orders(order_id)
);

CREATE TABLE IF NOT EXISTS pending_approvals (
    approval_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    order_id TEXT NOT NULL,
    action_type TEXT NOT NULL CHECK (action_type IN ('refund', 'cancel_and_refund')),
    reason TEXT NOT NULL,
    calculated_amount REAL NOT NULL,
    restocking_fee REAL NOT NULL DEFAULT 0.0,
    shipping_refunded REAL NOT NULL DEFAULT 0.0,
    tax_refunded REAL NOT NULL DEFAULT 0.0,
    idempotency_key TEXT NOT NULL UNIQUE,
    policy_citations_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected', 'executed', 'failed')),
    created_at TEXT NOT NULL,
    FOREIGN KEY (order_id) REFERENCES orders(order_id)
);
"""


def get_db_path(db_path: Optional[str] = None) -> Path:
    path = Path(db_path or settings.db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(get_db_path(db_path)))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Optional[str] = None) -> None:
    """Create all tables if they do not already exist."""
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.commit()


def list_orders_with_summary(db_path: Optional[str] = None) -> list[dict]:
    """Read-only join of orders, accounts, shipments, and settled refund totals."""
    sql = """
        SELECT
            o.order_id,
            a.customer_name,
            a.tier,
            a.region,
            o.item_name,
            o.category,
            o.item_subtotal,
            o.shipping_fee,
            o.tax_amount,
            o.total_paid,
            o.currency,
            o.order_date,
            o.delivered_date,
            o.condition_report,
            o.fraud_risk,
            o.has_chargeback,
            o.days_late,
            o.chaos_profile,
            o.order_status,
            o.customer_notes,
            s.status AS shipment_status,
            s.carrier,
            s.days_since_last_scan,
            COALESCE(
                (SELECT SUM(r.amount) FROM refunds r WHERE r.order_id = o.order_id AND r.status = 'settled'),
                0.0
            ) AS refunded_total
        FROM orders o
        JOIN accounts a ON a.account_id = o.account_id
        LEFT JOIN shipments s ON s.order_id = o.order_id
        ORDER BY o.order_id ASC
    """
    with get_connection(db_path) as conn:
        rows = conn.execute(sql).fetchall()
    return [dict(row) for row in rows]


def list_refunds(db_path: Optional[str] = None) -> list[dict]:
    """Read-only list of all refund records, newest first."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM refunds ORDER BY created_at DESC, refund_id DESC"
        ).fetchall()
    return [dict(row) for row in rows]


def list_pending_approvals(
    status: Optional[str] = "pending", db_path: Optional[str] = None
) -> list[dict]:
    """List approval requests, optionally filtered by status."""
    with get_connection(db_path) as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM pending_approvals WHERE status = ? ORDER BY created_at DESC",
                (status,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM pending_approvals ORDER BY created_at DESC"
            ).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["policy_citations"] = json.loads(item.pop("policy_citations_json"))
        results.append(item)
    return results
