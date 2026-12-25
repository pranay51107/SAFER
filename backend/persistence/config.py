from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class PersistenceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    uri: str = Field(default="mongodb://localhost:27017/")
    database: str = Field(default="safer_db", min_length=1)
    tls: bool = False
    server_selection_timeout_ms: int = Field(default=1500, ge=50, le=30000)
    connect_timeout_ms: int = Field(default=1500, ge=50, le=30000)

    @classmethod
    def from_environment(cls) -> "PersistenceConfig":
        project_root = Path(__file__).resolve().parents[2]
        env_files = (
            Path.cwd() / ".env",
            project_root / ".env",
        )
        for env_file in dict.fromkeys(env_files):
            if not env_file.exists():
                continue
            for line in env_file.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                if key not in os.environ:
                    os.environ[key] = value.strip().strip("\"'")
        enabled = os.getenv(
            "SAFER_PERSISTENCE_ENABLED",
            "false",
        ).strip().lower() in {"1", "true", "yes", "on"}
        try:
            timeout = int(os.getenv("SAFER_MONGODB_TIMEOUT_MS", "1500"))
        except (TypeError, ValueError):
            timeout = 1500
        return cls(
            enabled=enabled,
            uri=os.getenv("MONGODB_URI", "mongodb://localhost:27017/"),
            database=os.getenv("MONGODB_DATABASE", "safer_db"),
            tls=os.getenv("SAFER_MONGODB_TLS", "false").strip().lower()
            in {"1", "true", "yes", "on"},
            server_selection_timeout_ms=timeout,
            connect_timeout_ms=timeout,
        )
