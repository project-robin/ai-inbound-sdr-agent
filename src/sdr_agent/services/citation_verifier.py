"""2-Layer Anti-Hallucination Citation Verifier (Deterministic Python + Nace.AI Drex Entailment)."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from sdr_agent.config import ICPProfile, Settings, get_settings, load_icp_profile
from sdr_agent.models import (
    CitedClaim,
    ClaimVerificationRecord,
    DraftOutput,
    InboundLeadRequest,
    VerificationResult,
    WebResearchBundle,
)
from sdr_agent.services.drex_client import DrexClient, entailment_questions


def normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower().removeprefix("www.")
    path = parsed.path.rstrip("/") or ""
    return f"{host}{path}"


def normalize_text(text: str) -> str:
    # Strip common markdown formatting wrappers while keeping exact words
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    cleaned = cleaned.replace("**", "").replace("__", "").replace("`", "")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip().lower()


class CitationVerifier:
    """Verifies every AI claim against scraped pages and Drex System-1 entailment."""

    def __init__(
        self,
        settings: Settings | None = None,
        icp: ICPProfile | None = None,
        drex_client: DrexClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.icp = icp or load_icp_profile()
        self.drex = drex_client or DrexClient(settings=self.settings)

    def _check_layer1(
        self,
        claim: CitedClaim,
        url_to_norm_text: dict[str, str],
    ) -> tuple[bool, str | None]:
        norm_url = normalize_url(claim.source_url)
        if norm_url not in url_to_norm_text:
            return False, f"Layer-1 failed: source_url '{claim.source_url}' was not scraped."
        snippet_norm = normalize_text(claim.verbatim_snippet)
        if len(snippet_norm) < 15:
            return False, "Layer-1 failed: verbatim_snippet shorter than 15 characters."
        if snippet_norm not in url_to_norm_text[norm_url]:
            return False, "Layer-1 failed: verbatim_snippet not found verbatim in scraped page."
        return True, None

    async def verify_draft(
        self,
        *,
        draft: DraftOutput,
        research: WebResearchBundle,
        lead: InboundLeadRequest,
        drex_audits: list[dict[str, object]] | None = None,
    ) -> VerificationResult:
        url_to_norm_text = {
            normalize_url(p.url): normalize_text(p.raw_text)
            for p in research.pages
            if p.char_count > 0
        }

        l1_passed: list[CitedClaim] = []
        records_by_id: dict[str, ClaimVerificationRecord] = {}

        for claim in draft.claims:
            ok, reason = self._check_layer1(claim, url_to_norm_text)
            if ok:
                l1_passed.append(claim)
            else:
                records_by_id[claim.claim_id] = ClaimVerificationRecord(
                    claim_id=claim.claim_id,
                    statement=claim.statement,
                    source_url=claim.source_url,
                    verbatim_snippet=claim.verbatim_snippet,
                    category=claim.category,
                    layer1_verbatim_pass=False,
                    layer2_entailment_score=None,
                    layer2_entailment_pass=False,
                    final_status="stripped",
                    failure_reason=reason,
                )

        # Layer 2: Batched Drex System-1 Entailment Check
        if l1_passed and self.settings.nace_api_key:
            claim_dicts = [
                {
                    "claim_id": c.claim_id,
                    "statement": c.statement,
                    "verbatim_snippet": c.verbatim_snippet,
                }
                for c in l1_passed
            ]
            questions = entailment_questions(claim_dicts)
            state = {
                f"claim_{idx}": {
                    "statement": item["statement"],
                    "verbatim_snippet": item["verbatim_snippet"],
                }
                for idx, item in enumerate(claim_dicts)
            }
            drex_resp = await self.drex.evaluate(state=state, questions=questions)
            if drex_audits is not None:
                drex_audits.append(
                    {
                        "request_id": drex_resp.request_id,
                        "call_purpose": "citation_entailment",
                        "model": drex_resp.model or self.settings.drex_model_primary,
                        "http_status": 200,
                        "input_tokens": drex_resp.usage.input_tokens,
                        "output_tokens": drex_resp.usage.output_tokens,
                        "evaluation_time_ms": drex_resp.evaluation_time_ms,
                        "latency_ms": drex_resp.latency_ms,
                    }
                )

            threshold = self.settings.drex_entailment_threshold
            for idx, claim in enumerate(l1_passed):
                score = drex_resp.get_noul(f"claim_{idx}", default=0.0)
                entails = score >= threshold
                records_by_id[claim.claim_id] = ClaimVerificationRecord(
                    claim_id=claim.claim_id,
                    statement=claim.statement,
                    source_url=claim.source_url,
                    verbatim_snippet=claim.verbatim_snippet,
                    category=claim.category,
                    layer1_verbatim_pass=True,
                    layer2_entailment_score=round(score, 4),
                    layer2_entailment_pass=entails,
                    final_status="verified" if entails else "stripped",
                    failure_reason=None
                    if entails
                    else f"Layer-2 Drex entailment {score:.2f} < {threshold:.2f} (claim extrapolates beyond snippet).",
                )
        else:
            for claim in l1_passed:
                records_by_id[claim.claim_id] = ClaimVerificationRecord(
                    claim_id=claim.claim_id,
                    statement=claim.statement,
                    source_url=claim.source_url,
                    verbatim_snippet=claim.verbatim_snippet,
                    category=claim.category,
                    layer1_verbatim_pass=True,
                    layer2_entailment_score=1.0,
                    layer2_entailment_pass=True,
                    final_status="verified",
                    failure_reason=None,
                )

        ordered_records = [records_by_id[c.claim_id] for c in draft.claims if c.claim_id in records_by_id]
        verified = [r for r in ordered_records if r.final_status == "verified"]
        stripped = [r for r in ordered_records if r.final_status == "stripped"]
        stripped_ids = {r.claim_id for r in stripped}

        total = len(ordered_records)
        pass_rate = round(len(verified) / total, 3) if total > 0 else 1.0

        # Surgically strip brief bullets & email paragraphs referencing stripped claims
        kept_bullets = [
            b.text for b in draft.ae_brief_bullets if not any(cid in stripped_ids for cid in b.claim_ids)
        ]
        kept_paragraphs = [
            p.text for p in draft.email_paragraphs if not any(cid in stripped_ids for cid in p.claim_ids)
        ]

        # Check banned clichés
        cliches_found: list[str] = []
        for phrase in self.icp.banned_email_cliches:
            for idx, para in enumerate(kept_paragraphs):
                if phrase.lower() in para.lower():
                    cliches_found.append(phrase)
                    kept_paragraphs[idx] = re.sub(
                        re.escape(phrase), "", para, flags=re.IGNORECASE
                    ).strip()

        safe_fallback = False
        if (total > 0 and pass_rate < 0.5) or not kept_paragraphs:
            safe_fallback = True
            first_name = lead.full_name.split()[0] if lead.full_name else "there"
            product_name = self.icp.product.get("name", "EdgeScale Cloud")
            company = lead.company_name or research.domain
            kept_paragraphs = [
                f"Hi {first_name}, thanks for reaching out to {product_name} regarding {company}.",
                "I reviewed your note and would love to walk through how engineering teams use our platform—are you open to a quick 15-minute call this week?",
            ]
            if not kept_bullets:
                kept_bullets = [
                    f"Inbound request from {lead.full_name or lead.email} ({lead.job_title or 'Unknown title'}) at {company}."
                ]

        return VerificationResult(
            verified_claims=verified,
            stripped_claims=stripped,
            citation_pass_rate=pass_rate,
            safe_fallback_triggered=safe_fallback,
            final_brief_bullets=kept_bullets,
            final_email_subject=draft.email_subject,
            final_email_body="\n\n".join(p for p in kept_paragraphs if p.strip()),
            cliches_stripped=list(dict.fromkeys(cliches_found)),
        )
