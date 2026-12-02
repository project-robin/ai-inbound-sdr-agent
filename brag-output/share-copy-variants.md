# Share Copy Variants — EdgeScale Inbound SDR (`ai-inbound-sdr-agent`)

## X / Twitter
15 minutes of manual SDR research -> **9.67 seconds, zero hallucinations.**

Built an autonomous inbound qualifier powered by:
- **Nace.AI Drex System One** (calibrated ICP scoring + entailment gate)
- **Gemini 3.5 Flash-Lite** (structured cited briefs)
- **HubSpot + Slack Block Kit HITL**

96.7% routing accuracy · 100% hallucination catch rate · $0.00042/lead.

## LinkedIn
Every inbound team wants sub-30-second speed-to-lead, but blind AI auto-responders hallucinate.

We built `ai-inbound-sdr-agent` with a 2-layer citation verifier (verbatim URL/snippet check + Nace.AI Drex System One entailment) so unverified claims are stripped before Slack ever sees them.

Measured on a 30-lead eval suite:
- 96.7% routing accuracy (100% edge-case defense for competitors, existing customers, and @gmail.com CTO overrides)
- 5.04s median speed-to-lead (9.67s live end-to-end)
- $0.00042 average AI cost per lead
