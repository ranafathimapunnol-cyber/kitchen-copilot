from typing import Literal
from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr  # type: ignore
from pydantic_settings import BaseSettings, SettingsConfigDict  # type: ignore


class Settings(BaseSettings):
    APP_NAME: str = "Kitchen Copilot API"
    APP_VERSION: str = "0.1.0"
    AGENT_ENABLED: bool = False
    # System-generated operational tasks (M8): checked after stock and
    # purchase changes and every SYSTEM_TASK_INTERVAL_SECONDS in the
    # background (0 turns the background check off).
    SYSTEM_TASKS_ENABLED: bool = True
    SYSTEM_TASK_INTERVAL_SECONDS: int = 600

    # Private storage for supplier bill attachments (ADR-008). "local" keeps
    # files on disk, outside the repository, for development. The production
    # S3-compatible provider is not chosen yet (decision D9).
    ATTACHMENT_STORAGE_BACKEND: str = "local"
    ATTACHMENT_STORAGE_DIR: str = str(
        Path.home() / "kitchen-copilot-data" / "bill-attachments"
    )

    # The campuses' local time zone. Business dates ("today", "this
    # month", "a payment cannot be dated in the future") follow it, not the
    # server clock, which is UTC in the Docker image.
    APP_TIMEZONE: str = "Asia/Kolkata"

    # Gemini AI configuration
    GEMINI_API_KEY: str | None = None
    GEMINI_MODEL: str = "gemini-3.1-flash-lite"
    # Stage 12: the external model is used only when AGENT_ENABLED is true
    # and a key is configured; it only helps read the request (never sees
    # tool results). Approved procedure documents (Markdown) for retrieval.
    AGENT_LLM_TIMEOUT_SECONDS: float = 12.0
    AGENT_PROCEDURES_DIR: str | None = None
    AGENT_PROPOSAL_TTL_HOURS: int = 72

    DATABASE_URL: str
    SECRET_KEY: str

    # JWT expiration
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Authentication cookie settings
    ACCESS_COOKIE_NAME: str = "access_token"
    REFRESH_COOKIE_NAME: str = "refresh_token"
    CSRF_COOKIE_NAME: str = "csrf_token"
    CSRF_HEADER_NAME: str = "X-CSRF-Token"

    # Stage 11: platform (SUPER_ADMIN) sessions use their own cookie and
    # signing key, last PLATFORM_SESSION_MINUTES and are not refreshed
    # (sign in again after they expire). Interim, not a client decision.
    PLATFORM_ACCESS_COOKIE_NAME: str = "platform_access_token"
    PLATFORM_SESSION_MINUTES: int = 30

    # Phase 3 (campus ERP headcount feed): the credential is read from the
    # environment only and is never stored in the database or shown.
    ERP_HEADCOUNT_API_TOKEN: str | None = None

    # Local development: False
    # Production with HTTPS: True
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: str = "lax"
    COOKIE_DOMAIN: str | None = None

    # Password setup and reset links.
    # FRONTEND_BASE_URL is the web app's public address, used to build the
    # links in account emails. It must be https:// except for localhost.
    # Password emails are not sent until it is set.
    FRONTEND_BASE_URL: str | None = None
    PASSWORD_RESET_TOKEN_EXPIRE_MINUTES: int = 30
    PASSWORD_SETUP_TOKEN_EXPIRE_HOURS: int = 72
    # Organisation Admin invitations (7 Dec 2026): "link" returns the
    # single-use setup link to the inviting Platform Super Admin to copy and
    # hand over (no email is sent; the development default); "email" sends
    # it with the account emails instead.
    ORG_ADMIN_INVITE_DELIVERY: Literal["link", "email"] = "link"

    # Rate limits for password endpoints, per rolling window.
    PASSWORD_RATE_LIMIT_WINDOW_SECONDS: int = 900
    PASSWORD_RESET_REQUESTS_PER_EMAIL: int = 3
    PASSWORD_RESET_REQUESTS_PER_IP: int = 10
    PASSWORD_TOKEN_ATTEMPTS_PER_IP: int = 20

    # Outgoing email (SMTP). Email is disabled until SMTP_HOST and
    # EMAIL_FROM are set. The names SMTP_FROM_EMAIL, SMTP_FROM_NAME and
    # SMTP_USE_TLS (STARTTLS) are accepted as well (automation engine, Dec
    # 2026). Gmail: smtp.gmail.com, port 587, STARTTLS, an App Password.
    # Configured only through the environment: never from the web app, so
    # the API cannot be pointed at an arbitrary server.
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: SecretStr | None = None
    SMTP_STARTTLS: bool = Field(default=True, validation_alias=AliasChoices("SMTP_STARTTLS", "SMTP_USE_TLS"))
    SMTP_SSL: bool = False
    SMTP_TIMEOUT_SECONDS: float = 10.0
    EMAIL_FROM: str | None = Field(default=None, validation_alias=AliasChoices("EMAIL_FROM", "SMTP_FROM_EMAIL"))
    EMAIL_FROM_NAME: str = Field(default="Kitchen Copilot",
                                 validation_alias=AliasChoices("EMAIL_FROM_NAME", "SMTP_FROM_NAME"))

    # Alert and automation engine (Dec 2026, ADR-004). With a broker URL the
    # API only queues work: Celery workers send email and run actions, and
    # Celery Beat runs scheduled evaluation, retries and escalations (the
    # API's own background loop then stops, so nothing runs twice). Without
    # one, the same work runs in the API process as before.
    AUTOMATION_ENABLED: bool = True
    CELERY_BROKER_URL: str | None = None
    CELERY_RESULT_BACKEND: str | None = None
    # How often due rules, retries and escalations are looked for.
    AUTOMATION_TICK_SECONDS: int = 60
    EMAIL_MAX_ATTEMPTS: int = 5
    EMAIL_RETRY_BASE_SECONDS: int = 60
    ACTION_MAX_ATTEMPTS: int = 3
    # A send or action left "in progress" this long was interrupted (worker
    # restart). Emails are then failed, never re-sent blindly.
    AUTOMATION_STALE_SECONDS: int = 600

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
