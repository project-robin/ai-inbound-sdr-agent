"""FastAPI application and HTTP endpoints."""

from __future__ import annotations

import json
import urllib.parse
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from sdr_agent.config import Settings, get_settings, load_icp_profile
from sdr_agent.db import Database
from sdr_agent.models import (
    HITLActionRequest,
    HITLActionResponse,
    InboundLeadRequest,
    PipelineRunTrace,
)
from sdr_agent.pipeline.orchestrator import InboundSDROrchestrator
from sdr_agent.services.slack_service import SlackService, verify_slack_signature
from sdr_agent.services.slack_socket import SlackSocketWorker

SCENARIO_PRESETS = [
    {
        "id": "enterprise_stripe",
        "label": "Enterprise ICP (stripe.com)",
        "badge": "Tier 1",
        "payload": {
            "email": "alex.chen@stripe.com",
            "full_name": "Alex Chen",
            "company_name": "Stripe",
            "company_domain": "stripe.com",
            "job_title": "VP of Platform Infrastructure",
            "form_message": "Evaluating EdgeScale Cloud for multi-region preview environments and SOC2 Type II + SAML SSO across 180 engineers. Looking to migrate next quarter.",
        },
    },
    {
        "id": "midmarket_posthog",
        "label": "Mid-Market ICP (posthog.com)",
        "badge": "Tier 2",
        "payload": {
            "email": "elena@posthog.com",
            "full_name": "Elena Vance",
            "company_name": "PostHog",
            "company_domain": "posthog.com",
            "job_title": "Staff Product Engineer",
            "form_message": "Interested in your AI gateway routing and edge compute pricing for our dev team.",
        },
    },
    {
        "id": "gmail_cto_override",
        "label": "@gmail.com CTO Override",
        "badge": "Override",
        "payload": {
            "email": "marcus.cto. stealth@gmail.com".replace(" ", ""),
            "full_name": "Marcus Thorne",
            "company_name": "Stealth AI Infra",
            "company_domain": "",
            "job_title": "CTO & Co-Founder",
            "form_message": "Migrating 45 engineers from Heroku to EdgeScale Cloud next month. Need SOC2 Type II report, SAML SSO, and custom enterprise SLA.",
        },
    },
    {
        "id": "gmail_student",
        "label": "@gmail.com Student Signup",
        "badge": "Disqualify",
        "payload": {
            "email": "college.student99@gmail.com",
            "full_name": "Samir Patel",
            "company_name": "State University",
            "company_domain": "",
            "job_title": "CS Student",
            "form_message": "Building a weekend hackathon project for my class.",
        },
    },
    {
        "id": "competitor_netlify",
        "label": "Competitor (netlify.com)",
        "badge": "Blocked",
        "payload": {
            "email": "pm@netlify.com",
            "full_name": "Jordan Lee",
            "company_name": "Netlify",
            "company_domain": "netlify.com",
            "job_title": "Product Manager",
            "form_message": "Want to see your pricing and enterprise feature list.",
        },
    },
    {
        "id": "customer_linear",
        "label": "Existing Customer (linear.app)",
        "badge": "CSM Route",
        "payload": {
            "email": "ops@linear.app",
            "full_name": "Taylor Kim",
            "company_name": "Linear",
            "company_domain": "linear.app",
            "job_title": "Head of Infrastructure",
            "form_message": "We want to add 50 more seats and enable EU edge regions on our enterprise plan.",
        },
    },
    {
        "id": "broken_site",
        "label": "Broken / Unreachable Site",
        "badge": "Graceful",
        "payload": {
            "email": "founder@nonexistent-domain-xyz-9988.invalid",
            "full_name": "Dana Wright",
            "company_name": "Stealth Labs",
            "company_domain": "nonexistent-domain-xyz-9988.invalid",
            "job_title": "Founder",
            "form_message": "Looking for edge hosting options for our upcoming launch.",
        },
    },
]


def create_app(
    *,
    db_override: Database | None = None,
    settings_override: Settings | None = None,
) -> FastAPI:
    settings = settings_override or get_settings()
    icp = load_icp_profile()
    db = db_override or Database(settings.database_url)
    socket_worker = SlackSocketWorker(settings, db)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await db.init_schema()
        await socket_worker.start()
        try:
            yield
        finally:
            await socket_worker.stop()
            if db_override is None:
                await db.close()

    app = FastAPI(
        title="AI Inbound SDR Agent",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def get_db() -> Database:
        return db

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "integrations": {
                "drex_system_one": bool(settings.nace_api_key),
                "gemini_model": settings.gemini_model if settings.gemini_api_key else "disabled",
                "firecrawl": bool(settings.firecrawl_api_key),
                "hubspot": bool(settings.hubspot_access_token),
                "slack_socket_mode": settings.slack_socket_mode_ready,
                "resend_email": bool(settings.resend_api_key),
            },
        }

    @app.get("/api/v1/presets")
    async def get_presets() -> list[dict[str, Any]]:
        return SCENARIO_PRESETS

    @app.post("/api/v1/webhooks/inbound", response_model=PipelineRunTrace)
    async def ingest_inbound_lead(
        lead: InboundLeadRequest,
        x_idempotency_key: str | None = Header(default=None),
        database: Database = Depends(get_db),
    ) -> PipelineRunTrace:
        if x_idempotency_key and not lead.idempotency_key:
            lead.idempotency_key = x_idempotency_key
        orchestrator = InboundSDROrchestrator(db=database, settings=settings, icp=icp)
        return await orchestrator.process_lead(lead)

    @app.get("/api/v1/runs", response_model=list[PipelineRunTrace])
    async def list_runs(limit: int = 25, database: Database = Depends(get_db)) -> list[PipelineRunTrace]:
        return await database.list_runs(limit=limit)

    @app.get("/api/v1/runs/{run_id}", response_model=PipelineRunTrace)
    async def get_run(run_id: str, database: Database = Depends(get_db)) -> PipelineRunTrace:
        trace = await database.get_run(run_id)
        if not trace:
            raise HTTPException(status_code=404, detail="Run not found")
        return trace

    @app.post("/api/v1/runs/{run_id}/action", response_model=HITLActionResponse)
    async def hitl_action(
        run_id: str,
        req: HITLActionRequest,
        database: Database = Depends(get_db),
    ) -> HITLActionResponse:
        slack_svc = SlackService(settings)
        res = await slack_svc.handle_hitl_action(db=database, run_id=run_id, req=req)
        if not res:
            raise HTTPException(status_code=404, detail="Run not found")
        return res

    @app.post("/api/v1/webhooks/slack/interactions")
    async def slack_interactions_webhook(
        request: Request,
        x_slack_request_timestamp: str = Header(default=""),
        x_slack_signature: str = Header(default=""),
        database: Database = Depends(get_db),
    ) -> dict[str, Any]:
        raw_body = await request.body()
        if not verify_slack_signature(
            settings.slack_signing_secret,
            x_slack_request_timestamp,
            raw_body,
            x_slack_signature,
        ):
            raise HTTPException(status_code=401, detail="Invalid Slack signature")

        parsed = urllib.parse.parse_qs(raw_body.decode("utf-8"))
        payload_str = (parsed.get("payload") or ["{}"])[0]
        payload = json.loads(payload_str)
        actions = payload.get("actions") or []
        if not actions:
            return {"ok": True}
        action_id = actions[0].get("action_id", "")
        run_id = actions[0].get("value", "")
        user = (payload.get("user") or {}).get("username") or "Slack User"
        action_map = {
            "approve_and_send": "approve_and_send",
            "route_to_ae": "route_to_ae",
            "disqualify": "disqualify",
        }
        if action_id in action_map and run_id:
            slack_svc = SlackService(settings)
            await slack_svc.handle_hitl_action(
                db=database,
                run_id=run_id,
                req=HITLActionRequest(action=action_map[action_id], actor=f"@{user}"),  # type: ignore[arg-type]
            )
        return {"ok": True}

    @app.get("/api/v1/metrics")
    async def get_metrics(database: Database = Depends(get_db)) -> dict[str, Any]:
        return await database.get_metrics_summary()

    return app


app = create_app()
