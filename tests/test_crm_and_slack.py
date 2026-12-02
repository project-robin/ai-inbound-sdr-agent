"""Tests for CRM adapter (HubSpot PAK exchange + 403 dry-run), Slack HMAC, and Resend sandbox override."""

from __future__ import annotations

import hashlib
import hmac
import time

import httpx
import pytest
import respx

from sdr_agent.config import AERosterEntry, Settings, load_icp_profile
from sdr_agent.db import Database
from sdr_agent.models import InboundLeadRequest
from sdr_agent.services.crm_adapter import HubSpotCRMAdapter
from sdr_agent.services.email_service import EmailService
from sdr_agent.services.slack_service import verify_slack_signature


@pytest.mark.asyncio
async def test_hubspot_pak_exchange_and_403_graceful_dry_run():
    settings = Settings(hubspot_access_token="CiTestPakToken123")
    icp = load_icp_profile()

    with respx.mock(assert_all_called=False) as router:
        router.post("https://api.hubapi.com/localdevauth/v1/auth/refresh").mock(
            return_value=httpx.Response(
                200,
                json={"oauthAccessToken": "exchanged_tok", "expiresAtMillis": int(time.time() * 1000) + 900_000},
            )
        )
        router.post("https://api.hubapi.com/crm/v3/objects/companies/search").mock(
            return_value=httpx.Response(200, json={"results": [{"id": "comp_1", "properties": {"lifecyclestage": "lead"}}]})
        )
        router.post("https://api.hubapi.com/crm/v3/objects/contacts/search").mock(
            return_value=httpx.Response(200, json={"results": []})
        )
        router.post("https://api.hubapi.com/crm/v3/objects/contacts").mock(
            return_value=httpx.Response(403, json={"status": "error", "category": "MISSING_SCOPES"})
        )

        adapter = HubSpotCRMAdapter(settings, icp)
        res = await adapter.sync_qualified_lead(
            lead=InboundLeadRequest(email="vp@acme.dev", full_name="Alex Chen", company_name="Acme"),
            domain="acme.dev",
            icp_tier="tier_1_enterprise",
            route_decision="route_to_ae",
            owner=AERosterEntry(id="101", name="Elena Rostova", email="elena@edgescale.dev"),
            brief_summary="Strong ICP fit.",
        )

    assert res.provider == "hubspot"
    assert res.sync_mode == "hubspot_read_live_write_dry_run"
    assert res.matched_account_id == "comp_1"
    assert res.missing_scopes_hint is not None


def test_slack_hmac_signature_verification():
    secret = "test_signing_secret_xyz"
    ts = str(int(time.time()))
    body = b"payload=%7B%22type%22%3A%22block_actions%22%7D"
    sig = "v0=" + hmac.new(secret.encode(), f"v0:{ts}:{body.decode()}".encode(), hashlib.sha256).hexdigest()

    assert verify_slack_signature(secret, ts, body, sig, now_ts=int(ts)) is True
    assert verify_slack_signature(secret, ts, body, "v0=bad", now_ts=int(ts)) is False
    assert verify_slack_signature(secret, str(int(ts) - 400), body, sig, now_ts=int(ts)) is False


@pytest.mark.asyncio
async def test_email_sandbox_override_redirects_recipient():
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.init_schema()
    settings = Settings(resend_api_key="", email_sandbox_override="safe-inbox@edgescale.dev")
    svc = EmailService(settings)

    res = await svc.send_email(
        db=db,
        run_id="run_test_1",
        intended_to="alex.chen@stripe.com",
        subject="Stripe + EdgeScale",
        body="Hello Alex",
    )
    assert res["intended_to"] == "alex.chen@stripe.com"
    assert res["actual_to"] == "safe-inbox@edgescale.dev"
    assert "[SANDBOX -> alex.chen@stripe.com]" in res["subject"]
    await db.close()
