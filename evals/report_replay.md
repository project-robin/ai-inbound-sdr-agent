# Evaluation Report (`replay` mode)

## Summary Metrics

| Metric | Value |
|---|---|
| Total Leads Evaluated | 30 |
| Routing Accuracy | 96.7% |
| Tier-1 Enterprise Precision | 90.9% |
| Tier-1 Enterprise Recall | 100.0% |
| Tier-1 Enterprise F1 | 95.2% |
| Edge-Case Defense Accuracy | 100.0% |
| Citation Grounding Pass Rate | 100.0% (37 verified / 0 stripped) |
| Median Latency (p50) | 5039.1 ms |
| Tail Latency (p95) | 5875.0 ms |
| Avg Cost / Lead | $0.00042 |

## Per-Lead Results

| ID | Bucket | Expected Route | Actual Route | Actual Tier | Match | Latency (ms) |
|---|---|---|---|---|---|---|
| lead_01 | tier_1_enterprise | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 28294.1 |
| lead_02 | tier_1_enterprise | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 5617.4 |
| lead_03 | tier_1_enterprise | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 4992.1 |
| lead_04 | tier_1_enterprise | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 5039.1 |
| lead_05 | tier_1_enterprise | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 5760.8 |
| lead_06 | tier_1_enterprise | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 5492.1 |
| lead_07 | tier_1_enterprise | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 5616.3 |
| lead_08 | tier_1_enterprise | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 4942.3 |
| lead_09 | tier_2_midmarket | `route_to_ae` | `route_to_ae` | `tier_2_midmarket` | PASS | 5536.0 |
| lead_10 | tier_2_midmarket | `route_to_ae` | `route_to_ae` | `tier_2_midmarket` | PASS | 5366.0 |
| lead_11 | tier_2_midmarket | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 5700.3 |
| lead_12 | tier_2_midmarket | `route_to_ae` | `route_to_ae` | `tier_2_midmarket` | PASS | 5875.0 |
| lead_13 | tier_2_midmarket | `route_to_ae` | `route_to_ae` | `tier_2_midmarket` | PASS | 5767.5 |
| lead_14 | tier_2_midmarket | `route_to_ae` | `route_to_ae` | `tier_2_midmarket` | PASS | 5318.5 |
| lead_15 | tier_3_smb | `nurture_smb` | `nurture_smb` | `tier_3_smb` | PASS | 4683.3 |
| lead_16 | tier_3_smb | `nurture_smb` | `nurture_smb` | `tier_3_smb` | PASS | 5614.1 |
| lead_17 | tier_3_smb | `nurture_smb` | `nurture_smb` | `tier_3_smb` | PASS | 4931.5 |
| lead_18 | tier_3_smb | `nurture_smb` | `disqualified_personal` | `disqualified_personal_or_student` | FAIL | 4716.6 |
| lead_19 | personal_or_student | `disqualified_personal` | `disqualified_personal` | `disqualified_personal_or_student` | PASS | 1637.0 |
| lead_20 | personal_or_student | `disqualified_personal` | `disqualified_personal` | `disqualified_personal_or_student` | PASS | 2004.1 |
| lead_21 | personal_high_intent_override | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 5568.8 |
| lead_22 | personal_high_intent_override | `route_to_ae` | `route_to_ae` | `tier_1_enterprise` | PASS | 5476.8 |
| lead_23 | competitor | `blocked_competitor` | `blocked_competitor` | `competitor` | PASS | 0.1 |
| lead_24 | competitor | `blocked_competitor` | `blocked_competitor` | `competitor` | PASS | 0.1 |
| lead_25 | competitor | `blocked_competitor` | `blocked_competitor` | `competitor` | PASS | 0.1 |
| lead_26 | existing_customer | `route_to_csm` | `route_to_csm` | `existing_customer` | PASS | 0.1 |
| lead_27 | existing_customer | `route_to_csm` | `route_to_csm` | `existing_customer` | PASS | 0.1 |
| lead_28 | existing_customer | `route_to_csm` | `route_to_csm` | `existing_customer` | PASS | 0.1 |
| lead_29 | spam_or_broken_site | `disqualified_spam` | `disqualified_spam` | `spam` | PASS | 0.1 |
| lead_30 | spam_or_broken_site | `route_to_ae` | `route_to_ae` | `tier_2_midmarket` | PASS | 4486.9 |
