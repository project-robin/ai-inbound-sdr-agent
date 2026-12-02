"""Outbound email delivery via Resend with mandatory EMAIL_SANDBOX_OVERRIDE safety guard."""

from __future__ import annotations

import httpx

from sdr_agent.config import Settings, get_settings
from sdr_agent.db import Database


class EmailService:
    """Sends approved outbound emails via Resend or logs dry-run deliveries safely."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def send_email(
        self,
        *,
        db: Database,
        run_id: str,
        intended_to: str,
        subject: str,
        body: str,
    ) -> dict[str, str]:
        override = self.settings.email_sandbox_override.strip()
        actual_to = override if override else intended_to
        final_subject = f"[SANDBOX -> {intended_to}] {subject}" if override else subject

        if not self.settings.resend_api_key:
            delivery_id = await db.save_email_delivery(
                run_id=run_id,
                provider="resend_dry_run",
                status="dry_run_logged",
                intended_to=intended_to,
                actual_to=actual_to,
                subject=final_subject,
                body=body,
            )
            return {
                "delivery_id": delivery_id,
                "provider": "resend_dry_run",
                "status": "dry_run_logged",
                "intended_to": intended_to,
                "actual_to": actual_to,
                "subject": final_subject,
            }

        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {self.settings.resend_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": self.settings.email_from,
                    "to": [actual_to],
                    "subject": final_subject,
                    "text": body,
                },
            )
            if resp.status_code in (200, 201):
                msg_id = str(resp.json().get("id") or "")
                delivery_id = await db.save_email_delivery(
                    run_id=run_id,
                    provider="resend",
                    status="sent",
                    intended_to=intended_to,
                    actual_to=actual_to,
                    subject=final_subject,
                    body=body,
                    provider_message_id=msg_id,
                )
                return {
                    "delivery_id": delivery_id,
                    "provider": "resend",
                    "status": "sent",
                    "intended_to": intended_to,
                    "actual_to": actual_to,
                    "provider_message_id": msg_id,
                    "subject": final_subject,
                }
            err = f"Resend HTTP {resp.status_code}: {resp.text[:200]}"
            delivery_id = await db.save_email_delivery(
                run_id=run_id,
                provider="resend",
                status="failed",
                intended_to=intended_to,
                actual_to=actual_to,
                subject=final_subject,
                body=body,
                error_message=err,
            )
            return {
                "delivery_id": delivery_id,
                "provider": "resend",
                "status": "failed",
                "intended_to": intended_to,
                "actual_to": actual_to,
                "error": err,
            }
