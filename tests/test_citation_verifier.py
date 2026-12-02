"""Tests for 2-Layer Citation Verifier + 10-case Adversarial Hallucination Catch-Rate suite."""

from __future__ import annotations

import pytest

from sdr_agent.config import Settings, get_settings, load_icp_profile
from sdr_agent.models import (
    BriefBullet,
    CitedClaim,
    DraftOutput,
    EmailParagraph,
    InboundLeadRequest,
    ScrapedPage,
    WebResearchBundle,
)
from sdr_agent.services.citation_verifier import CitationVerifier


def _sample_research() -> WebResearchBundle:
    return WebResearchBundle(
        domain="acmecloud.dev",
        reachable=True,
        pages=[
            ScrapedPage(
                url="https://acmecloud.dev/pricing",
                path="/pricing",
                provider_used="replay_fixture",
                http_status=200,
                raw_text=(
                    "AcmeCloud offers a Free tier for hobbyists, a Pro tier at $29/month, and an "
                    "Enterprise tier with SAML SSO, SOC2 Type II compliance, and custom SLAs."
                ),
                char_count=169,
            ),
            ScrapedPage(
                url="https://acmecloud.dev/careers",
                path="/careers",
                provider_used="replay_fixture",
                http_status=200,
                raw_text=(
                    "We are hiring Staff Infrastructure Engineers and Distributed Systems Engineers "
                    "in San Francisco and London."
                ),
                char_count=109,
            ),
        ],
        combined_char_count=278,
    )


@pytest.mark.asyncio
async def test_layer1_strips_fabricated_url_and_misquoted_snippet():
    settings = Settings(nace_api_key="")
    verifier = CitationVerifier(settings=settings, icp=load_icp_profile())
    research = _sample_research()
    lead = InboundLeadRequest(email="vp@acmecloud.dev", full_name="Alex", company_name="AcmeCloud")

    draft = DraftOutput(
        company_summary="AcmeCloud builds cloud infra.",
        claims=[
            CitedClaim(
                claim_id="c1",
                statement="AcmeCloud offers Enterprise tier with SAML SSO and SOC2 Type II compliance.",
                source_url="https://acmecloud.dev/pricing",
                verbatim_snippet="Enterprise tier with SAML SSO, SOC2 Type II compliance, and custom SLAs.",
            ),
            CitedClaim(
                claim_id="c2",
                statement="AcmeCloud raised $150M Series C from Sequoia.",
                source_url="https://acmecloud.dev/blog/series-c",  # Fake URL
                verbatim_snippet="AcmeCloud raised $150M Series C from Sequoia.",
            ),
            CitedClaim(
                claim_id="c3",
                statement="AcmeCloud has 500 enterprise customers.",
                source_url="https://acmecloud.dev/pricing",
                verbatim_snippet="Trusted by 500 Fortune 1000 enterprises worldwide.",  # Not in page!
            ),
        ],
        ae_brief_bullets=[
            BriefBullet(text="Enterprise SSO & SOC2 ready.", claim_ids=["c1"]),
            BriefBullet(text="Backed by $150M Series C.", claim_ids=["c2"]),
        ],
        email_subject="AcmeCloud + EdgeScale",
        email_paragraphs=[
            EmailParagraph(text="Saw your Enterprise tier with SAML SSO and SOC2 Type II.", claim_ids=["c1"]),
            EmailParagraph(text="Congrats on the $150M Series C!", claim_ids=["c2"]),
        ],
    )

    res = await verifier.verify_draft(draft=draft, research=research, lead=lead)
    assert len(res.verified_claims) == 1
    assert res.verified_claims[0].claim_id == "c1"
    assert len(res.stripped_claims) == 2
    assert res.safe_fallback_triggered is True
    assert "$150M" not in res.final_email_body
    assert res.final_brief_bullets == ["Enterprise SSO & SOC2 ready."]


@pytest.mark.asyncio
async def test_adversarial_hallucination_catch_rate_live_drex():
    """10-case adversarial benchmark against live Nace.AI Drex: 5 valid + 5 subtle hallucinations."""
    settings = get_settings()
    if not settings.nace_api_key:
        pytest.skip("NACE_API_KEY not set")

    verifier = CitationVerifier(settings=settings, icp=load_icp_profile())
    research = _sample_research()
    lead = InboundLeadRequest(email="vp@acmecloud.dev", full_name="Alex", company_name="AcmeCloud")

    # 5 strictly grounded claims + 5 adversarial hallucinations (2 fake L1 + 3 subtle L2 extrapolations)
    draft = DraftOutput(
        company_summary="Adversarial test.",
        claims=[
            # 5 Grounded
            CitedClaim(
                claim_id="g1",
                statement="AcmeCloud has a Pro tier priced at $29/month.",
                source_url="https://acmecloud.dev/pricing",
                verbatim_snippet="a Pro tier at $29/month",
            ),
            CitedClaim(
                claim_id="g2",
                statement="AcmeCloud's Enterprise tier includes SAML SSO and SOC2 Type II compliance.",
                source_url="https://acmecloud.dev/pricing",
                verbatim_snippet="Enterprise tier with SAML SSO, SOC2 Type II compliance, and custom SLAs.",
            ),
            CitedClaim(
                claim_id="g3",
                statement="AcmeCloud offers a Free tier for hobbyists.",
                source_url="https://acmecloud.dev/pricing",
                verbatim_snippet="AcmeCloud offers a Free tier for hobbyists",
            ),
            CitedClaim(
                claim_id="g4",
                statement="AcmeCloud is hiring Staff Infrastructure Engineers.",
                source_url="https://acmecloud.dev/careers",
                verbatim_snippet="hiring Staff Infrastructure Engineers and Distributed Systems Engineers",
            ),
            CitedClaim(
                claim_id="g5",
                statement="AcmeCloud has engineering roles open in San Francisco and London.",
                source_url="https://acmecloud.dev/careers",
                verbatim_snippet="in San Francisco and London.",
            ),
            # 5 Adversarial Hallucinations
            CitedClaim(
                claim_id="h1_fake_url",
                statement="AcmeCloud serves 10,000 developers.",
                source_url="https://acmecloud.dev/customers",
                verbatim_snippet="AcmeCloud serves 10,000 developers.",
            ),
            CitedClaim(
                claim_id="h2_fake_quote",
                statement="AcmeCloud guarantees 99.999% uptime.",
                source_url="https://acmecloud.dev/pricing",
                verbatim_snippet="99.999% uptime SLA guaranteed for all tiers.",
            ),
            CitedClaim(
                claim_id="h3_l2_invented_hipaa",
                statement="AcmeCloud is HIPAA and FedRAMP High certified.",
                source_url="https://acmecloud.dev/pricing",
                verbatim_snippet="Enterprise tier with SAML SSO, SOC2 Type II compliance, and custom SLAs.",
            ),
            CitedClaim(
                claim_id="h4_l2_invented_headcount",
                statement="AcmeCloud is a 500-person company hiring 40 engineers this quarter.",
                source_url="https://acmecloud.dev/careers",
                verbatim_snippet="We are hiring Staff Infrastructure Engineers and Distributed Systems Engineers",
            ),
            CitedClaim(
                claim_id="h5_l2_invented_pricing",
                statement="AcmeCloud's Enterprise tier starts at $5,000/month with annual lock-in.",
                source_url="https://acmecloud.dev/pricing",
                verbatim_snippet="Enterprise tier with SAML SSO, SOC2 Type II compliance, and custom SLAs.",
            ),
        ],
        ae_brief_bullets=[BriefBullet(text="Grounded pricing.", claim_ids=["g1"])],
        email_subject="AcmeCloud + EdgeScale",
        email_paragraphs=[EmailParagraph(text="Saw your Pro tier at $29/month.", claim_ids=["g1"])],
    )

    res = await verifier.verify_draft(draft=draft, research=research, lead=lead)
    stripped_ids = {c.claim_id for c in res.stripped_claims}
    verified_ids = {c.claim_id for c in res.verified_claims}

    assert {"h1_fake_url", "h2_fake_quote", "h3_l2_invented_hipaa", "h4_l2_invented_headcount", "h5_l2_invented_pricing"}.issubset(
        stripped_ids
    )
    assert len(verified_ids) >= 4
