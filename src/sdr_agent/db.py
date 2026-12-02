"""Async SQLAlchemy database layer supporting PostgreSQL and SQLite seamlessly."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    select,
    text,
    update,
)
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from sdr_agent.config import AERosterEntry
from sdr_agent.models import PipelineRunTrace

metadata = MetaData()

leads_table = Table(
    "leads",
    metadata,
    Column("lead_id", String, primary_key=True),
    Column("email", String, nullable=False),
    Column("email_domain", String, nullable=False),
    Column("company_domain", String, nullable=False),
    Column("full_name", String, nullable=False, default=""),
    Column("company_name", String, nullable=False, default=""),
    Column("job_title", String, nullable=False, default=""),
    Column("form_message", Text, nullable=False, default=""),
    Column("source", String, nullable=False, default="web_form"),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

pipeline_runs_table = Table(
    "pipeline_runs",
    metadata,
    Column("run_id", String, primary_key=True),
    Column("lead_id", String, nullable=False),
    Column("idempotency_key", String, nullable=False, index=True),
    Column("status", String, nullable=False, default="completed"),
    Column("route_decision", String, nullable=False),
    Column("icp_tier", String, nullable=False, default="unknown"),
    Column("personal_email_override", Boolean, nullable=False, default=False),
    Column("website_reachable", Boolean, nullable=False, default=False),
    Column("total_latency_ms", Float, nullable=False, default=0.0),
    Column("estimated_cost_usd", Float, nullable=False, default=0.0),
    Column("assigned_owner_name", String, nullable=False, default=""),
    Column("assigned_owner_email", String, nullable=False, default=""),
    Column("trace_json", Text, nullable=False, default="{}"),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

scraped_pages_table = Table(
    "scraped_pages",
    metadata,
    Column("page_id", String, primary_key=True),
    Column("run_id", String, nullable=False),
    Column("url", String, nullable=False),
    Column("provider_used", String, nullable=False),
    Column("http_status", Integer, nullable=False, default=0),
    Column("latency_ms", Float, nullable=False, default=0.0),
    Column("char_count", Integer, nullable=False, default=0),
    Column("error_message", Text, nullable=True),
)

drex_audit_table = Table(
    "drex_audit_log",
    metadata,
    Column("audit_id", String, primary_key=True),
    Column("run_id", String, nullable=False),
    Column("request_id", String, nullable=False, default=""),
    Column("call_purpose", String, nullable=False),
    Column("model", String, nullable=False),
    Column("http_status", Integer, nullable=False),
    Column("input_tokens", Integer, nullable=False, default=0),
    Column("output_tokens", Integer, nullable=False, default=0),
    Column("evaluation_time_ms", Float, nullable=False, default=0.0),
    Column("latency_ms", Float, nullable=False, default=0.0),
    Column("error_message", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

citation_audit_table = Table(
    "citation_audit_log",
    metadata,
    Column("audit_id", String, primary_key=True),
    Column("run_id", String, nullable=False),
    Column("claim_id", String, nullable=False),
    Column("statement", Text, nullable=False),
    Column("source_url", String, nullable=False),
    Column("verbatim_snippet", Text, nullable=False),
    Column("layer1_verbatim_pass", Boolean, nullable=False),
    Column("layer2_entailment_score", Float, nullable=True),
    Column("layer2_entailment_pass", Boolean, nullable=False),
    Column("final_status", String, nullable=False),
    Column("failure_reason", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

crm_sync_table = Table(
    "crm_sync_log",
    metadata,
    Column("sync_id", String, primary_key=True),
    Column("run_id", String, nullable=False),
    Column("provider", String, nullable=False),
    Column("sync_mode", String, nullable=False),
    Column("matched_account_id", String, nullable=True),
    Column("matched_contact_id", String, nullable=True),
    Column("assigned_owner_id", String, nullable=True),
    Column("assigned_owner_email", String, nullable=True),
    Column("payload_json", Text, nullable=False, default="{}"),
    Column("error_message", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

slack_approvals_table = Table(
    "slack_approvals",
    metadata,
    Column("approval_id", String, primary_key=True),
    Column("run_id", String, nullable=False, unique=True),
    Column("channel_id", String, nullable=False, default=""),
    Column("message_ts", String, nullable=False, default=""),
    Column("dispatch_mode", String, nullable=False, default="preview_only"),
    Column("status", String, nullable=False, default="pending"),
    Column("actor", String, nullable=False, default=""),
    Column("draft_subject", Text, nullable=False, default=""),
    Column("draft_body", Text, nullable=False, default=""),
    Column("blocks_json", Text, nullable=False, default="[]"),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

email_deliveries_table = Table(
    "email_deliveries",
    metadata,
    Column("delivery_id", String, primary_key=True),
    Column("run_id", String, nullable=False),
    Column("provider", String, nullable=False),
    Column("status", String, nullable=False),
    Column("intended_to", String, nullable=False),
    Column("actual_to", String, nullable=False),
    Column("subject", Text, nullable=False),
    Column("body", Text, nullable=False),
    Column("provider_message_id", String, nullable=True),
    Column("error_message", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

ae_rr_table = Table(
    "ae_round_robin_state",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("last_index", Integer, nullable=False, default=-1),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)


class Database:
    """Async database repository supporting PostgreSQL and SQLite."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.is_postgres = database_url.startswith("postgresql")
        if database_url.startswith("sqlite") and ":memory:" not in database_url:
            db_part = database_url.split("///", 1)[-1]
            Path(db_part).parent.mkdir(parents=True, exist_ok=True)
        self.engine: AsyncEngine = create_async_engine(database_url, echo=False, future=True)
        self.session_factory = async_sessionmaker(
            self.engine, class_=AsyncSession, expire_on_commit=False
        )

    async def init_schema(self) -> None:
        """Create tables if they do not exist (when running SQLite or fresh Postgres)."""
        async with self.engine.begin() as conn:
            if not self.is_postgres:
                await conn.run_sync(metadata.create_all)
            else:
                # Verify tables exist; if Postgres wasn't initialized via docker-entrypoint, create them.
                res = await conn.execute(
                    text("SELECT to_regclass('public.pipeline_runs')")
                )
                if res.scalar_one_or_none() is None:
                    await conn.run_sync(metadata.create_all)

            # Ensure round-robin seed row exists
            existing = await conn.execute(select(ae_rr_table).where(ae_rr_table.c.id == 1))
            if existing.first() is None:
                await conn.execute(
                    ae_rr_table.insert().values(
                        id=1, last_index=-1, updated_at=datetime.now(timezone.utc)
                    )
                )

    async def close(self) -> None:
        await self.engine.dispose()

    async def find_recent_idempotent_run(
        self, idempotency_key: str, window_minutes: int = 60
    ) -> PipelineRunTrace | None:
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
        async with self.session_factory() as session:
            stmt = (
                select(pipeline_runs_table.c.trace_json)
                .where(
                    pipeline_runs_table.c.idempotency_key == idempotency_key,
                    pipeline_runs_table.c.created_at >= cutoff,
                )
                .order_by(pipeline_runs_table.c.created_at.desc())
                .limit(1)
            )
            res = await session.execute(stmt)
            row = res.first()
            if not row:
                return None
            raw = row[0]
            data = json.loads(raw) if isinstance(raw, str) else raw
            trace = PipelineRunTrace.model_validate(data)
            trace.idempotent_replay = True
            return trace

    async def save_run(self, trace: PipelineRunTrace) -> None:
        now = datetime.now(timezone.utc)
        trace_payload = trace.model_dump(mode="json")
        trace_str = json.dumps(trace_payload)

        async with self.session_factory() as session:
            async with session.begin():
                await session.execute(
                    leads_table.insert().values(
                        lead_id=trace.lead_id,
                        email=trace.lead.email,
                        email_domain=trace.email_domain,
                        company_domain=trace.company_domain,
                        full_name=trace.lead.full_name,
                        company_name=trace.lead.company_name,
                        job_title=trace.lead.job_title,
                        form_message=trace.lead.form_message,
                        source=trace.lead.source,
                        created_at=trace.created_at,
                    )
                )

                if self.is_postgres:
                    await session.execute(
                        text(
                            """
                            INSERT INTO pipeline_runs (
                                run_id, lead_id, idempotency_key, status, route_decision,
                                icp_tier, personal_email_override, website_reachable,
                                total_latency_ms, estimated_cost_usd, assigned_owner_name,
                                assigned_owner_email, trace_json, created_at, updated_at
                            ) VALUES (
                                :run_id, :lead_id, :idempotency_key, :status, :route_decision,
                                :icp_tier, :personal_email_override, :website_reachable,
                                :total_latency_ms, :estimated_cost_usd, :assigned_owner_name,
                                :assigned_owner_email, CAST(:trace_json AS jsonb), :created_at, :updated_at
                            )
                            """
                        ),
                        {
                            "run_id": trace.run_id,
                            "lead_id": trace.lead_id,
                            "idempotency_key": trace.idempotency_key,
                            "status": "completed",
                            "route_decision": trace.route_decision,
                            "icp_tier": trace.icp_tier,
                            "personal_email_override": trace.personal_email_override,
                            "website_reachable": bool(trace.research and trace.research.reachable),
                            "total_latency_ms": trace.total_latency_ms,
                            "estimated_cost_usd": trace.estimated_cost_usd,
                            "assigned_owner_name": (trace.crm_sync.assigned_owner_name or "")
                            if trace.crm_sync
                            else "",
                            "assigned_owner_email": (trace.crm_sync.assigned_owner_email or "")
                            if trace.crm_sync
                            else "",
                            "trace_json": trace_str,
                            "created_at": trace.created_at,
                            "updated_at": now,
                        },
                    )
                else:
                    await session.execute(
                        pipeline_runs_table.insert().values(
                            run_id=trace.run_id,
                            lead_id=trace.lead_id,
                            idempotency_key=trace.idempotency_key,
                            status="completed",
                            route_decision=trace.route_decision,
                            icp_tier=trace.icp_tier,
                            personal_email_override=trace.personal_email_override,
                            website_reachable=bool(trace.research and trace.research.reachable),
                            total_latency_ms=trace.total_latency_ms,
                            estimated_cost_usd=trace.estimated_cost_usd,
                            assigned_owner_name=(trace.crm_sync.assigned_owner_name or "")
                            if trace.crm_sync
                            else "",
                            assigned_owner_email=(trace.crm_sync.assigned_owner_email or "")
                            if trace.crm_sync
                            else "",
                            trace_json=trace_str,
                            created_at=trace.created_at,
                            updated_at=now,
                        )
                    )

                if trace.research:
                    for page in trace.research.pages:
                        await session.execute(
                            scraped_pages_table.insert().values(
                                page_id=f"pg_{uuid.uuid4().hex[:14]}",
                                run_id=trace.run_id,
                                url=page.url,
                                provider_used=page.provider_used,
                                http_status=page.http_status,
                                latency_ms=page.latency_ms,
                                char_count=page.char_count,
                                error_message=page.error,
                            )
                        )

                if trace.verification:
                    all_claims = (
                        trace.verification.verified_claims + trace.verification.stripped_claims
                    )
                    for claim in all_claims:
                        await session.execute(
                            citation_audit_table.insert().values(
                                audit_id=f"cit_{uuid.uuid4().hex[:14]}",
                                run_id=trace.run_id,
                                claim_id=claim.claim_id,
                                statement=claim.statement,
                                source_url=claim.source_url,
                                verbatim_snippet=claim.verbatim_snippet,
                                layer1_verbatim_pass=claim.layer1_verbatim_pass,
                                layer2_entailment_score=claim.layer2_entailment_score,
                                layer2_entailment_pass=claim.layer2_entailment_pass,
                                final_status=claim.final_status,
                                failure_reason=claim.failure_reason,
                                created_at=now,
                            )
                        )

                if trace.crm_sync:
                    payload_str = json.dumps(trace.crm_sync.payload_preview)
                    if self.is_postgres:
                        await session.execute(
                            text(
                                """
                                INSERT INTO crm_sync_log (
                                    sync_id, run_id, provider, sync_mode, matched_account_id,
                                    matched_contact_id, assigned_owner_id, assigned_owner_email,
                                    payload_json, error_message, created_at
                                ) VALUES (
                                    :sync_id, :run_id, :provider, :sync_mode, :matched_account_id,
                                    :matched_contact_id, :assigned_owner_id, :assigned_owner_email,
                                    CAST(:payload_json AS jsonb), :error_message, :created_at
                                )
                                """
                            ),
                            {
                                "sync_id": f"crm_{uuid.uuid4().hex[:14]}",
                                "run_id": trace.run_id,
                                "provider": trace.crm_sync.provider,
                                "sync_mode": trace.crm_sync.sync_mode,
                                "matched_account_id": trace.crm_sync.matched_account_id,
                                "matched_contact_id": trace.crm_sync.matched_contact_id,
                                "assigned_owner_id": trace.crm_sync.assigned_owner_id,
                                "assigned_owner_email": trace.crm_sync.assigned_owner_email,
                                "payload_json": payload_str,
                                "error_message": trace.crm_sync.error,
                                "created_at": now,
                            },
                        )
                    else:
                        await session.execute(
                            crm_sync_table.insert().values(
                                sync_id=f"crm_{uuid.uuid4().hex[:14]}",
                                run_id=trace.run_id,
                                provider=trace.crm_sync.provider,
                                sync_mode=trace.crm_sync.sync_mode,
                                matched_account_id=trace.crm_sync.matched_account_id,
                                matched_contact_id=trace.crm_sync.matched_contact_id,
                                assigned_owner_id=trace.crm_sync.assigned_owner_id,
                                assigned_owner_email=trace.crm_sync.assigned_owner_email,
                                payload_json=payload_str,
                                error_message=trace.crm_sync.error,
                                created_at=now,
                            )
                        )

                if trace.slack:
                    blocks_str = json.dumps(trace.slack.blocks)
                    subj = trace.verification.final_email_subject if trace.verification else ""
                    body = trace.verification.final_email_body if trace.verification else ""
                    if self.is_postgres:
                        await session.execute(
                            text(
                                """
                                INSERT INTO slack_approvals (
                                    approval_id, run_id, channel_id, message_ts, dispatch_mode,
                                    status, actor, draft_subject, draft_body, blocks_json, updated_at
                                ) VALUES (
                                    :approval_id, :run_id, :channel_id, :message_ts, :dispatch_mode,
                                    :status, :actor, :draft_subject, :draft_body,
                                    CAST(:blocks_json AS jsonb), :updated_at
                                )
                                """
                            ),
                            {
                                "approval_id": trace.slack.approval_id,
                                "run_id": trace.run_id,
                                "channel_id": trace.slack.channel_id,
                                "message_ts": trace.slack.message_ts,
                                "dispatch_mode": trace.slack.dispatch_mode,
                                "status": trace.slack.status,
                                "actor": trace.slack.actor,
                                "draft_subject": subj,
                                "draft_body": body,
                                "blocks_json": blocks_str,
                                "updated_at": now,
                            },
                        )
                    else:
                        await session.execute(
                            slack_approvals_table.insert().values(
                                approval_id=trace.slack.approval_id,
                                run_id=trace.run_id,
                                channel_id=trace.slack.channel_id,
                                message_ts=trace.slack.message_ts,
                                dispatch_mode=trace.slack.dispatch_mode,
                                status=trace.slack.status,
                                actor=trace.slack.actor,
                                draft_subject=subj,
                                draft_body=body,
                                blocks_json=blocks_str,
                                updated_at=now,
                            )
                        )

    async def save_drex_audit(
        self,
        *,
        run_id: str,
        request_id: str,
        call_purpose: str,
        model: str,
        http_status: int,
        input_tokens: int,
        output_tokens: int,
        evaluation_time_ms: float,
        latency_ms: float,
        error_message: str | None = None,
    ) -> None:
        async with self.session_factory() as session:
            async with session.begin():
                await session.execute(
                    drex_audit_table.insert().values(
                        audit_id=f"drx_{uuid.uuid4().hex[:14]}",
                        run_id=run_id,
                        request_id=request_id,
                        call_purpose=call_purpose,
                        model=model,
                        http_status=http_status,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        evaluation_time_ms=evaluation_time_ms,
                        latency_ms=latency_ms,
                        error_message=error_message,
                        created_at=datetime.now(timezone.utc),
                    )
                )

    async def get_run(self, run_id: str) -> PipelineRunTrace | None:
        async with self.session_factory() as session:
            res = await session.execute(
                select(pipeline_runs_table.c.trace_json).where(
                    pipeline_runs_table.c.run_id == run_id
                )
            )
            row = res.first()
            if not row:
                return None
            raw = row[0]
            data = json.loads(raw) if isinstance(raw, str) else raw
            return PipelineRunTrace.model_validate(data)

    async def list_runs(self, limit: int = 25) -> list[PipelineRunTrace]:
        async with self.session_factory() as session:
            res = await session.execute(
                select(pipeline_runs_table.c.trace_json)
                .order_by(pipeline_runs_table.c.created_at.desc())
                .limit(limit)
            )
            runs: list[PipelineRunTrace] = []
            for (raw,) in res.fetchall():
                data = json.loads(raw) if isinstance(raw, str) else raw
                runs.append(PipelineRunTrace.model_validate(data))
            return runs

    async def update_run_after_hitl(
        self,
        *,
        run_id: str,
        new_status: str,
        actor: str,
        updated_subject: str | None = None,
        updated_body: str | None = None,
    ) -> PipelineRunTrace | None:
        trace = await self.get_run(run_id)
        if not trace:
            return None
        now = datetime.now(timezone.utc)
        if trace.slack:
            trace.slack.status = new_status  # type: ignore[assignment]
            trace.slack.actor = actor
        if trace.verification:
            if updated_subject is not None:
                trace.verification.final_email_subject = updated_subject
            if updated_body is not None:
                trace.verification.final_email_body = updated_body
        trace_str = json.dumps(trace.model_dump(mode="json"))

        async with self.session_factory() as session:
            async with session.begin():
                if self.is_postgres:
                    await session.execute(
                        text(
                            "UPDATE pipeline_runs SET trace_json = CAST(:trace_json AS jsonb), updated_at = :updated_at WHERE run_id = :run_id"
                        ),
                        {"trace_json": trace_str, "updated_at": now, "run_id": run_id},
                    )
                else:
                    await session.execute(
                        update(pipeline_runs_table)
                        .where(pipeline_runs_table.c.run_id == run_id)
                        .values(trace_json=trace_str, updated_at=now)
                    )

                values: dict[str, Any] = {"status": new_status, "actor": actor, "updated_at": now}
                if updated_subject is not None:
                    values["draft_subject"] = updated_subject
                if updated_body is not None:
                    values["draft_body"] = updated_body
                await session.execute(
                    update(slack_approvals_table)
                    .where(slack_approvals_table.c.run_id == run_id)
                    .values(**values)
                )
        return trace

    async def save_email_delivery(
        self,
        *,
        run_id: str,
        provider: str,
        status: str,
        intended_to: str,
        actual_to: str,
        subject: str,
        body: str,
        provider_message_id: str | None = None,
        error_message: str | None = None,
    ) -> str:
        delivery_id = f"eml_{uuid.uuid4().hex[:14]}"
        async with self.session_factory() as session:
            async with session.begin():
                await session.execute(
                    email_deliveries_table.insert().values(
                        delivery_id=delivery_id,
                        run_id=run_id,
                        provider=provider,
                        status=status,
                        intended_to=intended_to,
                        actual_to=actual_to,
                        subject=subject,
                        body=body,
                        provider_message_id=provider_message_id,
                        error_message=error_message,
                        created_at=datetime.now(timezone.utc),
                    )
                )
        return delivery_id

    async def next_round_robin_ae(self, roster: list[AERosterEntry]) -> AERosterEntry:
        if not roster:
            return AERosterEntry(id="ae_default", name="Default AE", email="ae@edgescale.dev")
        async with self.session_factory() as session:
            async with session.begin():
                res = await session.execute(
                    select(ae_rr_table.c.last_index).where(ae_rr_table.c.id == 1)
                )
                row = res.first()
                last_idx = int(row[0]) if row else -1
                next_idx = (last_idx + 1) % len(roster)
                await session.execute(
                    update(ae_rr_table)
                    .where(ae_rr_table.c.id == 1)
                    .values(last_index=next_idx, updated_at=datetime.now(timezone.utc))
                )
                return roster[next_idx]

    async def get_metrics_summary(self) -> dict[str, Any]:
        runs = await self.list_runs(limit=500)
        total = len(runs)
        if total == 0:
            return {
                "total_runs": 0,
                "p50_latency_ms": 0.0,
                "p95_latency_ms": 0.0,
                "avg_cost_usd": 0.0,
                "total_claims": 0,
                "verified_claims": 0,
                "stripped_claims": 0,
                "by_route": {},
            }
        latencies = sorted(r.total_latency_ms for r in runs)
        p50 = latencies[len(latencies) // 2]
        p95 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))]
        avg_cost = round(sum(r.estimated_cost_usd for r in runs) / total, 5)
        verified = sum(len(r.verification.verified_claims) for r in runs if r.verification)
        stripped = sum(len(r.verification.stripped_claims) for r in runs if r.verification)
        by_route: dict[str, int] = {}
        for r in runs:
            by_route[r.route_decision] = by_route.get(r.route_decision, 0) + 1
        return {
            "total_runs": total,
            "p50_latency_ms": round(p50, 1),
            "p95_latency_ms": round(p95, 1),
            "avg_cost_usd": avg_cost,
            "total_claims": verified + stripped,
            "verified_claims": verified,
            "stripped_claims": stripped,
            "by_route": by_route,
        }
