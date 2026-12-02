# Evaluation Report (`live` mode)

## Summary Metrics

| Metric | Value |
|---|---|
| Total Leads Evaluated | 5 |
| Routing Accuracy | 100.0% |
| Tier-1 Enterprise Precision | 100.0% |
| Tier-1 Enterprise Recall | 100.0% |
| Tier-1 Enterprise F1 | 100.0% |
| Edge-Case Defense Accuracy | 100.0% |
| Citation Grounding Pass Rate | 83.3% (5 verified / 1 stripped) |
| Median Latency (p50) | 11825.1 ms |
| Tail Latency (p95) | 12644.7 ms |
| Avg Cost / Lead | $0.00110 |

## Per-Lead Results

| ID | Bucket | Expected Route | Actual Route | Actual Tier | Match | Latency (ms) |
|---|---|---|---|---|---|---|
| lead_01 | tier_1_enterprise | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 7945.8 |
| lead_02 | tier_1_enterprise | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 9693.4 |
| lead_03 | tier_1_enterprise | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 11825.1 |
| lead_04 | tier_1_enterprise | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 12644.7 |
| lead_05 | tier_1_enterprise | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 12586.0 |
