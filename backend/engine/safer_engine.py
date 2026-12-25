"""In-memory orchestration for Module B SAFER.

The engine is intentionally not a transport or consensus implementation.  It
coordinates M1 assessment, M2 explicit validation processing, and M4
reconciliation while preserving evidence timestamps separately from logical
processing timestamps.
"""

from __future__ import annotations

from datetime import datetime
import math
import statistics
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.core.config import SAFERConfig
from backend.core.exceptions import SAFERContractError
from backend.core.models import (
    AgentTrustState,
    EvidenceRecord,
    EvidenceType,
    ReconciliationDecision,
    ValidationOutcome,
    ValidationRecord,
    ValidationSource,
)
from backend.evidence.evidence_intelligence import (
    EvidenceAssessment,
    EvidenceAssessmentStatus,
    EvidenceIntelligence,
)
from backend.trust.trust_manager import (
    IndependentValidatorEvidence,
    TrustHistory,
    TrustManager,
    TrustProcessingContext,
    TrustUpdateResult,
)
from backend.reconciliation.libra import LibraReconciler
from backend.persistence.manager import PersistenceManager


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

    def __init__(
        self,
        config: SAFERConfig | None = None,
        persistence: PersistenceManager | None = None,
    ) -> None:
        self.config = config or SAFERConfig()
        self.persistence = persistence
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
        if self.persistence is not None:
            self.persistence.persist_evidence(record)
            self.persistence.persist_assessment(record.id, assessment)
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
        if record.validation_source is ValidationSource.INDEPENDENT_EVIDENCE:
            try:
                context = self._verify_independent_validation(record, context)
            except SAFERContractError as exc:
                self._rejected_inputs[record.id] = str(exc)
                raise
        result = self.m2.process_validation_detailed(
            record.target_agent_id,
            record,
            context=context,
        )
        if self.persistence is not None:
            context_payload = (
                context.model_dump(mode="json")
                if hasattr(context, "model_dump")
                else dict(context or {})
            )
            self.persistence.persist_validation(
                record,
                result.reason,
                context_payload,
            )
            state = result.state
            self.persistence.persist_trust_event(
                record.target_agent_id,
                state.alpha,
                state.beta,
                state.expected_trust,
                {
                    "validation_id": record.id,
                    "reason": result.reason,
                    "accepted": result.accepted,
                },
            )
        return result

    def submit_independent_validation(
        self,
        subject_evidence_id: str,
        reference_evidence_ids: list[str],
        *,
        logical_timestamp: datetime,
    ) -> TrustUpdateResult:
        """Validate one report from distinct, current sensor observations."""
        subject = self._evidence.get(subject_evidence_id)
        if subject is None:
            raise SAFERContractError(
                f"Independent validation subject {subject_evidence_id!r} "
                "is not accepted evidence"
            )
        if (
            len(reference_evidence_ids) != len(set(reference_evidence_ids))
            or subject_evidence_id in reference_evidence_ids
        ):
            raise SAFERContractError(
                "Independent validation references must be unique and exclude "
                "the subject evidence"
            )

        validators = [
            self._evidence[evidence_id]
            for evidence_id in reference_evidence_ids
            if evidence_id in self._evidence
        ]
        if len(validators) != len(reference_evidence_ids):
            raise SAFERContractError(
                "Independent validation references must already be accepted evidence"
            )
        if any(
            validator.reference_cluster_id is None
            or not validator.metadata.get("sensor_type")
            for validator in validators
        ):
            raise SAFERContractError(
                "Independent validation references require sensor modality and "
                "reference-cluster metadata"
            )

        context = TrustProcessingContext(
            subject_evidence_id=subject_evidence_id,
            evaluated_agent_cluster_id=subject.metadata.get("target_id"),
            independent_validators=[
                IndependentValidatorEvidence(
                    agent_id=validator.reporting_agent_id,
                    sensor_type=str(validator.metadata.get("sensor_type", "")),
                    evidence_id=validator.id,
                    reference_cluster_id=validator.reference_cluster_id or "",
                )
                for validator in validators
            ],
        )
        outcome = self._independent_validation_outcome(subject, validators)
        validation = ValidationRecord(
            id=f"independent-validation:{subject.id}",
            target_agent_id=subject.reporting_agent_id,
            validation_source=ValidationSource.INDEPENDENT_EVIDENCE,
            outcome=outcome,
            lineage_ids=sorted([subject.id, *reference_evidence_ids]),
            reference_cluster_id=f"independent-validation:{subject.id}",
            timestamp=logical_timestamp,
        )
        return self.submit_validation(validation, context=context)

    def _verify_independent_validation(
        self,
        validation: ValidationRecord,
        context: TrustProcessingContext | dict[str, Any] | None,
    ) -> TrustProcessingContext:
        processing_context = (
            TrustProcessingContext.model_validate(context)
            if isinstance(context, dict)
            else context or TrustProcessingContext()
        )
        subject_id = processing_context.subject_evidence_id
        if subject_id is None:
            raise SAFERContractError(
                "Independent validation requires an accepted subject evidence ID"
            )
        subject = self._evidence.get(subject_id)
        if subject is None or subject.reporting_agent_id != validation.target_agent_id:
            raise SAFERContractError(
                "Independent validation subject must be accepted evidence from "
                "the validation target"
            )
        if subject.evidence_type is not EvidenceType.INDEPENDENT:
            raise SAFERContractError(
                "Copied or derived evidence cannot be independently validated"
            )

        validators = processing_context.independent_validators
        references = [self._evidence.get(item.evidence_id) for item in validators]
        if any(reference is None for reference in references):
            raise SAFERContractError(
                "Independent validation references must be accepted evidence"
            )
        reference_records = [reference for reference in references if reference is not None]
        if any(
            reference.evidence_type is not EvidenceType.INDEPENDENT
            for reference in reference_records
        ):
            raise SAFERContractError(
                "Copied or derived evidence cannot serve as independent references"
            )
        if set(validation.lineage_ids) != {
            subject.id,
            *(reference.id for reference in reference_records),
        }:
            raise SAFERContractError(
                "Independent validation lineage must identify its subject and "
                "all reference evidence exactly"
            )
        if validation.id != f"independent-validation:{subject.id}":
            raise SAFERContractError(
                "Independent validation ID must be derived from its subject evidence"
            )
        if validation.reference_cluster_id != f"independent-validation:{subject.id}":
            raise SAFERContractError(
                "Independent validation reference cluster must be derived from "
                "its subject evidence"
            )

        subject_target = subject.metadata.get("target_id")
        subject_tick = subject.metadata.get("tick")
        if subject_target is None or subject_tick is None:
            raise SAFERContractError(
                "Independent validation subject lacks target or tick metadata"
            )
        for validator, reference in zip(validators, reference_records):
            if (
                validator.agent_id != reference.reporting_agent_id
                or validator.sensor_type
                != str(reference.metadata.get("sensor_type", ""))
                or validator.reference_cluster_id != reference.reference_cluster_id
                or reference.metadata.get("target_id") != subject_target
                or reference.metadata.get("tick") != subject_tick
                or reference.reporting_agent_id == subject.reporting_agent_id
            ):
                raise SAFERContractError(
                    "Independent validation references must be matching, distinct "
                    "agents' observations of the same target and tick"
                )

        reference_ids = [record.id for record in reference_records]
        independence = self.m1.assess_independence(reference_records)
        if set(independence["independent"]) != set(reference_ids):
            raise SAFERContractError(
                "Correlated reference evidence cannot validate a report"
            )
        if any(
            self.m1.are_correlated(subject, reference)
            for reference in reference_records
        ):
            raise SAFERContractError(
                "Subject and reference evidence are correlated"
            )
        for reference in reference_records:
            assessment = self.m1.assess(reference, self._ordered_evidence())
            if assessment.status is not EvidenceAssessmentStatus.NORMAL:
                raise SAFERContractError(
                    "Independent validation requires M1-NORMAL reference evidence"
                )

        if validation.outcome is not self._independent_validation_outcome(
            subject, reference_records
        ):
            raise SAFERContractError(
                "Independent validation outcome does not match the observed evidence"
            )
        return processing_context

    @staticmethod
    def _independent_validation_outcome(
        subject: EvidenceRecord,
        references: list[EvidenceRecord],
    ) -> ValidationOutcome:
        if not references:
            raise SAFERContractError(
                "Independent validation requires reference evidence"
            )
        reference_median = statistics.median(record.value for record in references)
        try:
            sensor_sigma = float(subject.metadata.get("sensor_sigma", 0.0))
        except (TypeError, ValueError):
            sensor_sigma = 0.0
        tolerance = max(
            sensor_sigma,
            0.10 * max(abs(subject.value), abs(reference_median), 1.0),
        )
        if (
            not math.isfinite(subject.value)
            or not math.isfinite(reference_median)
            or not math.isfinite(tolerance)
        ):
            raise SAFERContractError(
                "Independent validation values and tolerances must be finite"
            )
        return (
            ValidationOutcome.POSITIVE
            if abs(subject.value - reference_median) <= tolerance
            else ValidationOutcome.NEGATIVE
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
        if self.persistence is not None:
            self.persistence.persist_decision(decision)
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
