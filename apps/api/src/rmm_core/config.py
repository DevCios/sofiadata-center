from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_JWT_SECRET = "dev-only-change-me-in-production-must-be-at-least-64-characters-long-0000"  # noqa: S105 - development default, rejected in production
MIN_JWT_SECRET_LENGTH = 32


class Settings(BaseSettings):
    """Typed, brand-agnostic runtime configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    api_cors_origins: str = Field(
        default="http://localhost:3000,http://localhost:8080",
        alias="API_CORS_ORIGINS",
    )

    # Branding (decoupled from internal identifiers)
    brand_config_path: str = Field(
        default="config/branding/default.brand.json",
        alias="BRAND_CONFIG_PATH",
    )
    brand_product_name: str | None = Field(default=None, alias="BRAND_PRODUCT_NAME")
    brand_company_name: str | None = Field(default=None, alias="BRAND_COMPANY_NAME")

    # Database & Redis
    database_url: str = Field(
        default="postgresql+psycopg://rmm_app:dev@localhost:5432/rmm_platform",
        alias="DATABASE_URL",
    )
    database_migration_url: str | None = Field(default=None, alias="DATABASE_MIGRATION_URL")
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    celery_broker_url: str = Field(default="redis://localhost:6379/1", alias="CELERY_BROKER_URL")
    celery_result_backend: str = Field(
        default="redis://localhost:6379/2",
        alias="CELERY_RESULT_BACKEND",
    )

    # Security & Cryptography
    jwt_secret_key: str = Field(
        default=_DEV_JWT_SECRET,
        alias="JWT_SECRET_KEY",
    )
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    jwt_access_token_expire_minutes: int = Field(
        default=15,
        alias="JWT_ACCESS_TOKEN_EXPIRE_MINUTES",
    )
    refresh_token_expire_days: int = Field(default=7, alias="REFRESH_TOKEN_EXPIRE_DAYS")
    mfa_encryption_key: str = Field(
        default="",
        alias="MFA_ENCRYPTION_KEY",
    )
    job_signing_private_key: str = Field(default="", alias="JOB_SIGNING_PRIVATE_KEY")
    # Fernet key for SNMP credentials (ADR-0009); separate from the MFA key.
    network_credentials_key: str = Field(default="", alias="NETWORK_CREDENTIALS_KEY")
    cookie_secure: bool = Field(default=False, alias="COOKIE_SECURE")

    # Login brute-force protection
    max_failed_login_attempts: int = Field(default=5, alias="MAX_FAILED_LOGIN_ATTEMPTS")
    account_lockout_minutes: int = Field(default=15, alias="ACCOUNT_LOCKOUT_MINUTES")
    # Console/API requests per verified user and minute (ADR-0013); nginx only caps per IP.
    api_user_rate_limit_per_minute: int = Field(default=600, ge=1, alias="API_USER_RATE_LIMIT_PER_MINUTE")

    # Bootstrap seed (only used by seed CLI when DB has 0 users)
    bootstrap_admin_email: str = Field(default="admin@example.com", alias="BOOTSTRAP_ADMIN_EMAIL")
    bootstrap_admin_name: str = Field(default="Platform Superadmin", alias="BOOTSTRAP_ADMIN_NAME")
    bootstrap_admin_password: str = Field(default="", alias="BOOTSTRAP_ADMIN_PASSWORD")

    @model_validator(mode="after")
    def _require_production_secrets(self) -> Settings:
        """Refuse to start in production with development-grade secrets."""
        if self.app_env != "production":
            return self
        problems: list[str] = []
        if self.jwt_secret_key == _DEV_JWT_SECRET or len(self.jwt_secret_key) < MIN_JWT_SECRET_LENGTH:
            problems.append(f"JWT_SECRET_KEY debe ser propio y de al menos {MIN_JWT_SECRET_LENGTH} caracteres")
        try:
            Fernet(self.mfa_encryption_key.strip().encode())
        except ValueError:
            problems.append("MFA_ENCRYPTION_KEY debe ser una clave Fernet válida")
        try:
            Fernet(self.network_credentials_key.strip().encode())
        except ValueError:
            problems.append("NETWORK_CREDENTIALS_KEY debe ser una clave Fernet válida")
        if not self.cookie_secure:
            problems.append("COOKIE_SECURE debe ser true")
        if problems:
            raise ValueError("Configuración insegura para producción: " + "; ".join(problems))
        return self

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.api_cors_origins.split(",") if origin.strip()]

    def load_branding(self) -> dict[str, Any]:
        default_brand: dict[str, Any] = {
            "product_name": "Enterprise RMM",
            "console_title": "Enterprise RMM Console",
            "tagline": "Enterprise Remote Monitoring & Management",
            "company_name": "Enterprise RMM",
            "support_email": "support@example.local",
            "logo_mark": "RM",
            "theme": {
                "primary": "#0f172a",
                "accent": "#2563eb",
                "surface": "#f8fafc",
                "danger": "#dc2626",
                "success": "#16a34a",
                "warning": "#d97706",
            },
        }
        candidate = Path(self.brand_config_path)
        if not candidate.is_absolute():
            # Resolve relative to repo root if running from apps/api
            for base in (Path.cwd(), Path.cwd().parent.parent):
                resolved = base / candidate
                if resolved.exists():
                    candidate = resolved
                    break
        if candidate.exists():
            try:
                loaded = json.loads(candidate.read_text(encoding="utf-8"))
                default_brand.update(loaded)
            except (OSError, json.JSONDecodeError):
                pass
        if self.brand_product_name:
            default_brand["product_name"] = self.brand_product_name
            default_brand["console_title"] = f"{self.brand_product_name} Console"
        if self.brand_company_name:
            default_brand["company_name"] = self.brand_company_name
        return default_brand


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
