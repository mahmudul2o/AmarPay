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
    sms_max_age_minutes: int = 1440


@lru_cache
def get_settings() -> Settings:
    return Settings()
