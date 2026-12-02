"""Async Nace.AI Drex System One client for calibrated ICP scoring & entailment verification."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx
from pydantic import BaseModel, Field

from sdr_agent.config import Settings, get_settings

logger = logging.getLogger(__name__)


class DrexError(Exception):
    """Base error for Nace.AI Drex failures."""


class DrexAuthError(DrexError):
    """Raised when NACE_API_KEY is missing or rejected."""


class DrexValidationError(DrexError):
    """Raised on HTTP 422 payload errors (not retried)."""


class DrexNoulAnswer(BaseModel):
    type: str = "noul"
    noul: float
    confidence: float | None = None


class DrexChoiceAnswer(BaseModel):
    type: str = "choice"
    choice: str
    confidence: float | None = None
    probabilities: dict[str, float] = Field(default_factory=dict)


class DrexUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0


class DrexResponse(BaseModel):
    model: str
    answers: dict[str, DrexNoulAnswer | DrexChoiceAnswer]
    usage: DrexUsage = Field(default_factory=DrexUsage)
    evaluation_time_ms: float = 0.0
    request_id: str = ""
    latency_ms: float = 0.0

    def get_noul(self, key: str, default: float = 0.0) -> float:
        ans = self.answers.get(key)
        if isinstance(ans, DrexNoulAnswer):
            return float(ans.noul)
        return default

    def get_choice(self, key: str) -> DrexChoiceAnswer | None:
        ans = self.answers.get(key)
        if isinstance(ans, DrexChoiceAnswer):
            return ans
        return None


def parse_drex_response(payload: dict[str, Any], latency_ms: float = 0.0) -> DrexResponse:
    raw_answers = payload.get("answers") or {}
    parsed: dict[str, DrexNoulAnswer | DrexChoiceAnswer] = {}
    for qid, ans in raw_answers.items():
        if not isinstance(ans, dict):
            continue
        if ans.get("type") == "choice" or "choice" in ans:
            parsed[qid] = DrexChoiceAnswer.model_validate(ans)
        else:
            parsed[qid] = DrexNoulAnswer.model_validate(ans)
    usage = DrexUsage.model_validate(payload.get("usage") or {})
    return DrexResponse(
        model=str(payload.get("model") or ""),
        answers=parsed,
        usage=usage,
        evaluation_time_ms=float(payload.get("evaluation_time_ms") or 0.0),
        request_id=str(payload.get("request_id") or ""),
        latency_ms=latency_ms,
    )


def personal_email_intent_questions() -> dict[str, Any]:
    """Evaluate whether a personal-email (@gmail.com, etc.) signup shows genuine enterprise intent."""
    return {
        "high_intent_enterprise_buyer": {
            "type": "noul",
            "instructions": (
                "Does this inbound lead submission from a personal email address demonstrate genuine "
                "enterprise or senior technical buying intent (such as a CTO, VP Engineering, Head of "
                "Platform, or Architect requesting SOC2, SAML SSO, enterprise SLA, production migration, "
                "or multi-region deployment) rather than a student project, hobbyist, or generic inquiry?"
            ),
            "criteria": {
                "true": "Senior technical/executive role or explicit enterprise requirements (SOC2, SSO, SLA, migration, team scale)",
                "false": "Student, class project, personal hobby, vague curiosity, or no enterprise buying signal",
            },
        }
    }


def icp_qualification_questions() -> dict[str, Any]:
    """Calibrated System-1 ICP tiering and buying-signal questions."""
    return {
        "icp_tier": {
            "type": "choice",
            "instructions": (
                "Classify the inbound lead's ICP fit for a Developer Cloud & AI Infrastructure platform "
                "(EdgeScale Cloud: global edge compute, preview environments, SOC2/SSO, AI gateway) "
                "using the lead form and scraped website evidence."
            ),
            "criteria": {
                "tier_1_enterprise": (
                    "B2B SaaS, Developer Tools, AI/ML, Fintech, or Enterprise Tech company with strong "
                    "scale or enterprise readiness signals (enterprise pricing/SOC2/SSO/SLA, global scale, "
                    "active engineering hiring, or senior technical buyer with urgent production/security need)"
                ),
                "tier_2_midmarket": (
                    "Legitimate B2B software/tech/AI company (roughly 25-200 employees or growing startup) "
                    "that fits the technical ICP and shows moderate product/team signals, without full "
                    "enterprise scale or urgent enterprise-grade requirements"
                ),
                "tier_3_smb": (
                    "Very small agency, early solo project, non-tech local business, or low-fit company "
                    "with minimal infrastructure needs"
                ),
                "disqualified_personal_or_student": (
                    "Student, academic assignment, personal hobbyist, or consumer signup with no company fit"
                ),
                "spam": (
                    "Gibberish, SEO/link-building pitch, automated bot submission, or obvious fake/spam lead"
                ),
            },
        },
        "has_enterprise_signals": {
            "type": "noul",
            "instructions": "Does the scraped website or lead indicate enterprise readiness (Enterprise pricing tier, SOC2/HIPAA/ISO27001, SAML SSO, custom SLA, or large engineering scale)?",
            "criteria": {
                "true": "Explicit enterprise tier, security compliance (SOC2/SSO/HIPAA), or large-scale production footprint",
                "false": "No enterprise pricing, compliance, or large-scale signals observed",
            },
        },
        "is_b2b_dev_ai_icp": {
            "type": "noul",
            "instructions": "Is the company a B2B SaaS, Developer Tools, AI/ML, Fintech, or software-first technology company?",
            "criteria": {
                "true": "Software/cloud/AI/fintech/developer-facing technology company",
                "false": "Non-software brick-and-mortar, consumer blog, or unrelated business",
            },
        },
        "active_growth_or_hiring": {
            "type": "noul",
            "instructions": "Does the scraped evidence show active engineering/platform hiring or recent product/growth momentum?",
            "criteria": {
                "true": "Open engineering/infrastructure/platform roles or clear product/customer growth",
                "false": "No hiring or growth evidence in the provided text",
            },
        },
        "high_buying_intent": {
            "type": "noul",
            "instructions": "Does the lead's form message or title express concrete buying intent (timeline, migration, security review, team seats, or technical evaluation)?",
            "criteria": {
                "true": "Specific technical evaluation, migration, compliance, or deployment timeline stated",
                "false": "Generic 'tell me more' or empty/vague inquiry",
            },
        },
    }


def entailment_questions(claims: list[dict[str, str]]) -> dict[str, Any]:
    """Build batched System-1 entailment questions for Layer-2 citation verification."""
    questions: dict[str, Any] = {}
    for idx, item in enumerate(claims):
        qid = f"claim_{idx}"
        questions[qid] = {
            "type": "noul",
            "instructions": (
                f"Evaluate ONLY claim '{item['claim_id']}': Does its verbatim_snippet strictly and "
                f"directly entail its statement without inventing any numbers, certifications, customer "
                f"names, or unstated capabilities? Statement: {item['statement']} | "
                f"Verbatim snippet: {item['verbatim_snippet']}"
            ),
            "criteria": {
                "true": "Every fact, number, and capability in the statement is directly supported by the verbatim snippet",
                "false": "The statement exaggerates, extrapolates, or adds any fact not present in the verbatim snippet",
            },
        }
    return questions


class DrexClient:
    """Async client for Nace.AI Drex System One API."""

    def __init__(
        self,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._transport = transport

    async def evaluate(
        self,
        *,
        state: Any,
        questions: dict[str, Any],
        model: str | None = None,
        max_retries: int = 3,
    ) -> DrexResponse:
        if not self.settings.nace_api_key:
            raise DrexAuthError("NACE_API_KEY is missing.")
        chosen_model = model or self.settings.drex_model_primary
        body = {"model": chosen_model, "state": state, "questions": questions}
        headers = {
            "Authorization": f"Bearer {self.settings.nace_api_key}",
            "Content-Type": "application/json",
        }
        last_exc: Exception | None = None
        async with httpx.AsyncClient(
            timeout=self.settings.drex_timeout_seconds,
            transport=self._transport,
        ) as client:
            for attempt in range(max_retries):
                t0 = time.perf_counter()
                try:
                    resp = await client.post(
                        self.settings.drex_systemone_url,
                        headers=headers,
                        json=body,
                    )
                    latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    if resp.status_code == 200:
                        return parse_drex_response(resp.json(), latency_ms=latency_ms)
                    if resp.status_code in (401, 403):
                        raise DrexAuthError(f"Drex auth error ({resp.status_code}): {resp.text[:300]}")
                    if resp.status_code == 422:
                        raise DrexValidationError(f"Drex 422: {resp.text[:400]}")
                    if resp.status_code == 429 or resp.status_code >= 500:
                        last_exc = DrexError(f"Drex HTTP {resp.status_code}: {resp.text[:250]}")
                        if attempt < max_retries - 1:
                            await asyncio.sleep(min(4.0, 0.5 * (2**attempt)))
                            continue
                        raise last_exc
                    raise DrexError(f"Drex HTTP {resp.status_code}: {resp.text[:250]}")
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    last_exc = exc
                    if attempt < max_retries - 1:
                        await asyncio.sleep(min(4.0, 0.5 * (2**attempt)))
                        continue
                    raise DrexError(f"Drex transport failed: {exc}") from exc
        raise DrexError(f"Drex failed: {last_exc}")
