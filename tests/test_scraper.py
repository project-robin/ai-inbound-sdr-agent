"""Tests for resilient ScraperWaterfall (Firecrawl -> Jina -> httpx/BS4 -> dead-site)."""

from __future__ import annotations

import httpx
import pytest
import respx

from sdr_agent.config import Settings
from sdr_agent.services.scraper import ScraperWaterfall


@pytest.mark.asyncio
async def test_scraper_waterfall_falls_back_to_jina_and_httpx():
    settings = Settings(firecrawl_api_key="fc-test-key", scraper_total_timeout_seconds=5.0)
    with respx.mock(assert_all_called=False) as router:
        # Firecrawl fails with 500
        router.post("https://api.firecrawl.dev/v1/scrape").mock(
            return_value=httpx.Response(500, json={"error": "rate limit"})
        )
        # Jina succeeds for homepage, fails for others -> httpx fallback for /pricing
        router.get("https://r.jina.ai/https://acme.dev").mock(
            return_value=httpx.Response(
                200,
                text="Acme Dev builds global edge infrastructure with SOC2 Type II compliance and enterprise SLAs.",
            )
        )
        router.get("https://r.jina.ai/https://acme.dev/pricing").mock(
            return_value=httpx.Response(503, text="unavailable")
        )
        router.get("https://acme.dev/pricing").mock(
            return_value=httpx.Response(
                200,
                text="<html><body><h1>Pricing</h1><p>Enterprise plan includes SAML SSO and 99.99% uptime SLA.</p></body></html>",
            )
        )
        router.get(url__regex=r".*").mock(return_value=httpx.Response(404, text="not found"))

        scraper = ScraperWaterfall(settings=settings)
        bundle = await scraper.research_domain("acme.dev")

    assert bundle.reachable is True
    providers = {p.path: p.provider_used for p in bundle.pages}
    assert providers["/"] == "jina_reader"
    assert providers["/pricing"] == "httpx_bs4"


@pytest.mark.asyncio
async def test_scraper_handles_unreachable_domain_gracefully():
    settings = Settings(firecrawl_api_key="", scraper_total_timeout_seconds=3.0)
    with respx.mock(assert_all_called=False) as router:
        router.get(url__regex=r".*").mock(side_effect=httpx.ConnectError("DNS failed"))
        scraper = ScraperWaterfall(settings=settings)
        bundle = await scraper.research_domain("nonexistent-domain-xyz.invalid")

    assert bundle.reachable is False
    assert bundle.combined_char_count == 0
    assert len(bundle.warnings) >= 1
