"""Settings, read from environment variables or a .env file."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    # Required. The server does not start without a password of 12 characters or more.
    admin_password: str = Field(min_length=12)
    session_hours: int = 12
    cookie_secure: bool = False  # set to true when the site is served over HTTPS
    allowed_hosts: str = "localhost,127.0.0.1"

    database_path: str = "monitor.db"
    retention_days: int = Field(default=30, ge=1)
    max_monitors: int = 100
    max_parallel_checks: int = Field(default=10, ge=1)
    failures_before_alert: int = Field(default=2, ge=1)
    # Off by default so the monitor cannot be used to reach internal services.
    allow_private_targets: bool = False

    # Email alerts. Leave smtp_host empty to turn them off.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = True
    alert_from: str = ""
    alert_to: str = ""

    @property
    def host_list(self) -> list[str]:
        return [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]

    @property
    def alerts_enabled(self) -> bool:
        return bool(self.smtp_host and self.alert_from and self.alert_to)
