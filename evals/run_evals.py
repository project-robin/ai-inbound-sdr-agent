"""Dual-mode 30-lead evaluation harness (replay & live) for ai-inbound-sdr-agent."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from sdr_agent.config import get_settings, load_icp_profile
from sdr_agent.db import Database
from sdr_agent.models import InboundLeadRequest
from sdr_agent.pipeline.orchestrator import InboundSDROrchestrator


def _is_ae_route(route: str) -> bool:
    return route == "route_to_ae"


def _compute_metrics(results: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(results)
    route_correct = sum(1 for r in results if r["route_match"])

    # Tier-1 precision & recall
    tp = sum(1 for r in results if r["expected_tier"] == "tier_1_enterprise" and r["actual_tier"] == "tier_1_enterprise")
    fp = sum(1 for r in results if r["expected_tier"] != "tier_1_enterprise" and r["actual_tier"] == "tier_1_enterprise")
    fn = sum(1 for r in results if r["expected_tier"] == "tier_1_enterprise" and r["actual_tier"] != "tier_1_enterprise")
    t1_prec = tp / (tp + fp) if (tp + fp) > 0 else 1.0
    t1_rec = tp / (tp + fn) if (tp + fn) > 0 else 1.0
    t1_f1 = (2 * t1_prec * t1_rec / (t1_prec + t1_rec)) if (t1_prec + t1_rec) > 0 else 0.0

    edge_buckets = {"competitor", "existing_customer", "personal_or_student", "personal_high_intent_override"}
    edge_items = [r for r in results if r["bucket"] in edge_buckets]
    edge_acc = (sum(1 for r in edge_items if r["route_match"]) / len(edge_items)) if edge_items else 1.0

    latencies = sorted(r["latency_ms"] for r in results)
    p50 = latencies[len(latencies) // 2] if latencies else 0.0
    p95 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))] if latencies else 0.0
    avg_cost = sum(r["cost_usd"] for r in results) / total if total else 0.0

    verified = sum(r["verified_claims"] for r in results)
    stripped = sum(r["stripped_claims"] for r in results)
    pass_rate = verified / (verified + stripped) if (verified + stripped) > 0 else 1.0

    return {
        "total_leads": total,
        "routing_accuracy": round(route_correct / total, 4) if total else 0.0,
        "tier1_precision": round(t1_prec, 4),
        "tier1_recall": round(t1_rec, 4),
        "tier1_f1": round(t1_f1, 4),
        "edge_case_accuracy": round(edge_acc, 4),
        "citation_grounding_pass_rate": round(pass_rate, 4),
        "verified_claims": verified,
        "stripped_claims": stripped,
        "p50_latency_ms": round(p50, 1),
        "p95_latency_ms": round(p95, 1),
        "avg_cost_usd": round(avg_cost, 5),
    }


def _render_markdown(mode: str, metrics: dict[str, Any], results: list[dict[str, Any]]) -> str:
    lines = [
        f"# Evaluation Report (`{mode}` mode)",
        "",
        "## Summary Metrics",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Total Leads Evaluated | {metrics['total_leads']} |",
        f"| Routing Accuracy | {metrics['routing_accuracy']:.1%} |",
        f"| Tier-1 Enterprise Precision | {metrics['tier1_precision']:.1%} |",
        f"| Tier-1 Enterprise Recall | {metrics['tier1_recall']:.1%} |",
        f"| Tier-1 Enterprise F1 | {metrics['tier1_f1']:.1%} |",
        f"| Edge-Case Defense Accuracy | {metrics['edge_case_accuracy']:.1%} |",
        f"| Citation Grounding Pass Rate | {metrics['citation_grounding_pass_rate']:.1%} ({metrics['verified_claims']} verified / {metrics['stripped_claims']} stripped) |",
        f"| Median Latency (p50) | {metrics['p50_latency_ms']} ms |",
        f"| Tail Latency (p95) | {metrics['p95_latency_ms']} ms |",
        f"| Avg Cost / Lead | ${metrics['avg_cost_usd']:.5f} |",
        "",
        "## Per-Lead Results",
        "",
        "| ID | Bucket | Expected Route | Actual Route | Actual Tier | Match | Latency (ms) |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        mark = "PASS" if r["route_match"] else "FAIL"
        lines.append(
            f"| {r['id']} | {r['bucket']} | `{r['expected_route']}` | `{r['actual_route']}` | `{r['actual_tier']}` | {mark} | {r['latency_ms']} |"
        )
    return "\n".join(lines) + "\n"


async def run_evals(mode: str = "replay", limit: int | None = None) -> dict[str, Any]:
    evals_dir = Path(__file__).resolve().parent
    golden = json.loads((evals_dir / "golden_leads.json").read_text(encoding="utf-8"))
    if limit is not None:
        golden = golden[:limit]

    settings = get_settings()
    icp = load_icp_profile()

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp_db_path = tmp.name

    db = Database(f"sqlite+aiosqlite:///{tmp_db_path}")
    await db.init_schema()
    orch = InboundSDROrchestrator(db=db, settings=settings, icp=icp)

    results: list[dict[str, Any]] = []
    try:
        for idx, item in enumerate(golden):
            payload = dict(item["payload"])
            payload["idempotency_key"] = f"eval_{mode}_{item['id']}_{int(time.time())}"
            if mode == "replay":
                payload["replay_pages"] = item.get("replay_pages", [])
            else:
                payload["replay_pages"] = None

            lead = InboundLeadRequest.model_validate(payload)
            trace = await orch.process_lead(lead)
            verified = len(trace.verification.verified_claims) if trace.verification else 0
            stripped = len(trace.verification.stripped_claims) if trace.verification else 0

            route_match = trace.route_decision == item["expected_route"]
            results.append(
                {
                    "id": item["id"],
                    "bucket": item["bucket"],
                    "expected_route": item["expected_route"],
                    "actual_route": trace.route_decision,
                    "expected_tier": item["expected_tier"],
                    "actual_tier": trace.icp_tier,
                    "route_match": route_match,
                    "verified_claims": verified,
                    "stripped_claims": stripped,
                    "latency_ms": trace.total_latency_ms,
                    "cost_usd": trace.estimated_cost_usd,
                }
            )
            print(
                f"[{idx + 1}/{len(golden)}] {item['id']} ({item['bucket']}) -> "
                f"route={trace.route_decision} (exp={item['expected_route']}) "
                f"tier={trace.icp_tier} latency={trace.total_latency_ms}ms"
            )
    finally:
        await db.close()
        if os.path.exists(tmp_db_path):
            os.remove(tmp_db_path)

    metrics = _compute_metrics(results)
    report = {"mode": mode, "metrics": metrics, "results": results}
    (evals_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (evals_dir / "report.md").write_text(_render_markdown(mode, metrics, results), encoding="utf-8")
    print("\n=== EVAL SUMMARY ===", json.dumps(metrics, indent=2))
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["replay", "live"], default="replay")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()
    asyncio.run(run_evals(mode=args.mode, limit=args.limit))


if __name__ == "__main__":
    main()
