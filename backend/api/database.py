from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import unquote, urlsplit

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError
from pymongo.uri_parser import parse_uri

from backend.api.models import ApiPrincipal
from backend.api.settings import ApiSettings

logger = logging.getLogger("safer.api.database")
MONGODB_URI_PATTERN = re.compile(r"mongodb(?:\+srv)?://[^\s\"'<>]+", re.IGNORECASE)
CREDENTIAL_VALUE_PATTERN = re.compile(
    r"(?i)\b(password|passwd|pwd|token|secret|username|user)\s*([=:])\s*"
    r"(\"[^\"]*\"|'[^']*'|[^,\s;}\]]+)"
)


def _safe_connection_error(exc: Exception, uri: str) -> str:
    message = MONGODB_URI_PATTERN.sub("mongodb://[REDACTED]", str(exc))
    try:
        parsed_uri = urlsplit(uri)
        credentials = [parsed_uri.username, parsed_uri.password]
    except ValueError:
        credentials = []
    for credential in credentials:
        if credential:
            for candidate in {credential, unquote(credential)}:
                message = message.replace(candidate, "[REDACTED]")
    message = CREDENTIAL_VALUE_PATTERN.sub(r"\1\2[REDACTED]", message)
    return message[:500] or "No diagnostic message available"


class ApiDatabase:
    """Mongo access limited to SAFER API-owned records and explicitly scoped reads."""

    def __init__(self, settings: ApiSettings) -> None:
        self.settings = settings
        self.client: MongoClient | None = None
        self.database: Any | None = None
        self.status = "disabled" if not settings.mongo_enabled else "not_connected"

    @property
    def available(self) -> bool:
        return self.database is not None and self.status == "connected"

    def connect(self) -> bool:
        if not self.settings.mongo_enabled:
            self.status = "disabled"
            return False
        try:
            parsed_uri = parse_uri(self.settings.mongo_uri, warn=False)
            tls = (
                self.settings.mongo_tls
                or self.settings.mongo_uri.startswith("mongodb+srv://")
                or self.settings.environment == "production"
            )
            client_options: dict[str, Any] = {}
            if (
                self.settings.mongo_uri.startswith("mongodb+srv://")
                and parsed_uri.get("username")
                and "authSource" not in parsed_uri.get("options", {})
            ):
                client_options["authSource"] = "admin"
            self.client = MongoClient(
                self.settings.mongo_uri,
                appname="SAFER-API",
                tls=tls,
                connectTimeoutMS=self.settings.mongo_connect_timeout_ms,
                serverSelectionTimeoutMS=self.settings.mongo_server_selection_timeout_ms,
                maxPoolSize=self.settings.mongo_max_pool_size,
                minPoolSize=0,
                retryWrites=True,
                **client_options,
            )
            self.client.admin.command("ping")
            self.database = self.client[self.settings.mongo_database]
            self._ensure_api_indexes()
            self.status = "connected"
            return True
        except (PyMongoError, TypeError, ValueError) as exc:
            self.status = "unavailable"
            logger.error(
                "API database connection failed error_class=%s message=%s",
                type(exc).__name__,
                _safe_connection_error(exc, self.settings.mongo_uri),
            )
            self.close()
            return False

    def _ensure_api_indexes(self) -> None:
        if self.database is None:
            return
        self.database["safer_api_users"].create_index(
            [("auth0_sub", ASCENDING)], unique=True, sparse=True, name="safer_user_subject"
        )
        self.database["safer_api_users"].create_index(
            [("native_subject", ASCENDING)], unique=True, sparse=True, name="safer_native_subject"
        )
        self.database["safer_api_users"].create_index(
            [("email_normalized", ASCENDING)], unique=True, name="safer_user_email"
        )
        self.database["safer_api_runs"].create_index(
            [("run_id", ASCENDING)], unique=True, name="safer_api_run_id"
        )
        self.database["safer_api_runs"].create_index(
            [("owner_id", ASCENDING), ("organization_id", ASCENDING), ("created_at", DESCENDING)],
            name="safer_owner_run_history",
        )
        self.database["safer_api_runs"].create_index(
            [("owner_id", ASCENDING), ("idempotency_key", ASCENDING)],
            unique=True,
            partialFilterExpression={"idempotency_key": {"$type": "string"}},
            name="safer_owner_idempotency",
        )
        self.database["safer_api_audit"].create_index(
            [("organization_id", ASCENDING), ("created_at", DESCENDING)],
            name="safer_audit_org_date",
        )

    def close(self) -> None:
        if self.client is not None:
            self.client.close()
        self.client = None
        self.database = None
        if self.status == "connected":
            self.status = "closed"

    def require_database(self) -> Any:
        if not self.available:
            raise RuntimeError("Database is unavailable")
        return self.database

    def authenticate_account(
        self,
        *,
        subject: str,
        email: str | None,
        email_verified: bool,
    ) -> dict[str, Any] | None:
        database = self.require_database()
        users = database["safer_api_users"]
        account = users.find_one({"auth0_sub": subject})
        if account is None and email and email_verified:
            # An invitation can be claimed only by the matching verified IdP email.
            users.update_one(
                {
                    "email_normalized": email.lower(),
                    "status": "invited",
                    "auth0_sub": {"$exists": False},
                },
                {"$set": {"auth0_sub": subject, "updated_at": datetime.now(timezone.utc)}},
            )
            account = users.find_one({"auth0_sub": subject})
        if account is None or account.get("status") != "active":
            return None
        return account

    def authenticate_native_subject(self, *, subject: str) -> dict[str, Any] | None:
        database = self.require_database()
        users = database["safer_api_users"]
        account = users.find_one(
            {
                "$or": [
                    {"native_subject": subject},
                    {"auth0_sub": subject},
                    {"user_id": subject},
                ]
            }
        )
        if account is None or account.get("status") != "active":
            return None
        return account

    def find_native_account_by_email(self, email: str) -> dict[str, Any] | None:
        return self.require_database()["safer_api_users"].find_one(
            {"email_normalized": email.strip().lower()}
        )

    def has_active_administrator(self) -> bool:
        return self.require_database()["safer_api_users"].find_one(
            {"role": "ADMINISTRATOR", "status": "active"},
            {"_id": 0, "user_id": 1},
        ) is not None

    def create_native_account(self, document: dict[str, Any]) -> dict[str, Any]:
        users = self.require_database()["safer_api_users"]
        try:
            users.insert_one(document)
            return {key: value for key, value in document.items() if key != "_id"}
        except DuplicateKeyError:
            existing = users.find_one(
                {"email_normalized": document["email_normalized"]},
                {"_id": 0},
            )
            if existing is not None:
                raise
            raise

    def find_invitation_by_token_hash(self, token_hash: str) -> dict[str, Any] | None:
        return self.require_database()["safer_api_users"].find_one(
            {
                "native_invitation_token_hash": token_hash,
                "status": {"$in": ["invited", "inviting"]},
            },
            {"_id": 0},
        )

    def activate_native_account(
        self,
        *,
        user_id: str,
        password_hash: str,
    ) -> bool:
        result = self.require_database()["safer_api_users"].update_one(
            {
                "user_id": user_id,
                "status": {"$in": ["invited", "inviting"]},
            },
            {
                "$set": {
                    "password_hash": password_hash,
                    "status": "active",
                    "updated_at": datetime.now(timezone.utc),
                },
                "$unset": {
                    "native_invitation_token_hash": "",
                },
            },
        )
        return result.matched_count == 1

    def create_password_reset(
        self,
        *,
        email: str,
        token_hash: str,
        expires_at: datetime,
    ) -> dict[str, Any] | None:
        users = self.require_database()["safer_api_users"]
        account = users.find_one({"email_normalized": email.lower()})
        if account is None or account.get("status") != "active":
            return None
        now = datetime.now(timezone.utc)
        users.update_one(
            {"user_id": account["user_id"], "organization_id": account["organization_id"]},
            {
                "$set": {
                    "password_reset_token_hash": token_hash,
                    "password_reset_expires_at": expires_at,
                    "password_reset_created_at": now,
                    "updated_at": now,
                }
            },
        )
        return account

    def find_password_reset_account(
        self,
        token_hash: str,
        now: datetime,
    ) -> dict[str, Any] | None:
        return self.require_database()["safer_api_users"].find_one(
            {
                "password_reset_token_hash": token_hash,
                "password_reset_expires_at": {"$gt": now},
                "status": "active",
            },
            {"_id": 0},
        )

    def consume_password_reset(
        self,
        *,
        user_id: str,
        token_hash: str,
        password_hash: str,
        now: datetime,
    ) -> bool:
        result = self.require_database()["safer_api_users"].update_one(
            {
                "user_id": user_id,
                "password_reset_token_hash": token_hash,
                "password_reset_expires_at": {"$gt": now},
                "status": "active",
            },
            {
                "$set": {
                    "password_hash": password_hash,
                    "updated_at": now,
                },
                "$unset": {
                    "password_reset_token_hash": "",
                    "password_reset_expires_at": "",
                    "password_reset_created_at": "",
                },
            },
        )
        return result.matched_count == 1

    def get_owned_run(self, run_id: str, principal: ApiPrincipal) -> dict[str, Any] | None:
        return self.require_database()["safer_api_runs"].find_one(
            {
                "run_id": run_id,
                "owner_id": principal.subject,
                "organization_id": principal.organization_id,
            },
            {"_id": 0, "idempotency_key": 0},
        )

    def list_owned_runs(
        self,
        principal: ApiPrincipal,
        *,
        page: int,
        page_size: int,
        run_type: str | None = None,
        run_status: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        query: dict[str, Any] = {
            "owner_id": principal.subject,
            "organization_id": principal.organization_id,
        }
        if run_type:
            query["run_type"] = run_type
        if run_status:
            query["status"] = run_status
        collection = self.require_database()["safer_api_runs"]
        total = collection.count_documents(query)
        rows = list(
            collection.find(query, {"_id": 0, "result": 0, "idempotency_key": 0})
            .sort("created_at", DESCENDING)
            .skip((page - 1) * page_size)
            .limit(page_size)
        )
        return rows, total

    def list_run_result_items(
        self,
        result_key: str,
        principal: ApiPrincipal,
        *,
        page: int,
        page_size: int,
        item_filter: dict[str, Any] | None = None,
        run_type: str | None = None,
        search: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        if result_key not in {"agents", "evidence", "validations", "decisions", "network_events"}:
            raise ValueError("Unsupported run result")
        match = {
            "owner_id": principal.subject,
            "organization_id": principal.organization_id,
            "status": "completed",
        }
        if run_type:
            match["run_type"] = run_type
        unwind_path = f"$result.{result_key}"
        pipeline: list[dict[str, Any]] = [
            {"$match": match},
            {"$unwind": unwind_path},
        ]
        if item_filter:
            pipeline.append(
                {
                    "$match": {
                        f"result.{result_key}.{key}": value
                        for key, value in item_filter.items()
                    }
                }
            )
        if search and search.strip():
            if result_key != "evidence":
                raise ValueError("Text search is supported only for evidence records")
            pattern = re.escape(search.strip())
            pipeline.append(
                {
                    "$match": {
                        "$or": [
                            {f"result.{result_key}.{field}": {"$regex": pattern, "$options": "i"}}
                            for field in (
                                "id",
                                "reporting_agent_id",
                                "provenance_source",
                                "metadata.sensor_type",
                                "metadata.target_id",
                            )
                        ]
                    }
                }
            )
        base_pipeline = [*pipeline, {"$count": "total"}]
        count_rows = list(self.require_database()["safer_api_runs"].aggregate(base_pipeline))
        total = count_rows[0]["total"] if count_rows else 0
        pipeline.extend(
            [
                {
                    "$project": {
                        "_id": 0,
                        "run_id": 1,
                        "created_at": 1,
                        "completed_at": 1,
                        "item": f"$result.{result_key}",
                    }
                },
                {
                    "$sort": {
                        "completed_at": DESCENDING,
                        "created_at": DESCENDING,
                        "run_id": DESCENDING,
                    }
                },
                {"$skip": (page - 1) * page_size},
                {"$limit": page_size},
            ]
        )
        rows = list(self.require_database()["safer_api_runs"].aggregate(pipeline))
        return rows, total

    def find_run_result_item(
        self,
        result_key: str,
        item_key: str,
        item_id: str,
        principal: ApiPrincipal,
        *,
        run_type: str | None = None,
    ) -> dict[str, Any] | None:
        if result_key not in {"agents", "evidence", "decisions"}:
            raise ValueError("Unsupported run result")
        match: dict[str, Any] = {
            "owner_id": principal.subject,
            "organization_id": principal.organization_id,
            "status": "completed",
        }
        if run_type:
            match["run_type"] = run_type
        pipeline = [
            {"$match": match},
            {"$unwind": f"$result.{result_key}"},
            {"$match": {f"result.{result_key}.{item_key}": item_id}},
            {
                "$project": {
                    "_id": 0,
                    "run_id": 1,
                    "created_at": 1,
                    "completed_at": 1,
                    "item": f"$result.{result_key}",
                }
            },
            {"$sort": {"created_at": DESCENDING}},
            {"$limit": 1},
        ]
        rows = list(self.require_database()["safer_api_runs"].aggregate(pipeline))
        return rows[0] if rows else None

    def list_trust_snapshots(
        self,
        principal: ApiPrincipal,
        *,
        page: int,
        page_size: int,
        agent_id: str | None = None,
        run_type: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        match = {
            "owner_id": principal.subject,
            "organization_id": principal.organization_id,
            "status": "completed",
        }
        if run_type:
            match["run_type"] = run_type
        pipeline: list[dict[str, Any]] = [
            {"$match": match},
            {"$project": {"run_id": 1, "completed_at": 1, "states": {"$objectToArray": "$result.trust_states"}}},
            {"$unwind": "$states"},
        ]
        if agent_id:
            pipeline.append({"$match": {"states.k": agent_id}})
        pipeline.append(
            {
                "$project": {
                    "_id": 0,
                    "run_id": 1,
                    "timestamp": "$completed_at",
                    "agent_id": "$states.k",
                    "trust": "$states.v.expected_trust",
                    "eligibility": "$states.v.eligibility",
                }
            }
        )
        counted = list(
            self.require_database()["safer_api_runs"].aggregate(
                [*pipeline, {"$count": "total"}]
            )
        )
        total = counted[0]["total"] if counted else 0
        pipeline.extend(
            [
                {"$sort": {"timestamp": DESCENDING, "run_id": DESCENDING}},
                {"$skip": (page - 1) * page_size},
                {"$limit": page_size},
            ]
        )
        rows = list(self.require_database()["safer_api_runs"].aggregate(pipeline))
        return rows, total

    def find_idempotent_run(self, owner_id: str, idempotency_key: str) -> dict[str, Any] | None:
        return self.require_database()["safer_api_runs"].find_one(
            {"owner_id": owner_id, "idempotency_key": idempotency_key},
            {"_id": 0},
        )

    def list_domain_records(
        self,
        collection_name: str,
        principal: ApiPrincipal,
        *,
        page: int,
        page_size: int,
        agent_id: str | None = None,
        run_type: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        allowed = {"agents", "evidence", "validations", "trust_history", "network_events", "decisions"}
        if collection_name not in allowed:
            raise ValueError("Unsupported data collection")
        database = self.require_database()
        run_query: dict[str, Any] = {
            "owner_id": principal.subject,
            "organization_id": principal.organization_id,
            "status": "completed",
        }
        if run_type:
            run_query["run_type"] = run_type
        run_ids = [
            row["run_id"]
            for row in database["safer_api_runs"].find(
                run_query,
                {"_id": 0, "run_id": 1},
            )
        ]
        if not run_ids:
            return [], 0
        query: dict[str, Any] = {"run_id": {"$in": run_ids}}
        if agent_id:
            query["agent_id"] = agent_id
        collection = database[collection_name]
        total = collection.count_documents(query)
        rows = list(
            collection.find(query, {"_id": 0})
            .sort("timestamp", DESCENDING)
            .skip((page - 1) * page_size)
            .limit(page_size)
        )
        return rows, total

    def insert_run(self, document: dict[str, Any]) -> dict[str, Any]:
        collection = self.require_database()["safer_api_runs"]
        try:
            collection.insert_one(document)
            return {key: value for key, value in document.items() if key != "_id"}
        except DuplicateKeyError:
            existing = collection.find_one(
                {
                    "owner_id": document["owner_id"],
                    "idempotency_key": document["idempotency_key"],
                },
                {"_id": 0, "result": 0, "idempotency_key": 0},
            )
            if existing is None:
                raise
            return existing

    def update_run(
        self,
        run_id: str,
        principal: ApiPrincipal,
        updates: dict[str, Any],
    ) -> bool:
        result = self.require_database()["safer_api_runs"].update_one(
            {
                "run_id": run_id,
                "owner_id": principal.subject,
                "organization_id": principal.organization_id,
            },
            {"$set": {**updates, "updated_at": datetime.now(timezone.utc)}},
        )
        return result.matched_count == 1

    def write_audit(
        self,
        *,
        organization_id: str,
        actor_id: str,
        action: str,
        target_id: str | None = None,
        outcome: str = "success",
    ) -> None:
        self.require_database()["safer_api_audit"].insert_one(
            {
                "audit_id": str(uuid.uuid4()),
                "organization_id": organization_id,
                "actor_id": actor_id,
                "action": action,
                "target_id": target_id,
                "outcome": outcome,
                "created_at": datetime.now(timezone.utc),
            }
        )
