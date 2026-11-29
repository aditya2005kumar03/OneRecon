"""Application configuration.

All settings come from environment variables (prefix ``ONERECON_``) or a local
``.env`` file. Nothing secret is hard-coded: if no secret key is supplied a
random one is generated for the process and a warning is logged.
"""
from __future__ import annotations

import logging
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

log = logging.getLogger(__name__)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ONERECON_", env_file=".env", extra="ignore")

    secret_key: str = ""
    database_url: str = "sqlite:///./var/onerecon.db"
    # Direct / session-mode connection used for schema migrations (Supabase: session pooler, port 5432)
    migration_database_url: str = ""
    db_pool_mode: str = "auto"  # auto | null (external pooler e.g. Supabase :6543) | queue
    auto_migrate: bool = True
    money_decimals: int = 4  # amounts are reconciled exactly as integers of 10^-4 units
    # Object storage: "local" (disk only) or "supabase" (disk + private Supabase Storage bucket)
    storage_backend: str = "local"
    supabase_url: str = ""
    supabase_service_key: str = ""  # secret / service_role key, server-side only
    storage_bucket: str = "onerecon"
    data_dir: Path = Path("./var")
    # Built React app (npm run build in web/); served at / when present, classic UI at /classic
    web_dist: Path = Path(__file__).resolve().parent.parent / "web" / "dist"
    token_ttl_minutes: int = 480
    log_level: str = "INFO"

    bootstrap_approver: str = "approver1"
    bootstrap_approver_password: str = ""
    bootstrap_investigator: str = "investigator1"
    bootstrap_investigator_password: str = ""

    mask_sensitive: bool = True

    outbound_api_key: str = ""

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "onerecon@example.com"
    smtp_starttls: bool = True
    alert_recipients: str = ""

    jira_url: str = ""
    jira_user: str = ""
    jira_token: str = ""
    jira_project: str = ""
    servicenow_instance: str = ""
    servicenow_user: str = ""
    servicenow_password: str = ""

    llm_provider: str = ""
    llm_api_key: str = ""
    llm_model: str = "claude-sonnet-5-5"

    # Reconciliation defaults (overridable per workflow)
    default_amount_abs_tolerance: float = 0.01
    default_amount_pct_tolerance: float = 0.1  # percent, i.e. 0.1 %
    default_date_tolerance_days: int = 0
    mapping_common_threshold: float = 0.95
    mapping_potential_threshold: float = 0.75
    max_upload_mb: int = 200
    # public demo (app/demo.py): shared, guard-railed, reset nightly by POST /api/demo/reset
    demo_mode: bool = False
    demo_reset_secret: str = ""
    run_inline: bool = False  # run reconciliations inside the request (serverless hosts)

    # Derived paths
    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def datasets_dir(self) -> Path:
        return self.data_dir / "datasets"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"

    @property
    def outbound_dir(self) -> Path:
        return self.data_dir / "outbound"

    @property
    def outbox_dir(self) -> Path:
        return self.data_dir / "outbox"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    def ensure_dirs(self) -> None:
        for p in (self.data_dir, self.uploads_dir, self.datasets_dir, self.reports_dir,
                  self.outbound_dir, self.outbox_dir, self.logs_dir):
            p.mkdir(parents=True, exist_ok=True)

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_provider and self.llm_api_key)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if not s.secret_key:
        s.secret_key = secrets.token_urlsafe(48)
        log.warning("ONERECON_SECRET_KEY not set - using a random per-process key; tokens reset on restart.")
    s.ensure_dirs()
    return s
