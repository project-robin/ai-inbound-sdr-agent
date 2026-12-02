"""End-to-end inbound SDR pipeline orchestrator (<30s speed-to-lead)."""

from __future__ import annotations

import time
import uuid

from sdr_agent.config import ICPProfile, Settings, get_settings, load_icp_profile
from sdr_agent.db import Database
from sdr_agent.models import (
    CRMSyncResult,
    DrexQualificationScores,
    ICPTier,
    InboundLeadRequest,
    PipelineRunTrace,
    RouteDecision,
    TraceStep,
    WebResearchBundle,
)
from sdr_agent.pipeline.guardrails import compute_idempotency_key, evaluate_guardrails
from sdr_agent.services.citation_verifier import CitationVerifier
from sdr_agent.services.crm_adapter import get_crm_adapter, select_owner_round_robin
from sdr_agent.services.drex_client import DrexClient, icp_qualification_questions
from sdr_agent.services.gemini_drafter import GeminiDrafter
from sdr_agent.services.scraper import ScraperWaterfall
from sdr_agent.services.slack_service import SlackService

# Conservative blended token cost estimates for telemetry
DREX_COST_PER_1M_IN = 0.25
GEMINI_COST_PER_1M_IN = 0.075
GEMINI_COST_PER_1M_OUT = 0.30


class InboundSDROrchestrator:
    """Runs the complete inbound qualification, verification, CRM, and Slack HITL pipeline."""

    def __init__(
        self,
        *,
        db: Database,
        settings: Settings | None = None,
        icp: ICPProfile | None = None,
        scraper: ScraperWaterfall | None = None,
        drex: DrexClient | None = None,
        drafter: GeminiDrafter | None = None,
        verifier: CitationVerifier | None = None,
        slack: SlackService | None = None,
    ) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.icp = icp or load_icp_profile()
        self.scraper = scraper or ScraperWaterfall(self.settings)
        self.drex = drex or DrexClient(self.settings)
        self.drafter = drafter or GeminiDrafter(self.settings, self.icp)
        self.verifier = verifier or CitationVerifier(self.settings, self.icp, self.drex)
        self.slack = slack or SlackService(self.settings)

    async def process_lead(self, lead: InboundLeadRequest) -> PipelineRunTrace:
        t_start = time.perf_counter()
        idem_key = compute_idempotency_key(lead)

        # 0. Idempotency check
        if lead.replay_pages is None:
            existing = await self.db.find_recent_idempotent_run(idem_key)
            if existing is not None:
                return existing

        run_id = f"run_{uuid.uuid4().hex[:12]}"
        lead_id = f"lead_{uuid.uuid4().hex[:12]}"
        steps: list[TraceStep] = []
        drex_audits: list[dict[str, object]] = []
        crm = get_crm_adapter(self.settings, self.icp)

        # 1. Pre-research Guardrails (Competitors, Existing Customers, Personal Emails)
        t_g = time.perf_counter()
        guard = await evaluate_guardrails(
            lead=lead,
            settings=self.settings,
            icp=self.icp,
            crm=crm,
            drex=self.drex,
        )
        steps.append(
            TraceStep(
                name="Edge-Case Guardrails",
                status="blocked" if not guard.should_continue else ("warning" if guard.personal_email_override else "ok"),
                latency_ms=round((time.perf_counter() - t_g) * 1000.0, 1),
                summary=guard.reason or f"Passed pre-research checks ({guard.company_domain}).",
                details={
                    "email_domain": guard.email_domain,
                    "company_domain": guard.company_domain,
                    "personal_email_override": guard.personal_email_override,
                    "personal_intent_score": guard.personal_intent_score,
                },
            )
        )

        if not guard.should_continue and guard.route_decision is not None:
            crm_sync: CRMSyncResult | None = None
            if guard.route_decision == "route_to_csm" and guard.crm_lookup:
                crm_sync = CRMSyncResult(
                    provider=crm.provider_name,
                    sync_mode="csm_routed",
                    matched_existing_customer=True,
                    matched_account_id=guard.crm_lookup.get("account_id"),
                    csm_name=guard.crm_lookup.get("csm_name"),
                    csm_email=guard.crm_lookup.get("csm_email"),
                    account_plan=guard.crm_lookup.get("plan"),
                    assigned_owner_name=guard.crm_lookup.get("csm_name") or "",
                    assigned_owner_email=guard.crm_lookup.get("csm_email") or "",
                )
            tier_map: dict[RouteDecision, ICPTier] = {
                "blocked_competitor": "competitor",
                "route_to_csm": "existing_customer",
                "disqualified_personal": "disqualified_personal_or_student",
                "disqualified_spam": "spam",
            }
            trace = PipelineRunTrace(
                run_id=run_id,
                lead_id=lead_id,
                idempotency_key=idem_key,
                lead=lead,
                email_domain=guard.email_domain,
                company_domain=guard.company_domain,
                route_decision=guard.route_decision,
                icp_tier=tier_map.get(guard.route_decision, "unknown"),
                guardrail_reason=guard.reason,
                personal_email_override=guard.personal_email_override,
                crm_sync=crm_sync,
                steps=steps,
                total_latency_ms=round((time.perf_counter() - t_start) * 1000.0, 1),
                estimated_cost_usd=0.0005 if guard.personal_intent_score is not None else 0.0,
            )
            trace.slack = await self.slack.dispatch_trace(trace)
            await self.db.save_run(trace)
            return trace

        # 2. Scraper Waterfall (Firecrawl -> Jina -> httpx/BS4)
        # If personal_email_override is true and no corporate domain was supplied, skip scraping gmail.com
        if guard.personal_email_override and guard.company_domain == guard.email_domain and lead.replay_pages is None:
            research = WebResearchBundle(
                domain=guard.company_domain,
                reachable=False,
                warnings=["Skipped web scrape on personal email domain; using form submission context only."],
            )
            steps.append(
                TraceStep(
                    name="Scraper Waterfall",
                    status="warning",
                    latency_ms=0.0,
                    summary="Skipped scraping personal email domain; relying on high-intent form note.",
                )
            )
        else:
            research = await self.scraper.research_domain(
                guard.company_domain,
                replay_pages=lead.replay_pages,
            )
            steps.append(
                TraceStep(
                    name="Scraper Waterfall",
                    status="ok" if research.reachable else "warning",
                    latency_ms=research.total_latency_ms,
                    summary=(
                        f"Scraped {sum(1 for p in research.pages if p.char_count > 0)}/{len(research.pages)} pages "
                        f"({research.combined_char_count} chars)."
                        if research.reachable
                        else f"Website unreachable or empty for {guard.company_domain}; degrading gracefully."
                    ),
                    details={"providers": [p.provider_used for p in research.pages]},
                )
            )

        # 3. Drex System-1 ICP Qualification & Buying-Signal Scoring
        drex_scores = DrexQualificationScores()
        total_drex_in = 0
        if self.settings.nace_api_key:
            scraped_excerpt = "\n\n".join(
                f"[{p.url}]\n{p.raw_text[:2200]}" for p in research.pages if p.char_count > 0
            )
            drex_state = {
                "lead": {
                    "full_name": lead.full_name,
                    "email": lead.email,
                    "job_title": lead.job_title,
                    "company_name": lead.company_name,
                    "company_domain": guard.company_domain,
                    "form_message": lead.form_message,
                    "personal_email_override": guard.personal_email_override,
                },
                "website_reachable": research.reachable,
                "website_text": scraped_excerpt or "WEBSITE_UNREACHABLE",
            }
            drex_resp = await self.drex.evaluate(
                state=drex_state,
                questions=icp_qualification_questions(),
            )
            drex_audits.append(
                {
                    "request_id": drex_resp.request_id,
                    "call_purpose": "icp_qualification",
                    "model": drex_resp.model or self.settings.drex_model_primary,
                    "http_status": 200,
                    "input_tokens": drex_resp.usage.input_tokens,
                    "output_tokens": drex_resp.usage.output_tokens,
                    "evaluation_time_ms": drex_resp.evaluation_time_ms,
                    "latency_ms": drex_resp.latency_ms,
                }
            )
            total_drex_in += drex_resp.usage.input_tokens
            tier_choice = drex_resp.get_choice("icp_tier")
            chosen_tier: ICPTier = (
                tier_choice.choice if tier_choice else "tier_2_midmarket"  # type: ignore[assignment]
            )
            drex_scores = DrexQualificationScores(
                icp_tier=chosen_tier,
                icp_tier_confidence=round(tier_choice.confidence or 0.0, 4) if tier_choice else 0.0,
                tier_probabilities=tier_choice.probabilities if tier_choice else {},
                has_enterprise_signals=round(drex_resp.get_noul("has_enterprise_signals"), 4),
                is_b2b_dev_ai_icp=round(drex_resp.get_noul("is_b2b_dev_ai_icp"), 4),
                active_growth_or_hiring=round(drex_resp.get_noul("active_growth_or_hiring"), 4),
                high_buying_intent=round(drex_resp.get_noul("high_buying_intent"), 4),
                personal_email_high_intent=guard.personal_intent_score,
                latency_ms=drex_resp.latency_ms,
                input_tokens=drex_resp.usage.input_tokens,
                output_tokens=drex_resp.usage.output_tokens,
            )
            steps.append(
                TraceStep(
                    name="Drex System-1 ICP Scoring",
                    status="ok",
                    latency_ms=drex_resp.latency_ms,
                    summary=(
                        f"Tier={drex_scores.icp_tier} (conf={drex_scores.icp_tier_confidence:.2f}, "
                        f"ent={drex_scores.has_enterprise_signals:.2f}, intent={drex_scores.high_buying_intent:.2f})"
                    ),
                )
            )
        else:
            drex_scores.icp_tier = "tier_2_midmarket"
            steps.append(
                TraceStep(
                    name="Drex System-1 ICP Scoring",
                    status="warning",
                    latency_ms=0.0,
                    summary="Skipped Drex (NACE_API_KEY unset); defaulted to tier_2_midmarket.",
                )
            )

        # Determine route decision from Drex tier
        route_map: dict[ICPTier, RouteDecision] = {
            "tier_1_enterprise": "route_to_ae",
            "tier_2_midmarket": "route_to_ae",
            "tier_3_smb": "nurture_smb",
            "disqualified_personal_or_student": "disqualified_personal",
            "spam": "disqualified_spam",
        }
        route_decision: RouteDecision = route_map.get(drex_scores.icp_tier, "route_to_ae")

        # 4. Gemini 3.5 Flash-Lite Cited Brief & Email Draft
        t_gem = time.perf_counter()
        draft, gem_meta = await self.drafter.generate_cited_draft(
            lead=lead,
            research=research,
            icp_tier=drex_scores.icp_tier,
        )
        gem_latency = round((time.perf_counter() - t_gem) * 1000.0, 1)
        steps.append(
            TraceStep(
                name="Gemini 3.5 Flash-Lite Drafter",
                status="ok",
                latency_ms=gem_latency,
                summary=f"Generated {len(draft.claims)} cited claims & draft email ({gem_meta.get('mode')}).",
            )
        )

        # 5. 2-Layer Anti-Hallucination Citation Verifier
        t_ver = time.perf_counter()
        verification = await self.verifier.verify_draft(
            draft=draft,
            research=research,
            lead=lead,
            drex_audits=drex_audits,
        )
        ver_latency = round((time.perf_counter() - t_ver) * 1000.0, 1)
        steps.append(
            TraceStep(
                name="2-Layer Citation Verifier",
                status="warning" if verification.stripped_claims else "ok",
                latency_ms=ver_latency,
                summary=(
                    f"{len(verification.verified_claims)} verified, {len(verification.stripped_claims)} stripped "
                    f"(pass_rate={verification.citation_pass_rate:.0%})."
                ),
            )
        )

        # 6. CRM L2A + AE Round-Robin + Sync
        t_crm = time.perf_counter()
        owner = await select_owner_round_robin(self.db, crm, self.icp)
        crm_sync = await crm.sync_qualified_lead(
            lead=lead,
            domain=guard.company_domain,
            icp_tier=drex_scores.icp_tier,
            route_decision=route_decision,
            owner=owner,
            brief_summary=draft.company_summary,
        )
        steps.append(
            TraceStep(
                name="CRM L2A & Round-Robin Sync",
                status="ok" if not crm_sync.error else "warning",
                latency_ms=round((time.perf_counter() - t_crm) * 1000.0, 1),
                summary=f"{crm_sync.provider} ({crm_sync.sync_mode}) -> Owner: {owner.name}",
            )
        )

        # Estimate cost (Drex + Gemini)
        est_cost = round(
            (total_drex_in / 1_000_000) * DREX_COST_PER_1M_IN
            + (2500 / 1_000_000) * GEMINI_COST_PER_1M_IN
            + (600 / 1_000_000) * GEMINI_COST_PER_1M_OUT,
            5,
        )

        trace = PipelineRunTrace(
            run_id=run_id,
            lead_id=lead_id,
            idempotency_key=idem_key,
            lead=lead,
            email_domain=guard.email_domain,
            company_domain=guard.company_domain,
            route_decision=route_decision,
            icp_tier=drex_scores.icp_tier,
            guardrail_reason=guard.reason,
            personal_email_override=guard.personal_email_override,
            research=research,
            drex_scores=drex_scores,
            draft_company_summary=draft.company_summary,
            verification=verification,
            crm_sync=crm_sync,
            steps=steps,
            total_latency_ms=round((time.perf_counter() - t_start) * 1000.0, 1),
            estimated_cost_usd=est_cost,
        )

        # 7. Slack Block Kit Dispatch
        t_slk = time.perf_counter()
        trace.slack = await self.slack.dispatch_trace(trace)
        steps.append(
            TraceStep(
                name="Slack HITL Block Kit",
                status="ok",
                latency_ms=round((time.perf_counter() - t_slk) * 1000.0, 1),
                summary=f"mode={trace.slack.dispatch_mode}, status={trace.slack.status}",
            )
        )
        trace.total_latency_ms = round((time.perf_counter() - t_start) * 1000.0, 1)

        await self.db.save_run(trace)
        for audit in drex_audits:
            await self.db.save_drex_audit(run_id=trace.run_id, **audit)  # type: ignore[arg-type]
        return trace
