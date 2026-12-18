"""FastAPI REST API for SpendGuard AI with Pydantic v2, Idempotency, and JSON Logging."""

from contextlib import asynccontextmanager
import hashlib
import json
import logging
import os
from pathlib import Path
import sys
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

try:
    from pythonjsonlogger.json import JsonFormatter
except ImportError:
    from pythonjsonlogger.jsonlogger import JsonFormatter  # type: ignore

from app.agent import run_audit_pipeline
from app.config import get_settings
from app.database import db_session, init_db, utc_now_iso
from app.mcp_server import list_registered_mcp_tools
from app.schemas import (
    AuditRequest,
    AuditResponse,
    AuditTrace,
    ClaimReviewRequest,
    ClaimSummary,
    HealthResponse,
    LineItem,
    MetricsResponse,
    PolicyViolation,
    FinOpsTelemetry,
)
from data.seed import seed_database, seed_policies


def _configure_logging() -> logging.Logger:
    settings = get_settings()
    logger = logging.getLogger("spendguard")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        formatter = JsonFormatter(
            "%(asctime)s %(levelname)s %(name)s %(message)s",
            rename_fields={"asctime": "timestamp", "levelname": "level"},
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    logger.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))
    logger.propagate = False
    return logger


logger = _configure_logging()


def _active_db_path() -> str:
    return os.environ.get("SPENDGUARD_DB_PATH") or get_settings().db_path


@asynccontextmanager
async def lifespan(app: FastAPI):
    db_path = _active_db_path()
    init_db(db_path)
    with db_session(db_path) as conn:
        count = conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0]
    if count == 0:
        seed_policies(db_path)
    logger.info("SpendGuard AI startup complete", extra={"event": "startup", "db_path": db_path})
    yield


app = FastAPI(
    title="SpendGuard AI",
    description="Autonomous Expense Audit & Policy-Enforcement Microservice for Indian Corporate Spend",
    version="1.0.0",
    lifespan=lifespan,
)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/", include_in_schema=False)
async def serve_console():
    """Serve the SpendGuard AI enterprise web console."""
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend assets not found.")
    return FileResponse(str(index_path))


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": exc.errors()})


def _compute_request_hash(req_model: AuditRequest, file_bytes: bytes | None) -> str:
    hasher = hashlib.sha256()
    hasher.update(req_model.model_dump_json().encode("utf-8"))
    if file_bytes:
        hasher.update(hashlib.sha256(file_bytes).digest())
    return hasher.hexdigest()


@app.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Readiness probe verifying SQLite database connectivity and MCP tools."""
    db_path = _active_db_path()
    settings = get_settings()
    try:
        init_db(db_path)
        with db_session(db_path) as conn:
            conn.execute("SELECT 1").fetchone()
        db_status = "connected"
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database error: {exc}") from exc

    return HealthResponse(
        status="ok",
        service="spendguard-ai",
        version=settings.app_version,
        db=db_status,
        mcp_tools=len(list_registered_mcp_tools()),
        llm_mode=settings.llm_mode,
    )


@app.post(
    "/api/v1/audit",
    response_model=AuditResponse,
    openapi_extra={
        "requestBody": {
            "content": {
                "application/json": {"schema": AuditRequest.model_json_schema()},
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "file": {"type": "string", "format": "binary"},
                            "employee_id": {"type": "string"},
                            "employee_role": {"type": "string"},
                            "city_tier": {"type": "string"},
                            "category": {"type": "string"},
                            "raw_text": {"type": "string"},
                        },
                    }
                },
            }
        }
    },
)
async def audit_expense_claim(
    request: Request,
    x_idempotency_key: str | None = Header(default=None, alias="X-Idempotency-Key"),
):
    """
    Audit an Indian GST invoice or corporate expense receipt.
    Supports both application/json and multipart/form-data file uploads, plus X-Idempotency-Key caching.
    Returns strictly the AuditResponse JSON structure.
    """
    content_type = (request.headers.get("content-type") or "").lower()
    file_bytes: bytes | None = None

    try:
        if "multipart/form-data" in content_type:
            form = await request.form()
            upload = form.get("file")
            filename = form.get("filename")
            if upload is not None and hasattr(upload, "read"):
                file_bytes = await upload.read()
                if not filename:
                    filename = getattr(upload, "filename", None)
            payload_dict: dict[str, Any] = {
                "employee_id": form.get("employee_id") or "EMP-101",
                "employee_role": form.get("employee_role") or "Analyst",
                "city_tier": form.get("city_tier") or "TIER_1",
                "category": form.get("category") or "MEALS",
                "raw_text": form.get("raw_text") or None,
                "filename": str(filename) if filename else None,
            }
            if form.get("claim_amount_hint") not in (None, ""):
                payload_dict["claim_amount_hint"] = float(str(form.get("claim_amount_hint")))
            if form.get("simulate_low_confidence") is not None:
                payload_dict["simulate_low_confidence"] = str(form.get("simulate_low_confidence")).lower() in (
                    "true",
                    "1",
                    "yes",
                )
            audit_req = AuditRequest.model_validate(payload_dict)
        else:
            raw_body = await request.body()
            if not raw_body:
                raise HTTPException(status_code=422, detail="Empty request body.")
            body_json = json.loads(raw_body.decode("utf-8"))
            audit_req = AuditRequest.model_validate(body_json)
    except ValidationError as exc:
        return JSONResponse(status_code=422, content={"detail": exc.errors()})
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid JSON payload: {exc}") from exc

    if not audit_req.raw_text and not audit_req.file_base64 and not file_bytes:
        raise HTTPException(
            status_code=422,
            detail="One of 'raw_text', 'file_base64', or multipart 'file' must be provided.",
        )

    db_path = _active_db_path()
    init_db(db_path)

    # Atomic X-Idempotency-Key lock + lookup (prevents TOCTOU race condition)
    req_hash = _compute_request_hash(audit_req, file_bytes)
    if x_idempotency_key:
        with db_session(db_path) as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO idempotency_keys (
                    idempotency_key, request_hash, response_json, status_code, state, created_at
                ) VALUES (?, ?, '{}', 200, 'IN_PROGRESS', ?)
                """,
                (x_idempotency_key, req_hash, utc_now_iso()),
            )
            acquired = conn.execute("SELECT changes()").fetchone()[0] == 1
            existing = None if acquired else conn.execute(
                "SELECT request_hash, response_json, status_code, state FROM idempotency_keys WHERE idempotency_key = ?",
                (x_idempotency_key,),
            ).fetchone()

        if existing:
            if existing["request_hash"] != req_hash:
                logger.warning(
                    "Idempotency key payload mismatch",
                    extra={"event": "idempotency_conflict", "idempotency_key": x_idempotency_key},
                )
                raise HTTPException(
                    status_code=409,
                    detail="X-Idempotency-Key was already used with a different request payload.",
                )
            if existing["state"] == "IN_PROGRESS":
                raise HTTPException(
                    status_code=409,
                    detail="Request with this X-Idempotency-Key is already in progress; retry shortly.",
                )
            logger.info(
                "Returning idempotent cached audit response",
                extra={"event": "idempotency_replay", "idempotency_key": x_idempotency_key},
            )
            return JSONResponse(
                content=json.loads(existing["response_json"]),
                status_code=int(existing["status_code"]),
                headers={"X-Idempotency-Replay": "true"},
            )

    try:
        response, _trace = await run_audit_pipeline(
            audit_req,
            file_bytes=file_bytes,
            db_path=db_path,
        )
    except Exception:
        if x_idempotency_key:
            with db_session(db_path) as conn:
                conn.execute(
                    "DELETE FROM idempotency_keys WHERE idempotency_key = ? AND state = 'IN_PROGRESS'",
                    (x_idempotency_key,),
                )
        raise

    response_dict = response.model_dump()

    if x_idempotency_key:
        with db_session(db_path) as conn:
            conn.execute(
                """
                UPDATE idempotency_keys
                SET response_json = ?, status_code = 200, state = 'COMPLETED'
                WHERE idempotency_key = ?
                """,
                (json.dumps(response_dict), x_idempotency_key),
            )

    logger.info(
        "Expense claim audited",
        extra={
            "event": "claim_audited",
            "claim_id": response.claim_id,
            "decision": response.decision,
            "routing_tier": response.finops_telemetry.routing_tier,
            "latency_ms": response.finops_telemetry.latency_ms,
            "estimated_cost_inr": response.finops_telemetry.estimated_cost_inr,
            "security_flags": response.security_flags,
            "pii_redacted_fields": response.pii_redacted_fields,
        },
    )
    return JSONResponse(content=response_dict, status_code=200)


def _row_to_claim_summary(row: Any, telemetry_row: Any | None) -> ClaimSummary:
    line_items = [LineItem(**li) for li in json.loads(row["line_items_json"] or "[]")]
    violations = [PolicyViolation(**v) for v in json.loads(row["policy_violations_json"] or "[]")]
    sec_flags = json.loads(row["security_flags_json"] or "[]")
    pii_fields = json.loads(row["pii_redacted_fields_json"] or "[]")
    trace = (
        AuditTrace.model_validate_json(row["audit_trace_json"])
        if row["audit_trace_json"]
        else None
    )
    telemetry = None
    if telemetry_row:
        telemetry = FinOpsTelemetry(
            routing_tier=telemetry_row["routing_tier"],
            latency_ms=int(telemetry_row["latency_ms"]),
            tokens_used=int(telemetry_row["tokens_used"]),
            estimated_cost_inr=float(telemetry_row["estimated_cost_inr"]),
            cost_saved_inr=float(telemetry_row["cost_saved_vs_all_tier2_inr"]),
        )
    return ClaimSummary(
        claim_id=row["claim_id"],
        employee_id=row["employee_id"],
        employee_role=row["employee_role"],
        city_tier=row["city_tier"],
        category=row["category"],
        decision=row["decision"],
        confidence_score=float(row["confidence_score"]),
        merchant_name=row["merchant_name"],
        gstin=row["merchant_gstin"],
        invoice_date=row["invoice_date"],
        invoice_number=row["invoice_number"] if "invoice_number" in row.keys() else None,
        total_amount=float(row["total_amount"]),
        tax_amount=float(row["tax_amount"]),
        line_items=line_items,
        policy_violations=violations,
        security_flags=sec_flags,
        pii_redacted_fields=pii_fields,
        finops_telemetry=telemetry,
        audit_trace=trace,
        reviewer_decision=row["reviewer_decision"] if "reviewer_decision" in row.keys() else None,
        reviewer_note=row["reviewer_note"] if "reviewer_note" in row.keys() else None,
        reviewed_at=row["reviewed_at"] if "reviewed_at" in row.keys() else None,
        created_at=row["created_at"],
    )


@app.get("/api/v1/claims")
async def list_claims(
    decision: str | None = Query(default=None),
    employee_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """List audited claims and their step-by-step audit traces."""
    db_path = _active_db_path()
    init_db(db_path)

    clauses: list[str] = []
    params: list[Any] = []
    if decision:
        clauses.append("decision = ?")
        params.append(decision.upper())
    if employee_id:
        clauses.append("employee_id = ?")
        params.append(employee_id)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db_session(db_path) as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM claims {where_sql}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM claims {where_sql} ORDER BY rowid DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()

        claim_ids = [r["claim_id"] for r in rows]
        telemetry_map: dict[str, Any] = {}
        if claim_ids:
            placeholders = ",".join("?" for _ in claim_ids)
            t_rows = conn.execute(
                f"SELECT * FROM finops_telemetry WHERE claim_id IN ({placeholders})",
                claim_ids,
            ).fetchall()
            for tr in t_rows:
                telemetry_map[tr["claim_id"]] = tr

    claims = [_row_to_claim_summary(r, telemetry_map.get(r["claim_id"])).model_dump() for r in rows]
    return {"total": int(total), "claims": claims}


@app.get("/api/v1/claims/{claim_id}")
async def get_claim_detail(claim_id: str) -> dict[str, Any]:
    """Retrieve a single audited claim and its full trace."""
    db_path = _active_db_path()
    init_db(db_path)
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM claims WHERE claim_id = ?", (claim_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Claim '{claim_id}' not found.")
        t_row = conn.execute(
            "SELECT * FROM finops_telemetry WHERE claim_id = ? ORDER BY id DESC LIMIT 1",
            (claim_id,),
        ).fetchone()
    return _row_to_claim_summary(row, t_row).model_dump()


@app.patch("/api/v1/claims/{claim_id}/review")
async def review_flagged_claim(claim_id: str, body: ClaimReviewRequest) -> dict[str, Any]:
    """Human-in-the-loop (HITL) Finance Reviewer override or confirmation for an audited claim."""
    db_path = _active_db_path()
    init_db(db_path)
    reviewed_ts = utc_now_iso()
    with db_session(db_path) as conn:
        existing = conn.execute("SELECT claim_id FROM claims WHERE claim_id = ?", (claim_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail=f"Claim '{claim_id}' not found.")
        conn.execute(
            """
            UPDATE claims
            SET decision = ?, reviewer_decision = ?, reviewer_note = ?, reviewed_at = ?
            WHERE claim_id = ?
            """,
            (body.decision, body.decision, body.reviewer_note.strip(), reviewed_ts, claim_id),
        )
        row = conn.execute("SELECT * FROM claims WHERE claim_id = ?", (claim_id,)).fetchone()
        t_row = conn.execute(
            "SELECT * FROM finops_telemetry WHERE claim_id = ? ORDER BY id DESC LIMIT 1",
            (claim_id,),
        ).fetchone()
    logger.info(
        "Finance reviewer updated claim decision",
        extra={"event": "hitl_review", "claim_id": claim_id, "decision": body.decision},
    )
    return _row_to_claim_summary(row, t_row).model_dump()


@app.get("/api/v1/policies")
async def list_policies() -> dict[str, Any]:
    """List configured corporate spend policies across roles, city tiers, and categories."""
    db_path = _active_db_path()
    init_db(db_path)
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT employee_role, city_tier, category, per_diem_cap_inr,
                   max_single_claim_inr, requires_gstin, policy_section
            FROM policies
            ORDER BY
              CASE employee_role WHEN 'Analyst' THEN 1 WHEN 'Manager' THEN 2 ELSE 3 END,
              city_tier,
              category
            """
        ).fetchall()
    return {
        "total": len(rows),
        "policies": [
            {
                "employee_role": r["employee_role"],
                "city_tier": r["city_tier"],
                "category": r["category"],
                "per_diem_cap_inr": float(r["per_diem_cap_inr"]),
                "max_single_claim_inr": float(r["max_single_claim_inr"]),
                "requires_gstin": bool(r["requires_gstin"]),
                "policy_section": r["policy_section"],
            }
            for r in rows
        ],
    }


@app.post("/api/v1/demo/reset")
async def reset_demo_database() -> dict[str, Any]:
    """Reset SQLite database back to seeded demo policies and 10 historical claims."""
    db_path = _active_db_path()
    summary = seed_database(db_path, reset=True, include_claims=True)
    logger.info("Demo database reset", extra={"event": "demo_reset", **summary})
    return {"status": "reset", **summary}


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 2)
    idx = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = int(idx)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = idx - lo
    return round(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac, 2)


@app.get("/api/v1/metrics", response_model=MetricsResponse)
async def get_finops_metrics() -> MetricsResponse:
    """Return live FinOps cost, routing tier distribution, latency percentiles, and audit risk metrics."""
    db_path = _active_db_path()
    init_db(db_path)
    with db_session(db_path) as conn:
        claim_rows = conn.execute("SELECT decision, security_flags_json, pii_redacted_fields_json, policy_violations_json FROM claims").fetchall()
        tel_rows = conn.execute(
            """
            SELECT claim_id, routing_tier, latency_ms, input_tokens, output_tokens,
                   tokens_used, estimated_cost_inr, cost_saved_vs_all_tier2_inr,
                   escalation_reasons_json, created_at
            FROM finops_telemetry
            ORDER BY id DESC
            """
        ).fetchall()

    decisions_breakdown = {"APPROVED": 0, "FLAGGED_FOR_REVIEW": 0, "REJECTED": 0}
    security_flags_count = 0
    pii_redactions_count = 0
    policy_violations_count = 0

    for c in claim_rows:
        dec = c["decision"]
        decisions_breakdown[dec] = decisions_breakdown.get(dec, 0) + 1
        if json.loads(c["security_flags_json"] or "[]"):
            security_flags_count += 1
        if json.loads(c["pii_redacted_fields_json"] or "[]"):
            pii_redactions_count += 1
        policy_violations_count += len(json.loads(c["policy_violations_json"] or "[]"))

    tier_dist = {"TIER_1_FAST": 0, "TIER_2_MULTIMODAL": 0}
    latencies: list[float] = []
    total_in = 0
    total_out = 0
    total_tokens = 0
    total_cost = 0.0
    total_saved = 0.0
    recent: list[dict[str, Any]] = []

    for idx, tr in enumerate(tel_rows):
        tier = tr["routing_tier"]
        tier_dist[tier] = tier_dist.get(tier, 0) + 1
        latencies.append(float(tr["latency_ms"]))
        total_in += int(tr["input_tokens"])
        total_out += int(tr["output_tokens"])
        total_tokens += int(tr["tokens_used"])
        total_cost += float(tr["estimated_cost_inr"])
        total_saved += float(tr["cost_saved_vs_all_tier2_inr"])
        if idx < 50:
            recent.append(
                {
                    "claim_id": tr["claim_id"],
                    "routing_tier": tier,
                    "latency_ms": int(tr["latency_ms"]),
                    "tokens_used": int(tr["tokens_used"]),
                    "estimated_cost_inr": float(tr["estimated_cost_inr"]),
                    "cost_saved_inr": float(tr["cost_saved_vs_all_tier2_inr"]),
                    "escalation_reasons": json.loads(tr["escalation_reasons_json"] or "[]"),
                    "created_at": tr["created_at"],
                }
            )

    n_tel = len(tel_rows)
    tier1_pct = round((tier_dist["TIER_1_FAST"] / n_tel) * 100.0, 2) if n_tel else 0.0
    tier2_pct = round((tier_dist["TIER_2_MULTIMODAL"] / n_tel) * 100.0, 2) if n_tel else 0.0
    baseline_total = total_cost + total_saved
    savings_pct = round((total_saved / baseline_total) * 100.0, 2) if baseline_total > 0 else 0.0
    sorted_lat = sorted(latencies)
    avg_lat = round(sum(latencies) / n_tel, 2) if n_tel else 0.0

    return MetricsResponse(
        total_claims=len(claim_rows),
        decisions_breakdown=decisions_breakdown,
        tier_distribution=tier_dist,
        tier1_percentage=tier1_pct,
        tier2_percentage=tier2_pct,
        total_tokens_used=total_tokens,
        total_input_tokens=total_in,
        total_output_tokens=total_out,
        total_estimated_cost_inr=round(total_cost, 4),
        total_cost_saved_inr=round(total_saved, 4),
        savings_percentage=savings_pct,
        avg_latency_ms=avg_lat,
        p50_latency_ms=_percentile(sorted_lat, 50),
        p95_latency_ms=_percentile(sorted_lat, 95),
        security_flags_count=security_flags_count,
        pii_redactions_count=pii_redactions_count,
        policy_violations_count=policy_violations_count,
        recent_telemetry=recent,
    )
