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
    body = RunCreateRequest(ticks=2, seed=13, jamming_enabled=False)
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
        assert len(calls) == 1
        assert calls[0]["write_output"] is False
        with pytest.raises(IdempotencyConflictError):
            service.create_run(
                RunCreateRequest(ticks=3, seed=13, jamming_enabled=False),
                principal,
                "request-key-0001",
                "simulation",
            )
    finally:
        service.close()
