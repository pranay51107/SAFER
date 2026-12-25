"""M2 Dynamic Agent Trust Management.

This stage updates no trust from M1 anomalies or M4 decisions.  It uses only
explicit validation records and conservative independence checks.  Cluster
agreement is a provisional heuristic, never ground truth.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.core.config import SAFERConfig
from backend.core.exceptions import SAFERContractError
from backend.core.models import (
    AgentTrustState,
    EligibilityCategory,
    ValidationOutcome,
    ValidationRecord,
    ValidationSource,
)


class IndependentValidatorEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: str = Field(min_length=1)
    sensor_type: str = Field(min_length=1)
    evidence_id: str = Field(min_length=1)
    reference_cluster_id: str = Field(min_length=1)


class TrustProcessingContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claimant_agent_id: str | None = None
    evaluated_agent_cluster_id: str | None = None
    reference_cluster_ids: list[str] = Field(default_factory=list)
    evaluation_mode: str | None = None
    validator_agent_id: str | None = None
    validator_sensor_type: str | None = None
    subject_evidence_id: str | None = None
    independent_validators: list[IndependentValidatorEvidence] = Field(
        default_factory=list
    )
    delivered_tick: int | None = Field(default=None, ge=0)
    original_timestamp: datetime | None = None
    validation_age_ticks: int | None = Field(default=None, ge=0)
    stale_after_ticks: int | None = Field(default=None, ge=1)


class TrustHistoryEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    validation_id: str
    timestamp: datetime
    source: ValidationSource
    outcome: ValidationOutcome | None = None
    accepted: bool
    reason: str
    previous_trust: float
    new_trust: float
    lineage_ids: list[str] = Field(default_factory=list)
    reference_cluster_id: str | None = None


class TrustHistory(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: str
    state: AgentTrustState
    events: list[TrustHistoryEvent] = Field(default_factory=list)


class TrustUpdateResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: AgentTrustState
    accepted: bool
    reason: str
    diagnostics: dict[str, Any] = Field(default_factory=dict)


class TrustManager:
    """Manage per-agent Beta trust states and independent validation history."""

    def __init__(self, config: SAFERConfig | None = None) -> None:
        self.config = config or SAFERConfig()
        self._states: dict[str, AgentTrustState] = {}
        self._events: dict[str, list[TrustHistoryEvent]] = {}

    def get_state(self, agent_id: str) -> AgentTrustState:
        if agent_id not in self._states:
            self._states[agent_id] = AgentTrustState(agent_id=agent_id)
            self._events[agent_id] = []
        return self._states[agent_id]

    def get_history(self, agent_id: str) -> TrustHistory:
        return TrustHistory(
            agent_id=agent_id,
            state=self.get_state(agent_id).model_copy(deep=True),
            events=[event.model_copy(deep=True) for event in self._events.get(agent_id, [])],
        )

    def export_state(self, agent_id: str) -> dict[str, Any]:
        """Export a validated, JSON-serializable trust and history snapshot."""
        return self.get_history(agent_id).model_dump(mode="json")

    def export_json(self, agent_id: str) -> str:
        return self.get_history(agent_id).model_dump_json()

    def export_all_json(self) -> str:
        histories = [
            self.get_history(agent_id)
            for agent_id in sorted(self._states)
        ]
        payload = [history.model_dump(mode="json") for history in histories]
        from pydantic import TypeAdapter

        return TypeAdapter(list[TrustHistory]).dump_json(payload).decode("utf-8")

    def import_history(self, history: TrustHistory | dict[str, Any]) -> AgentTrustState:
        """Import and validate a single persisted trust history."""
        try:
            parsed = (
                history
                if isinstance(history, TrustHistory)
                else TrustHistory.model_validate(history)
            )
        except Exception as exc:
            raise SAFERContractError(f"Invalid trust history: {exc}") from exc

        state = parsed.state.model_copy(deep=True)
        if state.agent_id != parsed.agent_id:
            raise SAFERContractError(
                "Trust history agent_id and state.agent_id must match"
            )
        state.eligibility = self._eligibility(state)
        self._states[parsed.agent_id] = state
        self._events[parsed.agent_id] = [
            event.model_copy(deep=True) for event in parsed.events
        ]
        return state.model_copy(deep=True)

    def import_json(self, payload: str) -> AgentTrustState:
        try:
            data = TrustHistory.model_validate_json(payload)
        except Exception as exc:
            raise SAFERContractError(f"Invalid trust history JSON: {exc}") from exc
        return self.import_history(data)

    def import_all_json(self, payload: str) -> dict[str, AgentTrustState]:
        from pydantic import TypeAdapter

        try:
            histories = TypeAdapter(list[TrustHistory]).validate_json(payload)
        except Exception as exc:
            raise SAFERContractError(f"Invalid trust history collection JSON: {exc}") from exc

        imported: dict[str, AgentTrustState] = {}
        for history in histories:
            imported[history.agent_id] = self.import_history(history)
        return imported

    def _eligibility(self, state: AgentTrustState) -> EligibilityCategory:
        independent_count = (
            state.independent_positive_count
            + state.independent_negative_count
        )
        minimum = self.config.trust.minimum_validation_count
        if independent_count < minimum:
            return EligibilityCategory.INSUFFICIENT_HISTORY
        trust = state.expected_trust
        if trust >= self.config.trust.eligible_trust_threshold:
            return EligibilityCategory.ELIGIBLE
        if trust <= self.config.trust.ineligible_trust_threshold:
            return EligibilityCategory.INELIGIBLE
        return EligibilityCategory.INSUFFICIENT_HISTORY

    def get_eligibility(
        self,
        state: AgentTrustState,
    ) -> tuple[float, EligibilityCategory]:
        eligibility = self._eligibility(state)
        state.eligibility = eligibility
        return state.expected_trust, eligibility

    def apply_trust_decay(
        self,
        agent_id: str,
        decay_factor: float,
    ) -> AgentTrustState:
        """Decay trust toward neutral Beta(1,1) after stale evidence."""
        if decay_factor <= 0.0 or decay_factor > 1.0:
            raise SAFERContractError(
                "decay_factor must be greater than 0 and at most 1"
            )
        state = self.get_state(agent_id)
        state.alpha = 1.0 + (state.alpha - 1.0) * decay_factor
        state.beta = 1.0 + (state.beta - 1.0) * decay_factor
        state.eligibility = self._eligibility(state)
        self._states[agent_id] = state
        return state.model_copy(deep=True)

    def _record_event(
        self,
        agent_id: str,
        validation: ValidationRecord,
        accepted: bool,
        reason: str,
        previous_trust: float,
        outcome: ValidationOutcome | None = None,
    ) -> None:
        state = self.get_state(agent_id)
        event = TrustHistoryEvent(
            validation_id=validation.id,
            timestamp=validation.timestamp,
            source=validation.validation_source,
            outcome=outcome,
            accepted=accepted,
            reason=reason,
            previous_trust=previous_trust,
            new_trust=state.expected_trust,
            lineage_ids=sorted(set(validation.lineage_ids)),
            reference_cluster_id=validation.reference_cluster_id,
        )
        self._events[agent_id].append(event)

    def _has_lineage_overlap(
        self,
        agent_id: str,
        validation: ValidationRecord,
    ) -> bool:
        new_lineage = set(validation.lineage_ids)
        for event in self._events.get(agent_id, []):
            if not event.accepted:
                continue
            if new_lineage & set(event.lineage_ids):
                return True
        return False

    def _has_cluster_overlap(
        self,
        agent_id: str,
        validation: ValidationRecord,
    ) -> bool:
        if validation.reference_cluster_id is None:
            return False
        for event in self._events.get(agent_id, []):
            if event.accepted and (
                event.reference_cluster_id == validation.reference_cluster_id
            ):
                return True
        return False

    def process_validation_detailed(
        self,
        agent_id: str,
        validation: ValidationRecord,
        state: AgentTrustState | None = None,
        context: TrustProcessingContext | dict[str, Any] | None = None,
    ) -> TrustUpdateResult:
        try:
            record = ValidationRecord.model_validate(validation)
        except Exception as exc:
            raise SAFERContractError(f"Invalid validation record: {exc}") from exc

        if record.target_agent_id != agent_id:
            raise SAFERContractError(
                "Validation target_agent_id must match the managed agent_id"
            )

        current = (
            state.model_copy(deep=True)
            if state is not None
            else self.get_state(agent_id).model_copy(deep=True)
        )
        if current.agent_id != agent_id:
            raise SAFERContractError(
                "Agent trust state agent_id must match the managed agent_id"
            )
        previous_trust = current.expected_trust

        processing_context = (
            TrustProcessingContext.model_validate(context)
            if isinstance(context, dict)
            else context or TrustProcessingContext()
        )

        if (
            processing_context.validation_age_ticks is not None
            and processing_context.stale_after_ticks is not None
            and processing_context.validation_age_ticks
            > processing_context.stale_after_ticks
        ):
            reason = "Validation is stale and is not accepted"
            self._states[agent_id] = current
            self._record_event(
                agent_id,
                record,
                False,
                reason,
                previous_trust,
            )
            return TrustUpdateResult(
                state=current,
                accepted=False,
                reason=reason,
                diagnostics={
                    "validation_age_ticks": processing_context.validation_age_ticks,
                    "stale_after_ticks": processing_context.stale_after_ticks,
                    "stale": True,
                },
            )

        if record.id in current.processed_validation_ids:
            self._states[agent_id] = current
            self._record_event(
                agent_id,
                record,
                False,
                "Duplicate validation ID has already been processed",
                previous_trust,
            )
            return TrustUpdateResult(
                state=current,
                accepted=False,
                reason="Duplicate validation ID",
                diagnostics={"validation_id": record.id, "duplicate": True},
            )

        validator_ids = (
            [item.agent_id for item in processing_context.independent_validators]
            if record.validation_source is ValidationSource.INDEPENDENT_EVIDENCE
            else (
                [processing_context.validator_agent_id]
                if processing_context.validator_agent_id is not None
                else []
            )
        )
        if agent_id in validator_ids:
            reason = "Validation is a self-validation"
            self._states[agent_id] = current
            self._record_event(agent_id, record, False, reason, previous_trust)
            return TrustUpdateResult(
                state=current,
                accepted=False,
                reason=reason,
                diagnostics={"validator_agent_ids": validator_ids, "self_validation": True},
            )
        repeated_validator_ids = set(validator_ids) & current.accepted_validator_ids
        if repeated_validator_ids:
            reason = "Repeated validator has already provided corroboration"
            self._states[agent_id] = current
            self._record_event(agent_id, record, False, reason, previous_trust)
            return TrustUpdateResult(
                state=current,
                accepted=False,
                reason=reason,
                diagnostics={
                    "validator_agent_ids": sorted(repeated_validator_ids),
                    "repeated_validator": True,
                },
            )

        if record.validation_source is ValidationSource.INDEPENDENT_EVIDENCE:
            independent_validators = processing_context.independent_validators
            validator_ids = [item.agent_id for item in independent_validators]
            modalities = [item.sensor_type for item in independent_validators]
            evidence_ids = [item.evidence_id for item in independent_validators]
            reference_clusters = [
                item.reference_cluster_id for item in independent_validators
            ]
            valid_context = (
                processing_context.subject_evidence_id is not None
                and processing_context.subject_evidence_id in record.lineage_ids
                and len(validator_ids)
                >= self.config.trust.minimum_independent_validators
                and len(validator_ids) == len(set(validator_ids))
                and len(modalities) == len(validator_ids)
                and len(set(modalities))
                >= self.config.trust.minimum_validator_modalities
                and len(evidence_ids) == len(set(evidence_ids))
                and len(reference_clusters) == len(set(reference_clusters))
                and len(reference_clusters)
                >= self.config.trust.minimum_reference_clusters
                and set(evidence_ids).issubset(record.lineage_ids)
                and record.reference_cluster_id is not None
            )
            if not valid_context:
                reason = (
                    "Independent validation lacks the required distinct validators, "
                    "modalities, evidence lineage, or reference clusters"
                )
                self._states[agent_id] = current
                self._record_event(agent_id, record, False, reason, previous_trust)
                return TrustUpdateResult(
                    state=current,
                    accepted=False,
                    reason=reason,
                    diagnostics={"independent_validation_context_invalid": True},
                )

            overlapping_clusters = (
                set(reference_clusters) & current.accepted_reference_clusters
            )
            if overlapping_clusters:
                reason = (
                    "Independent validation reuses a reference cluster from an "
                    "accepted validation"
                )
                self._states[agent_id] = current
                self._record_event(agent_id, record, False, reason, previous_trust)
                return TrustUpdateResult(
                    state=current,
                    accepted=False,
                    reason=reason,
                    diagnostics={
                        "correlated": True,
                        "reference_cluster_overlap": sorted(overlapping_clusters),
                    },
                )

        if processing_context.claimant_agent_id == agent_id:
            reason = "Validation is a claim by the evaluated agent"
            self._states[agent_id] = current
            self._record_event(agent_id, record, False, reason, previous_trust)
            return TrustUpdateResult(
                state=current,
                accepted=False,
                reason=reason,
                diagnostics={"own_claim": True},
            )

        if agent_id in record.lineage_ids:
            reason = "Validation lineage is owned by the evaluated agent"
            self._states[agent_id] = current
            self._record_event(agent_id, record, False, reason, previous_trust)
            return TrustUpdateResult(
                state=current,
                accepted=False,
                reason=reason,
                diagnostics={"own_claim_lineage": True},
            )

        if record.validation_source is ValidationSource.NONE:
            reason = "Validation source NONE does not update trust"
            self._states[agent_id] = current
            self._record_event(agent_id, record, False, reason, previous_trust)
            return TrustUpdateResult(
                state=current,
                accepted=False,
                reason=reason,
                diagnostics={"source": "NONE"},
            )

        if record.validation_source is ValidationSource.GROUND_TRUTH:
            ground_truth_allowed = (
                self.config.trust.ground_truth_enabled
                and processing_context.evaluation_mode
                == self.config.trust.ground_truth_evaluation_mode
            )
            if not ground_truth_allowed:
                reason = (
                    "GROUND_TRUTH is disabled or no matching explicit evaluation "
                    "mode was supplied"
                )
                self._states[agent_id] = current
                self._record_event(agent_id, record, False, reason, previous_trust)
                return TrustUpdateResult(
                    state=current,
                    accepted=False,
                    reason=reason,
                    diagnostics={
                        "source": "GROUND_TRUTH",
                        "enabled": self.config.trust.ground_truth_enabled,
                        "evaluation_mode": processing_context.evaluation_mode,
                    },
                )

        if record.validation_source is ValidationSource.CLUSTER_AGREEMENT:
            own_cluster = processing_context.evaluated_agent_cluster_id
            if (
                own_cluster is not None
                and record.reference_cluster_id == own_cluster
            ):
                reason = (
                    "CLUSTER_AGREEMENT validation belongs to the evaluated "
                    "agent's own cluster"
                )
                self._states[agent_id] = current
                self._record_event(agent_id, record, False, reason, previous_trust)
                return TrustUpdateResult(
                    state=current,
                    accepted=False,
                    reason=reason,
                    diagnostics={"own_cluster_reference": True},
                )

            reference_clusters = {
                cluster
                for cluster in processing_context.reference_cluster_ids
                if cluster and cluster != own_cluster
            }
            if record.reference_cluster_id is not None:
                reference_clusters.add(record.reference_cluster_id)
            if own_cluster is not None and (
                record.reference_cluster_id == own_cluster
            ):
                reference_clusters.discard(record.reference_cluster_id)
            minimum = self.config.trust.minimum_reference_clusters
            if len(reference_clusters) < minimum:
                reason = (
                    f"CLUSTER_AGREEMENT requires at least {minimum} independent "
                    "reference clusters outside the evaluated agent's cluster"
                )
                self._states[agent_id] = current
                self._record_event(agent_id, record, False, reason, previous_trust)
                return TrustUpdateResult(
                    state=current,
                    accepted=False,
                    reason=reason,
                    diagnostics={
                        "reference_cluster_count": len(reference_clusters),
                        "minimum_reference_clusters": minimum,
                    },
                )

            if (
                processing_context.validator_agent_id is None
                or processing_context.validator_sensor_type is None
                or record.reference_cluster_id is None
            ):
                reason = (
                    "CLUSTER_AGREEMENT requires validator identity, sensor modality, "
                    "and reference cluster"
                )
                self._states[agent_id] = current
                self._record_event(agent_id, record, False, reason, previous_trust)
                return TrustUpdateResult(
                    state=current,
                    accepted=False,
                    reason=reason,
                    diagnostics={
                        "validator_identity_missing": (
                            processing_context.validator_agent_id is None
                        ),
                        "validator_modality_missing": (
                            processing_context.validator_sensor_type is None
                        ),
                        "reference_cluster_missing": (
                            record.reference_cluster_id is None
                        ),
                    },
                )

            validator_id = processing_context.validator_agent_id
            modality = processing_context.validator_sensor_type
            reference_cluster = record.reference_cluster_id

        if self._has_lineage_overlap(agent_id, record):
            reason = "Validation shares lineage with an already processed validation"
            self._states[agent_id] = current
            self._record_event(agent_id, record, False, reason, previous_trust)
            return TrustUpdateResult(
                state=current,
                accepted=False,
                reason=reason,
                diagnostics={"correlated": True, "reason": "lineage_overlap"},
            )

        if self._has_cluster_overlap(agent_id, record):
            reason = "Validation shares a reference cluster with an accepted validation"
            self._states[agent_id] = current
            self._record_event(agent_id, record, False, reason, previous_trust)
            return TrustUpdateResult(
                state=current,
                accepted=False,
                reason=reason,
                diagnostics={"correlated": True, "reason": "cluster_overlap"},
            )

        if record.validation_source is ValidationSource.CLUSTER_AGREEMENT:
            validator_id = processing_context.validator_agent_id
            modality = processing_context.validator_sensor_type
            reference_cluster = record.reference_cluster_id
            current.accepted_validator_ids.add(validator_id)
            current.accepted_validator_modalities.add(modality)
            current.accepted_reference_clusters.add(reference_cluster)
            current.processed_validation_ids.add(record.id)
            current.last_validation_timestamp = record.timestamp
            record.processed = True

            if record.outcome is ValidationOutcome.NEGATIVE:
                current.beta += 1.0
                current.independent_negative_count += 1
                reason = "Independent disagreement recorded; trust penalized"
            elif record.outcome is ValidationOutcome.POSITIVE:
                reason = (
                    "Peer agreement corroboration recorded; positive agreement "
                    "does not add Beta trust"
                )
            else:
                raise SAFERContractError(
                    f"Unsupported validation outcome: {record.outcome}"
                )

            current.eligibility = self._eligibility(current)
            self._states[agent_id] = current
            self._record_event(
                agent_id,
                record,
                True,
                reason,
                previous_trust,
                record.outcome,
            )
            return TrustUpdateResult(
                state=current.model_copy(deep=True),
                accepted=True,
                reason=reason,
                diagnostics={
                    "validation_id": record.id,
                    "source": record.validation_source.value,
                    "peer_agreement": record.outcome is ValidationOutcome.POSITIVE,
                    "trust_beta_update": record.outcome is ValidationOutcome.NEGATIVE,
                    "validator_count": len(current.accepted_validator_ids),
                    "modality_count": len(current.accepted_validator_modalities),
                    "cluster_count": len(current.accepted_reference_clusters),
                },
            )

        if record.outcome is ValidationOutcome.POSITIVE:
            current.alpha += 1.0
            current.independent_positive_count += 1
        elif record.outcome is ValidationOutcome.NEGATIVE:
            current.beta += 1.0
            current.independent_negative_count += 1
        else:
            raise SAFERContractError(
                f"Unsupported validation outcome: {record.outcome}"
            )

        current.processed_validation_ids.add(record.id)
        if record.validation_source is ValidationSource.INDEPENDENT_EVIDENCE:
            current.accepted_validator_ids.update(
                item.agent_id
                for item in processing_context.independent_validators
            )
            current.accepted_validator_modalities.update(
                item.sensor_type
                for item in processing_context.independent_validators
            )
            current.accepted_reference_clusters.update(
                item.reference_cluster_id
                for item in processing_context.independent_validators
            )
        elif processing_context.validator_agent_id is not None:
            current.accepted_validator_ids.add(
                processing_context.validator_agent_id
            )
        if processing_context.validator_sensor_type is not None:
            current.accepted_validator_modalities.add(
                processing_context.validator_sensor_type
            )
        current.last_validation_timestamp = record.timestamp
        record.processed = True
        current.eligibility = self._eligibility(current)
        self._states[agent_id] = current
        self._record_event(
            agent_id,
            record,
            True,
            "Independent validation accepted",
            previous_trust,
            record.outcome,
        )
        return TrustUpdateResult(
            state=current.model_copy(deep=True),
            accepted=True,
            reason="Independent validation accepted",
            diagnostics={
                "validation_id": record.id,
                "source": record.validation_source.value,
                "duplicate": False,
            },
        )

    def process_validation(
        self,
        agent_id: str,
        validation: ValidationRecord,
        state: AgentTrustState | None = None,
        context: TrustProcessingContext | dict[str, Any] | None = None,
    ) -> AgentTrustState:
        return self.process_validation_detailed(
            agent_id,
            validation,
            state,
            context,
        ).state
