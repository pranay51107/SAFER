from datetime import datetime, timedelta, timezone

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
from backend.trust.trust_manager import TrustProcessingContext


NOW = datetime(2026, 12, 19, tzinfo=timezone.utc)


def evidence(
    evidence_id: str,
    value: float,
    *,
    agent: str = "a",
    provenance: str | None = None,
    evidence_type: EvidenceType = EvidenceType.INDEPENDENT,
    lineage: list[str] | None = None,
    cluster: str | None = None,
) -> EvidenceRecord:
    return EvidenceRecord(
        id=evidence_id,
        value=value,
        metadata={},
        reporting_agent_id=agent,
        provenance_source=provenance or f"p-{evidence_id}",
        timestamp=NOW,
        evidence_type=evidence_type,
        parent_evidence_ids=[],
        lineage_ids=lineage or [],
        reference_cluster_id=cluster,
    )


def ground_truth_validation(
    validation_id: str,
    agent: str,
    outcome: ValidationOutcome = ValidationOutcome.POSITIVE,
) -> ValidationRecord:
    return ValidationRecord(
        id=validation_id,
        target_agent_id=agent,
        validation_source=ValidationSource.GROUND_TRUTH,
        outcome=outcome,
        lineage_ids=[],
        reference_cluster_id=None,
        timestamp=NOW,
        processed=False,
    )


def eligible_engine() -> SAFEREngine:
    config = SAFERConfig()
    config.trust.ground_truth_enabled = True
    config.libra.maximum_cluster_share = 1.0
    engine = SAFEREngine(config)
    context = TrustProcessingContext(evaluation_mode="EVALUATION")
    for index in range(10):
        engine.submit_validation(
            ground_truth_validation(f"v-{index}", "a"),
            context,
        )
    for index in range(10):
        engine.submit_validation(
            ground_truth_validation(f"w-{index}", "b"),
            context,
        )
    return engine


def test_evidence_submission_and_m1_assessment():
    engine = SAFEREngine()
    result = engine.submit_evidence(
        evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1")
    )

    assert result.accepted is True
    assert result.assessment is not None
    assert result.assessment.evidence_id == "e1"
    assert engine.get_assessment("e1") is not None
    assert len(engine.get_evidence()) == 1


def test_duplicate_evidence_is_rejected_without_replacing_record():
    engine = SAFEREngine()
    first = evidence("e1", 10.0)
    engine.submit_evidence(first)
    duplicate = engine.submit_evidence(
        evidence("e1", 99.0)
    )

    assert duplicate.accepted is False
    assert duplicate.duplicate is True
    assert engine.get_evidence()[0].value == 10.0
    assert "Duplicate evidence" in engine.get_rejected_inputs()["e1"]


def test_invalid_evidence_raises_shared_exception_and_records_rejection():
    engine = SAFEREngine()
    with pytest.raises(SAFERContractError):
        engine.submit_evidence({"id": "bad"})

    assert "bad" in engine.get_rejected_inputs()


def test_nonfinite_evidence_is_rejected():
    engine = SAFEREngine()
    record = evidence("nan", 10.0).model_copy(update={"value": float("nan")})
    with pytest.raises(SAFERContractError):
        engine.submit_evidence(record)

    assert "nan" in engine.get_rejected_inputs()


def test_m2_explicit_validation_updates_trust():
    engine = eligible_engine()

    state_a = engine.get_trust_state("a")
    state_b = engine.get_trust_state("b")

    assert state_a.expected_trust == 11.0 / 12.0
    assert state_b.expected_trust == 11.0 / 12.0


def test_end_to_end_reconciliation():
    engine = eligible_engine()
    engine.submit_evidence(
        evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1")
    )
    engine.submit_evidence(
        evidence("e2", 11.0, agent="b", provenance="p2", cluster="c2")
    )

    decision = engine.reconcile(NOW)

    assert decision.status is DecisionStatus.CONFIDENT
    assert decision.estimate == pytest.approx(10.5)
    assert decision.uncertainty == pytest.approx(0.5)
    assert decision.n_independent_clusters == 2
    assert set(decision.contributing_evidence_ids) == {"e1", "e2"}


def test_missing_trust_state_excludes_evidence():
    engine = SAFEREngine()
    engine.submit_evidence(
        evidence("e1", 10.0, agent="unknown", provenance="p1", cluster="c1")
    )
    decision = engine.reconcile(NOW)

    assert decision.status is DecisionStatus.INSUFFICIENT
    assert "e1" in decision.excluded
    assert "no m2 trust state" in decision.diagnostics["exclusion_reasons"]["e1"].lower()


def test_empty_and_insufficient_evidence():
    engine = SAFEREngine()
    empty = engine.reconcile(NOW)
    assert empty.status is DecisionStatus.INSUFFICIENT
    assert empty.estimate is None

    engine.submit_evidence(
        evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1")
    )
    insufficient = engine.reconcile(NOW)
    assert insufficient.status is DecisionStatus.INSUFFICIENT


def test_delayed_out_of_order_evidence_is_processed():
    engine = eligible_engine()
    engine.submit_evidence(
        evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1")
    )
    first = engine.reconcile(NOW + timedelta(seconds=10))

    late = evidence("e2", 11.0, agent="b", provenance="p2", cluster="c2")
    late = late.model_copy(update={"timestamp": NOW - timedelta(seconds=20)})
    engine.submit_evidence(late)
    second = engine.reconcile(NOW)

    assert late.timestamp < NOW
    assert "e2" in second.contributing_evidence_ids
    assert second.estimate == pytest.approx(10.5)
    assert second.logical_timestamp == NOW + timedelta(seconds=10)
    assert second.revision == first.revision + 1


def test_repeated_reconciliation_is_noop_for_state_and_revision():
    engine = eligible_engine()
    engine.submit_evidence(
        evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1")
    )
    engine.submit_evidence(
        evidence("e2", 11.0, agent="b", provenance="p2", cluster="c2")
    )

    first = engine.reconcile(NOW)
    second = engine.reconcile(NOW)

    assert second.revision == first.revision
    assert second.revision_history == first.revision_history
    assert second.model_dump(exclude={"logical_timestamp"}) == (
        first.model_dump(exclude={"logical_timestamp"})
    )


def test_decision_revision_tracks_new_evidence():
    engine = eligible_engine()
    engine.submit_evidence(
        evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1")
    )
    first = engine.reconcile(NOW)
    engine.submit_evidence(
        evidence("e2", 12.0, agent="b", provenance="p2", cluster="c2")
    )
    second = engine.reconcile(NOW + timedelta(seconds=1))

    assert second.revision == first.revision + 1
    assert second.revision_history[-1].changed_evidence_ids == ["e2"]


def test_snapshot_export_import_round_trip():
    engine = eligible_engine()
    engine.submit_evidence(
        evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1")
    )
    engine.submit_evidence(
        evidence("e2", 11.0, agent="b", provenance="p2", cluster="c2")
    )
    engine.reconcile(NOW)

    payload = engine.export_json()
    restored = SAFEREngine(engine.config)
    restored.import_json(payload)

    assert restored.get_evidence() == engine.get_evidence()
    assert restored.get_assessments().keys() == engine.get_assessments().keys()
    assert restored.get_trust_state("a").alpha == engine.get_trust_state("a").alpha
    assert restored.get_latest_decision() == engine.get_latest_decision()


def test_deterministic_repeated_runs():
    def run(records):
        engine = eligible_engine()
        for record in records:
            engine.submit_evidence(record)
        return engine.reconcile(NOW)

    e1 = evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1")
    e2 = evidence("e2", 11.0, agent="b", provenance="p2", cluster="c2")

    first = run([e1, e2])
    second = run([e2, e1])

    assert first.model_dump(exclude={"revision_history", "logical_timestamp"}) == (
        second.model_dump(exclude={"revision_history", "logical_timestamp"})
    )
