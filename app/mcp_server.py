"""Model Context Protocol (MCP) server exposing auditable read-only policy and verification tools."""

from datetime import datetime
import json
import os
import re
import time
from typing import Any

import mcp
from mcp.server import MCPServer
from rapidfuzz import fuzz

from app.config import get_settings
from app.database import db_session, init_db


_RUNTIME_DB_PATH: str | None = None


def set_mcp_db_path(db_path: str | None) -> None:
    """Allow runtime/test code to bind the MCP tools to a specific SQLite DB."""
    global _RUNTIME_DB_PATH
    _RUNTIME_DB_PATH = db_path


def _active_db_path() -> str:
    return _RUNTIME_DB_PATH or os.environ.get("SPENDGUARD_DB_PATH") or get_settings().db_path


mcp_server = MCPServer(
    name="SpendGuard MCP",
    version="1.0.0",
    instructions="Auditable read-only corporate expense policy, duplicate claim, and line-item verification tools.",
)


# --- Restricted item taxonomy (Corporate Expense Policy §4.2–§4.4) ---
SAFE_NON_ALCOHOLIC_PHRASES = (
    "root beer",
    "ginger beer",
    "ginger ale",
    "virgin mojito",
    "non alcoholic",
    "non-alcoholic",
    "zero alcohol",
    "mocktail",
    "masala chai",
    "iced tea",
    "green tea",
    "cold coffee",
    "fresh lime",
    "buttermilk",
    "lassi",
    "jaljeera",
    "soda water",
    "tonic water",
    "mineral water",
    "paneer",
    "butter naan",
    "butter chicken",
    "butter masala",
)

RESTRICTED_RULES: list[tuple[str, str, str, tuple[str, ...]]] = [
    (
        "Alcoholic beverage",
        "ALCOHOL",
        "Corporate Expense Policy §4.2",
        (
            "beer",
            "craft beer",
            "pitcher",
            "pint",
            "draught",
            "lager",
            "ipa",
            "stout",
            "wine",
            "red wine",
            "white wine",
            "champagne",
            "prosecco",
            "whiskey",
            "whisky",
            "scotch",
            "bourbon",
            "single malt",
            "vodka",
            "rum",
            "gin",
            "tequila",
            "brandy",
            "cognac",
            "cocktail",
            "mojito",
            "margarita",
            "sangria",
            "long island",
            "kingfisher",
            "bira",
            "budweiser",
            "heineken",
            "corona",
            "hoegaarden",
            "carlsberg",
            "old monk",
            "glenfiddich",
            "chivas",
            "jack daniels",
            "johnnie walker",
            "absolut",
            "smirnoff",
            "bacardi",
            "imfl",
            "liquor",
            "alcohol",
            "bar charges",
            "peg",
        ),
    ),
    (
        "Tobacco or vaping product",
        "TOBACCO",
        "Corporate Expense Policy §4.3",
        (
            "cigarette",
            "cigarettes",
            "marlboro",
            "gold flake",
            "classic milds",
            "classic regular",
            "cigar",
            "tobacco",
            "hookah",
            "sheesha",
            "shisha",
            "vape",
            "e-cigarette",
            "juul",
            "nicotine",
        ),
    ),
    (
        "Personal entertainment or wellness",
        "PERSONAL_ENTERTAINMENT",
        "Corporate Expense Policy §4.4",
        (
            "spa",
            "massage",
            "salon",
            "manicure",
            "pedicure",
            "facial",
            "casino",
            "lottery",
            "betting",
            "gaming",
            "movie ticket",
            "cinema",
            "mini bar",
            "minibar",
            "pay per view",
            "gift card",
            "personal shopping",
            "nightclub",
        ),
    ),
]


def _parse_date(date_str: str | None) -> datetime | None:
    if not date_str:
        return None
    cleaned = date_str.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d-%b-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def _default_policy(employee_role: str, city_tier: str, category: str) -> dict[str, Any]:
    role_caps = {
        "Analyst": {"TIER_1": 1500.0, "TIER_2": 1000.0},
        "Manager": {"TIER_1": 3000.0, "TIER_2": 2000.0},
        "Director": {"TIER_1": 6000.0, "TIER_2": 4000.0},
    }
    cat_mult = {
        "MEALS": 1.0,
        "LOCAL_CONVEYANCE": 1.2,
        "OFFICE_SUPPLIES": 2.0,
        "LODGING": 3.5,
        "TRAVEL": 5.0,
        "CLIENT_ENTERTAINMENT": 1.5,
    }
    base = role_caps.get(employee_role, role_caps["Analyst"]).get(city_tier, 1500.0)
    cap = round(base * cat_mult.get(category, 1.0), 2)
    return {
        "found": False,
        "employee_role": employee_role,
        "city_tier": city_tier,
        "category": category,
        "per_diem_cap_inr": cap,
        "max_single_claim_inr": cap,
        "requires_gstin": True,
        "policy_section": "Corporate Expense Policy §3.0 (Fallback Cap)",
    }


@mcp_server.tool()
def get_employee_policy(employee_role: str, city_tier: str, category: str) -> dict[str, Any]:
    """
    Fetch corporate spend cap and GST rules for a given employee role, city tier, and expense category.
    Read-only query against the SpendGuard policy table.
    """
    role_norm = employee_role.strip().title()
    tier_norm = city_tier.strip().upper().replace("-", "_").replace(" ", "_")
    if tier_norm in {"1", "TIER1"}:
        tier_norm = "TIER_1"
    elif tier_norm in {"2", "TIER2"}:
        tier_norm = "TIER_2"
    cat_norm = category.strip().upper().replace(" ", "_")

    db_path = _active_db_path()
    init_db(db_path)
    with db_session(db_path) as conn:
        row = conn.execute(
            """
            SELECT employee_role, city_tier, category, per_diem_cap_inr,
                   max_single_claim_inr, requires_gstin, policy_section
            FROM policies
            WHERE lower(employee_role) = lower(?)
              AND upper(city_tier) = upper(?)
              AND upper(category) = upper(?)
            LIMIT 1
            """,
            (role_norm, tier_norm, cat_norm),
        ).fetchone()

    if row:
        return {
            "found": True,
            "employee_role": row["employee_role"],
            "city_tier": row["city_tier"],
            "category": row["category"],
            "per_diem_cap_inr": float(row["per_diem_cap_inr"]),
            "max_single_claim_inr": float(row["max_single_claim_inr"]),
            "requires_gstin": bool(row["requires_gstin"]),
            "policy_section": row["policy_section"],
        }
    return _default_policy(role_norm, tier_norm, cat_norm)


@mcp_server.tool()
def check_duplicate_claim(
    employee_id: str,
    merchant_gstin: str,
    amount: float,
    invoice_date: str,
    invoice_number: str = "",
) -> dict[str, Any]:
    """
    Detect exact duplicates, fuzzy near-duplicates within a 7-day window,
    and cross-employee duplicate GST invoices. Read-only query against historical claims.
    """
    window_days = get_settings().duplicate_window_days
    db_path = _active_db_path()
    init_db(db_path)

    norm_emp = employee_id.strip()
    norm_gstin = (merchant_gstin or "").strip().upper()
    norm_inv = (invoice_number or "").strip().upper()
    target_dt = _parse_date(invoice_date)

    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT claim_id, employee_id, merchant_name, merchant_gstin,
                   invoice_date, invoice_number, total_amount, decision, created_at
            FROM claims
            WHERE decision != 'REJECTED'
              AND (employee_id = ? OR (merchant_gstin = ? AND ? != ''))
            ORDER BY created_at DESC
            LIMIT 250
            """,
            (norm_emp, norm_gstin, norm_gstin),
        ).fetchall()

    matches: list[dict[str, Any]] = []
    highest_type = "NONE"
    best_similarity = 0.0

    for row in rows:
        hist_emp = (row["employee_id"] or "").strip()
        hist_gstin = (row["merchant_gstin"] or "").strip().upper()
        hist_inv = (row["invoice_number"] or "").strip().upper()
        hist_amount = float(row["total_amount"])
        hist_dt = _parse_date(row["invoice_date"])

        # Exempt distinct explicit invoice numbers on legitimate multiple bills
        if norm_inv and hist_inv and norm_inv != hist_inv:
            continue

        # Date window evaluation
        if target_dt and hist_dt:
            day_diff = abs((target_dt - hist_dt).days)
            if day_diff > window_days:
                continue
        else:
            day_diff = 0 if (invoice_date or "").strip() == (row["invoice_date"] or "").strip() else 999
            if day_diff > window_days:
                continue

        gstin_sim = 0.0
        if norm_gstin and hist_gstin:
            gstin_sim = float(fuzz.ratio(norm_gstin, hist_gstin))
        amount_diff = abs(hist_amount - amount)
        max_amt = max(hist_amount, amount, 1.0)
        amount_pct_diff = amount_diff / max_amt

        is_exact_same_fields = (
            bool(norm_gstin and hist_gstin and norm_gstin == hist_gstin)
            and day_diff == 0
            and amount_diff <= 1.0
        )

        # Cross-employee collision: different employee submitting exact same GSTIN + date + amount
        if hist_emp != norm_emp:
            if is_exact_same_fields:
                dup_kind = "CROSS_EMPLOYEE_DUPLICATE"
                best_similarity = max(best_similarity, 0.99)
                if highest_type not in ("EXACT_DUPLICATE",):
                    highest_type = "CROSS_EMPLOYEE_DUPLICATE"
                matches.append(
                    {
                        "existing_claim_id": row["claim_id"],
                        "employee_id": hist_emp,
                        "merchant_name": row["merchant_name"],
                        "merchant_gstin": hist_gstin,
                        "invoice_date": row["invoice_date"],
                        "total_amount": hist_amount,
                        "days_apart": day_diff,
                        "match_type": dup_kind,
                        "similarity_score": 0.99,
                    }
                )
            continue

        is_fuzzy_near = (
            (gstin_sim >= 86.0 and amount_pct_diff <= 0.10 and day_diff <= window_days)
            or (
                (not norm_gstin or not hist_gstin)
                and amount_diff <= 5.0
                and day_diff <= window_days
            )
        )

        if is_exact_same_fields or is_fuzzy_near:
            dup_kind = "EXACT_DUPLICATE" if is_exact_same_fields else "FUZZY_NEAR_DUPLICATE"
            sim_score = round(
                1.0 if is_exact_same_fields else max(0.75, (gstin_sim / 100.0) * (1.0 - amount_pct_diff)),
                4,
            )
            best_similarity = max(best_similarity, sim_score)
            if dup_kind == "EXACT_DUPLICATE":
                highest_type = "EXACT_DUPLICATE"
            elif highest_type not in ("EXACT_DUPLICATE", "CROSS_EMPLOYEE_DUPLICATE"):
                highest_type = "FUZZY_NEAR_DUPLICATE"
            matches.append(
                {
                    "existing_claim_id": row["claim_id"],
                    "employee_id": hist_emp,
                    "merchant_name": row["merchant_name"],
                    "merchant_gstin": hist_gstin,
                    "invoice_date": row["invoice_date"],
                    "total_amount": hist_amount,
                    "days_apart": day_diff,
                    "match_type": dup_kind,
                    "similarity_score": sim_score,
                }
            )

    return {
        "is_duplicate": highest_type != "NONE",
        "duplicate_type": highest_type,
        "window_days": window_days,
        "similarity_score": best_similarity,
        "matching_claims": matches,
    }


def _match_restricted_item(item_name: str) -> tuple[bool, str | None, str | None, str | None]:
    """Evaluate a line item name against corporate restricted-item rules."""
    cleaned = re.sub(r"[^a-z0-9\s-]", " ", item_name.lower()).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return False, None, None, None

    # Strip safe non-alcoholic phrases on strict word boundaries so substrings like "lassi"
    # inside "Classic Milds Cigarettes" never suppress real restricted-item detection.
    sanitized = cleaned
    for safe in SAFE_NON_ALCOHOLIC_PHRASES:
        sanitized = re.sub(rf"\b{re.escape(safe)}\b", " ", sanitized)
    sanitized = re.sub(r"\s+", " ", sanitized).strip()
    if not sanitized:
        return False, None, None, None

    tokens = sanitized.split()
    for label, category, section, keywords in RESTRICTED_RULES:
        for kw in keywords:
            if " " in kw:
                if kw in sanitized or fuzz.partial_ratio(kw, sanitized) >= 92:
                    return True, label, category, section
            else:
                if re.search(rf"\b{re.escape(kw)}\b", sanitized):
                    return True, label, category, section
                for tok in tokens:
                    if len(tok) >= 4 and fuzz.ratio(kw, tok) >= 88:
                        return True, label, category, section
    return False, None, None, None


@mcp_server.tool()
def validate_line_items(items: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Validate receipt line items against restricted spend categories (alcohol, tobacco, personal entertainment).
    Returns annotated items and any Corporate Expense Policy violations.
    """
    validated_items: list[dict[str, Any]] = []
    violations: list[dict[str, str]] = []

    for item in items:
        name = str(item.get("name", "")).strip()
        qty = float(item.get("qty", 1.0) or 1.0)
        amount = float(item.get("amount", 0.0) or 0.0)
        is_restricted, label, category, section = _match_restricted_item(name)
        validated_items.append(
            {
                "name": name,
                "qty": qty,
                "amount": amount,
                "restricted": is_restricted,
                "restriction_category": category,
                "policy_section": section,
            }
        )
        if is_restricted:
            violations.append(
                {
                    "code": "RESTRICTED_ITEM",
                    "detail": f"{label} ('{name}') violates {section}",
                    "item_name": name,
                }
            )

    return {
        "total_items": len(validated_items),
        "restricted_count": sum(1 for i in validated_items if i["restricted"]),
        "validated_items": validated_items,
        "violations": violations,
    }


async def invoke_tool_via_mcp(
    tool_name: str,
    arguments: dict[str, Any],
    db_path: str | None = None,
) -> tuple[dict[str, Any], float]:
    """
    Execute an MCP tool through a genuine mcp.Client <-> MCPServer JSON-RPC session.
    Returns (parsed_json_result, duration_ms).
    """
    if db_path is not None:
        set_mcp_db_path(db_path)

    start = time.perf_counter()
    async with mcp.Client(mcp_server) as client:
        call_res = await client.call_tool(tool_name, arguments)

    elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
    if call_res.is_error:
        err_text = call_res.content[0].text if call_res.content else "Unknown MCP tool error"
        raise RuntimeError(f"MCP tool '{tool_name}' failed: {err_text}")

    raw_text = call_res.content[0].text if call_res.content else "{}"
    parsed = json.loads(raw_text)
    return parsed, elapsed_ms


def list_registered_mcp_tools() -> list[str]:
    """Return names of tools registered on the SpendGuard MCP server."""
    return ["get_employee_policy", "check_duplicate_claim", "validate_line_items"]


if __name__ == "__main__":
    mcp_server.run(transport="stdio")
