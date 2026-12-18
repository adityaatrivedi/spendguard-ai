"""SQLite database initialization, schema, and connection helpers for SpendGuard AI."""

from contextlib import contextmanager
from datetime import datetime, timezone
import random
import sqlite3
from pathlib import Path
from typing import Iterator

from app.config import get_settings


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS policies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_role TEXT NOT NULL,
    city_tier TEXT NOT NULL,
    category TEXT NOT NULL,
    per_diem_cap_inr REAL NOT NULL,
    max_single_claim_inr REAL NOT NULL,
    requires_gstin INTEGER NOT NULL DEFAULT 1,
    policy_section TEXT NOT NULL,
    UNIQUE(employee_role, city_tier, category)
);

CREATE TABLE IF NOT EXISTS claims (
    claim_id TEXT PRIMARY KEY,
    employee_id TEXT NOT NULL,
    employee_role TEXT NOT NULL,
    city_tier TEXT NOT NULL,
    category TEXT NOT NULL,
    merchant_name TEXT NOT NULL,
    merchant_gstin TEXT,
    invoice_date TEXT,
    invoice_number TEXT,
    currency TEXT NOT NULL DEFAULT 'INR',
    total_amount REAL NOT NULL,
    tax_amount REAL NOT NULL DEFAULT 0.0,
    line_items_json TEXT NOT NULL,
    decision TEXT NOT NULL,
    confidence_score REAL NOT NULL,
    policy_violations_json TEXT NOT NULL,
    security_flags_json TEXT NOT NULL,
    pii_redacted_fields_json TEXT NOT NULL,
    audit_trace_json TEXT,
    reviewer_decision TEXT,
    reviewer_note TEXT,
    reviewed_at TEXT,
    is_seeded INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_claims_employee_date
ON claims (employee_id, invoice_date);

CREATE INDEX IF NOT EXISTS idx_claims_gstin_amount
ON claims (merchant_gstin, total_amount);

CREATE TABLE IF NOT EXISTS finops_telemetry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id TEXT NOT NULL,
    routing_tier TEXT NOT NULL,
    latency_ms INTEGER NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    tokens_used INTEGER NOT NULL,
    estimated_cost_inr REAL NOT NULL,
    cost_saved_vs_all_tier2_inr REAL NOT NULL,
    escalation_reasons_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_telemetry_claim_id
ON finops_telemetry (claim_id);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    idempotency_key TEXT PRIMARY KEY,
    request_hash TEXT NOT NULL,
    response_json TEXT NOT NULL,
    status_code INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'COMPLETED',
    created_at TEXT NOT NULL
);
"""


def resolve_db_path(db_path: str | None = None) -> Path:
    """Resolve and ensure parent directory exists for the SQLite database."""
    target = Path(db_path or get_settings().db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def get_connection(db_path: str | None = None) -> sqlite3.Connection:
    """Open a configured SQLite connection with WAL mode and Row factory."""
    path = resolve_db_path(db_path)
    conn = sqlite3.connect(str(path), timeout=10.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


@contextmanager
def db_session(db_path: str | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager yielding a SQLite connection with automatic commit/close."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db(db_path: str | None = None) -> Path:
    """Initialize SQLite schema, apply non-destructive migrations, and return DB path."""
    path = resolve_db_path(db_path)
    with db_session(str(path)) as conn:
        conn.executescript(SCHEMA_SQL)
        _ensure_column(conn, "claims", "invoice_number", "TEXT")
        _ensure_column(conn, "claims", "reviewer_decision", "TEXT")
        _ensure_column(conn, "claims", "reviewer_note", "TEXT")
        _ensure_column(conn, "claims", "reviewed_at", "TEXT")
        _ensure_column(conn, "idempotency_keys", "state", "TEXT NOT NULL DEFAULT 'COMPLETED'")
    return path


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def generate_claim_id(db_path: str | None = None) -> str:
    """Generate a unique SpendGuard claim identifier like CLM-2026-8841."""
    year = datetime.now(timezone.utc).year
    with db_session(db_path) as conn:
        for _ in range(25):
            suffix = random.randint(2000, 9999)
            candidate = f"CLM-{year}-{suffix}"
            exists = conn.execute(
                "SELECT 1 FROM claims WHERE claim_id = ?", (candidate,)
            ).fetchone()
            if not exists:
                return candidate
    suffix = random.randint(10000, 99999)
    return f"CLM-{year}-{suffix}"
