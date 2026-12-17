from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "AmarPay"
    environment: str = "development"
    secret_key: str = "dev-only-change-me"
    database_url: str = (
        "mysql+pymysql://amarpay:change-me@127.0.0.1:3306/amarpay?charset=utf8mb4"
    )
    base_url: str = "http://127.0.0.1:8000"
    auto_approve: bool = True
    balance_verify: bool = False
    amount_tolerance_poisha: int = 500
    sms_max_age_minutes: int = 1440
    webhook_secret: str = ""
    webhook_base_url: str = ""
    webhook_max_attempts: int = 5
    webhook_timeout_seconds: int = 15
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str = "AmarPay <noreply@localhost>"
    admin_email: str | None = None
    rate_limit_requests_per_minute: int = 60
    rate_limit_window_seconds: int = 60
    idempotency_key_ttl_minutes: int = 60
    allowed_api_ips: str = ""
    min_amount_poisha: int = 100
    max_amount_poisha: int = 100000000
    max_request_body_bytes: int = 1048576
    login_max_attempts: int = 5
    login_lockout_minutes: int = 15
    webhook_secret_encryption_key: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
