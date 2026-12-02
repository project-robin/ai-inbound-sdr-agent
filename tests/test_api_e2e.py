"""FastAPI end-to-end API tests (webhook -> trace -> HITL action -> metrics)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sdr_agent.api.main import create_app
from sdr_agent.config import Settings
from sdr_agent.db import Database


def test_api_end_to_end_flow():
    db = Database("sqlite+aiosqlite:///:memory:")
    settings = Settings(
        nace_api_key="",
        gemini_api_key="",
        hubspot_access_token="",
        slack_bot_token="",
        slack_app_token="",
        resend_api_key="",
        email_sandbox_override="sandbox@edgescale.dev",
    )
    app = create_app(db_override=db, settings_override=settings)

    with TestClient(app) as client:
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"

        presets = client.get("/api/v1/presets")
        assert presets.status_code == 200
        assert len(presets.json()) >= 5

        # Submit an enterprise lead with replay_pages
        resp = client.post(
            "/api/v1/webhooks/inbound",
            json={
                "email": "vp@acmecloud.dev",
                "full_name": "Alex Chen",
                "company_name": "AcmeCloud",
                "company_domain": "acmecloud.dev",
                "job_title": "VP Engineering",
                "form_message": "Need SOC2 and preview environments.",
                "replay_pages": [
                    {
                        "url": "https://acmecloud.dev/pricing",
                        "path": "/pricing",
                        "raw_text": "Enterprise tier with SAML SSO and SOC2 Type II compliance.",
                    }
                ],
            },
        )
        assert resp.status_code == 200
        run = resp.json()
        run_id = run["run_id"]
        assert run["route_decision"] == "route_to_ae"
        assert run["slack"]["dispatch_mode"] == "preview_only"

        # Execute HITL Approve & Send
        act = client.post(
            f"/api/v1/runs/{run_id}/action",
            json={"action": "approve_and_send", "actor": "UI Reviewer"},
        )
        assert act.status_code == 200
        assert act.json()["new_status"] == "approved_sent"
        assert act.json()["email_delivery"]["actual_to"] == "sandbox@edgescale.dev"

        # Metrics reflect 1 run
        m = client.get("/api/v1/metrics")
        assert m.status_code == 200
        assert m.json()["total_runs"] >= 1
