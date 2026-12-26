from __future__ import annotations

import json
import logging
import threading
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from backend.api.database import ApiDatabase
from backend.api.models import ApiPrincipal, RunCreateRequest
from backend.api.settings import ApiSettings
from backend.persistence.config import PersistenceConfig
from backend.persistence.manager import PersistenceManager
from run_integrated import run_integrated_simulation

logger = logging.getLogger("safer.api.simulations")


class RunQueueFullError(Exception):
    pass


class IdempotencyConflictError(Exception):
    pass


class SimulationRunService:
    def __init__(self, settings: ApiSettings, database: ApiDatabase) -> None:
        self.settings = settings
        self.database = database
        self._executor = ThreadPoolExecutor(
            max_workers=settings.simulation_workers,
            thread_name_prefix="safer-sim",
        )
        self._lock = threading.Lock()
        self._in_flight = 0

    def create_run(
        self,
        request: RunCreateRequest,
        principal: ApiPrincipal,
        idempotency_key: str,
        run_type: str,
        request_id: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        existing = self.database.find_idempotent_run(principal.subject, idempotency_key)
        if existing is not None:
            self._ensure_same_request(existing, request, run_type)
            return existing, False
        with self._lock:
            if self._in_flight >= self.settings.simulation_queue_limit:
                raise RunQueueFullError
            now = datetime.now(timezone.utc)
            run_id = f"{run_type}-{uuid.uuid4().hex}"
            document = {
                "run_id": run_id,
                "run_type": run_type,
                "owner_id": principal.subject,
                "organization_id": principal.organization_id,
                "configuration": request.model_dump(mode="json"),
                "idempotency_key": idempotency_key,
                "request_id": request_id,
                "status": "queued",
                "created_at": now,
                "updated_at": now,
                "failure_code": None,
            }
            stored = self.database.insert_run(document)
            if stored["run_id"] != run_id:
                self._ensure_same_request(stored, request, run_type)
                return stored, False
            self._in_flight += 1
        try:
            future = self._executor.submit(self._execute, stored, principal, request)
        except RuntimeError as exc:
            with self._lock:
                self._in_flight = max(0, self._in_flight - 1)
            self.database.update_run(
                stored["run_id"],
                principal,
                {
                    "status": "failed",
                    "failure_code": "executor_unavailable",
                    "completed_at": datetime.now(timezone.utc),
                },
            )
            raise RuntimeError("Simulation executor is unavailable") from exc
        future.add_done_callback(self._completed)
        return stored, True

    @staticmethod
    def _ensure_same_request(
        existing: dict[str, Any],
        request: RunCreateRequest,
        run_type: str,
    ) -> None:
        existing_configuration = RunCreateRequest.model_validate(
            existing.get("configuration", {})
        ).model_dump(mode="json")
        if (
            existing.get("run_type") != run_type
            or existing_configuration != request.model_dump(mode="json")
        ):
            raise IdempotencyConflictError(
                "Idempotency key was already used for a different request"
            )

    def _execute(
        self,
        run: dict[str, Any],
        principal: ApiPrincipal,
        request: RunCreateRequest,
    ) -> None:
        run_id = run["run_id"]
        request_id = run.get("request_id")
        try:
            started_at = datetime.now(timezone.utc)
            if not self.database.update_run(
                run_id,
                principal,
                {
                    "status": "running",
                    "started_at": started_at,
                    "progress": {
                        "current_simulation": request.run_index,
                        "total_simulations": request.run_count,
                        "current_tick": 0,
                        "total_ticks": request.ticks,
                        "stage": "initializing",
                        "updated_at": started_at.isoformat(),
                    },
                },
            ):
                raise RuntimeError("Run status transition could not be persisted")
            logger.info("simulation_started request_id=%s run_id=%s", request_id, run_id)
            isolated_persistence = PersistenceManager(PersistenceConfig(enabled=False))

            def update_progress(progress: dict[str, Any]) -> None:
                progress_record = {
                    "current_simulation": request.run_index,
                    "total_simulations": request.run_count,
                    "total_ticks": request.ticks,
                    **progress,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
                if not self.database.update_run(
                    run_id,
                    principal,
                    {"progress": progress_record},
                ):
                    raise RuntimeError("Run progress could not be persisted")

            result = run_integrated_simulation(
                ticks=request.ticks,
                jammed=request.jamming_enabled,
                seed=request.seed,
                num_agents=request.total_agents,
                byzantine_agents=request.byzantine_agents,
                progress_callback=update_progress,
                persistence=isolated_persistence,
                write_output=False,
                verbose=False,
            )
            serialized_result = json.loads(json.dumps(result, allow_nan=False))
            update_progress(
                {
                    "current_tick": request.ticks,
                    "stage": "result_persistence",
                }
            )
            if not self.database.update_run(
                run_id,
                principal,
                {
                    "status": "completed",
                    "result": serialized_result,
                    "completed_at": datetime.now(timezone.utc),
                    "failure_code": None,
                },
            ):
                raise RuntimeError("Run result could not be persisted")
            logger.info("simulation_completed request_id=%s run_id=%s", request_id, run_id)
        except Exception as exc:
            failure_code = type(exc).__name__
            logger.exception(
                "simulation_failed request_id=%s run_id=%s failure_code=%s",
                request_id,
                run_id,
                failure_code,
            )
            try:
                self.database.update_run(
                    run_id,
                    principal,
                    {
                        "status": "failed",
                        "failure_code": failure_code,
                        "completed_at": datetime.now(timezone.utc),
                    },
                )
            except Exception:
                logger.exception("simulation_failure_status_persist_failed run_id=%s", run_id)

    def _completed(self, future: Future[Any]) -> None:
        with self._lock:
            self._in_flight = max(0, self._in_flight - 1)

    def close(self) -> None:
        self._executor.shutdown(wait=True, cancel_futures=False)
