"use client";

import { useCallback, useEffect, useState } from "react";
import type {
  HealthResponse,
  MetricsSummary,
  PipelineRunTrace,
  PresetItem,
} from "./types";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

function formatRouteLabel(route: string): string {
  switch (route) {
    case "route_to_ae":
      return "Routed to AE";
    case "route_to_csm":
      return "Routed to CSM";
    case "blocked_competitor":
      return "Blocked competitor";
    case "disqualified_personal":
      return "Personal email skipped";
    case "disqualified_spam":
      return "Spam disqualified";
    case "nurture_smb":
      return "SMB nurture";
    default:
      return route;
  }
}

function formatTierLabel(tier: string): string {
  switch (tier) {
    case "tier_1_enterprise":
      return "Tier 1 Enterprise";
    case "tier_2_midmarket":
      return "Tier 2 Mid-market";
    case "tier_3_smb":
      return "Tier 3 SMB";
    case "competitor":
      return "Competitor";
    case "existing_customer":
      return "Existing customer";
    case "disqualified_personal_or_student":
      return "Personal or student";
    case "spam":
      return "Spam";
    default:
      return tier;
  }
}

function routeTextColor(route: string): string {
  switch (route) {
    case "route_to_ae":
      return "text-[#047857]";
    case "route_to_csm":
      return "text-[#1d4ed8]";
    case "blocked_competitor":
    case "disqualified_spam":
      return "text-[#be123c]";
    case "disqualified_personal":
      return "text-[#4b5263]";
    default:
      return "text-[#b45309]";
  }
}

function stepIndicatorColor(status: string): string {
  switch (status) {
    case "ok":
      return "bg-[#047857]";
    case "warning":
      return "bg-[#b45309]";
    case "blocked":
      return "bg-[#be123c]";
    default:
      return "bg-[#9ca3af]";
  }
}

export default function HomePage() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [metrics, setMetrics] = useState<MetricsSummary | null>(null);
  const [presets, setPresets] = useState<PresetItem[]>([]);
  const [selectedPresetId, setSelectedPresetId] = useState<string>("enterprise_stripe");
  const [runs, setRuns] = useState<PipelineRunTrace[]>([]);
  const [selectedRun, setSelectedRun] = useState<PipelineRunTrace | null>(null);
  const [activeTab, setActiveTab] = useState<"brief" | "slack" | "crm">("brief");

  // Form state
  const [email, setEmail] = useState("alex.chen@stripe.com");
  const [fullName, setFullName] = useState("Alex Chen");
  const [companyName, setCompanyName] = useState("Stripe");
  const [companyDomain, setCompanyDomain] = useState("stripe.com");
  const [jobTitle, setJobTitle] = useState("VP of Platform Infrastructure");
  const [formMessage, setFormMessage] = useState(
    "Evaluating EdgeScale Cloud for multi-region preview environments and SOC2 Type II + SAML SSO across 180 engineers."
  );

  const [submitting, setSubmitting] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  // Edit draft modal state
  const [editOpen, setEditOpen] = useState(false);
  const [editSubject, setEditSubject] = useState("");
  const [editBody, setEditBody] = useState("");

  const refreshData = useCallback(async () => {
    try {
      const [hRes, mRes, pRes, rRes] = await Promise.all([
        fetch(`${API_BASE}/health`),
        fetch(`${API_BASE}/api/v1/metrics`),
        fetch(`${API_BASE}/api/v1/presets`),
        fetch(`${API_BASE}/api/v1/runs?limit=15`),
      ]);
      if (hRes.ok) setHealth(await hRes.json());
      if (mRes.ok) setMetrics(await mRes.json());
      if (pRes.ok) setPresets(await pRes.json());
      if (rRes.ok) {
        const list: PipelineRunTrace[] = await rRes.json();
        setRuns(list);
        if (list.length > 0) {
          setSelectedRun((prev) => {
            if (!prev) return list[0];
            return list.find((r) => r.run_id === prev.run_id) || list[0];
          });
        }
      }
    } catch {
      // Backend might be starting
    }
  }, []);

  useEffect(() => {
    refreshData();
  }, [refreshData]);

  const handlePresetChange = (presetId: string) => {
    setSelectedPresetId(presetId);
    const found = presets.find((p) => p.id === presetId);
    if (!found) return;
    setEmail(found.payload.email);
    setFullName(found.payload.full_name);
    setCompanyName(found.payload.company_name);
    setCompanyDomain(found.payload.company_domain);
    setJobTitle(found.payload.job_title);
    setFormMessage(found.payload.form_message);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    setActionNotice(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/webhooks/inbound`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email,
          full_name: fullName,
          company_name: companyName,
          company_domain: companyDomain,
          job_title: jobTitle,
          form_message: formMessage,
          idempotency_key: `ui_${Date.now()}`,
        }),
      });
      if (!res.ok) {
        throw new Error(`Request failed with status ${res.status}`);
      }
      const trace: PipelineRunTrace = await res.json();
      setSelectedRun(trace);
      await refreshData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to qualify lead");
    } finally {
      setSubmitting(false);
    }
  };

  const handleHitlAction = async (
    action: "approve_and_send" | "edit_draft" | "route_to_ae" | "disqualify",
    overrideSubject?: string,
    overrideBody?: string
  ) => {
    if (!selectedRun) return;
    setActionBusy(true);
    setActionNotice(null);
    try {
      const res = await fetch(
        `${API_BASE}/api/v1/runs/${selectedRun.run_id}/action`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            action,
            actor: "UI Reviewer",
            edited_subject: overrideSubject,
            edited_body: overrideBody,
          }),
        }
      );
      if (!res.ok) throw new Error(`Action failed (${res.status})`);
      const data = await res.json();
      setActionNotice(
        `Status updated to ${data.new_status}` +
          (data.email_delivery
            ? `, email ${data.email_delivery.status} to ${data.email_delivery.actual_to}`
            : "")
      );
      setEditOpen(false);
      await refreshData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Approval action failed");
    } finally {
      setActionBusy(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#f7f8fa] text-[#111318]">
      {/* Single-line architectural header */}
      <header className="border-b border-[#e2e5ec] bg-[#ffffff]">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div className="flex items-center gap-3">
            <span className="flex h-8 w-8 items-center justify-center rounded-md bg-[#1d4ed8] text-[15px] font-bold text-white">
              ES
            </span>
            <span className="text-[18px] font-bold tracking-tight text-[#111318]">
              EdgeScale Inbound SDR
            </span>
          </div>

          <div className="text-[13px] font-medium text-[#4b5263]">
            {health
              ? `Drex System One, ${health.integrations.gemini_model}, ${
                  health.integrations.hubspot ? "HubSpot" : "Local CRM"
                }`
              : "Connecting to qualification engine"}
          </div>
        </div>

        {/* Hairline metrics bar */}
        <div className="border-t border-[#e2e5ec] bg-[#f7f8fa]">
          <div className="mx-auto grid max-w-[1440px] grid-cols-2 gap-6 px-6 py-3.5 sm:grid-cols-5">
            <div>
              <div className="text-[13px] text-[#4b5263]">Total leads</div>
              <div className="tabular-nums text-[18px] font-semibold text-[#111318]">
                {metrics?.total_runs ?? 0}
              </div>
            </div>
            <div>
              <div className="text-[13px] text-[#4b5263]">Median speed-to-lead</div>
              <div className="tabular-nums text-[18px] font-semibold text-[#047857]">
                {metrics ? `${(metrics.p50_latency_ms / 1000).toFixed(2)}s` : "0.00s"}
              </div>
            </div>
            <div>
              <div className="text-[13px] text-[#4b5263]">Tail latency (p95)</div>
              <div className="tabular-nums text-[18px] font-semibold text-[#111318]">
                {metrics ? `${(metrics.p95_latency_ms / 1000).toFixed(2)}s` : "0.00s"}
              </div>
            </div>
            <div>
              <div className="text-[13px] text-[#4b5263]">Average cost</div>
              <div className="tabular-nums text-[18px] font-semibold text-[#111318]">
                ${metrics?.avg_cost_usd.toFixed(5) ?? "0.00000"}
              </div>
            </div>
            <div>
              <div className="text-[13px] text-[#4b5263]">Citations verified / stripped</div>
              <div className="tabular-nums text-[18px] font-semibold text-[#111318]">
                <span className="text-[#047857]">{metrics?.verified_claims ?? 0}</span>
                {" / "}
                <span className="text-[#be123c]">{metrics?.stripped_claims ?? 0}</span>
              </div>
            </div>
          </div>
        </div>
      </header>

      {/* Main 2-pane workspace */}
      <main className="mx-auto grid max-w-[1440px] grid-cols-1 lg:grid-cols-12">
        {/* Left pane: Demo form + recent runs */}
        <section className="border-b border-[#e2e5ec] bg-[#ffffff] px-6 py-6 lg:col-span-4 lg:border-b-0 lg:border-r">
          <h2 className="text-[18px] font-semibold tracking-tight text-[#111318]">
            Inbound lead simulator
          </h2>

          <div className="mt-4">
            <label
              htmlFor="preset-select"
              className="mb-1.5 block text-[13px] font-medium text-[#4b5263]"
            >
              Scenario preset
            </label>
            <select
              id="preset-select"
              value={selectedPresetId}
              onChange={(e) => handlePresetChange(e.target.value)}
              className="ui-transition w-full rounded-md border border-[#d4d8e2] bg-[#ffffff] px-3 py-2 text-[15px] text-[#111318] focus:border-[#1d4ed8] focus:outline-none"
            >
              {presets.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
            </select>
          </div>

          <form onSubmit={handleSubmit} className="mt-5 space-y-3.5">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-[13px] font-medium text-[#4b5263]">
                  Full name
                </label>
                <input
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  className="ui-transition w-full rounded-md border border-[#d4d8e2] bg-[#ffffff] px-3 py-2 text-[15px] text-[#111318] focus:border-[#1d4ed8] focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-[13px] font-medium text-[#4b5263]">
                  Job title
                </label>
                <input
                  value={jobTitle}
                  onChange={(e) => setJobTitle(e.target.value)}
                  className="ui-transition w-full rounded-md border border-[#d4d8e2] bg-[#ffffff] px-3 py-2 text-[15px] text-[#111318] focus:border-[#1d4ed8] focus:outline-none"
                />
              </div>
            </div>

            <div>
              <label className="mb-1 block text-[13px] font-medium text-[#4b5263]">
                Work email
              </label>
              <input
                required
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="ui-transition w-full rounded-md border border-[#d4d8e2] bg-[#ffffff] px-3 py-2 text-[15px] text-[#111318] focus:border-[#1d4ed8] focus:outline-none"
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-[13px] font-medium text-[#4b5263]">
                  Company
                </label>
                <input
                  value={companyName}
                  onChange={(e) => setCompanyName(e.target.value)}
                  className="ui-transition w-full rounded-md border border-[#d4d8e2] bg-[#ffffff] px-3 py-2 text-[15px] text-[#111318] focus:border-[#1d4ed8] focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-[13px] font-medium text-[#4b5263]">
                  Domain
                </label>
                <input
                  value={companyDomain}
                  onChange={(e) => setCompanyDomain(e.target.value)}
                  className="ui-transition w-full rounded-md border border-[#d4d8e2] bg-[#ffffff] px-3 py-2 text-[15px] text-[#111318] focus:border-[#1d4ed8] focus:outline-none"
                />
              </div>
            </div>

            <div>
              <label className="mb-1 block text-[13px] font-medium text-[#4b5263]">
                Form message
              </label>
              <textarea
                rows={3}
                value={formMessage}
                onChange={(e) => setFormMessage(e.target.value)}
                className="ui-transition w-full rounded-md border border-[#d4d8e2] bg-[#ffffff] px-3 py-2 text-[15px] text-[#111318] focus:border-[#1d4ed8] focus:outline-none"
              />
            </div>

            {errorMsg && (
              <div className="rounded-md border border-[#fecdd3] bg-[#fff1f2] px-3 py-2 text-[13px] text-[#be123c]">
                {errorMsg}
              </div>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="ui-transition w-full rounded-md bg-[#1d4ed8] px-4 py-2.5 text-[15px] font-semibold text-white hover:bg-[#1e40af] disabled:opacity-50"
            >
              {submitting ? "Qualifying lead..." : "Qualify lead"}
            </button>
          </form>

          {/* Recent runs list */}
          <div className="mt-8 border-t border-[#e2e5ec] pt-6">
            <h2 className="text-[18px] font-semibold tracking-tight text-[#111318]">
              Recent runs
            </h2>
            <div className="mt-3 divide-y divide-[#e2e5ec]">
              {runs.length === 0 && (
                <p className="py-3 text-[15px] text-[#4b5263]">
                  No runs recorded yet.
                </p>
              )}
              {runs.map((r) => {
                const isSelected = selectedRun?.run_id === r.run_id;
                return (
                  <button
                    key={r.run_id}
                    type="button"
                    onClick={() => setSelectedRun(r)}
                    className={`ui-transition flex w-full items-center justify-between px-2 py-3 text-left ${
                      isSelected ? "bg-[#f0f2f5]" : "hover:bg-[#f7f8fa]"
                    }`}
                  >
                    <div className="min-w-0 pr-3">
                      <div className="truncate text-[15px] font-semibold text-[#111318]">
                        {r.lead.company_name || r.company_domain}
                      </div>
                      <div className="truncate text-[13px] text-[#4b5263]">
                        {r.lead.email}
                      </div>
                    </div>
                    <div className="shrink-0 text-right">
                      <div
                        className={`text-[13px] font-semibold ${routeTextColor(
                          r.route_decision
                        )}`}
                      >
                        {formatRouteLabel(r.route_decision)}
                      </div>
                      <div className="tabular-nums text-[13px] text-[#4b5263]">
                        {(r.total_latency_ms / 1000).toFixed(2)}s
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        </section>

        {/* Right pane: Selected run trace & inspector */}
        <section className="px-6 py-6 lg:col-span-8">
          {!selectedRun ? (
            <div className="flex h-80 items-center justify-center rounded-lg border border-dashed border-[#d4d8e2] bg-[#ffffff] text-[15px] text-[#4b5263]">
              Submit an inbound lead or select a recent run to inspect the trace.
            </div>
          ) : (
            <div className="space-y-6">
              {/* Lead summary */}
              <div className="border-b border-[#e2e5ec] pb-5">
                <div className="flex flex-wrap items-baseline justify-between gap-4">
                  <div>
                    <div className="flex flex-wrap items-baseline gap-3">
                      <h1 className="text-[28px] font-bold tracking-tight text-[#111318]">
                        {selectedRun.lead.company_name || selectedRun.company_domain}
                      </h1>
                      <span
                        className={`text-[15px] font-semibold ${routeTextColor(
                          selectedRun.route_decision
                        )}`}
                      >
                        {formatRouteLabel(selectedRun.route_decision)}
                      </span>
                      <span className="text-[15px] text-[#4b5263]">
                        {formatTierLabel(selectedRun.icp_tier)}
                      </span>
                    </div>
                    <p className="mt-1 text-[15px] text-[#4b5263]">
                      {selectedRun.lead.full_name}, {selectedRun.lead.job_title} ({selectedRun.lead.email})
                    </p>
                    {selectedRun.personal_email_override && (
                      <p className="mt-1 text-[13px] font-semibold text-[#b45309]">
                        Personal email high-intent override triggered
                      </p>
                    )}
                    {selectedRun.guardrail_reason && (
                      <p className="mt-1 text-[13px] text-[#4b5263]">
                        {selectedRun.guardrail_reason}
                      </p>
                    )}
                  </div>

                  <div className="tabular-nums text-right">
                    <div className="text-[18px] font-semibold text-[#047857]">
                      {(selectedRun.total_latency_ms / 1000).toFixed(2)}s total
                    </div>
                    <div className="text-[13px] text-[#4b5263]">
                      ${selectedRun.estimated_cost_usd.toFixed(5)} estimated cost
                    </div>
                  </div>
                </div>

                {/* 6-step timeline strip */}
                <div className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  {selectedRun.steps.map((step, i) => (
                    <div
                      key={`${step.name}-${i}`}
                      className="rounded-md border border-[#e2e5ec] bg-[#ffffff] p-3"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span
                            className={`h-2 w-2 shrink-0 rounded-full ${stepIndicatorColor(
                              step.status
                            )}`}
                          />
                          <span className="text-[13px] font-semibold text-[#111318]">
                            {step.name}
                          </span>
                        </div>
                        <span className="tabular-nums text-[13px] text-[#4b5263]">
                          {step.latency_ms} ms
                        </span>
                      </div>
                      <p className="mt-1.5 text-[13px] leading-snug text-[#4b5263]">
                        {step.summary}
                      </p>
                    </div>
                  ))}
                </div>
              </div>

              {actionNotice && (
                <div className="rounded-md border border-[#a7f3d0] bg-[#ecfdf5] px-4 py-3 text-[15px] font-medium text-[#047857]">
                  {actionNotice}
                </div>
              )}

              {/* Underline tab navigation */}
              <div className="flex gap-6 border-b border-[#e2e5ec]">
                {[
                  { id: "brief", label: "Brief and citations" },
                  { id: "slack", label: "Slack approval" },
                  { id: "crm", label: "CRM and scores" },
                ].map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setActiveTab(tab.id as "brief" | "slack" | "crm")}
                    className={`ui-transition border-b-2 pb-3 text-[15px] font-semibold ${
                      activeTab === tab.id
                        ? "border-[#1d4ed8] text-[#111318]"
                        : "border-transparent text-[#4b5263] hover:text-[#111318]"
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              {/* Tab 1: Brief and citations */}
              {activeTab === "brief" && (
                <div className="space-y-6">
                  {!selectedRun.verification ? (
                    <div className="rounded-md border border-[#e2e5ec] bg-[#ffffff] p-5 text-[15px] text-[#4b5263]">
                      Pipeline stopped at pre-research guardrails ({formatRouteLabel(selectedRun.route_decision)}). No AI brief or outbound email was generated.
                    </div>
                  ) : (
                    <>
                      <div className="rounded-md border border-[#e2e5ec] bg-[#ffffff] p-5">
                        <div className="flex items-baseline justify-between gap-4">
                          <h2 className="text-[18px] font-semibold text-[#111318]">
                            AE qualification brief
                          </h2>
                          <span className="tabular-nums text-[13px] font-semibold text-[#047857]">
                            Citation pass rate {(selectedRun.verification.citation_pass_rate * 100).toFixed(0)}%
                          </span>
                        </div>
                        <p className="mt-2.5 max-w-[65ch] text-[15px] leading-relaxed text-[#111318]">
                          {selectedRun.draft_company_summary}
                        </p>
                        <ul className="mt-3 max-w-[65ch] space-y-2 text-[15px] text-[#4b5263]">
                          {selectedRun.verification.final_brief_bullets.map((b, idx) => (
                            <li key={idx} className="flex gap-2.5">
                              <span className="text-[#1d4ed8]">•</span>
                              <span>{b}</span>
                            </li>
                          ))}
                        </ul>
                      </div>

                      <div className="rounded-md border border-[#e2e5ec] bg-[#ffffff] p-5">
                        <h2 className="text-[18px] font-semibold text-[#111318]">
                          Verified citations ({selectedRun.verification.verified_claims.length})
                        </h2>
                        {selectedRun.verification.verified_claims.length === 0 ? (
                          <p className="mt-2 text-[15px] text-[#4b5263]">
                            No external web claims attached.
                          </p>
                        ) : (
                          <div className="mt-3 divide-y divide-[#e2e5ec]">
                            {selectedRun.verification.verified_claims.map((c) => (
                              <div key={c.claim_id} className="py-4 first:pt-1 last:pb-1">
                                <div className="flex flex-wrap items-baseline justify-between gap-2">
                                  <span className="text-[15px] font-semibold text-[#111318]">
                                    {c.statement}
                                  </span>
                                  <span className="tabular-nums text-[13px] font-semibold text-[#047857]">
                                    Verbatim pass, Drex noul {c.layer2_entailment_score?.toFixed(2) ?? "1.00"}
                                  </span>
                                </div>
                                <blockquote className="mt-2 max-w-[65ch] border-l-2 border-[#1d4ed8] pl-3 text-[15px] text-[#4b5263]">
                                  &ldquo;{c.verbatim_snippet}&rdquo;
                                </blockquote>
                                <a
                                  href={c.source_url}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="mt-1.5 inline-block text-[13px] font-medium text-[#1d4ed8] hover:underline"
                                >
                                  {c.source_url}
                                </a>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>

                      {selectedRun.verification.stripped_claims.length > 0 && (
                        <div className="rounded-md border border-[#fecdd3] bg-[#fff1f2] p-5">
                          <h2 className="text-[18px] font-semibold text-[#be123c]">
                            Stripped unverified claims ({selectedRun.verification.stripped_claims.length})
                          </h2>
                          <div className="mt-3 space-y-3">
                            {selectedRun.verification.stripped_claims.map((c) => (
                              <div key={c.claim_id} className="border-t border-[#fecdd3] pt-3 first:border-t-0 first:pt-0">
                                <div className="text-[15px] font-semibold text-[#111318]">
                                  {c.statement}
                                </div>
                                <div className="mt-1 text-[13px] text-[#be123c]">
                                  {c.failure_reason}
                                </div>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}

              {/* Tab 2: Slack approval */}
              {activeTab === "slack" && (
                <div className="rounded-md border border-[#e2e5ec] bg-[#ffffff] p-5">
                  <div className="flex flex-wrap items-baseline justify-between gap-3 border-b border-[#e2e5ec] pb-3">
                    <h2 className="text-[18px] font-semibold text-[#111318]">
                      Slack interactive approval
                    </h2>
                    <span className="text-[13px] font-medium text-[#4b5263]">
                      Status: <strong className="text-[#111318]">{selectedRun.slack?.status || "pending"}</strong>
                    </span>
                  </div>

                  {selectedRun.verification ? (
                    <div className="mt-4 space-y-4">
                      <div>
                        <div className="text-[13px] font-medium text-[#4b5263]">
                          Subject
                        </div>
                        <div className="mt-0.5 text-[15px] font-semibold text-[#111318]">
                          {selectedRun.verification.final_email_subject}
                        </div>
                      </div>

                      <div className="rounded-md bg-[#f7f8fa] p-4">
                        <pre className="whitespace-pre-wrap font-sans text-[15px] leading-relaxed text-[#111318]">
                          {selectedRun.verification.final_email_body}
                        </pre>
                      </div>

                      <div className="flex flex-wrap items-center gap-3 pt-1">
                        <button
                          type="button"
                          disabled={actionBusy}
                          onClick={() => handleHitlAction("approve_and_send")}
                          className="ui-transition rounded-md bg-[#1d4ed8] px-4 py-2 text-[15px] font-semibold text-white hover:bg-[#1e40af] disabled:opacity-50"
                        >
                          Approve and send
                        </button>
                        <button
                          type="button"
                          disabled={actionBusy}
                          onClick={() => {
                            setEditSubject(
                              selectedRun.verification?.final_email_subject || ""
                            );
                            setEditBody(
                              selectedRun.verification?.final_email_body || ""
                            );
                            setEditOpen(true);
                          }}
                          className="ui-transition rounded-md border border-[#d4d8e2] bg-[#ffffff] px-4 py-2 text-[15px] font-medium text-[#111318] hover:bg-[#f0f2f5]"
                        >
                          Edit draft
                        </button>
                        <button
                          type="button"
                          disabled={actionBusy}
                          onClick={() => handleHitlAction("route_to_ae")}
                          className="ui-transition rounded-md border border-[#d4d8e2] bg-[#ffffff] px-4 py-2 text-[15px] font-medium text-[#111318] hover:bg-[#f0f2f5]"
                        >
                          Route to AE
                        </button>
                        <button
                          type="button"
                          disabled={actionBusy}
                          onClick={() => handleHitlAction("disqualify")}
                          className="ui-transition rounded-md border border-[#fecdd3] bg-[#fff1f2] px-4 py-2 text-[15px] font-medium text-[#be123c] hover:bg-[#ffe4e6]"
                        >
                          Disqualify
                        </button>
                      </div>
                    </div>
                  ) : (
                    <p className="mt-4 text-[15px] text-[#4b5263]">
                      No interactive email approval required for {formatRouteLabel(selectedRun.route_decision)}.
                    </p>
                  )}
                </div>
              )}

              {/* Tab 3: CRM and scores */}
              {activeTab === "crm" && (
                <div className="space-y-6">
                  <div className="rounded-md border border-[#e2e5ec] bg-[#ffffff] p-5">
                    <h2 className="text-[18px] font-semibold text-[#111318]">
                      CRM sync and owner routing
                    </h2>
                    {selectedRun.crm_sync ? (
                      <dl className="mt-3 grid grid-cols-1 gap-3 text-[15px] sm:grid-cols-2">
                        <div>
                          <dt className="text-[13px] text-[#4b5263]">Provider</dt>
                          <dd className="font-semibold text-[#111318]">{selectedRun.crm_sync.provider}</dd>
                        </div>
                        <div>
                          <dt className="text-[13px] text-[#4b5263]">Sync mode</dt>
                          <dd className="font-semibold text-[#111318]">{selectedRun.crm_sync.sync_mode}</dd>
                        </div>
                        <div>
                          <dt className="text-[13px] text-[#4b5263]">Assigned owner</dt>
                          <dd className="font-semibold text-[#111318]">
                            {selectedRun.crm_sync.assigned_owner_name || "Unassigned"}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-[13px] text-[#4b5263]">Owner email</dt>
                          <dd className="text-[#111318]">
                            {selectedRun.crm_sync.assigned_owner_email || "None"}
                          </dd>
                        </div>
                      </dl>
                    ) : (
                      <p className="mt-2 text-[15px] text-[#4b5263]">
                        No CRM sync executed for this run.
                      </p>
                    )}
                  </div>

                  {selectedRun.drex_scores && (
                    <div className="rounded-md border border-[#e2e5ec] bg-[#ffffff] p-5">
                      <h2 className="text-[18px] font-semibold text-[#111318]">
                        Drex System One probabilities
                      </h2>
                      <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
                        {[
                          { label: "Enterprise signals", value: selectedRun.drex_scores.has_enterprise_signals },
                          { label: "B2B developer / AI fit", value: selectedRun.drex_scores.is_b2b_dev_ai_icp },
                          { label: "Growth and hiring", value: selectedRun.drex_scores.active_growth_or_hiring },
                          { label: "Buying intent", value: selectedRun.drex_scores.high_buying_intent },
                        ].map((item) => (
                          <div key={item.label}>
                            <div className="flex justify-between text-[13px] font-medium">
                              <span className="text-[#4b5263]">{item.label}</span>
                              <span className="tabular-nums font-semibold text-[#111318]">
                                {item.value.toFixed(2)}
                              </span>
                            </div>
                            <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-[#e2e5ec]">
                              <div
                                className="h-full rounded-full bg-[#1d4ed8]"
                                style={{ width: `${Math.round(item.value * 100)}%` }}
                              />
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {selectedRun.research && (
                    <div className="rounded-md border border-[#e2e5ec] bg-[#ffffff] p-5">
                      <h2 className="text-[18px] font-semibold text-[#111318]">
                        Scraped pages ({selectedRun.research.pages.length})
                      </h2>
                      <div className="mt-3 divide-y divide-[#e2e5ec] text-[13px]">
                        {selectedRun.research.pages.map((p) => (
                          <div
                            key={p.url}
                            className="flex flex-wrap items-center justify-between gap-2 py-2.5"
                          >
                            <span className="truncate font-medium text-[#111318]">{p.url}</span>
                            <span className="tabular-nums text-[#4b5263]">
                              {p.provider_used}, {p.char_count} chars, {p.latency_ms} ms
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </section>
      </main>

      {/* Edit draft modal */}
      {editOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#111318]/40 p-4">
          <div className="w-full max-w-lg space-y-4 rounded-lg border border-[#e2e5ec] bg-[#ffffff] p-6 shadow-xl">
            <h2 className="text-[18px] font-semibold text-[#111318]">
              Edit outbound draft
            </h2>
            <div>
              <label className="mb-1 block text-[13px] font-medium text-[#4b5263]">
                Subject
              </label>
              <input
                value={editSubject}
                onChange={(e) => setEditSubject(e.target.value)}
                className="w-full rounded-md border border-[#d4d8e2] bg-[#ffffff] px-3 py-2 text-[15px] text-[#111318] focus:border-[#1d4ed8] focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-[13px] font-medium text-[#4b5263]">
                Body
              </label>
              <textarea
                rows={6}
                value={editBody}
                onChange={(e) => setEditBody(e.target.value)}
                className="w-full rounded-md border border-[#d4d8e2] bg-[#ffffff] px-3 py-2 text-[15px] text-[#111318] focus:border-[#1d4ed8] focus:outline-none"
              />
            </div>
            <div className="flex justify-end gap-3">
              <button
                type="button"
                onClick={() => setEditOpen(false)}
                className="rounded-md border border-[#d4d8e2] px-4 py-2 text-[15px] font-medium text-[#111318]"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={actionBusy}
                onClick={() => handleHitlAction("edit_draft", editSubject, editBody)}
                className="rounded-md bg-[#1d4ed8] px-4 py-2 text-[15px] font-semibold text-white"
              >
                Save draft
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
