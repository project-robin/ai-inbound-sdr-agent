"""CRM adapters: HubSpot (PAK exchange + Private App), Salesforce REST, and Local Postgres Sandbox."""

from __future__ import annotations

import time
from typing import Any, Protocol

import httpx

from sdr_agent.config import AERosterEntry, ICPProfile, Settings, get_settings, load_icp_profile
from sdr_agent.db import Database
from sdr_agent.models import CRMSyncResult, InboundLeadRequest


class CRMAdapter(Protocol):
    provider_name: str

    async def lookup_account_and_contact(
        self, domain: str, email: str
    ) -> dict[str, Any]: ...

    async def get_available_owners(self, fallback_roster: list[AERosterEntry]) -> list[AERosterEntry]: ...

    async def sync_qualified_lead(
        self,
        *,
        lead: InboundLeadRequest,
        domain: str,
        icp_tier: str,
        route_decision: str,
        owner: AERosterEntry,
        brief_summary: str,
    ) -> CRMSyncResult: ...

    async def log_hitl_activity(
        self,
        *,
        contact_id: str | None,
        subject: str,
        body: str,
        actor: str,
    ) -> bool: ...


class LocalSandboxCRMAdapter:
    """Zero-dependency local CRM adapter backed by icp_profile.yaml seed customers & Postgres."""

    provider_name = "local_sandbox"

    def __init__(self, icp: ICPProfile) -> None:
        self.icp = icp

    async def lookup_account_and_contact(self, domain: str, email: str) -> dict[str, Any]:
        for cust in self.icp.seed_existing_customers:
            if cust.domain.lower() == domain.lower():
                return {
                    "matched_existing_customer": True,
                    "account_id": f"local_acct_{cust.domain}",
                    "account_name": cust.account_name,
                    "csm_name": cust.csm_name,
                    "csm_email": cust.csm_email,
                    "plan": cust.plan,
                    "contact_id": None,
                }
        return {"matched_existing_customer": False}

    async def get_available_owners(self, fallback_roster: list[AERosterEntry]) -> list[AERosterEntry]:
        return fallback_roster

    async def sync_qualified_lead(
        self,
        *,
        lead: InboundLeadRequest,
        domain: str,
        icp_tier: str,
        route_decision: str,
        owner: AERosterEntry,
        brief_summary: str,
    ) -> CRMSyncResult:
        payload = {
            "email": lead.email,
            "company_domain": domain,
            "icp_tier": icp_tier,
            "route_decision": route_decision,
            "owner_email": owner.email,
            "brief_summary": brief_summary,
        }
        return CRMSyncResult(
            provider=self.provider_name,
            sync_mode="sandbox_simulated",
            matched_account_id=f"local_acct_{domain}",
            matched_contact_id=f"local_cnt_{lead.email}",
            assigned_owner_id=owner.id,
            assigned_owner_name=owner.name,
            assigned_owner_email=owner.email,
            payload_preview=payload,
        )

    async def log_hitl_activity(
        self,
        *,
        contact_id: str | None,
        subject: str,
        body: str,
        actor: str,
    ) -> bool:
        return True


class HubSpotCRMAdapter:
    """HubSpot CRM adapter supporting both Private App (pat-...) and Developer PAK (Ci...) tokens."""

    provider_name = "hubspot"

    def __init__(
        self,
        settings: Settings,
        icp: ICPProfile,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.icp = icp
        self._transport = transport
        self._cached_access_token: str | None = None
        self._cached_expires_at_ms: int = 0

    async def _get_bearer_token(self, client: httpx.AsyncClient) -> str:
        raw = self.settings.hubspot_access_token.strip()
        if not raw:
            return ""
        # Private App tokens (pat-...) are used directly
        if raw.startswith("pat-"):
            return raw
        # HubSpot Personal Access Keys (Ci...) are exchanged via localdevauth
        now_ms = int(time.time() * 1000)
        if self._cached_access_token and now_ms < (self._cached_expires_at_ms - 60_000):
            return self._cached_access_token
        resp = await client.post(
            "https://api.hubapi.com/localdevauth/v1/auth/refresh",
            json={"encodedOAuthRefreshToken": raw},
            timeout=10.0,
        )
        if resp.status_code == 200:
            data = resp.json()
            self._cached_access_token = data.get("oauthAccessToken", "")
            self._cached_expires_at_ms = int(data.get("expiresAtMillis") or (now_ms + 900_000))
            return self._cached_access_token or ""
        return raw

    async def lookup_account_and_contact(self, domain: str, email: str) -> dict[str, Any]:
        # Check seed customers first for deterministic demo safety
        for cust in self.icp.seed_existing_customers:
            if cust.domain.lower() == domain.lower():
                return {
                    "matched_existing_customer": True,
                    "account_id": f"seed_acct_{cust.domain}",
                    "account_name": cust.account_name,
                    "csm_name": cust.csm_name,
                    "csm_email": cust.csm_email,
                    "plan": cust.plan,
                    "contact_id": None,
                }

        async with httpx.AsyncClient(transport=self._transport, timeout=10.0) as client:
            token = await self._get_bearer_token(client)
            headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
            matched_account_id: str | None = None
            matched_contact_id: str | None = None
            lifecycle_stage: str = ""

            try:
                comp_resp = await client.post(
                    "https://api.hubapi.com/crm/v3/objects/companies/search",
                    headers=headers,
                    json={
                        "filterGroups": [
                            {"filters": [{"propertyName": "domain", "operator": "EQ", "value": domain}]}
                        ],
                        "properties": ["name", "domain", "lifecyclestage"],
                        "limit": 1,
                    },
                )
                if comp_resp.status_code == 200:
                    results = comp_resp.json().get("results") or []
                    if results:
                        matched_account_id = str(results[0]["id"])
                        lifecycle_stage = (results[0].get("properties") or {}).get("lifecyclestage") or ""

                cnt_resp = await client.post(
                    "https://api.hubapi.com/crm/v3/objects/contacts/search",
                    headers=headers,
                    json={
                        "filterGroups": [
                            {"filters": [{"propertyName": "email", "operator": "EQ", "value": email}]}
                        ],
                        "properties": ["email", "firstname", "lastname", "lifecyclestage"],
                        "limit": 1,
                    },
                )
                if cnt_resp.status_code == 200:
                    results = cnt_resp.json().get("results") or []
                    if results:
                        matched_contact_id = str(results[0]["id"])
                        lifecycle_stage = lifecycle_stage or (
                            (results[0].get("properties") or {}).get("lifecyclestage") or ""
                        )
            except Exception:
                pass

            is_customer = lifecycle_stage.lower() == "customer"
            return {
                "matched_existing_customer": is_customer,
                "account_id": matched_account_id,
                "contact_id": matched_contact_id,
                "csm_name": "Maya Patel" if is_customer else None,
                "csm_email": "maya@edgescale.dev" if is_customer else None,
                "plan": "HubSpot Customer" if is_customer else None,
            }

    async def get_available_owners(self, fallback_roster: list[AERosterEntry]) -> list[AERosterEntry]:
        async with httpx.AsyncClient(transport=self._transport, timeout=10.0) as client:
            try:
                token = await self._get_bearer_token(client)
                resp = await client.get(
                    "https://api.hubapi.com/crm/v3/owners?limit=10",
                    headers={"Authorization": f"Bearer {token}"},
                )
                if resp.status_code == 200:
                    results = resp.json().get("results") or []
                    owners = [
                        AERosterEntry(
                            id=str(o["id"]),
                            name=f"{o.get('firstName', '')} {o.get('lastName', '')}".strip()
                            or o.get("email", "HubSpot Owner"),
                            email=o.get("email", "owner@edgescale.dev"),
                            territory="HubSpot",
                        )
                        for o in results
                        if o.get("email")
                    ]
                    if owners:
                        return owners
            except Exception:
                pass
        return fallback_roster

    async def sync_qualified_lead(
        self,
        *,
        lead: InboundLeadRequest,
        domain: str,
        icp_tier: str,
        route_decision: str,
        owner: AERosterEntry,
        brief_summary: str,
    ) -> CRMSyncResult:
        l2a = await self.lookup_account_and_contact(domain, lead.email)
        first_name, _, last_name = lead.full_name.partition(" ")
        contact_props = {
            "email": lead.email,
            "firstname": first_name,
            "lastname": last_name or "",
            "jobtitle": lead.job_title,
            "company": lead.company_name or domain,
        }
        if owner.id.isdigit():
            contact_props["hubspot_owner_id"] = owner.id

        payload_preview = {
            "contact": contact_props,
            "company": {"domain": domain, "name": lead.company_name or domain},
            "icp_tier": icp_tier,
            "route_decision": route_decision,
            "brief_summary": brief_summary,
        }

        async with httpx.AsyncClient(transport=self._transport, timeout=10.0) as client:
            token = await self._get_bearer_token(client)
            headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
            contact_id = l2a.get("contact_id")
            if not contact_id:
                try:
                    resp = await client.post(
                        "https://api.hubapi.com/crm/v3/objects/contacts",
                        headers=headers,
                        json={"properties": contact_props},
                    )
                    if resp.status_code in (200, 201):
                        contact_id = str(resp.json().get("id"))
                        return CRMSyncResult(
                            provider=self.provider_name,
                            sync_mode="hubspot_live_write",
                            matched_account_id=l2a.get("account_id"),
                            matched_contact_id=contact_id,
                            assigned_owner_id=owner.id,
                            assigned_owner_name=owner.name,
                            assigned_owner_email=owner.email,
                            payload_preview=payload_preview,
                        )
                    if resp.status_code == 403:
                        return CRMSyncResult(
                            provider=self.provider_name,
                            sync_mode="hubspot_read_live_write_dry_run",
                            matched_account_id=l2a.get("account_id"),
                            matched_contact_id=l2a.get("contact_id"),
                            assigned_owner_id=owner.id,
                            assigned_owner_name=owner.name,
                            assigned_owner_email=owner.email,
                            payload_preview=payload_preview,
                            missing_scopes_hint=(
                                "HubSpot token has live read scopes (contacts, companies, owners) but lacks "
                                "crm.objects.contacts.write; add a Private App token (pat-...) for live writes."
                            ),
                        )
                    return CRMSyncResult(
                        provider=self.provider_name,
                        sync_mode="hubspot_read_live_write_dry_run",
                        matched_account_id=l2a.get("account_id"),
                        matched_contact_id=l2a.get("contact_id"),
                        assigned_owner_id=owner.id,
                        assigned_owner_name=owner.name,
                        assigned_owner_email=owner.email,
                        payload_preview=payload_preview,
                        error=f"HubSpot HTTP {resp.status_code}: {resp.text[:200]}",
                    )
                except Exception as exc:
                    return CRMSyncResult(
                        provider=self.provider_name,
                        sync_mode="hubspot_read_live_write_dry_run",
                        assigned_owner_id=owner.id,
                        assigned_owner_name=owner.name,
                        assigned_owner_email=owner.email,
                        payload_preview=payload_preview,
                        error=str(exc),
                    )

        return CRMSyncResult(
            provider=self.provider_name,
            sync_mode="hubspot_live_matched",
            matched_account_id=l2a.get("account_id"),
            matched_contact_id=contact_id,
            assigned_owner_id=owner.id,
            assigned_owner_name=owner.name,
            assigned_owner_email=owner.email,
            payload_preview=payload_preview,
        )

    async def log_hitl_activity(
        self,
        *,
        contact_id: str | None,
        subject: str,
        body: str,
        actor: str,
    ) -> bool:
        if not contact_id or contact_id.startswith("local_"):
            return True
        async with httpx.AsyncClient(transport=self._transport, timeout=10.0) as client:
            try:
                token = await self._get_bearer_token(client)
                resp = await client.post(
                    "https://api.hubapi.com/crm/v3/objects/notes",
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json={
                        "properties": {
                            "hs_note_body": f"[AI Inbound SDR — Approved by {actor}]\nSubject: {subject}\n\n{body}"
                        }
                    },
                )
                return resp.status_code in (200, 201)
            except Exception:
                return False


class SalesforceCRMAdapter:
    """Salesforce REST API adapter (Lead/Account SOQL lookup + Lead upsert)."""

    provider_name = "salesforce"

    def __init__(self, settings: Settings, icp: ICPProfile) -> None:
        self.settings = settings
        self.icp = icp

    async def lookup_account_and_contact(self, domain: str, email: str) -> dict[str, Any]:
        for cust in self.icp.seed_existing_customers:
            if cust.domain.lower() == domain.lower():
                return {
                    "matched_existing_customer": True,
                    "account_id": f"seed_acct_{cust.domain}",
                    "account_name": cust.account_name,
                    "csm_name": cust.csm_name,
                    "csm_email": cust.csm_email,
                    "plan": cust.plan,
                }
        base = self.settings.salesforce_instance_url.rstrip("/")
        async with httpx.AsyncClient(timeout=10.0) as client:
            try:
                resp = await client.get(
                    f"{base}/services/data/v60.0/query",
                    params={"q": f"SELECT Id, Name, Type FROM Account WHERE Website LIKE '%{domain}%' LIMIT 1"},
                    headers={"Authorization": f"Bearer {self.settings.salesforce_access_token}"},
                )
                if resp.status_code == 200:
                    recs = resp.json().get("records") or []
                    if recs:
                        is_cust = str(recs[0].get("Type", "")).lower() == "customer"
                        return {
                            "matched_existing_customer": is_cust,
                            "account_id": recs[0].get("Id"),
                            "account_name": recs[0].get("Name"),
                        }
            except Exception:
                pass
        return {"matched_existing_customer": False}

    async def get_available_owners(self, fallback_roster: list[AERosterEntry]) -> list[AERosterEntry]:
        return fallback_roster

    async def sync_qualified_lead(
        self,
        *,
        lead: InboundLeadRequest,
        domain: str,
        icp_tier: str,
        route_decision: str,
        owner: AERosterEntry,
        brief_summary: str,
    ) -> CRMSyncResult:
        base = self.settings.salesforce_instance_url.rstrip("/")
        first_name, _, last_name = lead.full_name.partition(" ")
        payload = {
            "FirstName": first_name,
            "LastName": last_name or lead.email.split("@")[0],
            "Email": lead.email,
            "Company": lead.company_name or domain,
            "Title": lead.job_title,
            "Description": f"ICP Tier: {icp_tier}\n{brief_summary}",
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            try:
                resp = await client.post(
                    f"{base}/services/data/v60.0/sobjects/Lead",
                    headers={
                        "Authorization": f"Bearer {self.settings.salesforce_access_token}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                if resp.status_code in (200, 201):
                    return CRMSyncResult(
                        provider=self.provider_name,
                        sync_mode="salesforce_live_write",
                        matched_contact_id=resp.json().get("id"),
                        assigned_owner_id=owner.id,
                        assigned_owner_name=owner.name,
                        assigned_owner_email=owner.email,
                        payload_preview=payload,
                    )
            except Exception as exc:
                return CRMSyncResult(
                    provider=self.provider_name,
                    sync_mode="salesforce_dry_run_fallback",
                    assigned_owner_id=owner.id,
                    assigned_owner_name=owner.name,
                    assigned_owner_email=owner.email,
                    payload_preview=payload,
                    error=str(exc),
                )
        return CRMSyncResult(
            provider=self.provider_name,
            sync_mode="salesforce_dry_run_fallback",
            assigned_owner_id=owner.id,
            assigned_owner_name=owner.name,
            assigned_owner_email=owner.email,
            payload_preview=payload,
        )

    async def log_hitl_activity(
        self,
        *,
        contact_id: str | None,
        subject: str,
        body: str,
        actor: str,
    ) -> bool:
        return True


def get_crm_adapter(
    settings: Settings | None = None,
    icp: ICPProfile | None = None,
) -> CRMAdapter:
    cfg = settings or get_settings()
    profile = icp or load_icp_profile()
    if cfg.hubspot_access_token:
        return HubSpotCRMAdapter(cfg, profile)
    if cfg.salesforce_instance_url and cfg.salesforce_access_token:
        return SalesforceCRMAdapter(cfg, profile)
    return LocalSandboxCRMAdapter(profile)


async def select_owner_round_robin(
    db: Database,
    crm: CRMAdapter,
    icp: ICPProfile,
) -> AERosterEntry:
    roster = await crm.get_available_owners(icp.ae_roster)
    return await db.next_round_robin_ae(roster)
