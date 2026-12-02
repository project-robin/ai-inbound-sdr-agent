export interface PresetItem {
  id: string;
  label: string;
  badge: string;
  payload: {
    email: string;
    full_name: string;
    company_name: string;
    company_domain: string;
    job_title: string;
    form_message: string;
  };
}

export interface ClaimVerificationRecord {
  claim_id: string;
  statement: string;
  source_url: string;
  verbatim_snippet: string;
  category: string;
  layer1_verbatim_pass: boolean;
  layer2_entailment_score: number | null;
  layer2_entailment_pass: boolean;
  final_status: "verified" | "stripped";
  failure_reason: string | null;
}

export interface VerificationResult {
  verified_claims: ClaimVerificationRecord[];
  stripped_claims: ClaimVerificationRecord[];
  citation_pass_rate: number;
  safe_fallback_triggered: boolean;
  final_brief_bullets: string[];
  final_email_subject: string;
  final_email_body: string;
  cliches_stripped: string[];
}

export interface TraceStep {
  name: string;
  status: "ok" | "skipped" | "warning" | "blocked" | "error";
  latency_ms: number;
  summary: string;
  details: Record<string, unknown>;
}

export interface PipelineRunTrace {
  run_id: string;
  lead_id: string;
  idempotency_key: string;
  idempotent_replay: boolean;
  created_at: string;
  lead: {
    email: string;
    full_name: string;
    company_name: string;
    company_domain: string;
    job_title: string;
    form_message: string;
  };
  email_domain: string;
  company_domain: string;
  route_decision: string;
  icp_tier: string;
  guardrail_reason: string;
  personal_email_override: boolean;
  research?: {
    domain: string;
    reachable: boolean;
    total_latency_ms: number;
    combined_char_count: number;
    warnings: string[];
    pages: Array<{
      url: string;
      path: string;
      provider_used: string;
      http_status: number;
      latency_ms: number;
      char_count: number;
      error: string | null;
    }>;
  } | null;
  drex_scores?: {
    icp_tier: string;
    icp_tier_confidence: number;
    tier_probabilities: Record<string, number>;
    has_enterprise_signals: number;
    is_b2b_dev_ai_icp: number;
    active_growth_or_hiring: number;
    high_buying_intent: number;
    personal_email_high_intent: number | null;
    latency_ms: number;
  } | null;
  draft_company_summary: string;
  verification?: VerificationResult | null;
  crm_sync?: {
    provider: string;
    sync_mode: string;
    matched_existing_customer: boolean;
    csm_name: string | null;
    csm_email: string | null;
    account_plan: string | null;
    matched_account_id: string | null;
    matched_contact_id: string | null;
    assigned_owner_id: string | null;
    assigned_owner_name: string | null;
    assigned_owner_email: string | null;
    missing_scopes_hint: string | null;
    error: string | null;
  } | null;
  slack?: {
    approval_id: string;
    channel_id: string;
    message_ts: string;
    dispatch_mode: string;
    status: string;
    actor: string;
    blocks: Array<Record<string, unknown>>;
    error: string | null;
  } | null;
  steps: TraceStep[];
  total_latency_ms: number;
  estimated_cost_usd: number;
}

export interface MetricsSummary {
  total_runs: number;
  p50_latency_ms: number;
  p95_latency_ms: number;
  avg_cost_usd: number;
  total_claims: number;
  verified_claims: number;
  stripped_claims: number;
  by_route: Record<string, number>;
}

export interface HealthResponse {
  status: string;
  integrations: {
    drex_system_one: boolean;
    gemini_model: string;
    firecrawl: boolean;
    hubspot: boolean;
    slack_socket_mode: boolean;
    resend_email: boolean;
  };
}
