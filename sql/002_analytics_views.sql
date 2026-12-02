-- 002_analytics_views.sql: Operational & GTM unit economics views

CREATE OR REPLACE VIEW v_funnel_summary AS
SELECT
    route_decision,
    icp_tier,
    COUNT(*) AS lead_count,
    ROUND(AVG(total_latency_ms)::numeric, 1) AS avg_latency_ms,
    ROUND(AVG(estimated_cost_usd)::numeric, 5) AS avg_cost_usd
FROM pipeline_runs
GROUP BY route_decision, icp_tier
ORDER BY lead_count DESC;

CREATE OR REPLACE VIEW v_hallucination_guardrail_stats AS
SELECT
    COUNT(*) AS total_claims_evaluated,
    COUNT(*) FILTER (WHERE final_status = 'verified') AS verified_claims,
    COUNT(*) FILTER (WHERE final_status = 'stripped') AS stripped_claims,
    COUNT(*) FILTER (WHERE NOT layer1_verbatim_pass) AS failed_layer1_verbatim,
    COUNT(*) FILTER (WHERE layer1_verbatim_pass AND NOT layer2_entailment_pass) AS failed_layer2_entailment,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE final_status = 'verified') / NULLIF(COUNT(*), 0),
        2
    ) AS citation_pass_rate_pct
FROM citation_audit_log;

CREATE OR REPLACE VIEW v_latency_and_unit_economics AS
SELECT
    COUNT(*) AS total_runs,
    ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY total_latency_ms)::numeric, 1) AS p50_latency_ms,
    ROUND(PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY total_latency_ms)::numeric, 1) AS p95_latency_ms,
    ROUND(AVG(estimated_cost_usd)::numeric, 5) AS avg_cost_per_lead_usd,
    ROUND(SUM(estimated_cost_usd)::numeric, 4) AS total_spend_usd
FROM pipeline_runs;
