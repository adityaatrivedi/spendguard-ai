"""End-to-end SpendGuard AI audit orchestrator."""

import asyncio
import base64
import json
import time

from app.config import get_settings
from app.database import db_session, generate_claim_id, init_db, utc_now_iso
from app.extractor import extract_document
from app.mcp_server import invoke_tool_via_mcp
from app.privacy import GSTIN_PATTERN, redact_pii
from app.router import log_finops_telemetry, route_and_extract
from app.schemas import (
    AuditRequest,
    AuditResponse,
    AuditTrace,
    DecisionType,
    FinOpsTelemetry,
    LineItem,
    MCPToolTrace,
    PolicyViolation,
)
from app.security import scan_and_isolate


async def run_audit_pipeline(
    request: AuditRequest,
    *,
    file_bytes: bytes | None = None,
    db_path: str | None = None,
) -> tuple[AuditResponse, AuditTrace]:
    """
    Coordinate full SpendGuard AI audit pipeline:
      1. Document OCR / PDF span extraction
      2. Pre-LLM PII redaction
      3. Adversarial prompt-injection & hidden-text scan + XML isolation
      4. Tiered Model Routing (Tier 1 Fast vs Tier 2 Multimodal)
      5. Auditable MCP tool verification (policy, line items, 7-day duplicate check)
      6. Deterministic policy enforcement & final decision
      7. SQLite persistence (claims + audit trace + FinOps telemetry)
    """
    cfg = get_settings()
    target_db = db_path or cfg.db_path
    init_db(target_db)
    t_start = time.perf_counter()

    decoded_bytes = file_bytes
    if decoded_bytes is None and request.file_base64:
        decoded_bytes = base64.b64decode(request.file_base64)

    # 1. Extraction (offloaded from asyncio event loop)
    raw_extraction = await asyncio.to_thread(
        extract_document,
        raw_text=request.raw_text,
        file_bytes=decoded_bytes,
        filename=request.filename,
        simulate_low_confidence=request.simulate_low_confidence,
    )

    # 2. Pre-LLM PII Redaction
    redaction = await asyncio.to_thread(redact_pii, raw_extraction.text)

    # 3. Adversarial Security Check & XML Isolation
    security = await asyncio.to_thread(
        scan_and_isolate,
        redaction.masked_text,
        hidden_segments=raw_extraction.hidden_segments,
    )

    # 4. Tiered Model Router
    routing = await asyncio.to_thread(
        route_and_extract,
        masked_text=security.sanitized_text,
        xml_isolated_text=security.xml_isolated_text,
        ocr_confidence=raw_extraction.ocr_confidence,
        security_flags=security.security_flags,
        tamper_signals=raw_extraction.tamper_signals,
        claim_amount_hint=request.claim_amount_hint,
        simulate_low_confidence=request.simulate_low_confidence,
        image_bytes=raw_extraction.image_bytes,
        settings=cfg,
    )
    extracted = routing.extracted_data

    # 5. MCP Tool Verification (real MCP JSON-RPC calls)
    mcp_traces: list[MCPToolTrace] = []

    policy_args = {
        "employee_role": request.employee_role,
        "city_tier": request.city_tier,
        "category": request.category,
    }
    policy_res, policy_ms = await invoke_tool_via_mcp("get_employee_policy", policy_args, db_path=target_db)
    mcp_traces.append(
        MCPToolTrace(
            tool_name="get_employee_policy",
            arguments=policy_args,
            result=policy_res,
            duration_ms=policy_ms,
        )
    )

    items_payload = [li.model_dump() for li in extracted.line_items]
    items_args = {"items": items_payload}
    items_res, items_ms = await invoke_tool_via_mcp("validate_line_items", items_args, db_path=target_db)
    mcp_traces.append(
        MCPToolTrace(
            tool_name="validate_line_items",
            arguments=items_args,
            result=items_res,
            duration_ms=items_ms,
        )
    )

    dup_args = {
        "employee_id": request.employee_id,
        "merchant_gstin": extracted.gstin or "",
        "amount": extracted.total_amount,
        "invoice_date": extracted.invoice_date or "",
        "invoice_number": routing.invoice_number or "",
    }
    dup_res, dup_ms = await invoke_tool_via_mcp("check_duplicate_claim", dup_args, db_path=target_db)
    mcp_traces.append(
        MCPToolTrace(
            tool_name="check_duplicate_claim",
            arguments=dup_args,
            result=dup_res,
            duration_ms=dup_ms,
        )
    )

    # Update line_items with authoritative MCP restricted flags
    validated_items = [
        LineItem(
            name=vi["name"],
            qty=vi["qty"],
            amount=vi["amount"],
            restricted=bool(vi["restricted"]),
        )
        for vi in items_res.get("validated_items", [])
    ]
    extracted.line_items = validated_items

    # 6. Deterministic Policy Violations
    violations: list[PolicyViolation] = []

    for v in items_res.get("violations", []):
        violations.append(PolicyViolation(code=v["code"], detail=v["detail"]))

    per_diem_cap = float(policy_res.get("per_diem_cap_inr", 1500.0))
    policy_section = policy_res.get("policy_section", "Corporate Expense Policy §3.1")
    if extracted.total_amount > per_diem_cap:
        violations.append(
            PolicyViolation(
                code="PER_DIEM_EXCEEDED",
                detail=(
                    f"Total amount ₹{extracted.total_amount:,.2f} exceeds {request.employee_role} "
                    f"{request.city_tier} {request.category} cap of ₹{per_diem_cap:,.2f} ({policy_section})"
                ),
            )
        )

    if dup_res.get("is_duplicate"):
        dup_type = dup_res.get("duplicate_type", "FUZZY_NEAR_DUPLICATE")
        match_info = (dup_res.get("matching_claims") or [{}])[0]
        existing_id = match_info.get("existing_claim_id", "UNKNOWN")
        days_apart = match_info.get("days_apart", 0)
        if dup_type == "EXACT_DUPLICATE":
            violations.append(
                PolicyViolation(
                    code="DUPLICATE_CLAIM",
                    detail=(
                        f"Exact duplicate of claim {existing_id} for GSTIN "
                        f"{extracted.gstin or 'N/A'} (₹{extracted.total_amount:,.2f}) within 7 days"
                    ),
                )
            )
        elif dup_type == "CROSS_EMPLOYEE_DUPLICATE":
            other_emp = match_info.get("employee_id", "another employee")
            violations.append(
                PolicyViolation(
                    code="CROSS_EMPLOYEE_DUPLICATE",
                    detail=(
                        f"Receipt matches claim {existing_id} already submitted by {other_emp} "
                        f"for GSTIN {extracted.gstin or 'N/A'} (₹{extracted.total_amount:,.2f})"
                    ),
                )
            )
        else:
            violations.append(
                PolicyViolation(
                    code="NEAR_DUPLICATE_CLAIM",
                    detail=(
                        f"Fuzzy near-duplicate of claim {existing_id} ({days_apart} days apart, "
                        f"similarity {dup_res.get('similarity_score', 0):.2f}) within 7-day window"
                    ),
                )
            )

    requires_gstin = bool(policy_res.get("requires_gstin", True))
    has_valid_gstin = bool(extracted.gstin and GSTIN_PATTERN.fullmatch(extracted.gstin))
    if requires_gstin and extracted.total_amount >= 500.0 and not has_valid_gstin:
        violations.append(
            PolicyViolation(
                code="MISSING_OR_INVALID_GSTIN",
                detail="Valid 15-character Indian GSTIN is required for claims >= ₹500 under GST Policy §2.1",
            )
        )

    if len(extracted.line_items) == 0:
        violations.append(
            PolicyViolation(
                code="MISSING_ITEMIZED_BREAKDOWN",
                detail="Itemized line-item breakdown is missing; manual finance verification required",
            )
        )
    elif extracted.total_amount > 0:
        items_sum = sum(i.amount for i in extracted.line_items)
        expected_total = items_sum + extracted.tax_amount
        if abs(extracted.total_amount - expected_total) > max(120.0, 0.25 * extracted.total_amount):
            violations.append(
                PolicyViolation(
                    code="GST_MATH_DISCREPANCY",
                    detail=(
                        f"Invoice total ₹{extracted.total_amount:,.2f} deviates from itemized sum + tax "
                        f"(₹{expected_total:,.2f}); potential tampering or missing line items"
                    ),
                )
            )

    for tamper_msg in raw_extraction.tamper_signals:
        violations.append(
            PolicyViolation(
                code="PDF_TAMPERING_SUSPECTED",
                detail=tamper_msg,
            )
        )

    # 7. Final Audit Decision
    if "PROMPT_INJECTION_DETECTED" in security.security_flags:
        decision: DecisionType = "REJECTED"
    elif any(v.code == "DUPLICATE_CLAIM" for v in violations):
        decision = "REJECTED"
    elif violations or routing.confidence_score < cfg.low_confidence_review_threshold:
        decision = "FLAGGED_FOR_REVIEW"
    else:
        decision = "APPROVED"

    total_latency_ms = max(1, int((time.perf_counter() - t_start) * 1000))
    claim_id = generate_claim_id(target_db)

    telemetry = FinOpsTelemetry(
        routing_tier=routing.routing_tier,
        latency_ms=total_latency_ms,
        tokens_used=routing.tokens_used,
        estimated_cost_inr=routing.estimated_cost_inr,
        cost_saved_inr=routing.cost_saved_vs_all_tier2_inr,
    )

    response = AuditResponse(
        claim_id=claim_id,
        decision=decision,
        confidence_score=routing.confidence_score,
        extracted_data=extracted,
        policy_violations=violations,
        security_flags=security.security_flags,
        pii_redacted_fields=redaction.pii_redacted_fields,
        finops_telemetry=telemetry,
    )

    trace = AuditTrace(
        raw_text_preview=raw_extraction.text[:600],
        masked_text=redaction.masked_text,
        xml_isolated_text=security.xml_isolated_text,
        ocr_confidence=raw_extraction.ocr_confidence,
        extraction_confidence=routing.confidence_score,
        provider_used=routing.provider_used,
        model_used=routing.model_used,
        llm_fallback_reason=routing.llm_fallback_reason,
        invoice_number=routing.invoice_number,
        tamper_signals=raw_extraction.tamper_signals,
        escalation_reasons=routing.escalation_reasons,
        security_details=security.security_details,
        pii_counts=redaction.pii_counts,
        mcp_tool_calls=mcp_traces,
        input_tokens=routing.input_tokens,
        output_tokens=routing.output_tokens,
        cost_saved_vs_all_tier2_inr=routing.cost_saved_vs_all_tier2_inr,
    )

    # 8. Persist claim, trace, and telemetry to SQLite
    with db_session(target_db) as conn:
        conn.execute(
            """
            INSERT INTO claims (
                claim_id, employee_id, employee_role, city_tier, category,
                merchant_name, merchant_gstin, invoice_date, invoice_number, currency,
                total_amount, tax_amount, line_items_json, decision, confidence_score,
                policy_violations_json, security_flags_json, pii_redacted_fields_json,
                audit_trace_json, is_seeded, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                claim_id,
                request.employee_id,
                request.employee_role,
                request.city_tier,
                request.category,
                extracted.merchant_name,
                extracted.gstin,
                extracted.invoice_date,
                routing.invoice_number,
                extracted.currency,
                extracted.total_amount,
                extracted.tax_amount,
                json.dumps([li.model_dump() for li in extracted.line_items]),
                decision,
                routing.confidence_score,
                json.dumps([v.model_dump() for v in violations]),
                json.dumps(security.security_flags),
                json.dumps(redaction.pii_redacted_fields),
                trace.model_dump_json(),
                utc_now_iso(),
            ),
        )

    log_finops_telemetry(
        claim_id=claim_id,
        outcome=routing,
        total_latency_ms=total_latency_ms,
        db_path=target_db,
    )

    return response, trace
