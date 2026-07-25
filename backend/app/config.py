from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    app_env: str = Field(default="local", alias="APP_ENV")
    database_url: str = Field(
        default="postgresql+psycopg://cloudops:cloudops@localhost:5432/cloudops",
        alias="DATABASE_URL",
    )
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000",
        alias="CORS_ORIGINS",
    )
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_format: str = Field(default="json", alias="LOG_FORMAT")
    demo_mode: bool = Field(default=False, alias="DEMO_MODE")
    read_only_mode: bool = Field(default=False, alias="READ_ONLY_MODE")
    prometheus_url: str = Field(default="", alias="PROMETHEUS_URL")
    prometheus_timeout_seconds: float = Field(
        default=2.0,
        gt=0,
        le=30,
        alias="PROMETHEUS_TIMEOUT_SECONDS",
    )
    prometheus_namespace: str = Field(default="", alias="PROMETHEUS_NAMESPACE")
    prometheus_service: str = Field(default="backend", alias="PROMETHEUS_SERVICE")

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
