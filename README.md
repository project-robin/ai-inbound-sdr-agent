# `ai-inbound-sdr-agent` — Autonomous Inbound Lead Qualifier & Slack Router

This application qualifies inbound demo leads in less than 12 seconds. It replaces manual web research, removes unverified AI claims with a 2-layer citation check, updates the CRM, and sends an approval card to Slack.

---

## Demo Video & Workspace UI

Click the poster image to watch the 24.5-second product demo ([assets/demo.mp4](assets/demo.mp4)):

[![Product Demo Poster](assets/demo-poster.jpg)](assets/demo.mp4)

### Live Trace Workspace

![Inbound SDR Trace Workspace](assets/ui-workspace.png)

---

## Comparison: `ai-inbound-sdr-agent` vs. Other Inbound SDR Tools

No single tool fits every team. This table shows where this project is stronger and where other tools are better.

| Area | **This Project (`ai-inbound-sdr-agent`)** | **Manual SDR Team** | **No-Code Flows (Zapier / Make / n8n)** | **Commercial AI SDR Platforms** | **Rule-Based Routers (Chili Piper / LeanData)** |
|---|---|---|---|---|---|
| **Speed-to-Lead** | **5.04s median** (9.67s live end-to-end) | 15 minutes to 4 hours | 20 to 60 seconds | 30 to 120 seconds | **< 2 seconds** (faster; no research) |
| **Hallucination Check** | **2-layer check:** exact URL + quote check, then entailment check | Human review | None (single prompt) | Minimal or vendor-hidden | N/A (no AI draft) |
| **Scoring Method** | **Calibrated probability classifier** (`0.00–1.00`) | Manual checklist | Uncalibrated text score | Black-box vendor score | Static form field rules |
| **Edge-Case Defenses** | **Built in:** blocks competitors (`$0` cost), routes customers to CSM, escalates `@gmail.com` CTOs | Manual CRM check | Needs many manual branches | Often emails competitors or active accounts | Basic domain match only |
| **Human Approval** | **1-click Slack Block Kit** + Web UI (`Approve and send`, `Edit`, `Route`, `Disqualify`) | Manual email | Basic Slack alert | Often auto-sends without review | Routes meeting only |
| **Cost per Lead** | **\$0.00042** (replay) / **\$0.00110** (live web) | \$15 to \$30 (labor) | \$0.02 to \$0.10 | \$500 to \$3,000+ / month | Fixed seat license |
| **Where Competitors Are Better** | Requires self-hosting and engineering setup; single-touch draft only | **Best for deep discovery** on stealth or complex enterprise deals | **Best for non-engineers** who edit flows in a visual UI | **Best for turnkey setup** and multi-step outbound sequences | **Best for instant calendar booking** and complex CRM territory rules |

---

## Authentic Benchmark Results

We test this system with a 30-lead labeled benchmark ([evals/golden_leads.json](evals/golden_leads.json)), a 5-lead live-web run, and a 10-case adversarial hallucination test.

| Benchmark | Leads | Routing Accuracy | Tier-1 Precision / Recall | Edge-Case Accuracy | Citation Pass Rate | p50 / p95 Latency | Avg Cost / Lead |
|---|---:|---:|---:|---:|---:|---:|---:|
| **30-Lead Replay Eval** ([report_replay.md](evals/report_replay.md)) | 30 | **96.7%** (29/30) | **90.9% / 100.0%** | **100.0%** (10/10) | **100.0%** (`37/37`) | **5.04s / 5.88s** | **\$0.00042** |
| **5-Lead Live Web Eval** ([report.md](evals/report.md)) | 5 | **100.0%** (5/5) | **100.0% / 100.0%** | **100.0%** | **83.3%** (`5` verified, `1` stripped) | **11.83s / 12.64s** | **\$0.00110** |
| **Adversarial Hallucination Test** (`pytest`) | 10 | — | — | — | **100% catch rate** (`5/5` lies removed) | **< 3s** | — |

### Honest Error Analysis (What Failed in the Benchmark)

- **1 of 30 leads routed incorrectly (`lead_18`):** A solo maker running a hobby blog (`indiepixelcraft.io`) asked for a free tier. The classifier marked it `disqualified_personal` instead of `nurture_smb`.
- **1 of 6 Mid-Market leads upgraded to Tier 1 (`lead_11`):** A developer tool (`supabase.com`) with SOC2 on its pricing page scored as `tier_1_enterprise` instead of `tier_2_midmarket` (this lowered Tier-1 precision from `100%` to `90.9%`, though the AE route was still correct).
- **1 of 6 live-web claims stripped:** During the 5-lead live web run, the drafter wrote 1 claim that failed the strict citation check. The verifier removed that claim automatically before Slack output.

---

## Known Limitations (Where This Project Lacks)

- **Strict anti-bot websites:** Sites behind heavy Web Application Firewalls can block all scrapers. The pipeline stops scraping at `8.0s` and falls back to a safe discovery email based only on the form message.
- **Single-touch approval only:** The agent prepares the first reply and routes the lead. It does not run multi-step email follow-up sequences or book calendar slots directly.
- **Self-hosted engineering setup:** Teams must run FastAPI, PostgreSQL, and Next.js (or Docker). Non-technical ops teams may prefer a no-code tool.
- **Benchmark size:** The 30-lead set covers all 7 edge-case buckets, but it is a synthetic benchmark. Production accuracy depends on tuning `config/icp_profile.yaml` for your real inbound traffic.

---

## How the System Works

```mermaid
flowchart TD
    A["Inbound Demo / Form Webhook<br/>POST /api/v1/webhooks/inbound"] --> B["Idempotency Check<br/>(60-Minute SHA-256 Window)"]
    B --> C{"Pre-AI Guardrails"}
    C -->|Competitor Domain| D["Block & Log<br/>Zero AI Cost"]
    C -->|Existing Customer L2A| E["Route to CSM<br/>Stop Sales Draft"]
    C -->|"@gmail.com / .edu"| F{"Calibrated Classifier<br/>High-Intent Override?"}
    F -->|"Score < 0.80"| G["Disqualify Personal"]
    F -->|"Score >= 0.80"| H["Flag Override & Continue"]
    C -->|Corporate Domain| I["Scraper Waterfall<br/>(8.0s Hard Timeout)"]
    H --> I
    I --> J["Calibrated Scoring Classifier<br/>ICP Tier & Intent Signals"]
    J --> K["Structured-Output Drafter<br/>Strict JSON Brief & Email"]
    K --> L["2-Layer Citation Verifier<br/>L1: Exact URL & Quote Check<br/>L2: Entailment Check (>= 0.80)"]
    L -->|Unverified Claim| M["Remove Claim & Use Safe Fallback"]
    L -->|Verified| N["CRM Match & AE Round-Robin<br/>(HubSpot / Salesforce / Sandbox)"]
    M --> N
    N --> O["Slack Block Kit Approval<br/>(Socket Mode / HTTP Webhook)"]
    O --> P{"Human Decision"}
    P -->|Approve and Send| Q["Send Email + Log CRM Note"]
    P -->|Edit Draft| R["Save Edit & Re-queue"]
    P -->|Route to AE / Disqualify| S["Update Status in Postgres"]
```

1. **Check for duplicates:** The API creates a 60-minute SHA-256 key so repeat webhooks do not create duplicate CRM records.
2. **Run pre-AI guardrails:** Competitor domains stop at `$0` AI cost. Existing customers route to their CSM. Personal emails (`@gmail.com`, `.edu`) stop unless the classifier detects high enterprise intent (such as a CTO requesting SOC2 or SSO).
3. **Scrape company pages (`< 8.0s`):** The scraper checks `/`, `/pricing`, `/careers`, and `/about` across a multi-provider waterfall.
4. **Score and draft:** The calibrated classifier outputs ICP tier and intent probabilities (`0.00–1.00`). The structured-output drafter writes a JSON brief and a concise email (< 105 words).
5. **Verify citations (2 layers):** Layer 1 checks that the source URL was scraped and the quote appears verbatim. Layer 2 checks that the quote strictly supports the claim (`>= 0.80`). Unverified claims are removed automatically.
6. **Sync CRM and request approval:** The system assigns an AE by round-robin, syncs to HubSpot or Salesforce, and sends an interactive Slack approval card.

---

## Quickstart

1. **Copy environment variables:**
   ```bash
   cp .env.example .env
   ```
   Set your scoring, LLM, and optional CRM/Slack/email keys in `.env`. Optional integrations fall back to local sandbox/dry-run modes when empty.

2. **Start PostgreSQL (loads schema and 3 analytics views from `sql/`):**
   ```bash
   docker compose up -d postgres
   ```

3. **Install dependencies and run all 13 tests:**
   ```bash
   uv sync
   uv run pytest -v
   ```

4. **Run the evaluation suite:**
   ```bash
   uv run python -m evals.run_evals --mode replay
   uv run python -m evals.run_evals --mode live --limit 5
   ```

5. **Start the API and Web UI:**
   ```bash
   # Terminal 1: FastAPI backend
   uv run uvicorn sdr_agent.api.main:app --host 127.0.0.1 --port 8000

   # Terminal 2: Next.js trace workspace
   cd frontend && npm install && npm run dev
   ```
   Open `http://localhost:3000`.

---

## Repository Structure

| Path | Purpose |
|---|---|
| `assets/` | Product demo video (`demo.mp4`), poster (`demo-poster.jpg`), and UI screenshot (`ui-workspace.png`) |
| `config/icp_profile.yaml` | Configurable ICP rules, competitor blocklist, seed customers, and AE roster |
| `src/sdr_agent/pipeline/` | Pre-AI guardrails (`guardrails.py`) and end-to-end orchestrator (`orchestrator.py`) |
| `src/sdr_agent/services/` | Scraper waterfall, calibrated classifier client, structured drafter, 2-layer citation verifier, CRM, Slack, and email |
| `frontend/` | Minimalist light Next.js App Router demo form and live trace workspace |
| `evals/` | 30-lead labeled benchmark (`golden_leads.json`), runner (`run_evals.py`), and saved reports |
| `sql/` | PostgreSQL schema (`001_schema.sql`) and funnel/hallucination/unit-economics views (`002_analytics_views.sql`) |
| `tests/` | 13 unit, adversarial hallucination, and end-to-end API tests |
| `docs/` | Sanitized sample pipeline trace (`sample_trace.json`) |
