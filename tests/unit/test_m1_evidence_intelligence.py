from datetime import datetime, timezone

import pytest

from backend.core.config import SAFERConfig
from backend.core.exceptions import SAFERContractError
from backend.core.models import EvidenceRecord, EvidenceType
from backend.evidence.evidence_intelligence import (
    EvidenceAssessmentStatus,
    EvidenceIntelligence,
)


NOW = datetime(2026, 12, 19, tzinfo=timezone.utc)


def make_evidence(
    evidence_id: str,
    value: float,
    *,
    agent: str = "agent-a",
    provenance: str | None = None,
    evidence_type: EvidenceType = EvidenceType.INDEPENDENT,
    lineage: list[str] | None = None,
    cluster: str | None = None,
    metadata: dict | None = None,
) -> EvidenceRecord:
    return EvidenceRecord(
        id=evidence_id,
        value=value,
        metadata=metadata or {},
        reporting_agent_id=agent,
        provenance_source=provenance or f"source-{evidence_id}",
        timestamp=NOW,
        evidence_type=evidence_type,
        parent_evidence_ids=[],
        lineage_ids=lineage or [],
        reference_cluster_id=cluster,
    )


def test_normal_observation():
    target = make_evidence("target", 10.0)
    refs = [
        make_evidence("r1", 9.0),
        make_evidence("r2", 10.0),
        make_evidence("r3", 11.0),
    ]
    assessment = EvidenceIntelligence().assess(target, refs)

    assert assessment.status is EvidenceAssessmentStatus.NORMAL
    assert assessment.anomaly_score is not None
    assert assessment.anomaly_score < 3.5
    assert assessment.reference_count == 3


def test_clear_outlier():
    target = make_evidence("target", 100.0)
    refs = [
        make_evidence("r1", 10.0),
        make_evidence("r2", 10.0),
        make_evidence("r3", 10.0),
    ]
    assessment = EvidenceIntelligence().assess(target, refs)

    assert assessment.status is EvidenceAssessmentStatus.ANOMALOUS
    assert assessment.anomaly_score > 3.5
    assert "not proof" in assessment.explanation


def test_insufficient_reference_observations():
    target = make_evidence("target", 10.0)
    refs = [
        make_evidence("r1", 10.0),
        make_evidence("r2", 10.0),
    ]
    assessment = EvidenceIntelligence().assess(target, refs)

    assert assessment.status is EvidenceAssessmentStatus.INSUFFICIENT_REFERENCE
    assert assessment.reference_count == 2
    assert assessment.mad is None
    assert "3" in assessment.explanation


def test_zero_mad_is_numerically_stable():
    target = make_evidence("target", 10.0)
    refs = [
        make_evidence("r1", 10.0),
        make_evidence("r2", 10.0),
        make_evidence("r3", 10.0),
    ]
    assessment = EvidenceIntelligence().assess(target, refs)

    assert assessment.mad == 0.0
    assert assessment.denominator is not None
    assert assessment.denominator >= 1e-9 * 1.4826
    assert assessment.anomaly_score == 0.0


def test_sensor_uncertainty_is_used_as_scale():
    target = make_evidence("target", 10.0, metadata={"sensor_sigma": 100.0})
    refs = [
        make_evidence("r1", 10.0),
        make_evidence("r2", 10.0),
        make_evidence("r3", 10.0),
    ]
    assessment = EvidenceIntelligence().assess(target, refs)

    assert assessment.sensor_sigma == 100.0
    assert assessment.denominator == pytest.approx(148.26)
    assert assessment.status is EvidenceAssessmentStatus.NORMAL


def test_copied_and_derived_evidence_are_excluded():
    intelligence = EvidenceIntelligence()
    copied = make_evidence(
        "copy",
        10.0,
        evidence_type=EvidenceType.COPIED,
        lineage=["original-lineage"],
    )
    derived = make_evidence(
        "derived",
        11.0,
        evidence_type=EvidenceType.DERIVED,
        lineage=["original-lineage"],
    )
    independent = make_evidence("independent", 10.0)

    assessment = intelligence.assess(copied, [copied, independent])
    grouping = intelligence.assess_independence([copied, derived, independent])

    assert assessment.status is EvidenceAssessmentStatus.NORMAL
    assert grouping["excluded"] == ["copy", "derived"]
    assert grouping["independent"] == ["independent"]


def test_shared_lineage_is_correlated():
    intelligence = EvidenceIntelligence()
    records = [
        make_evidence("r1", 10.0, lineage=["lineage-a"]),
        make_evidence("r2", 11.0, lineage=["lineage-a"]),
    ]
    grouping = intelligence.assess_independence(records)

    assert grouping["independent"] == []
    assert grouping["correlated"] == ["r1", "r2"]


def test_shared_provenance_does_not_create_independence_across_agents():
    intelligence = EvidenceIntelligence()
    records = [
        make_evidence("r1", 10.0, agent="agent-a", provenance="shared-source"),
        make_evidence("r2", 10.1, agent="agent-b", provenance="shared-source"),
    ]
    grouping = intelligence.assess_independence(records)

    assert grouping["independent"] == []
    assert grouping["correlated"] == ["r1", "r2"]


def test_distinct_agents_with_distinct_provenance_are_independent():
    intelligence = EvidenceIntelligence()
    records = [
        make_evidence("r1", 10.0, agent="agent-a", provenance="source-a"),
        make_evidence("r2", 10.1, agent="agent-b", provenance="source-b"),
    ]
    grouping = intelligence.assess_independence(records)

    assert grouping["independent"] == ["r1", "r2"]
    assert grouping["correlated"] == []


def test_material_conflict_is_distinct_from_anomaly():
    target = make_evidence("target", 5.0)
    refs = [
        make_evidence("r1", 5.0),
        make_evidence("r2", 5.0),
        make_evidence("r3", 10.0),
        make_evidence("r4", 10.0),
    ]
    assessment = EvidenceIntelligence().assess(target, refs)

    assert assessment.status is EvidenceAssessmentStatus.CONFLICTING
    assert assessment.conflicting_evidence_ids
    assert "tolerance" in assessment.explanation


def test_configurable_conflict_and_anomaly_thresholds():
    config = SAFERConfig(
        mad={"anomaly_threshold": 10.0},
        conflict={"absolute_tolerance": 20.0, "relative_tolerance": 0.0},
    )
    target = make_evidence(
        "target",
        10.0,
        metadata={"sensor_sigma": 100.0},
    )
    refs = [
        make_evidence("r1", 20.0),
        make_evidence("r2", 20.0),
        make_evidence("r3", 20.0),
    ]
    assessment = EvidenceIntelligence(config).assess(target, refs)

    assert assessment.status is EvidenceAssessmentStatus.NORMAL
    assert assessment.diagnostics["anomaly_threshold"] == 10.0


def test_invalid_evidence_is_rejected():
    intelligence = EvidenceIntelligence()
    with pytest.raises(SAFERContractError):
        intelligence.validate_evidence({"id": "missing-fields"})


def test_nonfinite_value_is_rejected():
    intelligence = EvidenceIntelligence()
    record = {
        "id": "nan",
        "value": float("nan"),
        "metadata": {},
        "reporting_agent_id": "agent-a",
        "provenance_source": "source-a",
        "timestamp": NOW,
        "evidence_type": EvidenceType.INDEPENDENT,
        "parent_evidence_ids": [],
        "lineage_ids": [],
        "reference_cluster_id": None,
    }
    with pytest.raises(SAFERContractError):
        intelligence.validate_evidence(record)


def test_assessment_is_deterministic():
    target = make_evidence("target", 10.0)
    refs = [
        make_evidence("r3", 11.0),
        make_evidence("r1", 9.0),
        make_evidence("r2", 10.0),
    ]
    intelligence = EvidenceIntelligence()

    first = intelligence.assess(target, refs)
    second = intelligence.assess(target, list(reversed(refs)))

    assert first == second
