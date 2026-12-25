"""Pydantic data models shared by SAFER components.

Lineage is a set of identifiers for the source and prior evidence records that
contributed to a record.  It is intentionally more precise than a reporter
identity: copied or derived evidence carries lineage to its originals, while
independent evidence is defined as evidence that has independent provenance
and does not share lineage or reference-cluster membership with another source.

This is the initial independence rule for the project:

1. Only INDEPENDENT evidence may be an independent source.
2. Provenance sources must be present and distinct.
3. Shared lineage identifiers or reference_cluster_id values indicate correlation.
4. Reporting agent identity and reference-cluster identity alone never create
   independence.

``uncertainty`` on reconciliation decisions is a single standard deviation.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class EvidenceType(str, Enum):
    INDEPENDENT = "INDEPENDENT"
    COPIED = "COPIED"
    DERIVED = "DERIVED"


class ValidationSource(str, Enum):
    CLUSTER_AGREEMENT = "CLUSTER_AGREEMENT"
    INDEPENDENT_EVIDENCE = "INDEPENDENT_EVIDENCE"
    GROUND_TRUTH = "GROUND_TRUTH"
    NONE = "NONE"


class ValidationOutcome(str, Enum):
    POSITIVE = "POSITIVE"
    NEGATIVE = "NEGATIVE"


class EligibilityCategory(str, Enum):
    ELIGIBLE = "ELIGIBLE"
    INELIGIBLE = "INELIGIBLE"
    INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"


class DecisionStatus(str, Enum):
    CONFIDENT = "CONFIDENT"
    PROVISIONAL = "PROVISIONAL"
    INSUFFICIENT = "INSUFFICIENT"
    INFEASIBLE = "INFEASIBLE"


class EvidenceRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    value: float
    metadata: dict[str, Any] = Field(default_factory=dict)
    reporting_agent_id: str = Field(min_length=1)
    provenance_source: str = Field(min_length=1)
    timestamp: datetime
    evidence_type: EvidenceType
    parent_evidence_ids: list[str] = Field(default_factory=list)
    lineage_ids: list[str] = Field(default_factory=list)
    reference_cluster_id: str | None = None

    @field_validator("parent_evidence_ids", "lineage_ids")
    @classmethod
    def unique_ids(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("IDs must be unique within the list")
        if any(not value for value in values):
            raise ValueError("IDs must not be empty")
        return values


class ValidationRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    target_agent_id: str = Field(min_length=1)
    validation_source: ValidationSource
    outcome: ValidationOutcome
    lineage_ids: list[str] = Field(default_factory=list)
    reference_cluster_id: str | None = None
    timestamp: datetime
    processed: bool = False

    @field_validator("lineage_ids")
    @classmethod
    def unique_lineage_ids(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("lineage_ids must contain unique IDs")
        if any(not value for value in values):
            raise ValueError("lineage IDs must not be empty")
        return values


class AgentTrustState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: str = Field(min_length=1)
    alpha: float = Field(default=1.0, gt=0.0)
    beta: float = Field(default=1.0, gt=0.0)
    independent_positive_count: int = Field(default=0, ge=0)
    independent_negative_count: int = Field(default=0, ge=0)
    processed_validation_ids: set[str] = Field(default_factory=set)
    accepted_validator_ids: set[str] = Field(default_factory=set)
    accepted_validator_modalities: set[str] = Field(default_factory=set)
    accepted_reference_clusters: set[str] = Field(default_factory=set)
    last_validation_timestamp: datetime | None = None
    eligibility: EligibilityCategory = EligibilityCategory.INSUFFICIENT_HISTORY

    @property
    def expected_trust(self) -> float:
        return self.alpha / (self.alpha + self.beta)


EligibilityResult = AgentTrustState


class RevisionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision_number: int = Field(ge=0)
    previous_estimate: float | None = None
    new_estimate: float
    logical_timestamp: datetime
    reason: str = Field(min_length=1)
    changed_evidence_ids: list[str] = Field(default_factory=list)


class ReconciliationDecision(BaseModel):
    """Frozen LIBRA reconciliation decision contract.

    ``uncertainty`` is the numeric estimate's standard deviation.  A null
    value means uncertainty could not be represented for the current status.
    """

    model_config = ConfigDict(extra="forbid")

    decision_id: str = Field(min_length=1)
    estimate: float | None = None
    status: DecisionStatus
    uncertainty: float | None = Field(default=None, ge=0.0)
    contributing_evidence_ids: list[str] = Field(default_factory=list)
    allocations: dict[str, float] = Field(default_factory=dict)
    logical_timestamp: datetime
    revision: int = Field(default=0, ge=0)
    revision_history: list[RevisionRecord] = Field(default_factory=list)
    excluded: list[str] = Field(default_factory=list)
    explanation: str = ""
    clusters: list[str] = Field(default_factory=list)
    n_independent_clusters: int = Field(default=0, ge=0)
    diagnostics: dict[str, Any] = Field(default_factory=dict)
    schema_version: str = "1.0"


class MeshSensorType(str, Enum):
    """Sensor identities used by the in-process communication mesh."""

    OPTICAL = "optical"
    THERMAL = "thermal"
    RADAR = "radar"


class MeshAttackType(str, Enum):
    """Synthetic mesh-agent conditions for simulation and dashboard state."""

    NONE = "none"
    SPOOFING = "spoofing"
    BYZANTINE = "byzantine"
    JAMMING = "jamming"


class MeshObservation(BaseModel):
    agent_id: str
    tick: int
    target_id: str
    estimated_pos: tuple[float, float]
    uncertainty_sigma: float
    sensor_type: MeshSensorType
    observation_id: str | None = None


class MeshNetworkMessage(BaseModel):
    sender_id: str
    receiver_id: str
    sent_tick: int
    deliver_tick: int
    observation: MeshObservation
    consensus_estimate: tuple[float, float] | None = None


class MeshAgentState(BaseModel):
    agent_id: str
    position: tuple[float, float]
    velocity: tuple[float, float]
    sensor_type: MeshSensorType
    sensor_range: float
    comm_range: float
    attack_type: MeshAttackType = MeshAttackType.NONE
    collective_estimate: tuple[float, float] | None = None
    trust_score: float = 1.0

