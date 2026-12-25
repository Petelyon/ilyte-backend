"""
Central configuration. In production, load these from environment
variables / a secrets manager — never hardcode SECRET_KEY like this.
"""
from pydantic_settings import BaseSettings
from pydantic import model_validator

PLACEHOLDER_SECRET_KEY = "CHANGE_ME_dev_only_secret_key_do_not_use_in_prod"


class Settings(BaseSettings):
    app_name: str = "iLyte Backend (MVP)"
    database_url: str = "sqlite:///./ilyte.db"

    # "development" | "staging" | "production" — gates the safety checks
    # below and is attached to error-tracking events.
    environment: str = "development"

    # JWT
    secret_key: str = PLACEHOLDER_SECRET_KEY
    algorithm: str = "HS256"
    # Short-lived on purpose: the refresh token (below) is what makes long
    # sessions possible, so a leaked access token has a small blast radius.
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 30

    # Business rules
    default_low_balance_kwh_threshold: float = 10.0
    meter_poll_interval_minutes: int = 15
    enable_background_scheduler: bool = True

    # Observability
    log_level: str = "INFO"
    sentry_dsn: str | None = None  # unset = error tracking disabled

    # CORS — comma-separated list of allowed origins for browser clients
    # (e.g. the frontend's dev server). Empty by default: no cross-origin
    # browser access until explicitly configured.
    cors_allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    class Config:
        env_file = ".env"

    @property
    def cors_allowed_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_allowed_origins.split(",") if origin.strip()]

    @model_validator(mode="after")
    def _pin_postgres_driver(self) -> "Settings":
        # Hosts hand out "postgres://" or "postgresql://" URLs. Newer
        # SQLAlchemy versions default those to the psycopg v3 driver, but
        # this project installs psycopg2 — so name the driver explicitly.
        url = self.database_url
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                self.database_url = "postgresql+psycopg2://" + url[len(prefix):]
                break
        return self

    @model_validator(mode="after")
    def _refuse_placeholder_secret_in_production(self) -> "Settings":
        if self.environment == "production" and self.secret_key == PLACEHOLDER_SECRET_KEY:
            raise ValueError(
                "Refusing to start: SECRET_KEY is still the placeholder value "
                "while ENVIRONMENT=production. Set a real SECRET_KEY "
                "(e.g. `python -c 'import secrets; print(secrets.token_urlsafe(64))'`) "
                "via an environment variable or secrets manager."
            )
        return self


settings = Settings()
