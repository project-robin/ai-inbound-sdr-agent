"""Google Gemini 3.5 Flash-Lite structured drafter using google-genai Interactions API."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from google import genai

from sdr_agent.config import ICPProfile, Settings, get_settings, load_icp_profile
from sdr_agent.models import (
    BriefBullet,
    DraftOutput,
    EmailParagraph,
    InboundLeadRequest,
    WebResearchBundle,
)

logger = logging.getLogger(__name__)


def _build_research_context(research: WebResearchBundle) -> str:
    if not research.reachable:
        return "NO_REACHABLE_WEBSITE_CONTENT"
    chunks: list[str] = []
    for page in research.pages:
        if page.char_count > 0:
            chunks.append(f"=== SOURCE_URL: {page.url} ===\n{page.raw_text[:5500]}")
    return "\n\n".join(chunks) if chunks else "NO_REACHABLE_WEBSITE_CONTENT"


def strip_banned_cliches(text: str, banned: list[str]) -> tuple[str, list[str]]:
    """Detect banned AI-slop clichés in generated copy."""
    lower = text.lower()
    found = [phrase for phrase in banned if phrase.lower() in lower]
    return text, found


class GeminiDrafter:
    """Generates strictly cited AE briefs and concise outbound email drafts via Gemini 3.5 Flash-Lite."""

    def __init__(
        self,
        settings: Settings | None = None,
        icp: ICPProfile | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.icp = icp or load_icp_profile()
        self._client: genai.Client | None = None

    def _get_client(self) -> genai.Client:
        if self._client is None:
            if not self.settings.gemini_api_key:
                raise RuntimeError("GEMINI_API_KEY is missing.")
            self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    def _sync_generate(self, system_instruction: str, prompt: str) -> DraftOutput:
        client = self._get_client()
        interaction = client.interactions.create(
            model=self.settings.gemini_model,
            input=prompt,
            system_instruction=system_instruction,
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": DraftOutput.model_json_schema(),
            },
            store=False,
        )
        raw_json = interaction.output_text or "{}"
        return DraftOutput.model_validate_json(raw_json)

    async def generate_cited_draft(
        self,
        *,
        lead: InboundLeadRequest,
        research: WebResearchBundle,
        icp_tier: str,
    ) -> tuple[DraftOutput, dict[str, Any]]:
        """Generate a strict Pydantic-validated AE brief and outbound email draft."""
        product_name = self.icp.product.get("name", "EdgeScale Cloud")
        product_tagline = self.icp.product.get("tagline", "")
        banned = ", ".join(self.icp.banned_email_cliches)

        system_instruction = (
            f"You are an elite B2B GTM AI SDR researching inbound leads for {product_name} "
            f"({product_tagline}).\n"
            "CRITICAL ANTI-HALLUCINATION RULES:\n"
            "1. Every factual claim about the prospect's company MUST appear in `claims` with:\n"
            "   - `source_url`: the EXACT URL from `=== SOURCE_URL: ... ===`\n"
            "   - `verbatim_snippet`: an EXACT word-for-word substring (>=20 chars) copied verbatim from that URL's text.\n"
            "   - `statement`: a crisp factual statement strictly entailed by `verbatim_snippet` with ZERO extrapolation.\n"
            "2. NEVER invent revenue, employee counts, funding rounds, customer names, or SOC2/ISO certifications "
            "unless those exact words appear in `verbatim_snippet`.\n"
            "3. Each `ae_brief_bullets` item and `email_paragraphs` item MUST list the `claim_ids` it relies on "
            "(or `[]` if it only references the lead's own form submission).\n"
            "4. If website content is `NO_REACHABLE_WEBSITE_CONTENT`, return `claims: []` and write a short "
            "discovery-only email referencing ONLY the lead's form submission.\n"
            f"5. Outbound email MUST be <= 105 words, crisp, peer-to-peer, and NEVER use: {banned}."
        )

        context_block = _build_research_context(research)
        prompt = (
            f"INBOUND LEAD:\n"
            f"- Name: {lead.full_name or 'there'}\n"
            f"- Email: {lead.email}\n"
            f"- Title: {lead.job_title or 'Unknown'}\n"
            f"- Company: {lead.company_name or research.domain}\n"
            f"- Domain: {research.domain}\n"
            f"- Computed ICP Tier: {icp_tier}\n"
            f"- Form Message: {lead.form_message or '(none provided)'}\n\n"
            f"SCRAPED WEBSITE EVIDENCE:\n{context_block}"
        )

        if not self.settings.gemini_api_key:
            # Deterministic fallback if key is absent in unit tests
            fallback = DraftOutput(
                company_summary=f"{lead.company_name or research.domain} inbound evaluation.",
                claims=[],
                ae_brief_bullets=[
                    BriefBullet(
                        text=f"Inbound request from {lead.full_name or lead.email} ({lead.job_title or 'Unknown role'}).",
                        claim_ids=[],
                    )
                ],
                email_subject=f"{lead.company_name or research.domain} + {product_name}",
                email_paragraphs=[
                    EmailParagraph(
                        text=f"Hi {lead.full_name.split()[0] if lead.full_name else 'there'}, thanks for reaching out to {product_name}.",
                        claim_ids=[],
                    ),
                    EmailParagraph(
                        text="Happy to walk through our architecture and security posture—does a 15-minute call this week work?",
                        claim_ids=[],
                    ),
                ],
            )
            return fallback, {"mode": "no_gemini_key_fallback"}

        draft = await asyncio.to_thread(self._sync_generate, system_instruction, prompt)
        return draft, {"mode": "gemini_live", "model": self.settings.gemini_model}
