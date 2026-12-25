from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from backend.core.config import SAFERConfig
from backend.core.exceptions import SAFERContractError
from backend.core.models import (
    DecisionStatus,
    EvidenceRecord,
    EvidenceType,
    ValidationOutcome,
    ValidationRecord,
    ValidationSource,
)
from backend.engine import SAFEREngine
from backend.persistence.config import PersistenceConfig
from backend.persistence.manager import PersistenceManager
from backend.persistence.repositories.base import BaseRepository
from evaluation.metrics import calculate_error_metrics


NOW = datetime(2026, 12, 19, tzinfo=timezone.utc)


def observed(
    evidence_id: str,
    agent_id: str,
    sensor_type: str,
    *,
    tick: int = 1,
    value: float = 10.0,
    cluster: str | None = None,
    provenance: str | None = None,
    lineage: list[str] | None = None,
) -> EvidenceRecord:
    return EvidenceRecord(
        id=evidence_id,
        value=value,
        metadata={
            "target_id": "target-1",
            "tick": tick,
            "sensor_type": sensor_type,
            "sensor_sigma": 0.1,
        },
        reporting_agent_id=agent_id,
        provenance_source=provenance or f"sensor-{agent_id}-tick-{tick}",
        timestamp=NOW + timedelta(seconds=tick),
        evidence_type=EvidenceType.INDEPENDENT,
        lineage_ids=lineage or [],
        reference_cluster_id=cluster or evidence_id,
    )


def validation_engine(*, minimum_history: int = 3) -> SAFEREngine:
    config = SAFERConfig()
    config.trust.minimum_validation_count = minimum_history
    config.libra.maximum_cluster_share = 1.0
    return SAFEREngine(config)


def add_validation_evidence(
    engine: SAFEREngine,
    *,
    subject_value: float = 10.0,
    reference_value: float = 10.0,
    correlation: str | None = None,
) -> list[str]:
    records = [
        observed(
            "subject",
            "subject-agent",
            "optical",
            value=subject_value,
        ),
        observed(
            "reference-a",
            "validator-a",
            "thermal",
            value=reference_value,
            cluster="shared-reference" if correlation == "cluster" else None,
            provenance="shared-provenance" if correlation == "provenance" else None,
            lineage=["shared-lineage"] if correlation == "lineage" else None,
        ),
        observed(
            "reference-b",
            "validator-b",
            "radar",
            value=reference_value,
            cluster="shared-reference" if correlation == "cluster" else None,
            provenance="shared-provenance" if correlation == "provenance" else None,
            lineage=["shared-lineage"] if correlation == "lineage" else None,
        ),
        observed(
            "reference-c",
            "validator-c",
            "thermal",
            value=reference_value,
            cluster="shared-reference" if correlation == "cluster" else None,
            provenance="shared-provenance" if correlation == "provenance" else None,
            lineage=["shared-lineage"] if correlation == "lineage" else None,
        ),
    ]
    for record in records:
        assert engine.submit_evidence(record).accepted
    return [record.id for record in records]


def test_independent_positive_validation_increases_trust():
    engine = validation_engine()
    ids = add_validation_evidence(engine)

    result = engine.submit_independent_validation(
        ids[0],
        ids[1:],
        logical_timestamp=NOW,
    )

    assert result.accepted
    assert result.state.alpha == 2.0
    assert result.state.beta == 1.0
    assert result.state.expected_trust > 0.5


def test_cluster_agreement_alone_does_not_increase_trust():
    engine = validation_engine()
    cluster_validation = ValidationRecord(
        id="peer-agreement",
        target_agent_id="subject-agent",
        validation_source=ValidationSource.CLUSTER_AGREEMENT,
        outcome=ValidationOutcome.POSITIVE,
        lineage_ids=["subject-evidence"],
        reference_cluster_id="cluster-ref",
        timestamp=NOW,
    )

    result = engine.submit_validation(
        cluster_validation,
        {
            "validator_agent_id": "validator",
            "validator_sensor_type": "thermal",
            "evaluated_agent_cluster_id": "subject-cluster",
            "reference_cluster_ids": ["cluster-ref", "cluster-other"],
        },
    )

    assert result.accepted
    assert result.state.expected_trust == 0.5
    assert result.state.independent_positive_count == 0


@pytest.mark.parametrize(
    "correlation",
    ["cluster", "provenance", "lineage"],
)
def test_correlated_validators_cannot_inflate_trust(correlation):
    engine = validation_engine()
    ids = add_validation_evidence(
        engine,
        correlation=correlation,
    )

    with pytest.raises(SAFERContractError, match="Correlated"):
        engine.submit_independent_validation(
            ids[0],
            ids[1:],
            logical_timestamp=NOW,
        )

    assert engine.get_trust_state("subject-agent").expected_trust == 0.5


def test_duplicate_independent_validation_is_not_counted_twice():
    engine = validation_engine()
    ids = add_validation_evidence(engine)

    first = engine.submit_independent_validation(
        ids[0],
        ids[1:],
        logical_timestamp=NOW,
    )
    duplicate = engine.submit_independent_validation(
        ids[0],
        ids[1:],
        logical_timestamp=NOW,
    )

    assert first.accepted
    assert duplicate.accepted is False
    assert "duplicate" in duplicate.reason.lower()
    assert duplicate.state.alpha == 2.0


def test_insufficient_validation_history_does_not_create_eligibility():
    engine = validation_engine(minimum_history=3)
    ids = add_validation_evidence(engine)
    engine.submit_independent_validation(
        ids[0],
        ids[1:],
        logical_timestamp=NOW,
    )

    state = engine.get_trust_state("subject-agent")
    assert state.expected_trust > 0.5
    assert state.eligibility.value == "INSUFFICIENT_HISTORY"


def test_reused_validators_cannot_inflate_multiple_independent_validations():
    engine = validation_engine()
    sensor_types = ("optical", "thermal", "radar", "thermal")
    agents = ("subject-agent", "validator-a", "validator-b", "validator-c")
    for tick in (1, 2):
        for agent_id, sensor_type in zip(agents, sensor_types):
            assert engine.submit_evidence(
                observed(
                    f"t{tick}-{agent_id}",
                    agent_id,
                    sensor_type,
                    tick=tick,
                )
            ).accepted

    first = engine.submit_independent_validation(
        "t1-subject-agent",
        ["t1-validator-a", "t1-validator-b"],
        logical_timestamp=NOW,
    )
    repeated = engine.submit_independent_validation(
        "t2-subject-agent",
        ["t2-validator-a", "t2-validator-b"],
        logical_timestamp=NOW + timedelta(seconds=1),
    )

    assert first.accepted
    assert repeated.accepted is False
    assert "repeated validator" in repeated.reason.lower()
    assert repeated.state.alpha == first.state.alpha


def test_colluding_validators_with_shared_source_are_rejected():
    engine = validation_engine()
    ids = add_validation_evidence(
        engine,
        subject_value=100.0,
        reference_value=100.0,
        correlation="provenance",
    )

    with pytest.raises(SAFERContractError, match="Correlated"):
        engine.submit_independent_validation(
            ids[0],
            ids[1:],
            logical_timestamp=NOW,
        )

    assert engine.get_trust_state("subject-agent").alpha == 1.0


def test_normal_validation_path_does_not_use_ground_truth():
    engine = validation_engine()
    ids = add_validation_evidence(engine)
    engine.submit_independent_validation(
        ids[0],
        ids[1:],
        logical_timestamp=NOW,
    )

    state = engine.get_trust_state("subject-agent")
    assert all(
        event.source is ValidationSource.INDEPENDENT_EVIDENCE
        for event in engine.m2.get_history("subject-agent").events
    )
    assert state.expected_trust == pytest.approx(2 / 3)

    ground_truth = ValidationRecord(
        id="ground-truth-update",
        target_agent_id="subject-agent",
        validation_source=ValidationSource.GROUND_TRUTH,
        outcome=ValidationOutcome.POSITIVE,
        timestamp=NOW,
    )
    rejected = engine.submit_validation(
        ground_truth,
        {"evaluation_mode": "EVALUATION"},
    )
    assert rejected.accepted is False
    assert rejected.state.alpha == state.alpha


def test_independent_negative_validation_reduces_trust():
    engine = validation_engine()
    ids = add_validation_evidence(
        engine,
        subject_value=100.0,
        reference_value=10.0,
    )

    result = engine.submit_independent_validation(
        ids[0],
        ids[1:],
        logical_timestamp=NOW,
    )

    assert result.accepted
    assert result.state.beta == 2.0
    assert result.state.expected_trust < 0.5


def test_independent_evidence_can_produce_a_valid_estimate():
    engine = validation_engine(minimum_history=3)
    agents = [
        (f"agent-{index}", ("optical", "thermal", "radar")[index % 3])
        for index in range(7)
    ]
    for tick in range(1, 4):
        tick_records = []
        for agent_id, sensor_type in agents:
            record = observed(
                f"t{tick}-{agent_id}",
                agent_id,
                sensor_type,
                tick=tick,
            )
            assert engine.submit_evidence(record).accepted
            tick_records.append(record)

        for subject in tick_records:
            accepted_validators = engine.get_trust_state(
                subject.reporting_agent_id
            ).accepted_validator_ids
            candidates = [
                record
                for record in tick_records
                if record.reporting_agent_id != subject.reporting_agent_id
                and record.reporting_agent_id not in accepted_validators
            ]
            candidates.sort(key=lambda record: record.id)
            references = []
            modalities = set()
            for candidate in candidates:
                references.append(candidate)
                modalities.add(candidate.metadata["sensor_type"])
                if (
                    len(references)
                    >= engine.config.trust.minimum_independent_validators
                    and len(modalities)
                    >= engine.config.trust.minimum_validator_modalities
                ):
                    break
            assert len(references) >= 2
            assert len(modalities) >= 2
            result = engine.submit_independent_validation(
                subject.id,
                [record.id for record in references],
                logical_timestamp=subject.timestamp,
            )
            assert result.accepted

    decision = engine.reconcile(NOW + timedelta(seconds=4))
    assert decision.status is DecisionStatus.CONFIDENT
    assert decision.estimate == pytest.approx(10.0)
    assert all(
        state.eligibility.value == "ELIGIBLE"
        for state in engine.get_trust_states().values()
    )


def test_no_eligible_evidence_remains_insufficient_with_no_estimate():
    engine = validation_engine()
    engine.submit_evidence(observed("untrusted", "untrusted-agent", "optical"))

    decision = engine.reconcile(NOW)

    assert decision.status is DecisionStatus.INSUFFICIENT
    assert decision.estimate is None


def test_missing_estimates_are_not_recorded_as_zero_error():
    metrics = calculate_error_metrics([None], [10.0])
    assert metrics == {"count": 0, "mae": None, "rmse": None}


def test_mae_and_rmse_exclude_unavailable_estimates():
    metrics = calculate_error_metrics(
        [None, 12.0, 16.0],
        [10.0, 10.0, 20.0],
    )

    assert metrics["count"] == 2
    assert metrics["mae"] == pytest.approx(3.0)
    assert metrics["rmse"] == pytest.approx(10**0.5)


def test_mongodb_persists_unavailable_metrics_as_null():
    collection = Mock()
    manager = PersistenceManager(PersistenceConfig(enabled=False))
    manager.status = "connected"
    manager.run_id = "run-test"
    manager.repositories = {
        "experiments": BaseRepository(
            {"experiments": collection},
            "experiments",
        )
    }

    assert manager.complete_experiment(
        {
            "safer_mae": None,
            "safer_rmse": None,
            "safer_valid_estimate_count": 0,
        }
    )

    stored_metrics = collection.update_one.call_args.args[1]["$set"]["metrics"]
    assert stored_metrics == {
        "safer_mae": None,
        "safer_rmse": None,
        "safer_valid_estimate_count": 0,
    }
