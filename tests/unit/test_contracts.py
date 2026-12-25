from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from backend.core.config import ConflictConfig, LibraConfig, MADConfig, SAFERConfig, TrustConfig
from backend.core.models import (
    AgentTrustState,
    DecisionStatus,
    EligibilityCategory,
    EvidenceRecord,
    EvidenceType,
    ReconciliationDecision,
    RevisionRecord,
    ValidationOutcome,
    ValidationRecord,
    ValidationSource,
)


def evidence(**overrides):
    data = {
        "id": "e-1",
        "value": 1.25,
        "metadata": {"unit": "m", "sensor": "s-1"},
        "reporting_agent_id": "agent-a",
        "provenance_source": "sensor-1",
        "timestamp": datetime(2026, 12, 19, tzinfo=timezone.utc),
        "evidence_type": EvidenceType.INDEPENDENT,
        "parent_evidence_ids": [],
        "lineage_ids": ["lineage-1"],
        "reference_cluster_id": "cluster-1",
    }
    data.update(overrides)
    return EvidenceRecord(**data)


def test_evidence_validation_and_serialization():
    record = evidence()
    assert record.reporting_agent_id == "agent-a"
    assert record.provenance_source == "sensor-1"
    assert EvidenceType(record.evidence_type) is EvidenceType.INDEPENDENT
    assert EvidenceRecord.model_validate_json(record.model_dump_json()) == record


def test_evidence_enum_and_ids_validation():
    assert [item.value for item in EvidenceType] == [
        "INDEPENDENT",
        "COPIED",
        "DERIVED",
    ]
    with pytest.raises(ValidationError):
        evidence(parent_evidence_ids=["p", "p"])


def test_validation_record_serialization_and_enums():
    record = ValidationRecord(
        id="v-1",
        target_agent_id="agent-a",
        validation_source=ValidationSource.GROUND_TRUTH,
        outcome=ValidationOutcome.POSITIVE,
        lineage_ids=["lineage-1"],
        reference_cluster_id="cluster-1",
        timestamp=datetime(2026, 12, 19, tzinfo=timezone.utc),
    )
    assert record.processed is False
    assert ValidationSource(record.validation_source) is ValidationSource.GROUND_TRUTH
    assert ValidationOutcome(record.outcome) is ValidationOutcome.POSITIVE
    assert ValidationRecord.model_validate_json(record.model_dump_json()) == record


def test_validation_enum_values():
    assert [item.value for item in ValidationSource] == [
        "CLUSTER_AGREEMENT",
        "INDEPENDENT_EVIDENCE",
        "GROUND_TRUTH",
        "NONE",
    ]
    assert [item.value for item in ValidationOutcome] == [
        "POSITIVE",
        "NEGATIVE",
    ]


def test_agent_trust_beta_initialization_and_tracking():
    state = AgentTrustState(agent_id="agent-a")
    assert state.alpha == 1.0
    assert state.beta == 1.0
    assert state.expected_trust == 0.5
    assert state.eligibility is EligibilityCategory.INSUFFICIENT_HISTORY


def test_reconciliation_contract_serialization_and_statuses():
    timestamp = datetime(2026, 12, 19, tzinfo=timezone.utc)
    revision = RevisionRecord(
        revision_number=1,
        previous_estimate=1.0,
        new_estimate=1.2,
        logical_timestamp=timestamp,
        reason="new independent evidence",
        changed_evidence_ids=["e-1"],
    )
    decision = ReconciliationDecision(
        decision_id="d-1",
        estimate=1.2,
        status=DecisionStatus.PROVISIONAL,
        uncertainty=0.1,
        contributing_evidence_ids=["e-1"],
        allocations={"agent-a": 1.0},
        logical_timestamp=timestamp,
        revision=1,
        revision_history=[revision],
        excluded=[],
        explanation="Provisional estimate",
        clusters=["cluster-1"],
        n_independent_clusters=1,
        diagnostics={"sample_count": 1},
        schema_version="1.0",
    )
    assert [item.value for item in DecisionStatus] == [
        "CONFIDENT",
        "PROVISIONAL",
        "INSUFFICIENT",
        "INFEASIBLE",
    ]
    assert decision.uncertainty == 0.1
    assert ReconciliationDecision.model_validate_json(decision.model_dump_json()) == decision


def test_provisional_config_defaults():
    mad = MADConfig()
    assert mad.minimum_reference_count == 3
    assert mad.epsilon == 1e-9
    assert mad.anomaly_threshold == 3.5
    assert mad.default_sensor_sigma == 0.0

    trust = TrustConfig()
    assert trust.minimum_validation_count == 10
    assert trust.eligible_trust_threshold == 0.70
    assert trust.ineligible_trust_threshold == 0.50

    conflict = ConflictConfig()
    assert conflict.absolute_tolerance == 1e-9
    assert conflict.relative_tolerance == 0.10
    libra = LibraConfig()
    assert libra.minimum_independent_clusters == 2
    assert libra.maximum_cluster_share == 0.50

    config = SAFERConfig()
    assert config == SAFERConfig(
        mad=MADConfig(),
        trust=TrustConfig(),
        conflict=ConflictConfig(),
    )


def test_trust_threshold_configuration_validation():
    TrustConfig(minimum_validation_count=10)
    with pytest.raises(ValidationError):
        TrustConfig(
            eligible_trust_threshold=0.49,
            ineligible_trust_threshold=0.50,
        )
