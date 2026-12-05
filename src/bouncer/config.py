"""Typed application configuration and ICP profile loader."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ExistingCustomerSeed(BaseModel):
    domain: str
    account_name: str
    csm_name: str
    csm_email: str
    plan: str = "Enterprise"


class AERosterEntry(BaseModel):
    id: str
    name: str
    email: str
    territory: str = "NA"
    slack_handle: str = ""


class ICPProfile(BaseModel):
    product: dict[str, Any] = Field(default_factory=dict)
    icp: dict[str, Any] = Field(default_factory=dict)
    competitor_domains: list[str] = Field(default_factory=list)
    free_email_domains: list[str] = Field(default_factory=list)
    disposable_domains: list[str] = Field(default_factory=list)
    seed_existing_customers: list[ExistingCustomerSeed] = Field(default_factory=list)
    ae_roster: list[AERosterEntry] = Field(default_factory=list)
    banned_email_cliches: list[str] = Field(default_factory=list)


class Settings(BaseSettings):
    """Application settings loaded from .env and environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Nace.AI Drex System One
    nace_api_key: str = Field(default="", alias="NACE_API_KEY")
    nace_base_url: str = Field(default="https://console.nace.ai", alias="NACE_BASE_URL")
    drex_model_primary: str = Field(default="drex-max-v1.2", alias="DREX_MODEL_PRIMARY")
    drex_timeout_seconds: float = Field(default=20.0, alias="DREX_TIMEOUT_SECONDS")
    drex_entailment_threshold: float = Field(default=0.80, alias="DREX_ENTAILMENT_THRESHOLD")
    drex_personal_override_threshold: float = Field(
        default=0.80, alias="DREX_PERSONAL_OVERRIDE_THRESHOLD"
    )

    # Google Gemini
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-3.5-flash-lite", alias="GEMINI_MODEL")

    # Database (Postgres default, SQLite fallback supported seamlessly)
    database_url: str = Field(
        default="postgresql+asyncpg://sdr:sdr@localhost:5433/sdr_agent",
        alias="DATABASE_URL",
    )

    # Scraper Waterfall
    firecrawl_api_key: str = Field(default="", alias="FIRECRAWL_API_KEY")
    scraper_total_timeout_seconds: float = Field(
        default=8.0, alias="SCRAPER_TOTAL_TIMEOUT_SECONDS"
    )

    # CRM
    hubspot_access_token: str = Field(default="", alias="HUBSPOT_ACCESS_TOKEN")
    salesforce_instance_url: str = Field(default="", alias="SALESFORCE_INSTANCE_URL")
    salesforce_access_token: str = Field(default="", alias="SALESFORCE_ACCESS_TOKEN")

    # Slack
    slack_app_id: str = Field(default="", alias="SLACK_APP_ID")
    slack_signing_secret: str = Field(default="", alias="SLACK_SIGNING_SECRET")
    slack_bot_token: str = Field(default="", alias="SLACK_BOT_TOKEN")
    slack_app_token: str = Field(default="", alias="SLACK_APP_TOKEN")
    slack_channel_id: str = Field(default="", alias="SLACK_CHANNEL_ID")
    slack_csm_channel_id: str = Field(default="", alias="SLACK_CSM_CHANNEL_ID")

    # Email Delivery
    resend_api_key: str = Field(default="", alias="RESEND_API_KEY")
    email_from: str = Field(default="onboarding@resend.dev", alias="EMAIL_FROM")
    email_sandbox_override: str = Field(default="", alias="EMAIL_SANDBOX_OVERRIDE")

    # ICP Profile path
    icp_profile_path: Path = Field(
        default=Path("config/icp_profile.yaml"), alias="ICP_PROFILE_PATH"
    )

    @property
    def drex_systemone_url(self) -> str:
        """Return normalized Nace.AI System One endpoint URL."""
        base = self.nace_base_url.strip().rstrip("/")
        if base.endswith("/v1"):
            return f"{base}/systemone"
        if base.endswith("/v1/systemone"):
            return base
        return f"{base}/v1/systemone"

    @property
    def drex_models_url(self) -> str:
        """Return normalized Nace.AI models endpoint URL."""
        base = self.nace_base_url.strip().rstrip("/")
        if base.endswith("/v1"):
            return f"{base}/models"
        if base.endswith("/v1/systemone"):
            return base[: -len("/systemone")] + "/models"
        return f"{base}/v1/models"

    @property
    def effective_csm_channel_id(self) -> str:
        return self.slack_csm_channel_id or self.slack_channel_id

    @property
    def slack_socket_mode_ready(self) -> bool:
        return bool(
            self.slack_bot_token.startswith("xoxb-")
            and self.slack_app_token.startswith("xapp-")
            and self.slack_channel_id
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()


@lru_cache(maxsize=1)
def load_icp_profile(path: str | Path | None = None) -> ICPProfile:
    """Load ICP profile YAML from disk."""
    target = Path(path) if path else get_settings().icp_profile_path
    if not target.is_absolute():
        # Resolve relative to repo root if needed
        if not target.exists():
            repo_root = Path(__file__).resolve().parents[2]
            candidate = repo_root / target
            if candidate.exists():
                target = candidate
    if not target.exists():
        return ICPProfile()
    raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    return ICPProfile.model_validate(raw)
