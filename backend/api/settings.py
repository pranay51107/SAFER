from __future__ import annotations

import os
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from backend.persistence.config import PersistenceConfig


class ApiSettings(BaseModel):
    environment: Literal["development", "test", "staging", "production"] = "development"
    native_jwt_secret: str = ""
    native_access_token_minutes: int = Field(default=30, ge=5, le=1440)
    admin_bootstrap_token: str = ""
    login_max_attempts: int = Field(default=5, ge=1, le=100)
    login_lockout_minutes: int = Field(default=15, ge=1, le=1440)
    reset_token_minutes: int = Field(default=30, ge=5, le=240)
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_tls: bool = True
    reset_email_delivery: bool = True
    reset_dev_tokens: bool = False
    mongo_enabled: bool = False
    mongo_uri: str = "mongodb://localhost:27017/"
    mongo_database: str = "safer_db"
    mongo_tls: bool = False
    mongo_server_selection_timeout_ms: int = Field(default=3000, ge=100, le=30000)
    mongo_connect_timeout_ms: int = Field(default=3000, ge=100, le=30000)
    mongo_max_pool_size: int = Field(default=30, ge=1, le=200)
    cors_origins: list[str] = Field(default_factory=list)
    log_level: str = "INFO"
    max_page_size: int = Field(default=100, ge=1, le=500)
    simulation_workers: int = Field(default=1, ge=1, le=4)
    simulation_queue_limit: int = Field(default=4, ge=1, le=100)


    @classmethod
    def from_environment(cls) -> "ApiSettings":
        persistence = PersistenceConfig.from_environment()
        cors = [
            origin.strip().rstrip("/")
            for origin in os.getenv("SAFER_CORS_ORIGINS", "").split(",")
            if origin.strip()
        ]
        environment = os.getenv(
            "SAFER_API_ENV",
            os.getenv("APP_ENV", "development"),
        ).lower()
        if not cors and environment in {"development", "test"}:
            cors = [
                "http://localhost:5173",
                "http://127.0.0.1:5173",
            ]
        def positive_int(name: str, default: int, minimum: int, maximum: int) -> int:
            try:
                value = int(os.getenv(name, str(default)))
                return min(max(value, minimum), maximum)
            except (TypeError, ValueError):
                return default

        return cls(
            environment=os.getenv(
                "SAFER_API_ENV",
                os.getenv("APP_ENV", "development"),
            ).lower(),
            native_jwt_secret=os.getenv("SAFER_JWT_SECRET", ""),
            native_access_token_minutes=positive_int(
                "SAFER_ACCESS_TOKEN_MINUTES", 30, 5, 1440
            ),
            admin_bootstrap_token=os.getenv("SAFER_ADMIN_BOOTSTRAP_TOKEN", ""),
            login_max_attempts=positive_int(
                "SAFER_LOGIN_MAX_ATTEMPTS", 5, 1, 100
            ),
            login_lockout_minutes=positive_int(
                "SAFER_LOGIN_LOCKOUT_MINUTES", 15, 1, 1440
            ),
            reset_token_minutes=positive_int(
                "SAFER_RESET_TOKEN_MINUTES", 30, 5, 240
            ),
            smtp_host=os.getenv("SAFER_SMTP_HOST", ""),
            smtp_port=positive_int("SAFER_SMTP_PORT", 587, 1, 65535),
            smtp_username=os.getenv("SAFER_SMTP_USERNAME", ""),
            smtp_password=os.getenv("SAFER_SMTP_PASSWORD", ""),
            smtp_from=os.getenv("SAFER_SMTP_FROM", ""),
            smtp_use_tls=os.getenv("SAFER_SMTP_USE_TLS", "true").strip().lower()
            in {"1", "true", "yes", "on"},
            reset_dev_tokens=os.getenv("SAFER_DEV_RESET_TOKENS", "false").strip().lower()
            in {"1", "true", "yes", "on"},
            mongo_enabled=os.getenv(
                "SAFER_API_MONGODB_ENABLED",
                "true" if persistence.enabled else "false",
            ).strip().lower() in {"1", "true", "yes", "on"},
            mongo_uri=os.getenv("MONGODB_URI", persistence.uri),
            mongo_database=os.getenv("MONGODB_DATABASE", persistence.database),
            mongo_tls=os.getenv("SAFER_MONGODB_TLS", "false").strip().lower()
            in {"1", "true", "yes", "on"},
            mongo_server_selection_timeout_ms=positive_int(
                "SAFER_MONGODB_SERVER_SELECTION_TIMEOUT_MS", 3000, 100, 30000
            ),
            mongo_connect_timeout_ms=positive_int(
                "SAFER_MONGODB_CONNECT_TIMEOUT_MS", 3000, 100, 30000
            ),
            mongo_max_pool_size=positive_int(
                "SAFER_MONGODB_MAX_POOL_SIZE", 30, 1, 200
            ),
            cors_origins=cors,
            log_level=os.getenv("SAFER_LOG_LEVEL", "INFO").upper(),
            max_page_size=int(os.getenv("SAFER_API_MAX_PAGE_SIZE", "100")),
            simulation_workers=int(os.getenv("SAFER_SIMULATION_WORKERS", "1")),
            simulation_queue_limit=int(os.getenv("SAFER_SIMULATION_QUEUE_LIMIT", "4")),
        )

    @model_validator(mode="after")
    def validate_production_configuration(self) -> "ApiSettings":
        if "*" in self.cors_origins:
            raise ValueError("Wildcard CORS is not permitted")
        if self.environment == "production":
            if not self.native_jwt_secret or len(self.native_jwt_secret) < 32:
                raise ValueError("SAFER_JWT_SECRET must contain at least 32 characters in production")
            if not self.mongo_enabled or not self.mongo_uri:
                raise ValueError("MongoDB must be configured in production")
            if not self.mongo_tls and not self.mongo_uri.startswith("mongodb+srv://"):
                raise ValueError("SAFER_MONGODB_TLS=true is required for non-SRV production URIs")
            if not self.cors_origins:
                raise ValueError("SAFER_CORS_ORIGINS must contain the deployed frontend origin")
        return self
