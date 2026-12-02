-- 001_schema.sql: PostgreSQL schema for ai-inbound-sdr-agent

CREATE TABLE IF NOT EXISTS leads (
    lead_id TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    email_domain TEXT NOT NULL,
    company_domain TEXT NOT NULL,
    full_name TEXT NOT NULL DEFAULT '',
    company_name TEXT NOT NULL DEFAULT '',
    job_title TEXT NOT NULL DEFAULT '',
    form_message TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'web_form',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id TEXT PRIMARY KEY,
    lead_id TEXT NOT NULL REFERENCES leads(lead_id) ON DELETE CASCADE,
    idempotency_key TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'completed',
    route_decision TEXT NOT NULL,
    icp_tier TEXT NOT NULL DEFAULT 'unknown',
    personal_email_override BOOLEAN NOT NULL DEFAULT FALSE,
    website_reachable BOOLEAN NOT NULL DEFAULT FALSE,
    total_latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    estimated_cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    assigned_owner_name TEXT NOT NULL DEFAULT '',
    assigned_owner_email TEXT NOT NULL DEFAULT '',
    trace_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_pipeline_runs_idempotency ON pipeline_runs(idempotency_key);
CREATE INDEX IF NOT EXISTS idx_pipeline_runs_created_at ON pipeline_runs(created_at DESC);

CREATE TABLE IF NOT EXISTS scraped_pages (
    page_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    provider_used TEXT NOT NULL,
    http_status INTEGER NOT NULL DEFAULT 0,
    latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    char_count INTEGER NOT NULL DEFAULT 0,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS drex_audit_log (
    audit_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id) ON DELETE CASCADE,
    request_id TEXT NOT NULL DEFAULT '',
    call_purpose TEXT NOT NULL,
    model TEXT NOT NULL,
    http_status INTEGER NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    evaluation_time_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS citation_audit_log (
    audit_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id) ON DELETE CASCADE,
    claim_id TEXT NOT NULL,
    statement TEXT NOT NULL,
    source_url TEXT NOT NULL,
    verbatim_snippet TEXT NOT NULL,
    layer1_verbatim_pass BOOLEAN NOT NULL,
    layer2_entailment_score DOUBLE PRECISION,
    layer2_entailment_pass BOOLEAN NOT NULL,
    final_status TEXT NOT NULL,
    failure_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS crm_sync_log (
    sync_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    sync_mode TEXT NOT NULL,
    matched_account_id TEXT,
    matched_contact_id TEXT,
    assigned_owner_id TEXT,
    assigned_owner_email TEXT,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS slack_approvals (
    approval_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL UNIQUE REFERENCES pipeline_runs(run_id) ON DELETE CASCADE,
    channel_id TEXT NOT NULL DEFAULT '',
    message_ts TEXT NOT NULL DEFAULT '',
    dispatch_mode TEXT NOT NULL DEFAULT 'preview_only',
    status TEXT NOT NULL DEFAULT 'pending',
    actor TEXT NOT NULL DEFAULT '',
    draft_subject TEXT NOT NULL DEFAULT '',
    draft_body TEXT NOT NULL DEFAULT '',
    blocks_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS email_deliveries (
    delivery_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    status TEXT NOT NULL,
    intended_to TEXT NOT NULL,
    actual_to TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    provider_message_id TEXT,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ae_round_robin_state (
    id INTEGER PRIMARY KEY,
    last_index INTEGER NOT NULL DEFAULT -1,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO ae_round_robin_state (id, last_index) VALUES (1, -1) ON CONFLICT (id) DO NOTHING;
