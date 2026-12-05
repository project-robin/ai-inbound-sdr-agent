"""Pydantic domain models for inbound leads, scraping, Drex, Gemini, citations, CRM, and Slack."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


RouteDecision = Literal[
    "route_to_ae",
    "nurture_smb",
    "route_to_csm",
    "blocked_competitor",
    "disqualified_personal",
    "disqualified_spam",
    "insufficient_evidence",
]

ICPTier = Literal[
    "tier_1_enterprise",
    "tier_2_midmarket",
    "tier_3_smb",
    "disqualified_personal_or_student",
    "spam",
    "competitor",
    "existing_customer",
    "unknown",
]


class InboundLeadRequest(BaseModel):
    """Inbound demo/signup webhook payload (Demo Form or HubSpot Form compatible)."""

    email: str
    full_name: str = ""
    company_name: str = ""
    company_domain: str = ""
    job_title: str = ""
    form_message: str = ""
    source: str = "web_form"
    idempotency_key: str | None = None
    # Optional pre-scraped pages for deterministic eval replay mode
    replay_pages: list[dict[str, str]] | None = None


class ScrapedPage(BaseModel):
    url: str
    path: str = ""
    provider_used: str
    http_status: int = 0
    latency_ms: float = 0.0
    raw_text: str = ""
    char_count: int = 0
    error: str | None = None


class WebResearchBundle(BaseModel):
    domain: str
    reachable: bool
    pages: list[ScrapedPage] = Field(default_factory=list)
    total_latency_ms: float = 0.0
    combined_char_count: int = 0
    warnings: list[str] = Field(default_factory=list)


class CitedClaim(BaseModel):
    claim_id: str
    statement: str
    source_url: str
    verbatim_snippet: str
    category: Literal["product", "pricing", "hiring", "security", "scale", "other"] = "other"


class BriefBullet(BaseModel):
    text: str
    claim_ids: list[str] = Field(default_factory=list)


class EmailParagraph(BaseModel):
    text: str
    claim_ids: list[str] = Field(default_factory=list)


class DraftOutput(BaseModel):
    """Strict Pydantic schema enforced on Gemini 3.5 Flash-Lite structured output."""

    company_summary: str
    claims: list[CitedClaim] = Field(default_factory=list)
    ae_brief_bullets: list[BriefBullet] = Field(default_factory=list)
    email_subject: str
    email_paragraphs: list[EmailParagraph] = Field(default_factory=list)


class ClaimVerificationRecord(BaseModel):
    claim_id: str
    statement: str
    source_url: str
    verbatim_snippet: str
    category: str = "other"
    layer1_verbatim_pass: bool
    layer2_entailment_score: float | None = None
    layer2_entailment_pass: bool
    final_status: Literal["verified", "stripped"]
    failure_reason: str | None = None


class VerificationResult(BaseModel):
    verified_claims: list[ClaimVerificationRecord] = Field(default_factory=list)
    stripped_claims: list[ClaimVerificationRecord] = Field(default_factory=list)
    citation_pass_rate: float = 1.0
    safe_fallback_triggered: bool = False
    final_brief_bullets: list[str] = Field(default_factory=list)
    final_email_subject: str = ""
    final_email_body: str = ""
    cliches_stripped: list[str] = Field(default_factory=list)


class DrexQualificationScores(BaseModel):
    icp_tier: ICPTier = "unknown"
    icp_tier_confidence: float = 0.0
    tier_probabilities: dict[str, float] = Field(default_factory=dict)
    has_enterprise_signals: float = 0.0
    is_b2b_dev_ai_icp: float = 0.0
    active_growth_or_hiring: float = 0.0
    high_buying_intent: float = 0.0
    personal_email_high_intent: float | None = None
    latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0


class CRMSyncResult(BaseModel):
    provider: str
    sync_mode: str
    matched_existing_customer: bool = False
    csm_name: str | None = None
    csm_email: str | None = None
    account_plan: str | None = None
    matched_account_id: str | None = None
    matched_contact_id: str | None = None
    assigned_owner_id: str | None = None
    assigned_owner_name: str | None = None
    assigned_owner_email: str | None = None
    payload_preview: dict[str, Any] = Field(default_factory=dict)
    missing_scopes_hint: str | None = None
    error: str | None = None


class SlackDispatchResult(BaseModel):
    approval_id: str
    channel_id: str = ""
    message_ts: str = ""
    dispatch_mode: Literal["slack_live", "preview_only", "skipped"] = "preview_only"
    status: Literal["pending", "approved_sent", "routed_to_ae", "disqualified", "csm_notified", "blocked"] = "pending"
    actor: str = ""
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None


class TraceStep(BaseModel):
    name: str
    status: Literal["ok", "skipped", "warning", "blocked", "error"] = "ok"
    latency_ms: float = 0.0
    summary: str = ""
    details: dict[str, Any] = Field(default_factory=dict)


class PipelineRunTrace(BaseModel):
    run_id: str
    lead_id: str
    idempotency_key: str
    idempotent_replay: bool = False
    created_at: datetime = Field(default_factory=utc_now)
    lead: InboundLeadRequest
    email_domain: str
    company_domain: str
    route_decision: RouteDecision
    icp_tier: ICPTier
    guardrail_reason: str = ""
    personal_email_override: bool = False
    research: WebResearchBundle | None = None
    drex_scores: DrexQualificationScores | None = None
    draft_company_summary: str = ""
    verification: VerificationResult | None = None
    crm_sync: CRMSyncResult | None = None
    slack: SlackDispatchResult | None = None
    steps: list[TraceStep] = Field(default_factory=list)
    total_latency_ms: float = 0.0
    estimated_cost_usd: float = 0.0


class HITLActionRequest(BaseModel):
    action: Literal["approve_and_send", "edit_draft", "route_to_ae", "disqualify"]
    actor: str = "UI Reviewer"
    edited_subject: str | None = None
    edited_body: str | None = None
    reason: str | None = None


class HITLActionResponse(BaseModel):
    run_id: str
    action: str
    new_status: str
    actor: str
    email_delivery: dict[str, Any] | None = None
    crm_activity_logged: bool = False
    slack_updated: bool = False
    updated_subject: str = ""
    updated_body: str = ""
