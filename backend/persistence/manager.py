from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from pymongo.errors import PyMongoError

from .collections import COLLECTION_NAMES, INDEXES
from .config import PersistenceConfig
from .connection import MongoConnection
from .repositories.base import BaseRepository

logger = logging.getLogger("safer.persistence")


class PersistenceManager:
    def __init__(self, config: PersistenceConfig | None = None) -> None:
        self.config = config or PersistenceConfig.from_environment()
        self.connection = MongoConnection(self.config)
        self.repositories: dict[str, BaseRepository] = {}
        self.run_id: str | None = None
        self.status = self.connection.status
        self.last_error: str | None = None
        if self.config.enabled:
            self.connect()

    @staticmethod
    def new_run_id(prefix: str = "run") -> str:
        return f"{prefix}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:12]}"

    def connect(self) -> bool:
        if not self.connection.connect():
            self.status = self.connection.status
            return False
        database = self.connection.database
        if database is None:
            self.status = "unavailable"
            return False
        try:
            for name in COLLECTION_NAMES:
                if name not in database.list_collection_names():
                    database.create_collection(name)
            for collection_name, indexes in INDEXES.items():
                collection = database[collection_name]
                for keys, options in indexes:
                    collection.create_index(keys, **options)
            self.repositories = {
                name: BaseRepository(database, name)
                for name in COLLECTION_NAMES
            }
            self.status = "connected"
            return True
        except (PyMongoError, TypeError, ValueError) as exc:
            self.status = "unavailable"
            self.last_error = type(exc).__name__
            logger.warning("MongoDB initialization failed: %s", type(exc).__name__)
            return False

    def begin_run(
        self,
        *,
        experiment_name: str,
        seed: int,
        configuration: dict[str, Any] | None = None,
        agent_count: int | None = None,
        malicious_ratio: float | None = None,
        run_id: str | None = None,
    ) -> str:
        self.run_id = run_id or self.new_run_id()
        if self.available:
            self.repositories["experiments"].upsert(
                {"run_id": self.run_id},
                {
                    "run_id": self.run_id,
                    "experiment_name": experiment_name,
                    "random_seed": seed,
                    "configuration": configuration or {},
                    "agent_count": agent_count,
                    "malicious_ratio": malicious_ratio,
                    "metrics": {},
                    "execution_status": "running",
                    "created_at": datetime.now(timezone.utc),
                },
            )
        return self.run_id

    @property
    def available(self) -> bool:
        return self.status == "connected" and bool(self.repositories)

    def _repo(self, name: str) -> BaseRepository | None:
        return self.repositories.get(name) if self.available else None

    def persist_agent(self, agent_id: str, sensor_type: str, metadata: dict[str, Any] | None = None) -> bool:
        repo = self._repo("agents")
        if repo is None or self.run_id is None:
            return False
        return repo.upsert(
            {"run_id": self.run_id, "agent_id": agent_id},
            {
                "run_id": self.run_id,
                "agent_id": agent_id,
                "sensor_type": sensor_type,
                "metadata": metadata or {},
                "updated_at": datetime.now(timezone.utc),
            },
        )

    def persist_observation(self, observation_id: str, agent_id: str, sensor_type: str, measurement: dict[str, Any], timestamp: Any) -> bool:
        repo = self._repo("observations")
        if repo is None or self.run_id is None:
            return False
        return repo.upsert(
            {"run_id": self.run_id, "observation_id": observation_id},
            {
                "run_id": self.run_id,
                "observation_id": observation_id,
                "agent_id": agent_id,
                "sensor_type": sensor_type,
                "measurements": measurement,
                "timestamp": timestamp,
            },
        )

    def persist_evidence(self, evidence: Any) -> bool:
        repo = self._repo("evidence")
        if repo is None or self.run_id is None:
            return False
        try:
            payload = evidence.model_dump(mode="json")
        except AttributeError:
            payload = dict(evidence)
        document = {
            "run_id": self.run_id,
            "evidence_id": payload.get("id"),
            "source_agent": payload.get("reporting_agent_id"),
            "evidence_data": payload,
            "confidence": payload.get("metadata", {}).get("confidence"),
            "lineage": payload.get("lineage_ids", []) + payload.get("parent_evidence_ids", []),
            "timestamp": payload.get("timestamp"),
            "assessment_status": None,
        }
        return repo.upsert(
            {"run_id": self.run_id, "evidence_id": document["evidence_id"]},
            document,
        )

    def persist_assessment(self, evidence_id: str, assessment: Any) -> bool:
        repo = self._repo("evidence")
        if repo is None or self.run_id is None:
            return False
        try:
            payload = assessment.model_dump(mode="json")
        except AttributeError:
            payload = dict(assessment)
        status = payload.get("status")
        try:
            repo.collection.update_one(
                {"run_id": self.run_id, "evidence_id": evidence_id},
                {"$set": {"assessment_status": status}},
            )
            return True
        except (PyMongoError, TypeError, ValueError) as exc:
            logger.warning("MongoDB assessment update failed: %s", type(exc).__name__)
            return False

    def persist_validation(self, validation: Any, reason: str, context: dict[str, Any] | None = None) -> bool:
        repo = self._repo("validations")
        if repo is None or self.run_id is None:
            return False
        try:
            payload = validation.model_dump(mode="json")
        except AttributeError:
            payload = dict(validation)
        return repo.upsert(
            {"run_id": self.run_id, "validation_id": payload.get("id")},
            {
                "run_id": self.run_id,
                "validation_id": payload.get("id"),
                "evidence_id": payload.get("lineage_ids", [None])[0] if payload.get("lineage_ids") else None,
                "validator_identity": (context or {}).get("validator_agent_id"),
                "validation_result": payload.get("outcome"),
                "validation_reason": reason,
                "timestamp": payload.get("timestamp"),
            },
        )

    def persist_trust_event(self, agent_id: str, alpha: float, beta: float, trust_value: float, event: dict[str, Any] | None = None) -> bool:
        repo = self._repo("trust_history")
        if repo is None or self.run_id is None:
            return False
        return repo.insert({
            "run_id": self.run_id,
            "agent_id": agent_id,
            "alpha": alpha,
            "beta": beta,
            "trust_value": trust_value,
            "validation_event": event or {},
            "timestamp": datetime.now(timezone.utc),
        })

    def persist_network_event(self, sender: str, receiver: str | None, delivery_status: str, delay: int | None = None, packet_loss: float | None = None, jamming: dict[str, Any] | None = None, partitions: int | None = None) -> bool:
        repo = self._repo("network_events")
        if repo is None or self.run_id is None:
            return False
        return repo.insert({
            "run_id": self.run_id,
            "sender": sender,
            "receiver": receiver,
            "delivery_status": delivery_status,
            "delay": delay,
            "packet_loss": packet_loss,
            "jamming": jamming or {},
            "partition_count": partitions,
            "timestamp": datetime.now(timezone.utc),
        })

    def persist_decision(self, decision: Any) -> bool:
        repo = self._repo("decisions")
        if repo is None or self.run_id is None:
            return False
        try:
            payload = decision.model_dump(mode="json")
        except AttributeError:
            payload = dict(decision)
        return repo.upsert(
            {"run_id": self.run_id, "decision_id": payload.get("decision_id")},
            {
                "run_id": self.run_id,
                "decision_id": payload.get("decision_id"),
                "logical_timestamp": payload.get("logical_timestamp"),
                "status": payload.get("status"),
                "estimate": payload.get("estimate"),
                "evidence_references": payload.get("contributing_evidence_ids", []),
                "excluded_evidence": payload.get("excluded", []),
                "eligibility": payload.get("diagnostics", {}),
                "decision_reason": payload.get("explanation"),
                "uncertainty": payload.get("uncertainty"),
                "timestamp": datetime.now(timezone.utc),
            },
        )

    def complete_experiment(self, metrics: dict[str, Any], status: str = "completed") -> bool:
        repo = self._repo("experiments")
        if repo is None or self.run_id is None:
            return False
        return repo.update(
            {"run_id": self.run_id},
            {
                "metrics": metrics,
                "execution_status": status,
                "completed_at": datetime.now(timezone.utc),
            },
        )

    def dashboard_status(self) -> dict[str, Any]:
        return {
            "enabled": self.config.enabled,
            "status": self.status,
            "database": self.config.database,
            "run_id": self.run_id,
        }

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        repo = self._repo("experiments")
        return repo.find({}, limit=limit) if repo is not None else []

    def history(self, collection_name: str, limit: int = 100) -> list[dict[str, Any]]:
        repo = self._repo(collection_name)
        if repo is None:
            return []
        query = {"run_id": self.run_id} if self.run_id is not None else {}
        return repo.find(query, limit=limit)
