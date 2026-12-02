"""Deterministic + Drex System-1 pre-research guardrails (competitors, customers, personal emails)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from sdr_agent.config import ICPProfile, Settings
from sdr_agent.models import InboundLeadRequest, RouteDecision
from sdr_agent.services.crm_adapter import CRMAdapter
from sdr_agent.services.drex_client import DrexClient, personal_email_intent_questions


def extract_email_domain(email: str) -> str:
    if "@" not in email:
        return ""
    return email.strip().lower().split("@", 1)[1]


def normalize_domain(domain: str) -> str:
    d = domain.strip().lower()
    d = d.removeprefix("https://").removeprefix("http://").split("/")[0]
    return d.removeprefix("www.")


def compute_idempotency_key(lead: InboundLeadRequest) -> str:
    if lead.idempotency_key:
        return lead.idempotency_key
    raw = f"{lead.email.strip().lower()}|{normalize_domain(lead.company_domain)}|{lead.form_message.strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


@dataclass
class GuardrailOutcome:
    should_continue: bool
    email_domain: str
    company_domain: str
    route_decision: RouteDecision | None = None
    reason: str = ""
    personal_email_override: bool = False
    personal_intent_score: float | None = None
    crm_lookup: dict[str, Any] | None = None


async def evaluate_guardrails(
    *,
    lead: InboundLeadRequest,
    settings: Settings,
    icp: ICPProfile,
    crm: CRMAdapter,
    drex: DrexClient,
) -> GuardrailOutcome:
    email_domain = extract_email_domain(lead.email)
    explicit_domain = normalize_domain(lead.company_domain)
    company_domain = explicit_domain or email_domain

    # 1. Disposable / Spam email check
    if email_domain in {d.lower() for d in icp.disposable_domains}:
        return GuardrailOutcome(
            should_continue=False,
            email_domain=email_domain,
            company_domain=company_domain,
            route_decision="disqualified_spam",
            reason=f"Disposable email domain blocked: {email_domain}",
        )

    # 2. Competitor domain blocklist (pre-LLM)
    competitor_set = {d.lower() for d in icp.competitor_domains}
    if email_domain in competitor_set or company_domain in competitor_set:
        return GuardrailOutcome(
            should_continue=False,
            email_domain=email_domain,
            company_domain=company_domain,
            route_decision="blocked_competitor",
            reason=f"Competitor domain blocked pre-LLM: {company_domain}",
        )

    # 3. Existing customer check (CRM L2A + seed customers) -> route to CSM
    lookup = await crm.lookup_account_and_contact(company_domain, lead.email)
    if lookup.get("matched_existing_customer"):
        return GuardrailOutcome(
            should_continue=False,
            email_domain=email_domain,
            company_domain=company_domain,
            route_decision="route_to_csm",
            reason=f"Existing customer matched ({company_domain}) — routed to CSM {lookup.get('csm_name', '')}.",
            crm_lookup=lookup,
        )

    # 4. Personal / Student email defense with Drex high-intent override
    is_free = email_domain in {d.lower() for d in icp.free_email_domains}
    is_edu = email_domain.endswith(".edu") or ".edu." in email_domain
    if is_free or is_edu:
        intent_score: float | None = None
        if settings.nace_api_key:
            resp = await drex.evaluate(
                state={
                    "email_domain": email_domain,
                    "job_title": lead.job_title,
                    "company_name": lead.company_name,
                    "company_domain": explicit_domain,
                    "form_message": lead.form_message,
                },
                questions=personal_email_intent_questions(),
            )
            intent_score = resp.get_noul("high_intent_enterprise_buyer", default=0.0)
            if intent_score >= settings.drex_personal_override_threshold:
                return GuardrailOutcome(
                    should_continue=True,
                    email_domain=email_domain,
                    company_domain=explicit_domain or email_domain,
                    personal_email_override=True,
                    personal_intent_score=round(intent_score, 4),
                    reason=(
                        f"Personal email ({email_domain}) overridden due to high enterprise intent "
                        f"(Drex noul={intent_score:.2f})."
                    ),
                    crm_lookup=lookup,
                )

        return GuardrailOutcome(
            should_continue=False,
            email_domain=email_domain,
            company_domain=company_domain,
            route_decision="disqualified_personal",
            personal_intent_score=round(intent_score, 4) if intent_score is not None else None,
            reason=f"Personal/student email ({email_domain}) without enterprise buying override.",
            crm_lookup=lookup,
        )

    return GuardrailOutcome(
        should_continue=True,
        email_domain=email_domain,
        company_domain=company_domain,
        crm_lookup=lookup,
    )
