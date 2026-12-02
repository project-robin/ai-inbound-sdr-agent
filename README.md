# `ai-inbound-sdr-agent` — Autonomous Inbound Lead Qualifier & Slack Router

This system qualifies inbound demo leads in less than 12 seconds. It replaces manual SDR web research, prevents AI hallucinations with a 2-layer citation check, updates HubSpot or Salesforce, and sends an approval card to Slack.

---

## Launch Video & Live Web App

Click the poster image to view the 24.5-second launch video ([brag-output/brag.mp4](brag-output/brag.mp4)):

[![Launch Video Poster](brag-output/brag.jpg)](brag-output/brag.mp4)

### Minimalist Trace Workspace (`frontend/`)

![EdgeScale Inbound SDR Live Workspace](docs/ui-desktop.png)

---

## Comparison: `ai-inbound-sdr-agent` vs. Other Inbound SDR Software

| Feature | **This Project (`ai-inbound-sdr-agent`)** | **Manual SDR Team** | **No-Code AI Flows (Zapier / Make / n8n)** | **AI SDR SaaS (11x / Artisan / LLM Wrappers)** | **Rule-Based Routers (Chili Piper / LeanData)** |
|---|---|---|---|---|---|
| **Speed-to-Lead** | **5.04s median** (9.67s live end-to-end) | 15 minutes to 4 hours | 20 to 60 seconds | 30 to 120 seconds | < 5 seconds (no research) |
| **Hallucination Control** | **2-layer check:** exact URL + verbatim text check, then Nace.AI Drex entailment check | Human judgment | None (single LLM prompt) | None or basic prompt rule | N/A (no AI draft) |
| **Lead Scoring Method** | **Nace.AI Drex System One** calibrated probabilities (`0.00–1.00`) | Manual checklist | Uncalibrated LLM text score | Black-box vendor score | Static form rules only |
| **Competitor & Customer Defense** | **Pre-LLM blocklist** (`$0` AI cost) and CRM customer check -> route to CSM | Manual CRM lookup | Often missed or needs many branches | Often emails competitors or active accounts | Basic domain match only |
| **`@gmail.com` High-Intent Override** | **Yes.** Skips students, but escalates CTOs who ask for SOC2 or SSO | Manual review | Usually blocks all free emails | Usually blocks or spams all | Blocks all free emails |
| **Dead / Timeout Website Handling** | **Graceful fallback** (`8.0s` hard limit; sends discovery-only draft) | Manual search | Flow fails or times out | Often invents company facts | N/A |
| **Human Approval (HITL)** | **1-click Slack Block Kit** + Next.js UI (`Approve and send`, `Edit draft`, `Route to AE`, `Disqualify`) | Manual email | Basic Slack text alert | Auto-sends without review | Routes meeting only |
| **Built-In Eval Suite** | **30-lead replay + live eval** and 10-case adversarial hallucination test | None | None | Vendor-hidden | None |
| **AI Cost per Lead** | **\$0.00042** (replay) / **\$0.00110** (live web) | \$15 to \$30 (human time) | \$0.02 to \$0.10 | \$500 to \$3,000+ / month | Fixed SaaS seat cost |
| **Code & Data Ownership** | **100% open Python + TypeScript + PostgreSQL** | N/A | Locked in SaaS canvas | Closed vendor black box | Closed vendor |

---

## Measured Evaluation Results

All tests ran against live **Nace.AI Drex System One (`drex-max-v1.2`)** and **Google Gemini 3.5 Flash-Lite (`gemini-3.5-flash-lite`)**.

| Benchmark | Leads | Routing Accuracy | Tier-1 Precision / Recall | Edge-Case Accuracy | Citation Pass Rate | p50 / p95 Latency | Avg Cost / Lead |
|---|---:|---:|---:|---:|---:|---:|---:|
| **30-Lead Replay Eval** (`evals/report_replay.md`) | 30 | **96.7%** | **90.9% / 100.0%** | **100.0%** | **100.0%** (`37/37`) | **5.04s / 5.88s** | **\$0.00042** |
| **5-Lead Live Web Eval** (`evals/report.md`) | 5 | **100.0%** | **100.0% / 100.0%** | **100.0%** | **83.3%** (`5` verified, `1` stripped) | **11.83s / 12.64s** | **\$0.00110** |
| **Adversarial Hallucination Suite** (`pytest`) | 10 | — | — | — | **100% catch rate** (`5/5` lies removed) | **< 3s** | — |

---

## How the System Works

```mermaid
flowchart TD
    A["Inbound Demo / HubSpot Form Webhook<br/>POST /api/v1/webhooks/inbound"] --> B["Idempotency Check<br/>(60m SHA-256 Window)"]
    B --> C{"Edge-Case Guardrails<br/>Pre-LLM"}
    C -->|Competitor Domain| D["Block & Log<br/>No LLM Spend"]
    C -->|Existing Customer L2A| E["Route to CSM<br/>Suppress Sales Draft"]
    C -->|"@gmail.com / .edu"| F{"Nace.AI Drex System-1<br/>High-Intent Override?"}
    F -->|"noul < 0.80"| G["Disqualify Personal"]
    F -->|"noul >= 0.80"| H["Flag Override & Continue"]
    C -->|Valid Corporate Domain| I["Resilient Scraper Waterfall<br/>(<8s Timeout Budget)<br/>Firecrawl -> Jina -> httpx/BS4"]
    H --> I
    I --> J["Nace.AI Drex System-1<br/>Calibrated ICP Tiering & Signals"]
    J --> K["Gemini 3.5 Flash-Lite<br/>Strict Pydantic Cited Draft"]
    K --> L["2-Layer Citation Verifier<br/>L1: Verbatim Substring + URL<br/>L2: Drex Entailment (noul >= 0.80)"]
    L -->|Unverified Claims| M["Strip Claim & Trigger Safe Fallback"]
    L -->|Verified| N["CRM L2A & AE Round-Robin<br/>(HubSpot / Salesforce / Sandbox)"]
    M --> N
    N --> O["Slack Block Kit HITL<br/>(Socket Mode + HTTP Webhook)"]
    O --> P{"Human-in-the-Loop Action"}
    P -->|Approve & Send| Q["Resend Email API<br/>(EMAIL_SANDBOX_OVERRIDE) + CRM Note"]
    P -->|Edit Draft| R["Update Draft & Re-queue"]
    P -->|Route to AE / Disqualify| S["Update Status in Postgres"]
```

### Step-by-Step Flow

1. **Check for Duplicates:** The API builds a 60-minute SHA-256 key so repeat webhooks never create duplicate CRM records.
2. **Run Pre-LLM Guardrails:**
   - **Competitors** (`netlify.com`, `render.com`, `fly.io`, etc.) stop immediately at `$0` AI cost.
   - **Existing Customers** match in the CRM (`linear.app`, `figma.com`, `notion.so`, or live HubSpot/SFDC) and route to the CSM.
   - **`@gmail.com` / `.edu` Leads** pass to Nace.AI Drex System One. Students stop; CTOs who ask for SOC2 or SSO continue with an override flag.
3. **Scrape Company Pages (`< 8.0s`):** The scraper calls Firecrawl, Jina Reader, and `httpx` + BeautifulSoup in fallback order across `/`, `/pricing`, `/careers`, and `/about`.
4. **Score and Draft:** Nace.AI Drex computes ICP tier and intent probabilities. Gemini 3.5 Flash-Lite generates a strict Pydantic JSON brief and a concise email (< 105 words).
5. **Verify Citations (2 Layers):**
   - **Layer 1 (Python):** Confirms the source URL is in the scraped set and the quote appears verbatim in the page text.
   - **Layer 2 (Drex System One):** Checks if the quote strictly supports the claim (`noul >= 0.80`). Unverified claims are removed automatically.
6. **Sync CRM & Request Approval:** The system assigns an AE via round-robin, syncs to HubSpot/Salesforce, and sends a Slack Block Kit card (`Approve and send`, `Edit draft`, `Route to AE`, `Disqualify`).

---

## Key Engineering Guardrails & Trade-Offs

| Production Risk | System Solution | Trade-Off |
|---|---|---|
| **Slow or blocked websites** | Hard `8.0s` async timeout across Firecrawl -> Jina -> `httpx`. | If a site blocks all scrapers, the draft uses only the form message (no invented facts). |
| **LLM hallucinations** | Strip any claim that fails Layer-1 verbatim check or Layer-2 Drex check. | If > 50% of claims fail, the system sends a safe, template-based discovery email. |
| **HubSpot token scopes** | Developer PAKs (`Ci...`) exchange for live read access; `403` writes fall back to `hubspot_read_live_write_dry_run`. | Swap in a Private App token (`pat-...`) to enable live CRM writes with zero code changes. |
| **Local Slack testing** | Socket Mode (`xapp-` + `xoxb-`) runs interactive buttons with no `ngrok` tunnel. | Production deploys can switch to the HMAC-SHA256 signed webhook at `/api/v1/webhooks/slack/interactions`. |
| **Accidental test emails** | `EMAIL_SANDBOX_OVERRIDE` redirects all outbound emails to your test inbox. | Leave `EMAIL_SANDBOX_OVERRIDE` empty only when ready for production sends. |

---

## Quickstart

1. **Copy environment variables:**
   ```bash
   cp .env.example .env
   ```
   Add `NACE_API_KEY` and `GEMINI_API_KEY` in `.env`. Optional integrations (`HUBSPOT_ACCESS_TOKEN`, `FIRECRAWL_API_KEY`, `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, `RESEND_API_KEY`) fall back cleanly to local sandbox/dry-run modes when empty.

2. **Start PostgreSQL (loads schema and 3 analytics views from `sql/`):**
   ```bash
   docker compose up -d postgres
   ```

3. **Install dependencies and run all 13 tests:**
   ```bash
   uv sync
   uv run pytest -v
   ```

4. **Run the 30-lead evaluation suite:**
   ```bash
   uv run python -m evals.run_evals --mode replay
   uv run python -m evals.run_evals --mode live --limit 5
   ```

5. **Start the backend and Next.js UI:**
   ```bash
   # Terminal 1: FastAPI
   uv run uvicorn sdr_agent.api.main:app --host 127.0.0.1 --port 8000

   # Terminal 2: Next.js Trace UI
   cd frontend && npm install && npm run dev
   ```
   Open `http://localhost:3000`.

---

## Repository Map

| Path | Purpose |
|---|---|
| `src/sdr_agent/pipeline/guardrails.py` | Competitor, customer, spam, and `@gmail.com` override rules |
| `src/sdr_agent/pipeline/orchestrator.py` | End-to-end `< 12s` qualification pipeline |
| `src/sdr_agent/services/drex_client.py` | Nace.AI Drex System One client & calibrated scoring questions |
| `src/sdr_agent/services/gemini_drafter.py` | Gemini 3.5 Flash-Lite structured Pydantic drafter |
| `src/sdr_agent/services/citation_verifier.py` | 2-layer verbatim + Drex entailment verifier |
| `src/sdr_agent/services/scraper.py` | Firecrawl -> Jina -> `httpx`/BS4 waterfall |
| `src/sdr_agent/services/crm_adapter.py` | HubSpot (PAK + Private App), Salesforce, and local sandbox adapters |
| `src/sdr_agent/services/slack_service.py` | Slack Block Kit builder, HMAC check, and HITL action handler |
| `frontend/app/page.tsx` | Minimalist light Next.js Demo Form & Live Trace UI |
| `evals/golden_leads.json` & `evals/run_evals.py` | 30-lead dual-mode evaluation harness |
| `sql/001_schema.sql` & `sql/002_analytics_views.sql` | PostgreSQL tables and funnel/hallucination/unit-economics views |
| `tests/` | 13 unit, adversarial hallucination, and E2E tests |
