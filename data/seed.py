"""Database seeding script for SpendGuard AI corporate policies and historical claims."""

import argparse
import json
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import get_settings
from app.database import db_session, init_db, utc_now_iso


POLICIES_DATA: list[tuple[str, str, str, float, float, int, str]] = [
    # MEALS (§3.1)
    ("Analyst", "TIER_1", "MEALS", 1500.0, 1500.0, 1, "Corporate Expense Policy §3.1"),
    ("Analyst", "TIER_2", "MEALS", 1000.0, 1000.0, 1, "Corporate Expense Policy §3.1"),
    ("Manager", "TIER_1", "MEALS", 3000.0, 3000.0, 1, "Corporate Expense Policy §3.1"),
    ("Manager", "TIER_2", "MEALS", 2000.0, 2000.0, 1, "Corporate Expense Policy §3.1"),
    ("Director", "TIER_1", "MEALS", 6000.0, 6000.0, 1, "Corporate Expense Policy §3.1"),
    ("Director", "TIER_2", "MEALS", 4000.0, 4000.0, 1, "Corporate Expense Policy §3.1"),
    # LODGING (§3.2)
    ("Analyst", "TIER_1", "LODGING", 5500.0, 5500.0, 1, "Corporate Expense Policy §3.2"),
    ("Analyst", "TIER_2", "LODGING", 3500.0, 3500.0, 1, "Corporate Expense Policy §3.2"),
    ("Manager", "TIER_1", "LODGING", 8500.0, 8500.0, 1, "Corporate Expense Policy §3.2"),
    ("Manager", "TIER_2", "LODGING", 5500.0, 5500.0, 1, "Corporate Expense Policy §3.2"),
    ("Director", "TIER_1", "LODGING", 15000.0, 15000.0, 1, "Corporate Expense Policy §3.2"),
    ("Director", "TIER_2", "LODGING", 10000.0, 10000.0, 1, "Corporate Expense Policy §3.2"),
    # TRAVEL (§3.3)
    ("Analyst", "TIER_1", "TRAVEL", 8000.0, 8000.0, 1, "Corporate Expense Policy §3.3"),
    ("Analyst", "TIER_2", "TRAVEL", 6000.0, 6000.0, 1, "Corporate Expense Policy §3.3"),
    ("Manager", "TIER_1", "TRAVEL", 15000.0, 15000.0, 1, "Corporate Expense Policy §3.3"),
    ("Manager", "TIER_2", "TRAVEL", 12000.0, 12000.0, 1, "Corporate Expense Policy §3.3"),
    ("Director", "TIER_1", "TRAVEL", 30000.0, 30000.0, 1, "Corporate Expense Policy §3.3"),
    ("Director", "TIER_2", "TRAVEL", 25000.0, 25000.0, 1, "Corporate Expense Policy §3.3"),
    # CLIENT_ENTERTAINMENT (§3.4)
    ("Analyst", "TIER_1", "CLIENT_ENTERTAINMENT", 2500.0, 2500.0, 1, "Corporate Expense Policy §3.4"),
    ("Analyst", "TIER_2", "CLIENT_ENTERTAINMENT", 1800.0, 1800.0, 1, "Corporate Expense Policy §3.4"),
    ("Manager", "TIER_1", "CLIENT_ENTERTAINMENT", 5000.0, 5000.0, 1, "Corporate Expense Policy §3.4"),
    ("Manager", "TIER_2", "CLIENT_ENTERTAINMENT", 3500.0, 3500.0, 1, "Corporate Expense Policy §3.4"),
    ("Director", "TIER_1", "CLIENT_ENTERTAINMENT", 10000.0, 10000.0, 1, "Corporate Expense Policy §3.4"),
    ("Director", "TIER_2", "CLIENT_ENTERTAINMENT", 7000.0, 7000.0, 1, "Corporate Expense Policy §3.4"),
    # LOCAL_CONVEYANCE (§3.5)
    ("Analyst", "TIER_1", "LOCAL_CONVEYANCE", 1200.0, 1200.0, 0, "Corporate Expense Policy §3.5"),
    ("Analyst", "TIER_2", "LOCAL_CONVEYANCE", 800.0, 800.0, 0, "Corporate Expense Policy §3.5"),
    ("Manager", "TIER_1", "LOCAL_CONVEYANCE", 2000.0, 2000.0, 0, "Corporate Expense Policy §3.5"),
    ("Manager", "TIER_2", "LOCAL_CONVEYANCE", 1500.0, 1500.0, 0, "Corporate Expense Policy §3.5"),
    ("Director", "TIER_1", "LOCAL_CONVEYANCE", 4000.0, 4000.0, 0, "Corporate Expense Policy §3.5"),
    ("Director", "TIER_2", "LOCAL_CONVEYANCE", 3000.0, 3000.0, 0, "Corporate Expense Policy §3.5"),
    # OFFICE_SUPPLIES (§3.6)
    ("Analyst", "TIER_1", "OFFICE_SUPPLIES", 3000.0, 3000.0, 1, "Corporate Expense Policy §3.6"),
    ("Analyst", "TIER_2", "OFFICE_SUPPLIES", 2000.0, 2000.0, 1, "Corporate Expense Policy §3.6"),
    ("Manager", "TIER_1", "OFFICE_SUPPLIES", 5000.0, 5000.0, 1, "Corporate Expense Policy §3.6"),
    ("Manager", "TIER_2", "OFFICE_SUPPLIES", 4000.0, 4000.0, 1, "Corporate Expense Policy §3.6"),
    ("Director", "TIER_1", "OFFICE_SUPPLIES", 10000.0, 10000.0, 1, "Corporate Expense Policy §3.6"),
    ("Director", "TIER_2", "OFFICE_SUPPLIES", 8000.0, 8000.0, 1, "Corporate Expense Policy §3.6"),
]


HISTORICAL_CLAIMS = [
    {
        "claim_id": "CLM-2026-1001",
        "employee_id": "EMP-101",
        "employee_role": "Analyst",
        "city_tier": "TIER_1",
        "category": "MEALS",
        "merchant_name": "Darshini Tiffins",
        "merchant_gstin": "29AABCU9603R1ZM",
        "invoice_date": "2026-12-09",
        "total_amount": 680.0,
        "tax_amount": 32.38,
        "line_items": [
            {"name": "Masala Dosa", "qty": 2, "amount": 320.0, "restricted": False},
            {"name": "Filter Coffee", "qty": 4, "amount": 327.62, "restricted": False},
        ],
        "decision": "APPROVED",
        "confidence_score": 0.97,
        "routing_tier": "TIER_1_FAST",
        "latency_ms": 42,
        "input_tokens": 310,
        "output_tokens": 115,
        "estimated_cost_inr": 0.0065,
        "cost_saved_inr": 0.1337,
    },
    {
        "claim_id": "CLM-2026-1002",
        "employee_id": "EMP-102",
        "employee_role": "Manager",
        "city_tier": "TIER_1",
        "category": "TRAVEL",
        "merchant_name": "IndiGo Airlines",
        "merchant_gstin": "07AABCI2726B1Z5",
        "invoice_date": "2026-12-08",
        "total_amount": 6450.0,
        "tax_amount": 307.14,
        "line_items": [
            {"name": "BLR-BOM Economy Airfare", "qty": 1, "amount": 6142.86, "restricted": False},
        ],
        "decision": "APPROVED",
        "confidence_score": 0.95,
        "routing_tier": "TIER_2_MULTIMODAL",
        "latency_ms": 590,
        "input_tokens": 640,
        "output_tokens": 210,
        "estimated_cost_inr": 0.1460,
        "cost_saved_inr": 0.0,
    },
    {
        "claim_id": "CLM-2026-1003",
        "employee_id": "EMP-103",
        "employee_role": "Manager",
        "city_tier": "TIER_1",
        "category": "LODGING",
        "merchant_name": "Taj West End Bengaluru",
        "merchant_gstin": "29AAACT3957G1ZU",
        "invoice_date": "2026-12-07",
        "total_amount": 7800.0,
        "tax_amount": 936.0,
        "line_items": [
            {"name": "Deluxe Room Tariff 1 Night", "qty": 1, "amount": 6864.0, "restricted": False},
        ],
        "decision": "APPROVED",
        "confidence_score": 0.96,
        "routing_tier": "TIER_2_MULTIMODAL",
        "latency_ms": 615,
        "input_tokens": 650,
        "output_tokens": 205,
        "estimated_cost_inr": 0.1453,
        "cost_saved_inr": 0.0,
    },
    {
        "claim_id": "CLM-2026-1004",
        "employee_id": "EMP-101",
        "employee_role": "Analyst",
        "city_tier": "TIER_1",
        "category": "MEALS",
        "merchant_name": "Biryani Blues",
        "merchant_gstin": "07AAACB5342P1Z8",
        "invoice_date": "2026-11-28",
        "total_amount": 945.0,
        "tax_amount": 45.0,
        "line_items": [
            {"name": "Hyderabadi Veg Biryani", "qty": 2, "amount": 600.0, "restricted": False},
            {"name": "Mirchi Ka Salan", "qty": 2, "amount": 300.0, "restricted": False},
        ],
        "decision": "APPROVED",
        "confidence_score": 0.96,
        "routing_tier": "TIER_1_FAST",
        "latency_ms": 38,
        "input_tokens": 295,
        "output_tokens": 110,
        "estimated_cost_inr": 0.0062,
        "cost_saved_inr": 0.1340,
    },
    {
        "claim_id": "CLM-2026-1005",
        "employee_id": "EMP-104",
        "employee_role": "Director",
        "city_tier": "TIER_1",
        "category": "CLIENT_ENTERTAINMENT",
        "merchant_name": "Bombay Canteen",
        "merchant_gstin": "27AAACB9876M1Z2",
        "invoice_date": "2026-12-06",
        "total_amount": 4200.0,
        "tax_amount": 200.0,
        "line_items": [
            {"name": "Chef Tasting Menu", "qty": 4, "amount": 4000.0, "restricted": False},
        ],
        "decision": "APPROVED",
        "confidence_score": 0.95,
        "routing_tier": "TIER_1_FAST",
        "latency_ms": 48,
        "input_tokens": 330,
        "output_tokens": 120,
        "estimated_cost_inr": 0.0069,
        "cost_saved_inr": 0.1333,
    },
    {
        "claim_id": "CLM-2026-1006",
        "employee_id": "EMP-105",
        "employee_role": "Analyst",
        "city_tier": "TIER_2",
        "category": "LODGING",
        "merchant_name": "Lemon Tree Hotel Jaipur",
        "merchant_gstin": "08AAACL4125K1Z1",
        "invoice_date": "2026-12-09",
        "total_amount": 3150.0,
        "tax_amount": 378.0,
        "line_items": [
            {"name": "Standard Room Tariff", "qty": 1, "amount": 2772.0, "restricted": False},
        ],
        "decision": "APPROVED",
        "confidence_score": 0.96,
        "routing_tier": "TIER_1_FAST",
        "latency_ms": 44,
        "input_tokens": 300,
        "output_tokens": 112,
        "estimated_cost_inr": 0.0064,
        "cost_saved_inr": 0.1338,
    },
    {
        "claim_id": "CLM-2026-1007",
        "employee_id": "EMP-102",
        "employee_role": "Manager",
        "city_tier": "TIER_2",
        "category": "MEALS",
        "merchant_name": "Chokhi Dhani",
        "merchant_gstin": "08AAACC6190D1Z3",
        "invoice_date": "2026-12-10",
        "total_amount": 1680.0,
        "tax_amount": 80.0,
        "line_items": [
            {"name": "Rajasthani Thali", "qty": 2, "amount": 1600.0, "restricted": False},
        ],
        "decision": "APPROVED",
        "confidence_score": 0.97,
        "routing_tier": "TIER_1_FAST",
        "latency_ms": 39,
        "input_tokens": 288,
        "output_tokens": 108,
        "estimated_cost_inr": 0.0061,
        "cost_saved_inr": 0.1341,
    },
    {
        "claim_id": "CLM-2026-1008",
        "employee_id": "EMP-103",
        "employee_role": "Manager",
        "city_tier": "TIER_1",
        "category": "MEALS",
        "merchant_name": "Toit Brewpub",
        "merchant_gstin": "29AAACT5512N1Z9",
        "invoice_date": "2026-12-05",
        "total_amount": 2650.0,
        "tax_amount": 126.19,
        "line_items": [
            {"name": "Wood Fired Pizza", "qty": 2, "amount": 1123.81, "restricted": False},
            {"name": "Craft Beer Pint", "qty": 4, "amount": 1400.0, "restricted": True},
        ],
        "decision": "FLAGGED_FOR_REVIEW",
        "confidence_score": 0.94,
        "policy_violations": [
            {
                "code": "RESTRICTED_ITEM",
                "detail": "Alcoholic beverage ('Craft Beer Pint') violates Corporate Expense Policy §4.2",
            }
        ],
        "routing_tier": "TIER_2_MULTIMODAL",
        "latency_ms": 620,
        "input_tokens": 625,
        "output_tokens": 205,
        "estimated_cost_inr": 0.1426,
        "cost_saved_inr": 0.0,
    },
    {
        "claim_id": "CLM-2026-1009",
        "employee_id": "EMP-104",
        "employee_role": "Director",
        "city_tier": "TIER_1",
        "category": "OFFICE_SUPPLIES",
        "merchant_name": "Staples India Retail",
        "merchant_gstin": "27AAACS1234H1Z4",
        "invoice_date": "2026-12-04",
        "total_amount": 2450.0,
        "tax_amount": 373.73,
        "line_items": [
            {"name": "Ergonomic Laptop Stand", "qty": 1, "amount": 1400.0, "restricted": False},
            {"name": "USB-C Hub Adapter", "qty": 1, "amount": 676.27, "restricted": False},
        ],
        "decision": "APPROVED",
        "confidence_score": 0.98,
        "routing_tier": "TIER_1_FAST",
        "latency_ms": 36,
        "input_tokens": 290,
        "output_tokens": 110,
        "estimated_cost_inr": 0.0062,
        "cost_saved_inr": 0.1340,
    },
    {
        "claim_id": "CLM-2026-1010",
        "employee_id": "EMP-105",
        "employee_role": "Analyst",
        "city_tier": "TIER_1",
        "category": "LOCAL_CONVEYANCE",
        "merchant_name": "Uber India Systems",
        "merchant_gstin": "07AAACU7754D1Z6",
        "invoice_date": "2026-12-10",
        "total_amount": 540.0,
        "tax_amount": 25.71,
        "line_items": [
            {"name": "Airport Cab Ride T2 to Koramangala", "qty": 1, "amount": 514.29, "restricted": False},
        ],
        "decision": "APPROVED",
        "confidence_score": 0.97,
        "routing_tier": "TIER_1_FAST",
        "latency_ms": 35,
        "input_tokens": 280,
        "output_tokens": 105,
        "estimated_cost_inr": 0.0060,
        "cost_saved_inr": 0.1342,
    },
]


def seed_policies(db_path: str | None = None) -> int:
    """Seed spend policies idempotently."""
    init_db(db_path)
    with db_session(db_path) as conn:
        conn.executemany(
            """
            INSERT OR REPLACE INTO policies (
                employee_role, city_tier, category, per_diem_cap_inr,
                max_single_claim_inr, requires_gstin, policy_section
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            POLICIES_DATA,
        )
        return len(POLICIES_DATA)


def seed_database(
    db_path: str | None = None,
    *,
    reset: bool = False,
    include_claims: bool = True,
) -> dict[str, int]:
    """Initialize and seed SQLite database with policies and optional historical claims."""
    path = init_db(db_path)
    if reset:
        with db_session(str(path)) as conn:
            conn.execute("DELETE FROM policies")
            conn.execute("DELETE FROM claims")
            conn.execute("DELETE FROM finops_telemetry")
            conn.execute("DELETE FROM idempotency_keys")

    policies_count = seed_policies(str(path))
    claims_inserted = 0

    if include_claims:
        now_iso = utc_now_iso()
        with db_session(str(path)) as conn:
            for item in HISTORICAL_CLAIMS:
                exists = conn.execute(
                    "SELECT 1 FROM claims WHERE claim_id = ?", (item["claim_id"],)
                ).fetchone()
                if exists:
                    continue
                violations = item.get("policy_violations", [])
                conn.execute(
                    """
                    INSERT INTO claims (
                        claim_id, employee_id, employee_role, city_tier, category,
                        merchant_name, merchant_gstin, invoice_date, currency,
                        total_amount, tax_amount, line_items_json, decision, confidence_score,
                        policy_violations_json, security_flags_json, pii_redacted_fields_json,
                        audit_trace_json, is_seeded, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'INR', ?, ?, ?, ?, ?, ?, '[]', '[]', NULL, 1, ?)
                    """,
                    (
                        item["claim_id"],
                        item["employee_id"],
                        item["employee_role"],
                        item["city_tier"],
                        item["category"],
                        item["merchant_name"],
                        item["merchant_gstin"],
                        item["invoice_date"],
                        item["total_amount"],
                        item["tax_amount"],
                        json.dumps(item["line_items"]),
                        item["decision"],
                        item["confidence_score"],
                        json.dumps(violations),
                        now_iso,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO finops_telemetry (
                        claim_id, routing_tier, latency_ms, input_tokens, output_tokens,
                        tokens_used, estimated_cost_inr, cost_saved_vs_all_tier2_inr,
                        escalation_reasons_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '[]', ?)
                    """,
                    (
                        item["claim_id"],
                        item["routing_tier"],
                        item["latency_ms"],
                        item["input_tokens"],
                        item["output_tokens"],
                        item["input_tokens"] + item["output_tokens"],
                        item["estimated_cost_inr"],
                        item["cost_saved_inr"],
                        now_iso,
                    ),
                )
                claims_inserted += 1

    return {"policies": policies_count, "claims_inserted": claims_inserted}


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed SpendGuard AI SQLite database.")
    parser.add_argument("--db-path", default=get_settings().db_path, help="SQLite DB path")
    parser.add_argument("--reset", action="store_true", help="Clear existing records before seeding")
    args = parser.parse_args()
    summary = seed_database(args.db_path, reset=args.reset, include_claims=True)
    print(f"Seeded {args.db_path}: {summary['policies']} policies, {summary['claims_inserted']} historical claims.")


if __name__ == "__main__":
    main()
