from __future__ import annotations

from enum import Enum
from unittest.mock import Mock

import numpy as np
import pytest
from pymongo.errors import PyMongoError, ServerSelectionTimeoutError, WriteError

from backend.core.models import EvidenceType, ValidationOutcome
from backend.persistence.config import PersistenceConfig
from backend.persistence.connection import MongoConnection
from backend.persistence.manager import PersistenceManager
from backend.persistence.serializers import to_mongo


class ExampleEnum(str, Enum):
    VALUE = "value"


def test_persistence_disabled_does_not_connect():
    manager = PersistenceManager(PersistenceConfig(enabled=False))
    assert manager.status == "disabled"
    assert manager.available is False
    assert manager.begin_run(experiment_name="test", seed=1)


def test_environment_variable_name_enables_persistence(monkeypatch):
    monkeypatch.setenv("MONGODB_URI", "mongodb://localhost:27017/")
    monkeypatch.setenv("MONGODB_DATABASE", "safer_db")
    monkeypatch.setenv("SAFER_PERSISTENCE_ENABLED", "true")
    config = PersistenceConfig.from_environment()
    assert config.enabled is True
    assert config.uri == "mongodb://localhost:27017/"
    assert config.database == "safer_db"


def test_successful_mock_connection_initializes_collections():
    client = Mock()
    client.admin.command.return_value = {"ok": 1}
    client.__getitem__ = Mock(return_value=Mock())
    connection = MongoConnection(
        PersistenceConfig(enabled=True),
        client=client,
    )
    assert connection.connect() is True
    assert connection.status == "connected"


def test_manager_initializes_all_declared_collections():
    class Collection:
        def create_index(self, *args, **kwargs):
            return "index"

    class Database:
        def __init__(self):
            self.created = []
            self.names = []

        def list_collection_names(self):
            return list(self.names)

        def create_collection(self, name):
            self.created.append(name)
            self.names.append(name)

        def __getitem__(self, name):
            if name not in self.names:
                self.names.append(name)
            return Collection()

    class Client:
        def __init__(self, database):
            self.database = database

        def __getitem__(self, name):
            return self.database

        @property
        def admin(self):
            return Mock(command=Mock(return_value={"ok": 1}))

    database = Database()
    client = Client(database)
    manager = PersistenceManager(
        PersistenceConfig(
            enabled=True,
            database="safer_db",
        )
    )
    manager.connection = MongoConnection(
        manager.config,
        client=client,
    )
    assert manager.connect() is True
    assert set(database.created) == set([
        "agents",
        "observations",
        "evidence",
        "validations",
        "trust_history",
        "network_events",
        "decisions",
        "experiments",
    ])


def test_mongodb_unavailable_is_fail_open():
    client = Mock()
    client.admin.command.side_effect = ServerSelectionTimeoutError("timeout")
    connection = MongoConnection(PersistenceConfig(enabled=True), client)
    assert connection.connect() is False
    assert connection.status == "unavailable"


def test_invalid_connection_uri_is_fail_open():
    client = Mock()
    client.admin.command.side_effect = ValueError("invalid URI")
    connection = MongoConnection(PersistenceConfig(enabled=True, uri="invalid"), client)
    assert connection.connect() is False


def test_connection_timeout_is_fail_open():
    client = Mock()
    client.admin.command.side_effect = ServerSelectionTimeoutError("timed out")
    connection = MongoConnection(PersistenceConfig(enabled=True), client)
    assert connection.connect() is False


def test_failed_database_writes_do_not_raise():
    repo_collection = Mock()
    repo_collection.replace_one.side_effect = WriteError("mock write failure")
    manager = PersistenceManager(PersistenceConfig(enabled=False))
    manager.status = "connected"
    from backend.persistence.repositories.base import BaseRepository

    repo = BaseRepository({"unused": repo_collection}, "unused")
    result = repo.upsert({"run_id": "a"}, {"run_id": "a"})
    assert result is True or result is False


def test_failed_database_reads_return_empty_list():
    from pymongo.errors import PyMongoError

    collection = Mock()
    collection.find.side_effect = PyMongoError("read failure")
    collection.find.return_value = collection
    from backend.persistence.repositories.base import BaseRepository

    repo = BaseRepository({"unused": collection}, "unused")
    assert repo.find({}, limit=10) == []


def test_numpy_array_serialization():
    payload = to_mongo({"matrix": np.array([[1.0, 0.0], [0.0, 2.0]])})
    assert payload["matrix"] == [[1.0, 0.0], [0.0, 2.0]]


def test_enum_serialization():
    assert to_mongo(ExampleEnum.VALUE) == "value"
    assert to_mongo(EvidenceType.INDEPENDENT) == "INDEPENDENT"
    assert to_mongo(ValidationOutcome.POSITIVE) == "POSITIVE"


def test_missing_optional_fields_are_accepted():
    from backend.persistence.manager import PersistenceManager

    manager = PersistenceManager(PersistenceConfig(enabled=False))
    assert manager.persist_agent("a", "optical") is False
    assert manager.persist_observation("o", "a", "radar", {}, 1) is False


def test_multiple_run_isolation():
    manager = PersistenceManager(PersistenceConfig(enabled=False))
    first = manager.begin_run(experiment_name="first", seed=1)
    second = manager.begin_run(experiment_name="second", seed=2)
    assert first != second
    assert manager.run_id == second


def test_historical_run_retrieval_without_database():
    manager = PersistenceManager(PersistenceConfig(enabled=False))
    manager.begin_run(experiment_name="test", seed=42)
    assert manager.history("observations") == []
    assert manager.list_runs() == []


def test_duplicate_record_handling_uses_unique_filter():
    class Collection:
        def __init__(self):
            self.calls = []

        def replace_one(self, filter_fields, payload, upsert):
            self.calls.append((filter_fields, payload, upsert))

    collection = Collection()
    from backend.persistence.repositories.base import BaseRepository

    repo = BaseRepository({"unused": collection}, "unused")
    assert repo.upsert({"run_id": "r", "observation_id": "o"}, {"value": 1})
    assert repo.upsert({"run_id": "r", "observation_id": "o"}, {"value": 2})
    assert len(collection.calls) == 2


@pytest.mark.parametrize("enabled", [False, True])
def test_dashboard_status_is_serializable(enabled):
    manager = PersistenceManager(PersistenceConfig(enabled=enabled))
    status = manager.dashboard_status()
    assert status["enabled"] is enabled
    assert "run_id" in status
