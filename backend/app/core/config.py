"""Application configuration.

All security-sensitive values must come from the environment. The application
refuses to start when SECRET_KEY is missing or too short, so a misconfigured
deployment fails loudly instead of silently running with a forgeable JWT key.
"""
from __future__ import annotations

import sys
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_SECRET_KEY_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # ---------- Application ----------
    PROJECT_NAME: str = "IT Asset Management"
    VERSION: str = "3.0.0"
    API_V1_STR: str = "/api/v1"
    APP_ENV: Literal["production", "development"] = "production"
    LOG_LEVEL: str = "INFO"
    LOG_JSON: bool = True
    TRUST_PROXY_HEADERS: bool = True

    # ---------- Database ----------
    POSTGRES_SERVER: str = "postgres"
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = ""
    POSTGRES_DB: str = "itasset"
    POSTGRES_PORT: int = 5432
    DATABASE_URL: str | None = None
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_TIMEOUT: int = 30
    DB_ECHO: bool = False

    # ---------- Redis ----------
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0
    REDIS_PASSWORD: str = ""
    REDIS_URL: str | None = None

    # ---------- JWT ----------
    SECRET_KEY: str = Field(default="", description="JWT signing key, >= 32 chars, required")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480  # 8 hours

    # ---------- Bootstrap ----------
    ADMIN_INIT_USERNAME: str = "admin"
    ADMIN_INIT_EMAIL: str = "admin@example.com"
    # Empty means: generate a random password on first boot and print it once.
    ADMIN_INIT_PASSWORD: str = ""
    SEED_DEMO_DATA: bool = False

    # ---------- Security ----------
    ALLOW_PUBLIC_REGISTRATION: bool = False
    LOGIN_MAX_FAILED_ATTEMPTS: int = 5
    LOGIN_LOCKOUT_MINUTES: int = 15
    RATE_LIMIT_LOGIN: str = "20/minute"
    RATE_LIMIT_SENSITIVE: str = "10/minute"
    RATE_LIMIT_ENABLED: bool = True

    # ---------- Uploads ----------
    STATIC_DIR: str = "/app/static"
    UPLOAD_MAX_BYTES: int = 5 * 1024 * 1024
    UPLOAD_ALLOWED_EXTENSIONS: list[str] = ["png", "jpg", "jpeg", "webp", "ico"]

    # ---------- CORS ----------
    BACKEND_CORS_ORIGINS: list[str] = []

    @field_validator("SECRET_KEY")
    @classmethod
    def _validate_secret_key(cls, v: str) -> str:
        if len(v) < MIN_SECRET_KEY_LENGTH:
            raise ValueError(
                "SECRET_KEY 未配置或长度不足 "
                f"{MIN_SECRET_KEY_LENGTH} 位。请在 .env 中设置随机密钥，例如："
                'python -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
        return v

    @field_validator("POSTGRES_PASSWORD")
    @classmethod
    def _validate_db_password(cls, v: str) -> str:
        if not v:
            raise ValueError("POSTGRES_PASSWORD 未配置，请在 .env 中设置数据库密码")
        return v

    @property
    def sqlalchemy_database_uri(self) -> str:
        if self.DATABASE_URL:
            return self.DATABASE_URL
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def redis_uri(self) -> str:
        if self.REDIS_URL:
            return self.REDIS_URL
        auth = f":{self.REDIS_PASSWORD}@" if self.REDIS_PASSWORD else ""
        return f"redis://{auth}{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    try:
        return Settings()
    except Exception as exc:  # pragma: no cover - startup guard
        print(f"FATAL: 配置校验失败，服务拒绝启动：{exc}", file=sys.stderr)
        raise


settings = get_settings()
