"""Optional Slack Bolt Socket Mode worker for zero-ngrok local HITL interactivity."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from slack_bolt.async_app import AsyncApp

from sdr_agent.config import Settings
from sdr_agent.db import Database
from sdr_agent.models import HITLActionRequest
from sdr_agent.services.slack_service import SlackService

logger = logging.getLogger(__name__)


class SlackSocketWorker:
    """Starts Slack Socket Mode listener when SLACK_BOT_TOKEN and SLACK_APP_TOKEN are present."""

    def __init__(self, settings: Settings, db: Database) -> None:
        self.settings = settings
        self.db = db
        self._handler: AsyncSocketModeHandler | None = None
        self._task: asyncio.Task[Any] | None = None

    async def start(self) -> None:
        if not self.settings.slack_socket_mode_ready:
            return
        app = AsyncApp(token=self.settings.slack_bot_token)
        slack_svc = SlackService(self.settings)

        async def _dispatch_btn(ack: Any, body: dict[str, Any], action_name: str) -> None:
            await ack()
            run_id = body["actions"][0]["value"]
            user = (body.get("user") or {}).get("username") or "Slack User"
            await slack_svc.handle_hitl_action(
                db=self.db,
                run_id=run_id,
                req=HITLActionRequest(action=action_name, actor=f"@{user}"),  # type: ignore[arg-type]
            )

        @app.action("approve_and_send")
        async def handle_approve(ack: Any, body: dict[str, Any]) -> None:
            await _dispatch_btn(ack, body, "approve_and_send")

        @app.action("route_to_ae")
        async def handle_route(ack: Any, body: dict[str, Any]) -> None:
            await _dispatch_btn(ack, body, "route_to_ae")

        @app.action("disqualify")
        async def handle_disqualify(ack: Any, body: dict[str, Any]) -> None:
            await _dispatch_btn(ack, body, "disqualify")

        @app.action("open_edit_modal")
        async def handle_edit_modal(ack: Any, body: dict[str, Any], client: Any) -> None:
            await ack()
            run_id = body["actions"][0]["value"]
            trace = await self.db.get_run(run_id)
            subj = trace.verification.final_email_subject if trace and trace.verification else ""
            ebody = trace.verification.final_email_body if trace and trace.verification else ""
            await client.views_open(
                trigger_id=body["trigger_id"],
                view={
                    "type": "modal",
                    "callback_id": "edit_draft_submit",
                    "private_metadata": run_id,
                    "title": {"type": "plain_text", "text": "Edit Draft Email"},
                    "submit": {"type": "plain_text", "text": "Save & Update"},
                    "blocks": [
                        {
                            "type": "input",
                            "block_id": "subj_block",
                            "label": {"type": "plain_text", "text": "Subject"},
                            "element": {
                                "type": "plain_text_input",
                                "action_id": "subj_input",
                                "initial_value": subj,
                            },
                        },
                        {
                            "type": "input",
                            "block_id": "body_block",
                            "label": {"type": "plain_text", "text": "Email Body"},
                            "element": {
                                "type": "plain_text_input",
                                "action_id": "body_input",
                                "multiline": True,
                                "initial_value": ebody,
                            },
                        },
                    ],
                },
            )

        @app.view("edit_draft_submit")
        async def handle_edit_submit(ack: Any, body: dict[str, Any], view: dict[str, Any]) -> None:
            await ack()
            run_id = view["private_metadata"]
            vals = view["state"]["values"]
            subj = vals["subj_block"]["subj_input"]["value"]
            ebody = vals["body_block"]["body_input"]["value"]
            user = (body.get("user") or {}).get("username") or "Slack User"
            await slack_svc.handle_hitl_action(
                db=self.db,
                run_id=run_id,
                req=HITLActionRequest(
                    action="edit_draft",
                    actor=f"@{user}",
                    edited_subject=subj,
                    edited_body=ebody,
                ),
            )

        self._handler = AsyncSocketModeHandler(app, self.settings.slack_app_token)
        self._task = asyncio.create_task(self._handler.start_async())
        logger.info("Slack Socket Mode worker started.")

    async def stop(self) -> None:
        if self._handler is not None:
            try:
                await self._handler.close_async()
            except Exception:
                pass
        if self._task is not None and not self._task.done():
            self._task.cancel()
