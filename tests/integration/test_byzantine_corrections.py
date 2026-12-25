from __future__ import annotations

from datetime import datetime, timezone

from backend.core.config import SAFERConfig
from backend.core.models import (
    EvidenceRecord,
    EvidenceType,
    ValidationOutcome,
    ValidationRecord,
    ValidationSource,
)
from backend.engine.safer_engine import SAFEREngine
from backend.evidence.evidence_intelligence import (
    EvidenceAssessmentStatus,
    EvidenceIntelligence,
)
from backend.trust.trust_manager import TrustProcessingContext
from evaluation.benchmarks.byzantine_benchmark import _build_trust_states


NOW = datetime(2026, 12, 24, tzinfo=timezone.utc)


def evidence(
    evidence_id: str,
    value: float,
    agent: str,
    *,
    lineage: str,
    cluster: str,
    provenance: str,
    evidence_type: EvidenceType = EvidenceType.INDEPENDENT,
) -> EvidenceRecord:
    return EvidenceRecord(
        id=evidence_id,
        value=value,
        metadata={"uncertainty": 1.0, "sensor_sigma": 1.0},
        reporting_agent_id=agent,
        provenance_source=provenance,
        timestamp=NOW,
        evidence_type=evidence_type,
        lineage_ids=[lineage],
        reference_cluster_id=cluster,
    )


def trust_state(engine: SAFEREngine, agent_id: str):
    state = engine.get_trust_state(agent_id)
    state.alpha = 9.0
    state.beta = 1.0
    state.independent_positive_count = 10
    state.independent_negative_count = 0
    state.eligibility = state.eligibility
    return state


def test_honest_correlated_observations_can_be_assessed_normally():
    target = evidence(
        "target", 50.0, "honest-a",
        lineage="legitimate-sensor",
        cluster="sensor-cluster",
        provenance="source-a",
    )
    refs = [
        target,
        evidence(
            "honest-b", 50.5, "honest-b",
            lineage="legitimate-sensor",
            cluster="sensor-cluster",
            provenance="source-b",
        ),
        evidence(
            "honest-c", 49.5, "honest-c",
            lineage="legitimate-sensor",
            cluster="sensor-cluster",
            provenance="source-c",
        ),
    ]

    assessment = EvidenceIntelligence().assess(target, refs)

    assert assessment.status in (
        EvidenceAssessmentStatus.NORMAL,
        EvidenceAssessmentStatus.INSUFFICIENT_REFERENCE,
    )
    assert "robust_consensus" in assessment.explanation or "independent" in assessment.explanation.lower()


def test_malicious_copied_evidence_is_excluded():
    copied = evidence(
        "copied", 80.0, "malicious-a",
        lineage="copied-lineage",
        cluster="copied-cluster",
        provenance="copied-source",
        evidence_type=EvidenceType.COPIED,
    )
    honest = evidence(
        "honest", 50.0, "honest-a",
        lineage="honest-lineage",
        cluster="honest-cluster",
        provenance="honest-source",
    )
    assessment = EvidenceIntelligence().assess(copied, [copied, honest])

    assert assessment.status is EvidenceAssessmentStatus.NORMAL
    assert "copied" in assessment.explanation.lower() or assessment.excluded_copied_or_derived_ids


def test_shared_lineage_malicious_evidence_remains_distinguishable():
    malicious = evidence(
        "malicious", 70.0, "malicious-a",
        lineage="shared-malicious-lineage",
        cluster="shared-malicious-cluster",
        provenance="shared-malicious-source",
    )
    honest = [
        evidence(
            f"honest-{index}", 50.0 + index * 0.1, f"honest-{index}",
            lineage=f"honest-lineage-{index}",
            cluster=f"honest-cluster-{index}",
            provenance=f"honest-source-{index}",
        )
        for index in range(3)
    ]

    assessment = EvidenceIntelligence().assess(malicious, [malicious, *honest])

    assert assessment.status in (
        EvidenceAssessmentStatus.ANOMALOUS,
        EvidenceAssessmentStatus.CONFLICTING,
    )


def test_independent_false_target_is_anomalous():
    target = evidence(
        "false", 90.0, "malicious",
        lineage="false-lineage",
        cluster="false-cluster",
        provenance="false-source",
    )
    honest = [
        evidence(
            f"honest-{index}", 50.0, f"honest-{index}",
            lineage=f"lineage-{index}",
            cluster=f"cluster-{index}",
            provenance=f"source-{index}",
        )
        for index in range(4)
    ]
    assessment = EvidenceIntelligence().assess(target, [target, *honest])

    assert assessment.status in (
        EvidenceAssessmentStatus.ANOMALOUS,
        EvidenceAssessmentStatus.CONFLICTING,
    )


def test_high_confidence_manipulated_evidence_is_not_auto_trusted():
    record = evidence(
        "manipulated", 75.0, "malicious",
        lineage="manipulated-lineage",
        cluster="manipulated-cluster",
        provenance="manipulated-source",
    )
    record.metadata["uncertainty"] = 0.05
    honest = [
        evidence(
            f"honest-{index}", 50.0, f"honest-{index}",
            lineage=f"lineage-{index}",
            cluster=f"cluster-{index}",
            provenance=f"source-{index}",
        )
        for index in range(4)
    ]
    assessment = EvidenceIntelligence().assess(record, [record, *honest])

    assert assessment.status in (
        EvidenceAssessmentStatus.ANOMALOUS,
        EvidenceAssessmentStatus.CONFLICTING,
    )


def test_all_copied_evidence_returns_insufficient_without_silent_estimate():
    engine = SAFEREngine(SAFERConfig())
    records = [
        evidence(
            f"copied-{index}", 80.0, f"malicious-{index}",
            lineage="shared-copy",
            cluster="shared-copy",
            provenance="shared-copy",
            evidence_type=EvidenceType.COPIED,
        )
        for index in range(3)
    ]
    for record in records:
        engine.submit_evidence(record)
    decision = engine.reconcile(NOW)

    assert decision.estimate is None
    assert decision.status.value in ("INSUFFICIENT", "INFEASIBLE")


def test_duplicate_validation_is_rejected():
    engine = SAFEREngine()
    validation = ValidationRecord(
        id="duplicate-validation",
        target_agent_id="agent-a",
        validation_source=ValidationSource.CLUSTER_AGREEMENT,
        outcome=ValidationOutcome.POSITIVE,
        lineage_ids=["lineage-a"],
        reference_cluster_id="cluster-b",
        timestamp=NOW,
    )
    context = TrustProcessingContext(
        validator_agent_id="validator-a",
        validator_sensor_type="optical",
        evaluated_agent_cluster_id="cluster-a",
        reference_cluster_ids=["cluster-b", "cluster-c"],
    )

    first = engine.submit_validation(validation, context=context)
    second = engine.submit_validation(validation, context=context)

    assert first.accepted is True
    assert second.accepted is False


def test_delayed_validation_is_not_discarded_by_timestamp():
    engine = SAFEREngine()
    validation = ValidationRecord(
        id="delayed-validation",
        target_agent_id="agent-a",
        validation_source=ValidationSource.CLUSTER_AGREEMENT,
        outcome=ValidationOutcome.POSITIVE,
        lineage_ids=["lineage-delayed"],
        reference_cluster_id="cluster-b",
        timestamp=NOW,
    )
    context = TrustProcessingContext(
        validator_agent_id="validator-a",
        validator_sensor_type="optical",
        evaluated_agent_cluster_id="cluster-a",
        reference_cluster_ids=["cluster-b", "cluster-c"],
    )

    result = engine.submit_validation(validation, context=context)
    state = engine.get_trust_state("agent-a")

    assert result.accepted is True
    assert state.alpha == 1.0


def test_trust_observed_validation_does_not_receive_malicious_labels():
    records = [
        evidence(
            f"record-{index}", 50.0 + index * 0.1, f"agent-{index}",
            lineage=f"lineage-{index}",
            cluster=f"cluster-{index}",
            provenance=f"source-{index}",
        )
        for index in range(5)
    ]

    engine, predicted = _build_trust_states(
        records,
        seed=42,
        history_count=10,
    )

    assert engine.config.trust.ground_truth_enabled is False
    assert set(predicted) == {record.reporting_agent_id for record in records}
    for agent_id in predicted:
        history = engine.m2.get_history(agent_id)
        assert all(
            event.source is ValidationSource.CLUSTER_AGREEMENT
            for event in history.events
        )


def test_mixed_honest_and_malicious_evidence_is_split():
    honest = [
        evidence(
            f"honest-{index}", 50.0 + index * 0.1, f"honest-{index}",
            lineage=f"honest-lineage-{index}",
            cluster=f"honest-cluster-{index}",
            provenance=f"honest-source-{index}",
        )
        for index in range(4)
    ]
    malicious = evidence(
        "malicious", 90.0, "malicious",
        lineage="malicious-lineage",
        cluster="malicious-cluster",
        provenance="malicious-source",
    )

    engine = SAFEREngine(SAFERConfig())
    for record in [*honest, malicious]:
        state = trust_state(engine, record.reporting_agent_id)
        engine.m2._states[record.reporting_agent_id] = state
        engine.submit_evidence(record)
    decision = engine.reconcile(NOW)

    assert "malicious" in decision.excluded
    assert any(
        evidence_id.startswith("honest")
        for evidence_id in decision.contributing_evidence_ids
    )
