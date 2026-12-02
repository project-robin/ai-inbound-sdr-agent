"""Tests for edge-case guardrails (competitors, existing customers, @gmail.com overrides, idempotency)."""

from __future__ import annotations

import pytest

from sdr_agent.config import Settings, load_icp_profile
from sdr_agent.db import Database
from sdr_agent.models import InboundLeadRequest
from sdr_agent.pipeline.guardrails import evaluate_guardrails
from sdr_agent.pipeline.orchestrator import InboundSDROrchestrator
from sdr_agent.services.crm_adapter import LocalSandboxCRMAdapter
from sdr_agent.services.drex_client import DrexClient


@pytest.mark.asyncio
async def test_competitor_blocked_pre_llm():
    settings = Settings(nace_api_key="", gemini_api_key="")
    icp = load_icp_profile()
    crm = LocalSandboxCRMAdapter(icp)
    drex = DrexClient(settings)

    lead = InboundLeadRequest(
        email="pm@netlify.com",
        full_name="Jordan Lee",
        company_name="Netlify",
        company_domain="netlify.com",
        form_message="Show me your pricing.",
    )
    out = await evaluate_guardrails(lead=lead, settings=settings, icp=icp, crm=crm, drex=drex)
    assert out.should_continue is False
    assert out.route_decision == "blocked_competitor"


@pytest.mark.asyncio
async def test_existing_customer_routed_to_csm():
    settings = Settings(nace_api_key="", gemini_api_key="")
    icp = load_icp_profile()
    crm = LocalSandboxCRMAdapter(icp)
    drex = DrexClient(settings)

    lead = InboundLeadRequest(
        email="ops@linear.app",
        full_name="Taylor Kim",
        company_name="Linear",
        company_domain="linear.app",
        form_message="Adding 50 seats.",
    )
    out = await evaluate_guardrails(lead=lead, settings=settings, icp=icp, crm=crm, drex=drex)
    assert out.should_continue is False
    assert out.route_decision == "route_to_csm"
    assert out.crm_lookup and out.crm_lookup["csm_name"] == "Maya Patel"


@pytest.mark.asyncio
async def test_disposable_email_disqualified_as_spam():
    settings = Settings(nace_api_key="", gemini_api_key="")
    icp = load_icp_profile()
    crm = LocalSandboxCRMAdapter(icp)
    drex = DrexClient(settings)

    lead = InboundLeadRequest(email="bot@mailinator.com", form_message="Buy backlinks")
    out = await evaluate_guardrails(lead=lead, settings=settings, icp=icp, crm=crm, drex=drex)
    assert out.should_continue is False
    assert out.route_decision == "disqualified_spam"


@pytest.mark.asyncio
async def test_gmail_student_vs_cto_override_live_drex():
    from sdr_agent.config import get_settings

    settings = get_settings()
    if not settings.nace_api_key:
        pytest.skip("NACE_API_KEY not set")
    icp = load_icp_profile()
    crm = LocalSandboxCRMAdapter(icp)
    drex = DrexClient(settings)

    student = InboundLeadRequest(
        email="student99@gmail.com",
        full_name="Samir",
        job_title="CS Student",
        form_message="Building a weekend class project.",
    )
    out_student = await evaluate_guardrails(lead=student, settings=settings, icp=icp, crm=crm, drex=drex)
    assert out_student.should_continue is False
    assert out_student.route_decision == "disqualified_personal"

    cto = InboundLeadRequest(
        email="marcus.cto@gmail.com",
        full_name="Marcus Thorne",
        job_title="CTO & Co-Founder",
        company_name="Stealth AI",
        form_message="Migrating 45 engineers from Heroku next month. Need SOC2 Type II report, SAML SSO, and custom enterprise SLA.",
    )
    out_cto = await evaluate_guardrails(lead=cto, settings=settings, icp=icp, crm=crm, drex=drex)
    assert out_cto.should_continue is True
    assert out_cto.personal_email_override is True


@pytest.mark.asyncio
async def test_idempotent_webhook_replay():
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.init_schema()
    settings = Settings(nace_api_key="", gemini_api_key="", hubspot_access_token="")
    orch = InboundSDROrchestrator(db=db, settings=settings)

    lead = InboundLeadRequest(
        email="pm@netlify.com",
        company_domain="netlify.com",
        idempotency_key="idem_test_123",
    )
    r1 = await orch.process_lead(lead)
    r2 = await orch.process_lead(lead)
    assert r1.run_id == r2.run_id
    assert r1.idempotent_replay is False
    assert r2.idempotent_replay is True
    await db.close()
