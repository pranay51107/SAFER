from __future__ import annotations

import logging
from typing import Any

from pymongo.errors import PyMongoError

from ..serializers import to_mongo

logger = logging.getLogger("safer.persistence")


class BaseRepository:
    def __init__(self, database: Any, collection_name: str) -> None:
        self.collection = database[collection_name]
        self.collection_name = collection_name

    def upsert(self, filter_fields: dict[str, Any], document: dict[str, Any]) -> bool:
        try:
            payload = to_mongo(document)
            self.collection.replace_one(
                filter_fields,
                payload,
                upsert=True,
            )
            return True
        except (PyMongoError, TypeError, ValueError) as exc:
            logger.warning("MongoDB write failed for %s: %s", self.collection_name, type(exc).__name__)
            return False

    def insert(self, document: dict[str, Any]) -> bool:
        try:
            self.collection.insert_one(to_mongo(document))
            return True
        except (PyMongoError, TypeError, ValueError) as exc:
            logger.warning("MongoDB write failed for %s: %s", self.collection_name, type(exc).__name__)
            return False

    def find(self, query: dict[str, Any], limit: int = 100) -> list[dict[str, Any]]:
        try:
            rows = list(
                self.collection.find(query, {"_id": 0})
                .sort("timestamp", -1)
                .limit(max(1, min(limit, 1000)))
            )
            return rows
        except (PyMongoError, TypeError, ValueError) as exc:
            logger.warning("MongoDB read failed for %s: %s", self.collection_name, type(exc).__name__)
            return []

    def update(self, query: dict[str, Any], update: dict[str, Any]) -> bool:
        try:
            self.collection.update_one(query, {"$set": to_mongo(update)})
            return True
        except (PyMongoError, TypeError, ValueError) as exc:
            logger.warning("MongoDB update failed for %s: %s", self.collection_name, type(exc).__name__)
            return False
