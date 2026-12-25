"""M1 Evidence Intelligence.

This module performs only evidence assessment: robust anomaly scoring,
material-conflict identification, provenance/lineage grouping, and
independence-aware support selection.

It deliberately does not update trust or produce reconciliation decisions.
"""

from __future__ import annotations

import math
import statistics
from enum import Enum
from typing import Any, Iterable

from pydantic import BaseModel, ConfigDict, Field

from backend.core.config import SAFERConfig
from backend.core.exceptions import SAFERContractError
from backend.core.models import EvidenceRecord, EvidenceType


class EvidenceAssessmentStatus(str, Enum):
    NORMAL = "NORMAL"
    ANOMALOUS = "ANOMALOUS"
    INSUFFICIENT_REFERENCE = "INSUFFICIENT_REFERENCE"
    CONFLICTING = "CONFLICTING"


class EvidenceAssessment(BaseModel):
    """M1-specific assessment output.

    This module-local output is not a reconciliation decision.  Numeric
    ``anomaly_score`` is the modified-z-style score from M1's MAD formula.
    """

    model_config = ConfigDict(extra="forbid")

    evidence_id: str = Field(min_length=1)
    status: EvidenceAssessmentStatus
    anomaly_score: float | None = None
    median: float | None = None
    mad: float | None = None
    sensor_sigma: float | None = None
    denominator: float | None = None
    reference_count: int = Field(default=0, ge=0)
    independent_support_ids: list[str] = Field(default_factory=list)
    conflicting_evidence_ids: list[str] = Field(default_factory=list)
    excluded_copied_or_derived_ids: list[str] = Field(default_factory=list)
    explanation: str
    diagnostics: dict[str, Any] = Field(default_factory=dict)


class EvidenceIntelligence:
    """Conservative evidence-quality and independence assessment."""

    def __init__(self, config: SAFERConfig | None = None) -> None:
        self.config = config or SAFERConfig()

    def validate_evidence(
        self,
        evidence: EvidenceRecord | dict[str, Any],
    ) -> EvidenceRecord:
        try:
            record = EvidenceRecord.model_validate(evidence)
        except Exception as exc:
            raise SAFERContractError(f"Invalid evidence record: {exc}") from exc

        if not math.isfinite(record.value):
            raise SAFERContractError(
                f"Invalid evidence record {record.id}: value must be finite"
            )
        return record

    def _sensor_sigma(self, record: EvidenceRecord) -> float:
        metadata = record.metadata
        for key in (
            "sensor_sigma",
            "sensor_uncertainty",
            "standard_deviation",
            "sigma",
            "uncertainty",
        ):
            value = metadata.get(key)
            if isinstance(value, (int, float)) and math.isfinite(float(value)):
                sigma = float(value)
                if sigma >= 0.0:
                    return sigma
        return self.config.mad.default_sensor_sigma

    @staticmethod
    def _lineage_set(record: EvidenceRecord) -> set[str]:
        return set(record.lineage_ids) | set(record.parent_evidence_ids)

    @classmethod
    def are_correlated(cls, left: EvidenceRecord, right: EvidenceRecord) -> bool:
        """Return True for clear lineage, provenance, or cluster correlation."""
        if left.id == right.id:
            return True
        if left.provenance_source == right.provenance_source:
            return True
        if (
            left.reference_cluster_id is not None
            and left.reference_cluster_id == right.reference_cluster_id
        ):
            return True
        if cls._lineage_set(left) & cls._lineage_set(right):
            return True
        return False

    def assess_independence(
        self,
        evidence: list[EvidenceRecord],
    ) -> dict[str, list[str]]:
        records = [
            self.validate_evidence(item)
            for item in evidence
        ]
        independent: list[str] = []
        correlated: list[str] = []
        excluded: list[str] = []

        independent_records = []
        for record in records:
            if record.evidence_type is not EvidenceType.INDEPENDENT:
                excluded.append(record.id)
                continue
            independent_records.append(record)

        correlated_ids: set[str] = set()
        for index, left in enumerate(independent_records):
            for right in independent_records[index + 1 :]:
                if left.id == right.id:
                    continue
                if self.are_correlated(left, right):
                    correlated_ids.update((left.id, right.id))

        for record in independent_records:
            if record.id in correlated_ids:
                correlated.append(record.id)
            else:
                independent.append(record.id)

        return {
            "independent": sorted(set(independent)),
            "correlated": sorted(set(correlated)),
            "excluded": sorted(set(excluded)),
        }

    def _independent_support(
        self,
        target: EvidenceRecord,
        context: Iterable[EvidenceRecord],
    ) -> list[EvidenceRecord]:
        candidates: list[EvidenceRecord] = []
        for item in context:
            record = self.validate_evidence(item)
            if record.id == target.id:
                continue
            if record.evidence_type is not EvidenceType.INDEPENDENT:
                continue
            if not math.isfinite(record.value):
                continue
            if self.are_correlated(target, record):
                continue
            candidates.append(record)

        selected: list[EvidenceRecord] = []
        for candidate in sorted(candidates, key=lambda item: item.id):
            if any(self.are_correlated(candidate, chosen) for chosen in selected):
                continue
            selected.append(candidate)
        return selected

    def _materially_disagrees(
        self,
        left: EvidenceRecord,
        right: EvidenceRecord,
    ) -> bool:
        difference = abs(left.value - right.value)
        scale = max(abs(left.value), abs(right.value), 1.0)
        threshold = max(
            self.config.conflict.absolute_tolerance,
            self.config.conflict.relative_tolerance * scale,
        )
        if isinstance(left.metadata.get("sensor_sigma"), (int, float)):
            try:
                threshold = max(threshold, float(left.metadata["sensor_sigma"]))
            except (TypeError, ValueError):
                pass
        if isinstance(right.metadata.get("sensor_sigma"), (int, float)):
            try:
                threshold = max(threshold, float(right.metadata["sensor_sigma"]))
            except (TypeError, ValueError):
                pass
        return difference > threshold

    def assess(
        self,
        evidence: EvidenceRecord | dict[str, Any],
        context: list[EvidenceRecord],
    ) -> EvidenceAssessment:
        target = self.validate_evidence(evidence)
        validated_context = [
            self.validate_evidence(item)
            for item in context
        ]

        excluded = sorted({
            record.id
            for record in validated_context
            if record.evidence_type is not EvidenceType.INDEPENDENT
        })
        support = self._independent_support(target, validated_context)
        support_ids = [record.id for record in support]
        correlated_support = [
            record
            for record in validated_context
            if record.id != target.id
            and record.evidence_type is EvidenceType.INDEPENDENT
            and self.are_correlated(target, record)
        ]
        if len(support) < self.config.mad.minimum_reference_count:
            for record in correlated_support:
                if record not in support:
                    support.append(record)
            support_ids = [record.id for record in support]

        conflicting = [
            record.id
            for record in support
            if self._materially_disagrees(target, record)
        ]

        robust_consensus_conflict = False
        robust_median: float | None = None
        if len(support) > 0:
            support_values = [record.value for record in support]
            robust_median = statistics.median(support_values)
            scale = max(abs(target.value), abs(robust_median), 1.0)
            consensus_threshold = max(
                self.config.conflict.absolute_tolerance,
                self.config.conflict.relative_tolerance * scale,
                self._sensor_sigma(target),
            )
            robust_consensus_conflict = (
                abs(target.value - robust_median) > consensus_threshold
            )

        if target.evidence_type is not EvidenceType.INDEPENDENT:
            return EvidenceAssessment(
                evidence_id=target.id,
                status=EvidenceAssessmentStatus.NORMAL,
                reference_count=len(support),
                independent_support_ids=support_ids,
                conflicting_evidence_ids=conflicting,
                excluded_copied_or_derived_ids=sorted(
                    set(excluded) | {target.id}
                ),
                explanation=(
                    f"{target.evidence_type.value} evidence is not counted as "
                    "independent support; copied and derived evidence is excluded."
                ),
                diagnostics={
                    "reporting_agent_id": target.reporting_agent_id,
                    "provenance_source": target.provenance_source,
                    "lineage_ids": sorted(target.lineage_ids),
                    "reference_cluster_id": target.reference_cluster_id,
                    "copied_or_derived": True,
                },
            )

        if len(support) < self.config.mad.minimum_reference_count:
            return EvidenceAssessment(
                evidence_id=target.id,
                status=(
                    EvidenceAssessmentStatus.CONFLICTING
                    if robust_consensus_conflict
                    else EvidenceAssessmentStatus.INSUFFICIENT_REFERENCE
                ),
                sensor_sigma=self._sensor_sigma(target),
                reference_count=len(support),
                independent_support_ids=support_ids,
                conflicting_evidence_ids=sorted(conflicting),
                excluded_copied_or_derived_ids=excluded,
                explanation=(
                    "The observation materially disagrees with independent "
                    "support under the configured conflict tolerance."
                    if robust_consensus_conflict
                    else (
                        f"Only {len(support)} independent reference observations "
                        f"are available; "
                        f"{self.config.mad.minimum_reference_count} are required."
                    )
                ),
                diagnostics={
                    "minimum_reference_count": self.config.mad.minimum_reference_count,
                    "reporting_agent_id": target.reporting_agent_id,
                    "provenance_source": target.provenance_source,
                    "conflict_absolute_tolerance": self.config.conflict.absolute_tolerance,
                    "conflict_relative_tolerance": self.config.conflict.relative_tolerance,
                },
            )

        values = [record.value for record in support]
        median = statistics.median(values)
        mad = statistics.median([abs(value - median) for value in values])
        sensor_sigma = self._sensor_sigma(target)
        denominator = 1.4826 * max(
            mad,
            sensor_sigma,
            self.config.mad.epsilon,
        )
        anomaly_score = abs(target.value - median) / denominator

        is_anomalous = anomaly_score > self.config.mad.anomaly_threshold
        if is_anomalous:
            status = EvidenceAssessmentStatus.ANOMALOUS
        elif robust_consensus_conflict:
            status = EvidenceAssessmentStatus.CONFLICTING
        else:
            status = EvidenceAssessmentStatus.NORMAL
        if is_anomalous:
            explanation = (
                "The modified-z anomaly score exceeds the configurable threshold; "
                "this indicates a statistical anomaly, not proof of misconduct."
            )
        elif robust_consensus_conflict:
            explanation = (
                "The observation materially disagrees with independent "
                "robust consensus under the configured conflict tolerance."
            )
        else:
            explanation = (
                "The observation is within the configurable MAD-based anomaly "
                "threshold."
            )

        return EvidenceAssessment(
            evidence_id=target.id,
            status=status,
            anomaly_score=anomaly_score,
            median=median,
            mad=mad,
            sensor_sigma=sensor_sigma,
            denominator=denominator,
            reference_count=len(support),
            independent_support_ids=support_ids,
            conflicting_evidence_ids=sorted(conflicting),
            excluded_copied_or_derived_ids=excluded,
            explanation=explanation,
            diagnostics={
                "anomaly_threshold": self.config.mad.anomaly_threshold,
                "epsilon": self.config.mad.epsilon,
                "mad_scale": 1.4826,
                "robust_consensus_median": robust_median,
                "robust_consensus_conflict": robust_consensus_conflict,
                "reporting_agent_id": target.reporting_agent_id,
                "provenance_source": target.provenance_source,
                "lineage_ids": sorted(target.lineage_ids),
                "reference_cluster_id": target.reference_cluster_id,
            },
        )

    def assess_batch(
        self,
        evidence: list[EvidenceRecord | dict[str, Any]],
    ) -> list[EvidenceAssessment]:
        records = [self.validate_evidence(item) for item in evidence]
        return [
            self.assess(record, records)
            for record in sorted(records, key=lambda item: item.id)
        ]
