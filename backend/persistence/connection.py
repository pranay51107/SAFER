from __future__ import annotations

import logging
from typing import Any

from pymongo import MongoClient
from pymongo.errors import PyMongoError

from .config import PersistenceConfig

logger = logging.getLogger("safer.persistence")


class MongoConnection:
    def __init__(self, config: PersistenceConfig, client: Any | None = None) -> None:
        self.config = config
        self._client = client
        self._database = None
        self.available = False
        self.status = "disabled" if not config.enabled else "not_connected"

    def connect(self) -> bool:
        if not self.config.enabled:
            self.status = "disabled"
            return False
        try:
            if self._client is None:
                self._client = MongoClient(
                    self.config.uri,
                    tls=(
                        self.config.tls
                        or self.config.uri.startswith("mongodb+srv://")
                    ),
                    serverSelectionTimeoutMS=self.config.server_selection_timeout_ms,
                    connectTimeoutMS=self.config.connect_timeout_ms,
                )
            self._client.admin.command("ping")
            self._database = self._client[self.config.database]
            self.available = True
            self.status = "connected"
            return True
        except (PyMongoError, ValueError, TypeError) as exc:
            self.available = False
            self.status = "unavailable"
            logger.warning("MongoDB persistence unavailable: %s", type(exc).__name__)
            return False

    @property
    def database(self) -> Any | None:
        return self._database

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
