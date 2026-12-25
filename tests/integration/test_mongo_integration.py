from __future__ import annotations

import os

import pytest
from pymongo import MongoClient

from backend.persistence.config import PersistenceConfig
from backend.persistence.manager import PersistenceManager


pytestmark = pytest.mark.mongo


@pytest.mark.skipif(
    os.getenv("SAFER_RUN_MONGO_TESTS") != "1",
    reason="Real MongoDB tests require SAFER_RUN_MONGO_TESTS=1",
)
def test_real_local_mongo_insert_and_retrieve():
    config = PersistenceConfig(
        enabled=True,
        uri="mongodb://localhost:27017/",
        database="safer_db",
        server_selection_timeout_ms=1500,
        connect_timeout_ms=1500,
    )
    manager = PersistenceManager(config)
    assert manager.available is True
    run_id = manager.begin_run(
        experiment_name="pytest_mongo_integration",
        seed=4242,
        configuration={"test": True},
        agent_count=1,
    )
    assert manager.persist_agent("pytest-agent", "optical", {"test": True})
    assert manager.persist_observation(
        "pytest-observation",
        "pytest-agent",
        "radar",
        {"x": 1.0, "y": 2.0, "position": [1.0, 2.0]},
        1,
    )

    document = manager.connection.database["observations"].find_one(
        {"run_id": run_id, "observation_id": "pytest-observation"},
        {"_id": 0},
    )
    assert document is not None
    assert document["agent_id"] == "pytest-agent"
