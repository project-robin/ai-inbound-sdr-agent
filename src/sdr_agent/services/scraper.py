"""Resilient multi-provider web scraper waterfall (Firecrawl -> Jina Reader -> httpx/BS4 -> Playwright)."""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any

import httpx
from bs4 import BeautifulSoup

from sdr_agent.config import Settings, get_settings
from sdr_agent.models import ScrapedPage, WebResearchBundle

TARGET_PATHS = ("", "/pricing", "/careers", "/about")
MAX_PAGE_CHARS = 10_000


def _clean_text(raw: str) -> str:
    text = re.sub(r"[ \t]+", " ", raw)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:MAX_PAGE_CHARS]


def _extract_html_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    return _clean_text(text)


class ScraperWaterfall:
    """Scrapes key company pages concurrently under a strict total latency budget."""

    def __init__(
        self,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._transport = transport

    async def _try_firecrawl(self, client: httpx.AsyncClient, url: str) -> tuple[str, int, str | None]:
        if not self.settings.firecrawl_api_key:
            return "", 0, "no_firecrawl_key"
        try:
            resp = await client.post(
                "https://api.firecrawl.dev/v1/scrape",
                headers={
                    "Authorization": f"Bearer {self.settings.firecrawl_api_key}",
                    "Content-Type": "application/json",
                },
                json={"url": url, "formats": ["markdown"], "onlyMainContent": True},
                timeout=6.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                md = (data.get("data") or {}).get("markdown") or ""
                cleaned = _clean_text(md)
                if len(cleaned) >= 60:
                    return cleaned, 200, None
                return "", 200, "firecrawl_empty"
            return "", resp.status_code, f"firecrawl_http_{resp.status_code}"
        except Exception as exc:
            return "", 0, f"firecrawl_err:{type(exc).__name__}"

    async def _try_jina(self, client: httpx.AsyncClient, url: str) -> tuple[str, int, str | None]:
        try:
            resp = await client.get(
                f"https://r.jina.ai/{url}",
                headers={"Accept": "text/plain", "User-Agent": "ai-inbound-sdr-agent/1.0"},
                timeout=5.0,
                follow_redirects=True,
            )
            if resp.status_code == 200:
                cleaned = _clean_text(resp.text)
                if len(cleaned) >= 80:
                    return cleaned, 200, None
                return "", 200, "jina_empty"
            return "", resp.status_code, f"jina_http_{resp.status_code}"
        except Exception as exc:
            return "", 0, f"jina_err:{type(exc).__name__}"

    async def _try_httpx_bs4(self, client: httpx.AsyncClient, url: str) -> tuple[str, int, str | None]:
        try:
            resp = await client.get(
                url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; EdgeScaleSDRBot/1.0)"},
                timeout=4.5,
                follow_redirects=True,
            )
            if resp.status_code == 200:
                cleaned = _extract_html_text(resp.text)
                if len(cleaned) >= 60:
                    return cleaned, 200, None
                return "", 200, "html_empty"
            return "", resp.status_code, f"http_{resp.status_code}"
        except Exception as exc:
            return "", 0, f"httpx_err:{type(exc).__name__}"

    async def _scrape_single_url(self, client: httpx.AsyncClient, domain: str, path: str) -> ScrapedPage:
        url = f"https://{domain}{path}"
        t0 = time.perf_counter()
        errors: list[str] = []

        if self.settings.firecrawl_api_key:
            text, status, err = await self._try_firecrawl(client, url)
            if text:
                return ScrapedPage(
                    url=url,
                    path=path or "/",
                    provider_used="firecrawl",
                    http_status=status,
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                    raw_text=text,
                    char_count=len(text),
                )
            if err:
                errors.append(err)

        text, status, err = await self._try_jina(client, url)
        if text:
            return ScrapedPage(
                url=url,
                path=path or "/",
                provider_used="jina_reader",
                http_status=status,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                raw_text=text,
                char_count=len(text),
            )
        if err:
            errors.append(err)

        text, status, err = await self._try_httpx_bs4(client, url)
        if text:
            return ScrapedPage(
                url=url,
                path=path or "/",
                provider_used="httpx_bs4",
                http_status=status,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                raw_text=text,
                char_count=len(text),
            )
        if err:
            errors.append(err)

        return ScrapedPage(
            url=url,
            path=path or "/",
            provider_used="none",
            http_status=status,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            raw_text="",
            char_count=0,
            error="; ".join(errors) or "unreachable",
        )

    async def research_domain(
        self,
        domain: str,
        *,
        replay_pages: list[dict[str, str]] | None = None,
    ) -> WebResearchBundle:
        """Scrape homepage, /pricing, /careers, /about concurrently or load replay snapshots."""
        t0 = time.perf_counter()
        clean_domain = domain.strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]

        if replay_pages is not None:
            pages: list[ScrapedPage] = []
            for item in replay_pages:
                raw_text = _clean_text(item.get("raw_text", ""))
                url = item.get("url") or f"https://{clean_domain}{item.get('path', '')}"
                pages.append(
                    ScrapedPage(
                        url=url,
                        path=item.get("path", "/"),
                        provider_used="replay_fixture",
                        http_status=200 if raw_text else 404,
                        latency_ms=1.0,
                        raw_text=raw_text,
                        char_count=len(raw_text),
                        error=None if raw_text else "empty_replay_page",
                    )
                )
            total_chars = sum(p.char_count for p in pages)
            return WebResearchBundle(
                domain=clean_domain,
                reachable=total_chars > 0,
                pages=pages,
                total_latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                combined_char_count=total_chars,
                warnings=[] if total_chars > 0 else ["Replay pages contained no readable text."],
            )

        pages = []
        warnings: list[str] = []
        async with httpx.AsyncClient(transport=self._transport) as client:
            tasks = [self._scrape_single_url(client, clean_domain, path) for path in TARGET_PATHS]
            try:
                results = await asyncio.wait_for(
                    asyncio.gather(*tasks, return_exceptions=True),
                    timeout=self.settings.scraper_total_timeout_seconds,
                )
                for res in results:
                    if isinstance(res, ScrapedPage):
                        pages.append(res)
                    else:
                        warnings.append(f"Scrape task exception: {type(res).__name__}")
            except asyncio.TimeoutError:
                warnings.append(
                    f"Scraper waterfall hit {self.settings.scraper_total_timeout_seconds}s timeout budget."
                )

        usable_pages = [p for p in pages if p.char_count > 0]
        total_chars = sum(p.char_count for p in usable_pages)
        if not usable_pages:
            warnings.append(f"No reachable content scraped for {clean_domain}.")

        return WebResearchBundle(
            domain=clean_domain,
            reachable=len(usable_pages) > 0,
            pages=pages,
            total_latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            combined_char_count=total_chars,
            warnings=warnings,
        )
