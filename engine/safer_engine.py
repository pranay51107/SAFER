"""In-memory orchestration for Module B SAFER.

The engine is intentionally not a transport or consensus implementation.  It
coordinates M1 assessment, M2 explicit validation processing, and M4
reconciliation while preserving evidence timestamps separately from logical
processing timestamps.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from core.config import SAFERConfig
from core.exceptions import SAFERContractError
from core.models import (
    AgentTrustState,
    EvidenceRecord,
    ReconciliationDecision,
    ValidationRecord,
)
from m1.evidence_intelligence import (
    EvidenceAssessment,
    EvidenceIntelligence,
)
from m2.trust_manager import (
    TrustHistory,
    TrustManager,
    TrustProcessingContext,
    TrustUpdateResult,
)
from m4.libra import LibraReconciler


class EvidenceSubmissionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accepted: bool
    evidence_id: str
    duplicate: bool = False
    assessment: EvidenceAssessment | None = None
    reason: str


class SAFERSnapshot(BaseModel):
    """Serializable in-memory state snapshot."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    evidence: list[EvidenceRecord] = Field(default_factory=list)
    assessments: dict[str, EvidenceAssessment] = Field(default_factory=dict)
    trust_histories: list[TrustHistory] = Field(default_factory=list)
    latest_decision: ReconciliationDecision | None = None
    rejected_inputs: dict[str, str] = Field(default_factory=dict)


class SAFEREngine:
    """Central in-memory coordinator for SAFER M1, M2, and M4."""

    def __init__(self, config: SAFERConfig | None = None) -> None:
        self.config = config or SAFERConfig()
        self.m1 = EvidenceIntelligence(self.config)
        self.m2 = TrustManager(self.config)
        self.m4 = LibraReconciler(self.config)
        self._evidence: dict[str, EvidenceRecord] = {}
        self._assessments: dict[str, EvidenceAssessment] = {}
        self._latest_decision: ReconciliationDecision | None = None
        self._rejected_inputs: dict[str, str] = {}

    def submit_evidence(
        self,
        evidence: EvidenceRecord | dict[str, Any],
    ) -> EvidenceSubmissionResult:
        try:
            record = EvidenceRecord.model_validate(evidence)
        except Exception as exc:
            evidence_id = (
                evidence.get("id", "<invalid>")
                if isinstance(evidence, dict)
                else "<invalid>"
            )
            reason = f"Invalid evidence record: {exc}"
            self._rejected_inputs[str(evidence_id)] = reason
            raise SAFERContractError(reason) from exc

        try:
            record = self.m1.validate_evidence(record)
        except SAFERContractError as exc:
            reason = str(exc)
            self._rejected_inputs[record.id] = reason
            raise
        if record.id in self._evidence:
            result = EvidenceSubmissionResult(
                accepted=False,
                evidence_id=record.id,
                duplicate=True,
                assessment=self._assessments.get(record.id),
                reason="Duplicate evidence ID; existing evidence was preserved",
            )
            self._rejected_inputs[result.evidence_id] = result.reason
            return result

        self._evidence[record.id] = record
        records = self._ordered_evidence()
        assessment = self.m1.assess(record, records)
        self._assessments[record.id] = assessment
        return EvidenceSubmissionResult(
            accepted=True,
            evidence_id=record.id,
            assessment=assessment,
            reason="Evidence accepted and assessed",
        )

    def submit_validation(
        self,
        validation: ValidationRecord | dict[str, Any],
        context: TrustProcessingContext | dict[str, Any] | None = None,
    ) -> TrustUpdateResult:
        try:
            record = ValidationRecord.model_validate(validation)
        except Exception as exc:
            raise SAFERContractError(f"Invalid validation record: {exc}") from exc
        return self.m2.process_validation_detailed(
            record.target_agent_id,
            record,
            context=context,
        )

    def reconcile(
        self,
        logical_timestamp: datetime,
    ) -> ReconciliationDecision:
        evidence = self._ordered_evidence()
        trust = self.get_trust_states()

        for record in evidence:
            self._assessments[record.id] = self.m1.assess(record, evidence)

        decision = self.m4.reconcile(
            evidence=evidence,
            trust=trust,
            logical_timestamp=logical_timestamp,
            previous=self._latest_decision,
        )
        self._latest_decision = decision
        return decision

    def get_latest_decision(self) -> ReconciliationDecision | None:
        return (
            self._latest_decision.model_copy(deep=True)
            if self._latest_decision is not None
            else None
        )

    def get_assessment(self, evidence_id: str) -> EvidenceAssessment | None:
        assessment = self._assessments.get(evidence_id)
        return assessment.model_copy(deep=True) if assessment is not None else None

    def get_assessments(self) -> dict[str, EvidenceAssessment]:
        return {
            evidence_id: assessment.model_copy(deep=True)
            for evidence_id, assessment in sorted(self._assessments.items())
        }

    def get_evidence(self) -> list[EvidenceRecord]:
        return [
            record.model_copy(deep=True)
            for record in self._ordered_evidence()
        ]

    def get_trust_state(self, agent_id: str) -> AgentTrustState:
        return self.m2.get_state(agent_id).model_copy(deep=True)

    def get_trust_states(self) -> dict[str, AgentTrustState]:
        return {
            agent_id: self.m2.get_state(agent_id).model_copy(deep=True)
            for agent_id in sorted(self.m2._states)
        }

    def get_rejected_inputs(self) -> dict[str, str]:
        return dict(sorted(self._rejected_inputs.items()))

    def _ordered_evidence(self) -> list[EvidenceRecord]:
        return [
            self._evidence[evidence_id]
            for evidence_id in sorted(self._evidence)
        ]

    def export_snapshot(self) -> SAFERSnapshot:
        trust_histories = [
            self.m2.get_history(agent_id)
            for agent_id in sorted(self.m2._states)
        ]
        return SAFERSnapshot(
            evidence=self.get_evidence(),
            assessments=self.get_assessments(),
            trust_histories=trust_histories,
            latest_decision=self.get_latest_decision(),
            rejected_inputs=self.get_rejected_inputs(),
        )

    def export_json(self) -> str:
        return self.export_snapshot().model_dump_json()

    def import_snapshot(
        self,
        snapshot: SAFERSnapshot | dict[str, Any],
    ) -> None:
        try:
            parsed = (
                snapshot
                if isinstance(snapshot, SAFERSnapshot)
                else SAFERSnapshot.model_validate(snapshot)
            )
        except Exception as exc:
            raise SAFERContractError(f"Invalid SAFER snapshot: {exc}") from exc

        self._evidence = {}
        self._assessments = {}
        self._rejected_inputs = dict(parsed.rejected_inputs)
        self.m2 = TrustManager(self.config)
        self.m4 = LibraReconciler(self.config)
        self._latest_decision = (
            parsed.latest_decision.model_copy(deep=True)
            if parsed.latest_decision is not None
            else None
        )

        for record in parsed.evidence:
            accepted = self.submit_evidence(record)
            if not accepted.accepted and not accepted.duplicate:
                raise SAFERContractError(
                    f"Snapshot evidence ID {record.id} was rejected"
                )

        for history in parsed.trust_histories:
            self.m2.import_history(history)

        for evidence_id, assessment in parsed.assessments.items():
            if evidence_id in self._evidence:
                self._assessments[evidence_id] = assessment.model_copy(deep=True)

        if parsed.latest_decision is not None:
            evidence = self._ordered_evidence()
            trust = self.get_trust_states()
            if evidence:
                self.m4.reconcile(
                    evidence=evidence,
                    trust=trust,
                    logical_timestamp=parsed.latest_decision.logical_timestamp,
                    previous=parsed.latest_decision,
                )

    def import_json(self, payload: str) -> None:
        try:
            snapshot = SAFERSnapshot.model_validate_json(payload)
        except Exception as exc:
            raise SAFERContractError(f"Invalid SAFER snapshot JSON: {exc}") from exc
        self.import_snapshot(snapshot)
