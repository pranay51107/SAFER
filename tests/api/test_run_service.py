from __future__ import annotations

import threading

import pytest

from backend.api.models import ApiPrincipal, ROLE_PERMISSIONS, RunCreateRequest, UserRole
from backend.api.run_service import IdempotencyConflictError, SimulationRunService
from backend.api.settings import ApiSettings


class MemoryRunStore:
    def __init__(self):
        self.runs = {}
        self.completed = threading.Event()

    def find_idempotent_run(self, owner_id, key):
        return next(
            (
                row
                for row in self.runs.values()
                if row["owner_id"] == owner_id and row["idempotency_key"] == key
            ),
            None,
        )

    def insert_run(self, document):
        self.runs[document["run_id"]] = dict(document)
        return dict(document)

    def update_run(self, run_id, principal, updates):
        self.runs[run_id].update(updates)
        if updates.get("status") in {"completed", "failed"}:
            self.completed.set()
        return True


def test_explicit_run_is_persisted_and_idempotent(monkeypatch):
    calls = []

    def fake_run(**kwargs):
        calls.append(kwargs)
        kwargs["progress_callback"](
            {"current_tick": 1, "stage": "decision_reconciliation"}
        )
        return {
            "seed": kwargs["seed"],
            "ticks": kwargs["ticks"],
            "jamming_enabled": kwargs["jammed"],
            "mesh_metrics": {},
            "trust_states": {},
            "agents": [],
            "evidence": [],
            "assessments": {},
            "decisions": [],
            "validations": [],
        }

    monkeypatch.setattr("backend.api.run_service.run_integrated_simulation", fake_run)
    store = MemoryRunStore()
    service = SimulationRunService(
        ApiSettings(simulation_workers=1, simulation_queue_limit=2),
        store,
    )
    principal = ApiPrincipal(
        subject="auth0|owner",
        email="owner@example.com",
        role=UserRole.OPERATIONS_CONTROLLER,
        organization_id="org-one",
        permissions=ROLE_PERMISSIONS[UserRole.OPERATIONS_CONTROLLER],
    )
    body = RunCreateRequest(
        ticks=2,
        seed=13,
        jamming_enabled=False,
        total_agents=12,
        byzantine_agents=0,
        run_index=1,
        run_count=2,
        batch_id="batch-123",
    )
    try:
        first, created = service.create_run(body, principal, "request-key-0001", "simulation")
        assert created is True
        assert store.completed.wait(timeout=5)
        duplicate, duplicate_created = service.create_run(
            body, principal, "request-key-0001", "simulation"
        )
        assert duplicate_created is False
        assert duplicate["run_id"] == first["run_id"]
        saved = store.runs[first["run_id"]]
        assert saved["status"] == "completed"
        assert saved["owner_id"] == principal.subject
        assert saved["organization_id"] == principal.organization_id
        assert saved["result"]["seed"] == 13
        assert saved["progress"]["current_simulation"] == 1
        assert saved["progress"]["total_simulations"] == 2
        assert saved["progress"]["current_tick"] == 2
        assert saved["progress"]["stage"] == "result_persistence"
        assert len(calls) == 1
        assert calls[0]["write_output"] is False
        assert calls[0]["ticks"] == 2
        assert calls[0]["seed"] == 13
        assert calls[0]["jammed"] is False
        assert calls[0]["num_agents"] == 12
        assert calls[0]["byzantine_agents"] == 0
        with pytest.raises(IdempotencyConflictError):
            service.create_run(
                RunCreateRequest(ticks=3, seed=13, jamming_enabled=False),
                principal,
                "request-key-0001",
                "simulation",
            )
    finally:
        service.close()


def test_existing_run_idempotency_configuration_remains_compatible():
    store = MemoryRunStore()
    store.runs["legacy-run"] = {
        "run_id": "legacy-run",
        "run_type": "simulation",
        "owner_id": "auth0|owner",
        "organization_id": "org-one",
        "idempotency_key": "legacy-key-0001",
        "configuration": {
            "ticks": 2,
            "seed": 13,
            "jamming_enabled": False,
        },
    }
    service = SimulationRunService(
        ApiSettings(simulation_workers=1, simulation_queue_limit=2),
        store,
    )
    principal = ApiPrincipal(
        subject="auth0|owner",
        email="owner@example.com",
        role=UserRole.OPERATIONS_CONTROLLER,
        organization_id="org-one",
        permissions=ROLE_PERMISSIONS[UserRole.OPERATIONS_CONTROLLER],
    )
    try:
        run, created = service.create_run(
            RunCreateRequest(ticks=2, seed=13, jamming_enabled=False),
            principal,
            "legacy-key-0001",
            "simulation",
        )
        assert created is False
        assert run["run_id"] == "legacy-run"
    finally:
        service.close()
