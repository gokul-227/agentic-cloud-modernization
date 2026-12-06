"""Typed application configuration. Every value comes from the environment (prefix ACF_)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_DEV_TOKEN_SECRET = "dev-only-not-a-secret-change-me-32bytes!"  # noqa: S105 - public dev default


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ACF_", env_file=(".env", "../../.env.dev"), extra="ignore")

    environment: Literal["development", "test", "staging", "production"] = "development"
    brand_name: str = "Agentic Cloud Factory"
    public_base_url: str = "http://localhost:3000"

    # The API connects with a role that is subject to row-level security.
    database_url: str  # from .env.dev locally (make dev-env), Infisical elsewhere
    # Owner role, used only by migrations.
    migration_database_url: str
    redis_url: str = "redis://127.0.0.1:56390/0"

    auth_mode: Literal["dev", "workos", "demo"] = "dev"
    dev_token_secret: SecretStr = SecretStr(_DEFAULT_DEV_TOKEN_SECRET)
    # Shared passcode for the public demo deployment (auth_mode=demo only).
    demo_passcode: SecretStr | None = None
    access_token_ttl_seconds: int = 3600
    workos_client_id: str | None = None
    workos_issuer: str = "https://api.workos.com"

    # Model gateway (D-6). Keys come from Infisical via the environment; none are required.
    groq_api_key: SecretStr | None = None
    groq_model: str = "openai/gpt-oss-120b"
    cloudflare_account_id: str | None = None
    cloudflare_ai_token: SecretStr | None = None
    cloudflare_model: str = "@cf/openai/gpt-oss-120b"
    ollama_url: str | None = None
    ollama_model: str = "qwen2.5-coder:7b"

    # Product review
    data_dir: str = "var/data"
    max_upload_bytes: int = 50_000_000
    osv_enabled: bool = True

    # GitHub App (registered once by the platform owner; see docs/integrations/github-app.md)
    public_api_url: str = "http://127.0.0.1:8000"
    github_app_id: str | None = None
    github_app_slug: str | None = None
    github_private_key: SecretStr | None = None
    github_webhook_secret: SecretStr | None = None
    github_api_url: str = "https://api.github.com"
    state_secret: SecretStr = SecretStr("dev-only-state-secret-change-me-32-bytes")

    # Slack app (registered once by the platform owner; see docs/integrations/slack.md)
    slack_client_id: str | None = None
    slack_client_secret: SecretStr | None = None
    slack_signing_secret: SecretStr | None = None
    slack_api_url: str = "https://slack.com/api"
    # Ticket trackers (OAuth apps registered once by the platform owner; see docs/integrations/tickets.md)
    jira_client_id: str | None = None
    jira_client_secret: SecretStr | None = None
    linear_client_id: str | None = None
    linear_client_secret: SecretStr | None = None
    # Fernet key (urlsafe base64, 32 bytes) used to encrypt OAuth tokens at rest.
    encryption_key: SecretStr | None = None

    # Cloud connectors (read-only). AWS: the platform's own IAM principal that customers' roles trust;
    # its credentials come from the standard AWS environment/instance profile, never from customers.
    aws_platform_principal_arn: str | None = None
    aws_template_url: str | None = None  # public (e.g. S3) copy of the role template for quick-create
    # Azure/GCP workload identity federation: the platform signs short-lived assertions with this key;
    # the issuer must serve /.well-known/openid-configuration and the JWKS publicly.
    cloud_oidc_issuer: str | None = None
    cloud_oidc_private_key: SecretStr | None = None
    cloud_oidc_key_id: str = "acf-cloud-1"

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    rate_limit_per_minute: int = 600
    log_level: str = "INFO"

    @model_validator(mode="after")
    def _safe_production(self) -> Settings:
        if self.auth_mode == "demo":
            passcode = self.demo_passcode.get_secret_value() if self.demo_passcode else ""
            if len(passcode) < 16:
                raise ValueError("ACF_DEMO_PASSCODE (>=16 chars) is required when auth_mode=demo")
            secret = self.dev_token_secret.get_secret_value()
            if secret == _DEFAULT_DEV_TOKEN_SECRET or len(secret) < 32:
                raise ValueError("ACF_DEV_TOKEN_SECRET must be a non-default value of >=32 chars when auth_mode=demo")
            return self
        if self.environment in ("staging", "production"):
            if self.auth_mode == "dev":
                raise ValueError("ACF_AUTH_MODE=dev is forbidden outside development/test")
            if not self.workos_client_id:
                raise ValueError("ACF_WORKOS_CLIENT_ID is required when auth_mode=workos")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
