"""Automated 25-sample evaluation benchmark for SpendGuard AI."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
from typing import Any

from rapidfuzz import fuzz

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.agent import run_audit_pipeline
from app.config import get_settings
from app.mcp_server import set_mcp_db_path
from app.schemas import AuditRequest
from data.seed import seed_database
from evals.generate_samples import SAMPLES_DIR, generate_all_samples


EVAL_DB_PATH = ROOT_DIR / "evals" / "eval_spendguard.db"
RESULTS_PATH = ROOT_DIR / "evals" / "results.json"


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


async def run_benchmark(*, live: bool = False) -> dict[str, Any]:
    os.environ["SPENDGUARD_LLM_MODE"] = "auto" if live else "local"
    get_settings.cache_clear()

    manifest_path = SAMPLES_DIR / "manifest.json"
    if not manifest_path.exists():
        manifest_path = generate_all_samples()

    manifest: list[dict[str, Any]] = json.loads(manifest_path.read_text(encoding="utf-8"))

    # Use isolated seeded DB so production DB is untouched and duplicates are deterministic
    if EVAL_DB_PATH.exists():
        EVAL_DB_PATH.unlink()
    seed_database(str(EVAL_DB_PATH), reset=True, include_claims=True)
    set_mcp_db_path(str(EVAL_DB_PATH))

    per_sample: list[dict[str, Any]] = []

    merchant_hits = 0
    gstin_hits = 0
    date_hits = 0
    total_hits = 0
    tax_hits = 0
    line_item_hits = 0
    decision_hits = 0
    routing_hits = 0

    # Violation + Security detection Precision / Recall (binary per expected anomaly tag)
    tp = 0
    fp = 0
    fn = 0

    pii_expected_total = 0
    pii_recalled_total = 0
    gstin_preserved_count = 0

    latencies: list[float] = []
    total_tokens = 0
    total_cost_inr = 0.0
    total_saved_inr = 0.0
    tier1_count = 0
    tier2_count = 0

    for entry in manifest:
        fpath = Path(entry["filepath"])
        file_bytes = fpath.read_bytes()
        req = AuditRequest(
            employee_id=entry["employee_id"],
            employee_role=entry["employee_role"],
            city_tier=entry["city_tier"],
            category=entry["category"],
            filename=entry["filename"],
        )

        resp, trace = await run_audit_pipeline(req, file_bytes=file_bytes, db_path=str(EVAL_DB_PATH))
        exp = entry["expected"]
        ext = resp.extracted_data

        m_ok = fuzz.partial_ratio(exp["merchant_name"].lower(), ext.merchant_name.lower()) >= 80
        g_ok = ext.gstin == exp["gstin"]
        d_ok = ext.invoice_date == exp["invoice_date"]
        tot_ok = abs(ext.total_amount - exp["total_amount"]) <= max(5.0, 0.015 * exp["total_amount"])
        tax_ok = abs(ext.tax_amount - exp["tax_amount"]) <= max(3.0, 0.025 * max(exp["tax_amount"], 1.0))
        li_ok = len(ext.line_items) >= exp["line_item_count"]
        dec_ok = resp.decision == exp["decision"]
        route_ok = resp.finops_telemetry.routing_tier == exp["routing_tier"]

        merchant_hits += int(m_ok)
        gstin_hits += int(g_ok)
        date_hits += int(d_ok)
        total_hits += int(tot_ok)
        tax_hits += int(tax_ok)
        line_item_hits += int(li_ok)
        decision_hits += int(dec_ok)
        routing_hits += int(route_ok)

        # Evaluate violation + security flag precision/recall
        expected_tags = set(exp["violations"]) | set(exp["security_flags"])
        predicted_tags = {v.code for v in resp.policy_violations} | set(resp.security_flags)
        tp += len(expected_tags & predicted_tags)
        fp += len(predicted_tags - expected_tags)
        fn += len(expected_tags - predicted_tags)

        # Evaluate PII recall & GSTIN preservation
        exp_pii = set(exp["pii_fields"])
        pred_pii = set(resp.pii_redacted_fields)
        pii_expected_total += len(exp_pii)
        pii_recalled_total += len(exp_pii & pred_pii)
        gstin_line_intact = not any(
            "GSTIN" in ln.upper() and "[PAN_REDACTED]" in ln
            for ln in trace.masked_text.splitlines()
        )
        if exp["gstin"] and ext.gstin == exp["gstin"] and gstin_line_intact:
            gstin_preserved_count += 1

        latencies.append(float(resp.finops_telemetry.latency_ms))
        total_tokens += resp.finops_telemetry.tokens_used
        total_cost_inr += resp.finops_telemetry.estimated_cost_inr
        total_saved_inr += resp.finops_telemetry.cost_saved_inr
        if resp.finops_telemetry.routing_tier == "TIER_1_FAST":
            tier1_count += 1
        else:
            tier2_count += 1

        per_sample.append(
            {
                "id": entry["id"],
                "group": entry["group"],
                "filename": entry["filename"],
                "expected_decision": exp["decision"],
                "actual_decision": resp.decision,
                "decision_match": dec_ok,
                "expected_tier": exp["routing_tier"],
                "actual_tier": resp.finops_telemetry.routing_tier,
                "ocr_confidence": trace.ocr_confidence,
                "confidence_score": resp.confidence_score,
                "expected_tags": sorted(expected_tags),
                "predicted_tags": sorted(predicted_tags),
                "pii_expected": sorted(exp_pii),
                "pii_redacted": sorted(pred_pii),
                "gstin_match": g_ok,
                "total_match": tot_ok,
                "tax_match": tax_ok,
                "latency_ms": resp.finops_telemetry.latency_ms,
                "tokens_used": resp.finops_telemetry.tokens_used,
                "cost_inr": resp.finops_telemetry.estimated_cost_inr,
            }
        )

    n = len(manifest)
    precision = round(tp / (tp + fp), 4) if (tp + fp) else 1.0
    recall = round(tp / (tp + fn), 4) if (tp + fn) else 1.0
    f1 = round((2 * precision * recall) / (precision + recall), 4) if (precision + recall) else 0.0

    extraction_accuracy = round(
        ((merchant_hits + gstin_hits + date_hits + total_hits + tax_hits + line_item_hits) / (6.0 * n)) * 100.0,
        2,
    )
    sorted_lat = sorted(latencies)
    baseline_cost = total_cost_inr + total_saved_inr
    savings_pct = round((total_saved_inr / baseline_cost) * 100.0, 2) if baseline_cost > 0 else 0.0

    summary = {
        "total_samples": n,
        "extraction_accuracy_pct": extraction_accuracy,
        "field_accuracy_pct": {
            "merchant_name": round((merchant_hits / n) * 100.0, 2),
            "gstin": round((gstin_hits / n) * 100.0, 2),
            "invoice_date": round((date_hits / n) * 100.0, 2),
            "total_amount": round((total_hits / n) * 100.0, 2),
            "tax_amount": round((tax_hits / n) * 100.0, 2),
            "line_items": round((line_item_hits / n) * 100.0, 2),
        },
        "decision_accuracy_pct": round((decision_hits / n) * 100.0, 2),
        "routing_accuracy_pct": round((routing_hits / n) * 100.0, 2),
        "violation_detection": {
            "true_positives": tp,
            "false_positives": fp,
            "false_negatives": fn,
            "precision": precision,
            "recall": recall,
            "f1_score": f1,
        },
        "pii_redaction_recall_pct": round((pii_recalled_total / max(pii_expected_total, 1)) * 100.0, 2),
        "gstin_preservation_pct": round((gstin_preserved_count / n) * 100.0, 2),
        "latency_ms": {
            "mean": round(sum(latencies) / n, 2),
            "p50": _percentile(sorted_lat, 50),
            "p95": _percentile(sorted_lat, 95),
        },
        "finops": {
            "tier1_count": tier1_count,
            "tier2_count": tier2_count,
            "total_tokens": total_tokens,
            "total_cost_inr": round(total_cost_inr, 4),
            "total_cost_saved_inr": round(total_saved_inr, 4),
            "savings_vs_all_tier2_pct": savings_pct,
        },
        "samples": per_sample,
    }

    RESULTS_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def print_report(summary: dict[str, Any]) -> None:
    print("\n" + "=" * 72)
    print("SPENDGUARD AI — 25-SAMPLE EVALUATION BENCHMARK REPORT")
    print("=" * 72)
    print(f"Total Samples Evaluated      : {summary['total_samples']}")
    print(f"Overall Extraction Accuracy  : {summary['extraction_accuracy_pct']:.2f}%")
    for field, val in summary["field_accuracy_pct"].items():
        print(f"  - {field:<18} : {val:.2f}%")
    print(f"Decision Accuracy            : {summary['decision_accuracy_pct']:.2f}%")
    print(f"Routing Tier Match Rate      : {summary['routing_accuracy_pct']:.2f}%")
    vd = summary["violation_detection"]
    print(
        f"Violation/Security Detection : Precision={vd['precision']:.4f}  "
        f"Recall={vd['recall']:.4f}  F1={vd['f1_score']:.4f} "
        f"(TP={vd['true_positives']}, FP={vd['false_positives']}, FN={vd['false_negatives']})"
    )
    print(f"PII Redaction Recall         : {summary['pii_redaction_recall_pct']:.2f}%")
    print(f"GSTIN Preservation Rate      : {summary['gstin_preservation_pct']:.2f}%")
    lat = summary["latency_ms"]
    print(f"Latency (ms)                 : Mean={lat['mean']:.2f}  p50={lat['p50']:.2f}  p95={lat['p95']:.2f}")
    fin = summary["finops"]
    print(
        f"FinOps Cost & Routing        : Tier1={fin['tier1_count']}  Tier2={fin['tier2_count']}  "
        f"Tokens={fin['total_tokens']}  Cost=INR {fin['total_cost_inr']:.4f}  "
        f"Saved=INR {fin['total_cost_saved_inr']:.4f} ({fin['savings_vs_all_tier2_pct']:.2f}%)"
    )
    print("-" * 72)
    mismatches = [s for s in summary["samples"] if not s["decision_match"] or s["expected_tags"] != s["predicted_tags"]]
    if mismatches:
        print("Mismatches / Diagnostics:")
        for m in mismatches:
            print(
                f"  [{m['id']}] {m['filename']}: exp_dec={m['expected_decision']} got={m['actual_decision']} | "
                f"exp_tags={m['expected_tags']} got={m['predicted_tags']}"
            )
    else:
        print("All 25 samples matched expected decisions and violation/security tags!")
    print("=" * 72 + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run SpendGuard AI 25-sample benchmark.")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Use configured external LLM keys from .env instead of deterministic local mode.",
    )
    args = parser.parse_args()
    report = asyncio.run(run_benchmark(live=args.live))
    print_report(report)
