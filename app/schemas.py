"""Strict Pydantic v2 schemas for SpendGuard AI API and internal pipeline."""

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


DecisionType = Literal["APPROVED", "FLAGGED_FOR_REVIEW", "REJECTED"]
RoutingTierType = Literal["TIER_1_FAST", "TIER_2_MULTIMODAL"]
RoleType = Literal["Analyst", "Manager", "Director"]
CityTierType = Literal["TIER_1", "TIER_2"]


class LineItem(BaseModel):
    """Single extracted receipt line item."""

    model_config = ConfigDict(extra="forbid")

    name: str
    qty: float = Field(default=1.0, ge=0)
    amount: float = Field(ge=0)
    restricted: bool = False


class ExtractedData(BaseModel):
    """Structured fields extracted from a GST invoice or receipt."""

    model_config = ConfigDict(extra="forbid")

    merchant_name: str
    gstin: str | None = None
    invoice_date: str | None = None
    currency: str = "INR"
    total_amount: float = Field(ge=0)
    tax_amount: float = Field(default=0.0, ge=0)
    line_items: list[LineItem] = Field(default_factory=list)


class PolicyViolation(BaseModel):
    """Policy breach identified during deterministic/MCP audit."""

    model_config = ConfigDict(extra="forbid")

    code: str
    detail: str


class FinOpsTelemetry(BaseModel):
    """FinOps routing, latency, and INR cost telemetry for one request."""

    model_config = ConfigDict(extra="forbid")

    routing_tier: RoutingTierType
    latency_ms: int = Field(ge=0)
    tokens_used: int = Field(ge=0)
    estimated_cost_inr: float = Field(ge=0)
    cost_saved_inr: float = Field(ge=0)


class AuditResponse(BaseModel):
    """Strict response schema for POST /api/v1/audit."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str
    decision: DecisionType
    confidence_score: float = Field(ge=0.0, le=1.0)
    extracted_data: ExtractedData
    policy_violations: list[PolicyViolation] = Field(default_factory=list)
    security_flags: list[str] = Field(default_factory=list)
    pii_redacted_fields: list[str] = Field(default_factory=list)
    finops_telemetry: FinOpsTelemetry


class AuditRequest(BaseModel):
    """JSON request payload for POST /api/v1/audit."""

    model_config = ConfigDict(extra="forbid")

    employee_id: str = Field(default="EMP-101", min_length=1, max_length=64)
    employee_role: RoleType = "Analyst"
    city_tier: CityTierType = "TIER_1"
    category: str = Field(default="MEALS", min_length=1, max_length=64)
    raw_text: str | None = None
    file_base64: str | None = None
    filename: str | None = None
    claim_amount_hint: float | None = Field(default=None, ge=0)
    simulate_low_confidence: bool = False

    @field_validator("category")
    @classmethod
    def normalize_category(cls, v: str) -> str:
        return v.strip().upper()

    @field_validator("employee_role", mode="before")
    @classmethod
    def normalize_role(cls, v: Any) -> Any:
        if isinstance(v, str):
            return v.strip().title()
        return v

    @field_validator("city_tier", mode="before")
    @classmethod
    def normalize_city_tier(cls, v: Any) -> Any:
        if isinstance(v, str):
            val = v.strip().upper().replace("-", "_").replace(" ", "_")
            if val in {"1", "T1", "TIER1"}:
                return "TIER_1"
            if val in {"2", "T2", "TIER2"}:
                return "TIER_2"
            return val
        return v


class HealthResponse(BaseModel):
    """Health check payload."""

    status: str
    service: str
    version: str
    db: str
    mcp_tools: int
    llm_mode: str


class MCPToolTrace(BaseModel):
    """Auditable record of a single MCP tool invocation."""

    tool_name: str
    arguments: dict[str, Any]
    result: dict[str, Any]
    duration_ms: float


class AuditTrace(BaseModel):
    """Full step-by-step trace stored for inspection in GET /api/v1/claims."""

    raw_text_preview: str
    masked_text: str
    xml_isolated_text: str
    ocr_confidence: float
    extraction_confidence: float
    provider_used: str = "local_fallback"
    model_used: str = "deterministic-hybrid-v1"
    llm_fallback_reason: str | None = None
    invoice_number: str | None = None
    tamper_signals: list[str] = Field(default_factory=list)
    escalation_reasons: list[str] = Field(default_factory=list)
    security_details: list[str] = Field(default_factory=list)
    pii_counts: dict[str, int] = Field(default_factory=dict)
    mcp_tool_calls: list[MCPToolTrace] = Field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cost_saved_vs_all_tier2_inr: float = 0.0


class ClaimSummary(BaseModel):
    """Claim record returned by GET /api/v1/claims and GET /api/v1/claims/{claim_id}."""

    claim_id: str
    employee_id: str
    employee_role: str
    city_tier: str
    category: str
    decision: str
    confidence_score: float
    merchant_name: str
    gstin: str | None = None
    invoice_date: str | None = None
    invoice_number: str | None = None
    total_amount: float
    tax_amount: float
    line_items: list[LineItem] = Field(default_factory=list)
    policy_violations: list[PolicyViolation] = Field(default_factory=list)
    security_flags: list[str] = Field(default_factory=list)
    pii_redacted_fields: list[str] = Field(default_factory=list)
    finops_telemetry: FinOpsTelemetry | None = None
    audit_trace: AuditTrace | None = None
    reviewer_decision: str | None = None
    reviewer_note: str | None = None
    reviewed_at: str | None = None
    created_at: str


class ClaimReviewRequest(BaseModel):
    """Human-in-the-loop Finance Reviewer override/decision request."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["APPROVED", "REJECTED"]
    reviewer_note: str = Field(min_length=3, max_length=500)


class MetricsResponse(BaseModel):
    """Aggregated FinOps and audit performance metrics."""

    total_claims: int
    decisions_breakdown: dict[str, int]
    tier_distribution: dict[str, int]
    tier1_percentage: float
    tier2_percentage: float
    total_tokens_used: int
    total_input_tokens: int
    total_output_tokens: int
    total_estimated_cost_inr: float
    total_cost_saved_inr: float
    savings_percentage: float
    avg_latency_ms: float
    p50_latency_ms: float
    p95_latency_ms: float
    security_flags_count: int
    pii_redactions_count: int
    policy_violations_count: int
    recent_telemetry: list[dict[str, Any]]
