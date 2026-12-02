"""Slack Block Kit builder, HMAC signature verification, Socket Mode worker, and HITL handler."""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
import uuid
from typing import Any

from slack_sdk.web.async_client import AsyncWebClient

from sdr_agent.config import Settings, get_settings
from sdr_agent.db import Database
from sdr_agent.models import (
    HITLActionRequest,
    HITLActionResponse,
    PipelineRunTrace,
    SlackDispatchResult,
)
from sdr_agent.services.crm_adapter import get_crm_adapter
from sdr_agent.services.email_service import EmailService

logger = logging.getLogger(__name__)


def verify_slack_signature(
    signing_secret: str,
    timestamp: str,
    raw_body: bytes,
    signature: str,
    *,
    now_ts: int | None = None,
) -> bool:
    """Verify Slack X-Slack-Signature (v0=HMAC-SHA256) with 5-minute replay protection."""
    if not signing_secret or not timestamp or not signature:
        return False
    try:
        req_ts = int(timestamp)
    except ValueError:
        return False
    current = now_ts if now_ts is not None else int(time.time())
    if abs(current - req_ts) > 300:
        return False
    basestring = f"v0:{timestamp}:{raw_body.decode('utf-8')}"
    expected = "v0=" + hmac.new(
        signing_secret.encode("utf-8"),
        basestring.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


def build_lead_approval_blocks(trace: PipelineRunTrace) -> list[dict[str, Any]]:
    """Build interactive Slack Block Kit payload for qualified/overridden leads."""
    lead = trace.lead
    owner = trace.crm_sync.assigned_owner_name if trace.crm_sync else "Unassigned"
    verified_count = len(trace.verification.verified_claims) if trace.verification else 0
    stripped_count = len(trace.verification.stripped_claims) if trace.verification else 0

    badge = f"*{trace.icp_tier.upper()}* | Route: `{trace.route_decision}`"
    if trace.personal_email_override:
        badge += " | :warning: *Personal Email — High-Intent Override*"

    bullets = (
        "\n".join(f"• {b}" for b in trace.verification.final_brief_bullets[:4])
        if trace.verification and trace.verification.final_brief_bullets
        else "• No web bullets available."
    )
    subject = trace.verification.final_email_subject if trace.verification else ""
    body = trace.verification.final_email_body if trace.verification else ""

    return [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"Inbound Lead: {lead.company_name or trace.company_domain} ({lead.full_name or lead.email})",
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"{badge}\n"
                    f"*Contact:* {lead.full_name or 'N/A'} — {lead.job_title or 'N/A'} (`{lead.email}`)\n"
                    f"*Assigned AE:* {owner} | *Speed-to-Lead:* {round(trace.total_latency_ms / 1000.0, 2)}s | "
                    f"*Citations:* {verified_count} verified / {stripped_count} stripped"
                ),
            },
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*Verified AE Brief:*\n{bullets}"},
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Draft Email — Subject:* `{subject}`\n```{body[:900]}```",
            },
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Approve & Send Email"},
                    "style": "primary",
                    "action_id": "approve_and_send",
                    "value": trace.run_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Edit Draft"},
                    "action_id": "open_edit_modal",
                    "value": trace.run_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Route to AE"},
                    "action_id": "route_to_ae",
                    "value": trace.run_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Disqualify"},
                    "style": "danger",
                    "action_id": "disqualify",
                    "value": trace.run_id,
                },
            ],
        },
    ]


def build_csm_alert_blocks(trace: PipelineRunTrace) -> list[dict[str, Any]]:
    csm = trace.crm_sync.csm_name if trace.crm_sync else "Assigned CSM"
    plan = trace.crm_sync.account_plan if trace.crm_sync else "Active Plan"
    return [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"Existing Customer Expansion Signal: {trace.company_domain}",
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f":shield: *Routed to CSM ({csm}) — Sales Outreach Suppressed*\n"
                    f"*Account Plan:* {plan}\n"
                    f"*Lead:* {trace.lead.full_name} (`{trace.lead.email}`)\n"
                    f"*Form Note:* {trace.lead.form_message or '(none)'}"
                ),
            },
        },
    ]


def build_competitor_blocked_blocks(trace: PipelineRunTrace) -> list[dict[str, Any]]:
    return [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f":no_entry: *Competitor Blocked Pre-LLM:* `{trace.lead.email}` (`{trace.company_domain}`). No AI draft generated.",
            },
        }
    ]


class SlackService:
    """Dispatches Block Kit cards and executes HITL actions across Socket Mode, HTTP webhook, and UI."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def dispatch_trace(self, trace: PipelineRunTrace) -> SlackDispatchResult:
        approval_id = f"slk_{uuid.uuid4().hex[:14]}"
        if trace.route_decision == "route_to_csm":
            blocks = build_csm_alert_blocks(trace)
            status = "csm_notified"
            channel = self.settings.effective_csm_channel_id
        elif trace.route_decision == "blocked_competitor":
            blocks = build_competitor_blocked_blocks(trace)
            status = "blocked"
            channel = self.settings.slack_channel_id
        elif trace.route_decision in ("disqualified_personal", "disqualified_spam"):
            return SlackDispatchResult(
                approval_id=approval_id,
                dispatch_mode="skipped",
                status="disqualified",
                blocks=[],
            )
        else:
            blocks = build_lead_approval_blocks(trace)
            status = "pending"
            channel = self.settings.slack_channel_id

        if self.settings.slack_bot_token.startswith("xoxb-") and channel:
            client = AsyncWebClient(token=self.settings.slack_bot_token)
            try:
                resp = await client.chat_postMessage(
                    channel=channel,
                    text=f"Inbound SDR Lead: {trace.company_domain}",
                    blocks=blocks,
                )
                return SlackDispatchResult(
                    approval_id=approval_id,
                    channel_id=str(resp.get("channel") or channel),
                    message_ts=str(resp.get("ts") or ""),
                    dispatch_mode="slack_live",
                    status=status,  # type: ignore[arg-type]
                    blocks=blocks,
                )
            except Exception as exc:
                logger.warning("Slack postMessage failed, falling back to preview_only: %s", exc)
                return SlackDispatchResult(
                    approval_id=approval_id,
                    channel_id=channel,
                    dispatch_mode="preview_only",
                    status=status,  # type: ignore[arg-type]
                    blocks=blocks,
                    error=str(exc),
                )

        return SlackDispatchResult(
            approval_id=approval_id,
            channel_id=channel or "preview-channel",
            dispatch_mode="preview_only",
            status=status,  # type: ignore[arg-type]
            blocks=blocks,
        )

    async def handle_hitl_action(
        self,
        *,
        db: Database,
        run_id: str,
        req: HITLActionRequest,
    ) -> HITLActionResponse | None:
        trace = await db.get_run(run_id)
        if not trace:
            return None

        subj = req.edited_subject if req.edited_subject is not None else (
            trace.verification.final_email_subject if trace.verification else ""
        )
        body = req.edited_body if req.edited_body is not None else (
            trace.verification.final_email_body if trace.verification else ""
        )

        email_delivery: dict[str, Any] | None = None
        crm_logged = False

        if req.action == "approve_and_send":
            new_status = "approved_sent"
            email_svc = EmailService(self.settings)
            email_delivery = await email_svc.send_email(
                db=db,
                run_id=run_id,
                intended_to=trace.lead.email,
                subject=subj,
                body=body,
            )
            crm = get_crm_adapter(self.settings)
            crm_logged = await crm.log_hitl_activity(
                contact_id=trace.crm_sync.matched_contact_id if trace.crm_sync else None,
                subject=subj,
                body=body,
                actor=req.actor,
            )
        elif req.action == "edit_draft":
            new_status = "pending"
        elif req.action == "route_to_ae":
            new_status = "routed_to_ae"
        else:
            new_status = "disqualified"

        updated = await db.update_run_after_hitl(
            run_id=run_id,
            new_status=new_status,
            actor=req.actor,
            updated_subject=subj,
            updated_body=body,
        )

        slack_updated = False
        if (
            updated
            and updated.slack
            and updated.slack.dispatch_mode == "slack_live"
            and updated.slack.channel_id
            and updated.slack.message_ts
            and self.settings.slack_bot_token.startswith("xoxb-")
        ):
            try:
                client = AsyncWebClient(token=self.settings.slack_bot_token)
                await client.chat_update(
                    channel=updated.slack.channel_id,
                    ts=updated.slack.message_ts,
                    text=f"[{new_status.upper()}] {trace.company_domain} — handled by {req.actor}",
                    blocks=[
                        {
                            "type": "section",
                            "text": {
                                "type": "mrkdwn",
                                "text": (
                                    f"*{new_status.upper()}* by *{req.actor}* for `{trace.lead.email}` "
                                    f"({trace.company_domain})\n*Subject:* `{subj}`"
                                ),
                            },
                        }
                    ],
                )
                slack_updated = True
            except Exception as exc:
                logger.warning("Slack chat_update failed: %s", exc)

        return HITLActionResponse(
            run_id=run_id,
            action=req.action,
            new_status=new_status,
            actor=req.actor,
            email_delivery=email_delivery,
            crm_activity_logged=crm_logged,
            slack_updated=slack_updated,
            updated_subject=subj,
            updated_body=body,
        )
