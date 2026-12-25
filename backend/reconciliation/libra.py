"""LIBRA: Lineage-Informed Budgeted Reconciliation Algorithm.

LIBRA is deterministic and asynchronous.  It does not provide network
consensus.  Correlated evidence is connected conservatively by shared
provenance, lineage, or reference cluster.  Each connected component receives
at most ``maximum_cluster_share`` of the total raw weight budget.  Final
weights are normalized before estimating value and weighted population
standard deviation.

These are provisional safeguards, not a claim of collusion resistance.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Iterable

from backend.core.config import SAFERConfig
from backend.core.exceptions import SAFERContractError
from backend.core.models import (
    AgentTrustState,
    DecisionStatus,
    EligibilityCategory,
    EvidenceRecord,
    EvidenceType,
    ReconciliationDecision,
    RevisionRecord,
)
from backend.evidence.evidence_intelligence import (
    EvidenceAssessmentStatus,
    EvidenceIntelligence,
)


class _DisjointSet:
    def __init__(self, items: Iterable[str]) -> None:
        self.parent = {item: item for item in items}

    def find(self, item: str) -> str:
        parent = self.parent[item]
        if parent != item:
            self.parent[item] = self.find(parent)
        return self.parent[item]

    def union(self, left: str, right: str) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root == right_root:
            return
        smaller = sorted((left_root, right_root))[0]
        larger = sorted((left_root, right_root))[1]
        self.parent[larger] = smaller


class LibraReconciler:
    """Incremental lineage-informed budgeted reconciliation."""

    def __init__(self, config: SAFERConfig | None = None) -> None:
        self.config = config or SAFERConfig()
        self.evidence_intelligence = EvidenceIntelligence(self.config)
        self._evidence: dict[str, EvidenceRecord] = {}
        self._decision: ReconciliationDecision | None = None

    def _eligible_trust_category(
        self,
        state: AgentTrustState,
    ) -> EligibilityCategory:
        count = (
            state.independent_positive_count
            + state.independent_negative_count
        )
        if count < self.config.trust.minimum_validation_count:
            return EligibilityCategory.INSUFFICIENT_HISTORY
        trust = state.expected_trust
        if trust >= self.config.trust.eligible_trust_threshold:
            return EligibilityCategory.ELIGIBLE
        if trust <= self.config.trust.ineligible_trust_threshold:
            return EligibilityCategory.INELIGIBLE
        return EligibilityCategory.INSUFFICIENT_HISTORY

    def _component_ids(
        self,
        records: list[EvidenceRecord],
    ) -> tuple[_DisjointSet, dict[str, str]]:
        ids = [record.id for record in records]
        groups = _DisjointSet(ids)
        key_groups: dict[tuple[str, str], list[str]] = {}
        for record in records:
            keys = [
                ("provenance", record.provenance_source),
                ("cluster", record.reference_cluster_id or ""),
            ]
            keys.extend(
                ("lineage", lineage_id)
                for lineage_id in (
                    set(record.lineage_ids) | set(record.parent_evidence_ids)
                )
            )
            for key in keys:
                if key[1] == "":
                    continue
                representative = key_groups.setdefault(key, [])
                for evidence_id in representative:
                    groups.union(record.id, evidence_id)
                representative.append(record.id)
        roots = {record.id: groups.find(record.id) for record in records}
        return groups, roots

    def _decision_time(
        self,
        logical_timestamp: datetime,
        previous: ReconciliationDecision | None,
    ) -> datetime:
        previous_time = previous.logical_timestamp if previous is not None else None
        if previous_time is not None and previous_time > logical_timestamp:
            return previous_time
        if (
            self._decision is not None
            and self._decision.logical_timestamp > logical_timestamp
        ):
            return self._decision.logical_timestamp
        return logical_timestamp

    def reconcile(
        self,
        evidence: list[EvidenceRecord],
        trust: dict[str, AgentTrustState],
        logical_timestamp: datetime,
        previous: ReconciliationDecision | None = None,
    ) -> ReconciliationDecision:
        if previous is not None:
            self._decision = previous

        new_ids: list[str] = []
        invalid_ids: list[str] = []
        for item in evidence:
            try:
                record = EvidenceRecord.model_validate(item)
            except Exception as exc:
                raise SAFERContractError(f"Invalid evidence record: {exc}") from exc
            if not math.isfinite(record.value):
                invalid_ids.append(record.id)
                continue
            if record.id in self._evidence:
                continue
            self._evidence[record.id] = record
            new_ids.append(record.id)

        decision_time = self._decision_time(logical_timestamp, previous)
        records = [
            self._evidence[evidence_id]
            for evidence_id in sorted(self._evidence)
        ]
        excluded: list[str] = []
        exclusion_reasons: dict[str, str] = {}
        diagnostics: dict[str, object] = {
            "invalid_evidence_ids": sorted(set(invalid_ids)),
            "new_evidence_ids": sorted(set(new_ids)),
            "duplicate_evidence_ids": [],
        }
        duplicates = sorted({
            record.id
            for record in evidence
            if hasattr(record, "id") and record.id in new_ids
        })
        for item in evidence:
            if hasattr(item, "id") and item.id not in new_ids and item.id in self._evidence:
                diagnostics["duplicate_evidence_ids"].append(item.id)
        diagnostics["duplicate_evidence_ids"] = sorted(set(
            diagnostics["duplicate_evidence_ids"]
        ))

        if not records:
            return self._build_decision(
                estimate=None,
                status=DecisionStatus.INSUFFICIENT,
                uncertainty=None,
                allocations={},
                excluded=sorted(set(excluded) | set(invalid_ids)),
                contributing=[],
                clusters=[],
                n_independent_clusters=0,
                logical_timestamp=decision_time,
                previous=previous,
                changed_ids=new_ids,
                diagnostics={
                    **diagnostics,
                    "reason": "No valid evidence is available",
                },
                explanation="No valid numeric evidence is available.",
            )

        usable: list[tuple[EvidenceRecord, float, EvidenceAssessmentStatus]] = []
        for record in records:
            assessment = self.evidence_intelligence.assess(record, records)
            if record.evidence_type is not EvidenceType.INDEPENDENT:
                excluded.append(record.id)
                exclusion_reasons[record.id] = (
                    f"{record.evidence_type.value} evidence is not independent support"
                )
                continue
            if assessment.status in (
                EvidenceAssessmentStatus.ANOMALOUS,
                EvidenceAssessmentStatus.CONFLICTING,
            ):
                excluded.append(record.id)
                if assessment.status is EvidenceAssessmentStatus.ANOMALOUS:
                    exclusion_reasons[record.id] = (
                        "Excluded as M1-anomalous; anomaly is not proof of misconduct"
                    )
                else:
                    exclusion_reasons[record.id] = (
                        "Excluded as M1-conflicting; materially disagrees under "
                        "configured conflict criteria"
                    )
                continue

            state = trust.get(record.reporting_agent_id)
            if state is None:
                excluded.append(record.id)
                exclusion_reasons[record.id] = (
                    "Excluded: no M2 trust state was supplied"
                )
                continue
            category = self._eligible_trust_category(state)
            if category is not EligibilityCategory.ELIGIBLE:
                excluded.append(record.id)
                exclusion_reasons[record.id] = (
                    f"Excluded: M2 eligibility is {category.value}"
                )
                continue
            usable.append((record, state.expected_trust, assessment.status))

        excluded = sorted(set(excluded) | set(invalid_ids))
        for evidence_id in invalid_ids:
            exclusion_reasons[evidence_id] = "Excluded: non-finite numeric value"
        diagnostics["exclusion_reasons"] = {
            evidence_id: exclusion_reasons[evidence_id]
            for evidence_id in sorted(exclusion_reasons)
        }
        if not usable:
            return self._build_decision(
                estimate=None,
                status=DecisionStatus.INSUFFICIENT,
                uncertainty=None,
                allocations={},
                excluded=excluded,
                contributing=[],
                clusters=[],
                n_independent_clusters=0,
                logical_timestamp=decision_time,
                previous=previous,
                changed_ids=new_ids,
                diagnostics={
                    **diagnostics,
                    "usable_evidence_count": 0,
                },
                explanation=(
                    "No eligible, independent, and M1-NORMAL evidence is available."
                ),
            )

        usable_records = [item[0] for item in usable]
        _, roots = self._component_ids(usable_records)
        component_ids = sorted(set(roots.values()))
        raw_component_weights: dict[str, float] = {
            component_id: 0.0
            for component_id in component_ids
        }
        raw_evidence_weights: dict[str, float] = {}

        for record, trust_weight, _ in usable:
            raw_evidence_weights[record.id] = trust_weight
            raw_component_weights[roots[record.id]] += trust_weight

        total_raw = sum(raw_component_weights.values())
        if total_raw <= 0.0 or not math.isfinite(total_raw):
            return self._build_decision(
                estimate=None,
                status=DecisionStatus.INFEASIBLE,
                uncertainty=None,
                allocations={},
                excluded=excluded,
                contributing=[],
                clusters=[],
                n_independent_clusters=len(component_ids),
                logical_timestamp=decision_time,
                previous=previous,
                changed_ids=new_ids,
                diagnostics={
                    **diagnostics,
                    "raw_total_weight": total_raw,
                },
                explanation="Contribution weights cannot be normalized safely.",
            )

        max_share = self.config.libra.maximum_cluster_share
        if (
            len(component_ids) == 1
            and max_share < 1.0
            and len(usable_records) == 1
            and len(records) == 1
        ):
            only_component = component_ids[0]
            return self._build_decision(
                estimate=None,
                status=DecisionStatus.INFEASIBLE,
                uncertainty=None,
                allocations={},
                excluded=excluded,
                contributing=[],
                clusters=[only_component],
                n_independent_clusters=1,
                logical_timestamp=decision_time,
                previous=previous,
                changed_ids=new_ids,
                diagnostics={
                    **diagnostics,
                    "budget_violation": True,
                    "maximum_cluster_share": max_share,
                    "reason": (
                        "A single independent component cannot satisfy a "
                        "contribution share below 1.0"
                    ),
                },
                explanation=(
                    "INFEASIBLE: one independent evidence component cannot satisfy "
                    "the configured maximum_cluster_share because no remaining "
                    "independent component can receive the other share."
                ),
            )
        raw_component_shares = {
            component_id: weight / total_raw
            for component_id, weight in raw_component_weights.items()
        }
        capped_component_weights: dict[str, float] = {}
        capped_ids: set[str] = set()
        if len(component_ids) == 1:
            only_component = component_ids[0]
            capped_component_weights[only_component] = 1.0
        else:
            for component_id, share in raw_component_shares.items():
                if share > max_share:
                    capped_component_weights[component_id] = max_share
                    capped_ids.add(component_id)
                else:
                    capped_component_weights[component_id] = share

            uncapped_ids = [
                component_id
                for component_id in component_ids
                if component_id not in capped_ids
            ]
            uncapped_raw_total = sum(
                raw_component_shares[component_id]
                for component_id in uncapped_ids
            )
            if capped_ids and uncapped_raw_total > 0.0:
                remainder = 1.0 - sum(
                    capped_component_weights[component_id]
                    for component_id in capped_ids
                )
                for component_id in uncapped_ids:
                    uncapped_share = (
                        raw_component_shares[component_id]
                        / uncapped_raw_total
                        * remainder
                    )
                    capped_component_weights[component_id] = uncapped_share

        capped_total = sum(capped_component_weights.values())
        if capped_total <= 0.0 or not math.isclose(capped_total, 1.0, abs_tol=1e-9):
            return self._build_decision(
                estimate=None,
                status=DecisionStatus.INFEASIBLE,
                uncertainty=None,
                allocations={},
                excluded=excluded,
                contributing=[],
                clusters=[],
                n_independent_clusters=len(component_ids),
                logical_timestamp=decision_time,
                previous=previous,
                changed_ids=new_ids,
                diagnostics={**diagnostics, "capped_total_weight": capped_total},
                explanation="The contribution budget produced no usable weight.",
            )
        if len(component_ids) > 1 and any(
            share > max_share + 1e-12
            for share in capped_component_weights.values()
        ):
            return self._build_decision(
                estimate=None,
                status=DecisionStatus.INFEASIBLE,
                uncertainty=None,
                allocations={},
                excluded=excluded,
                contributing=[],
                clusters=[],
                n_independent_clusters=len(component_ids),
                logical_timestamp=decision_time,
                previous=previous,
                changed_ids=new_ids,
                diagnostics={
                    **diagnostics,
                    "budget_violation": True,
                    "maximum_cluster_share": max_share,
                },
                explanation=(
                    "The configured cluster budget cannot be satisfied because "
                    "fewer correlated components than required remain."
                ),
            )

        allocations: dict[str, float] = {}
        weighted_values: list[tuple[float, float]] = []
        for record, _, _ in usable:
            component_id = roots[record.id]
            component_raw = raw_component_weights[component_id]
            component_capped = capped_component_weights[component_id]
            if component_raw <= 0.0:
                allocation = 0.0
            else:
                allocation = (
                    raw_evidence_weights[record.id]
                    * component_capped
                    / component_raw
                    / 1.0
                )
            allocations[record.id] = allocation
            weighted_values.append((record.value, allocation))

        estimate = sum(value * allocation for value, allocation in weighted_values)
        uncertainty = math.sqrt(sum(
            allocation * (value - estimate) ** 2
            for value, allocation in weighted_values
        ))
        if not math.isfinite(estimate) or not math.isfinite(uncertainty):
            return self._build_decision(
                estimate=None,
                status=DecisionStatus.INFEASIBLE,
                uncertainty=None,
                allocations={},
                excluded=excluded,
                contributing=[],
                clusters=[],
                n_independent_clusters=len(component_ids),
                logical_timestamp=decision_time,
                previous=previous,
                changed_ids=new_ids,
                diagnostics={**diagnostics, "estimator": "non-finite result"},
                explanation="The numeric estimator produced a non-finite result.",
            )

        if len(component_ids) >= self.config.libra.minimum_independent_clusters:
            status = DecisionStatus.CONFIDENT
        else:
            status = DecisionStatus.PROVISIONAL

        clusters = sorted(component_ids)
        contributing = sorted(allocations)
        all_component_ids = sorted(set(
            root
            for root in self._component_ids(records)[1].values()
        ))
        return self._build_decision(
            estimate=estimate,
            status=status,
            uncertainty=uncertainty,
            allocations={
                evidence_id: allocation
                for evidence_id, allocation in sorted(allocations.items())
            },
            excluded=excluded,
            contributing=contributing,
            clusters=clusters,
            n_independent_clusters=len(all_component_ids),
            logical_timestamp=decision_time,
            previous=previous,
            changed_ids=new_ids,
            diagnostics={
                **diagnostics,
                "raw_component_weights": {
                    key: raw_component_weights[key]
                    for key in sorted(raw_component_weights)
                },
                "capped_component_weights": {
                    key: capped_component_weights[key]
                    for key in sorted(capped_component_weights)
                },
                "uncertainty_method": "normalized weighted population standard deviation",
                "budget_rule": (
                    "correlated components are capped at maximum_cluster_share "
                    "of total raw trust weight"
                ),
            },
            explanation=(
                f"{status.value} estimate from {len(component_ids)} "
                f"independent lineage/provenance/cluster component(s). "
                "Uncertainty is weighted population standard deviation."
            ),
        )

    def _build_decision(
        self,
        *,
        estimate: float | None,
        status: DecisionStatus,
        uncertainty: float | None,
        allocations: dict[str, float],
        excluded: list[str],
        contributing: list[str],
        clusters: list[str],
        n_independent_clusters: int,
        logical_timestamp: datetime,
        previous: ReconciliationDecision | None,
        changed_ids: list[str],
        diagnostics: dict[str, object],
        explanation: str,
    ) -> ReconciliationDecision:
        base = previous or self._decision
        revision_history = (
            [item.model_copy(deep=True) for item in base.revision_history]
            if base is not None
            else []
        )
        current_revision = base.revision if base is not None else 0
        decision_id = base.decision_id if base is not None else "libra-1"

        candidate = ReconciliationDecision(
            decision_id=decision_id,
            estimate=estimate,
            status=status,
            uncertainty=uncertainty,
            contributing_evidence_ids=contributing,
            allocations=allocations,
            logical_timestamp=logical_timestamp,
            revision=current_revision,
            revision_history=revision_history,
            excluded=sorted(set(excluded)),
            explanation=explanation,
            clusters=clusters,
            n_independent_clusters=n_independent_clusters,
            diagnostics=diagnostics,
            schema_version="1.0",
        )

        if base is not None:
            unchanged = (
                base.estimate == candidate.estimate
                and base.status == candidate.status
                and base.uncertainty == candidate.uncertainty
                and base.contributing_evidence_ids == candidate.contributing_evidence_ids
                and base.allocations == candidate.allocations
                and base.excluded == candidate.excluded
                and base.clusters == candidate.clusters
                and base.n_independent_clusters == candidate.n_independent_clusters
            )
            if unchanged:
                updated = base.model_copy(deep=True)
                updated.logical_timestamp = candidate.logical_timestamp
                self._decision = updated
                return self._decision
        elif changed_ids or candidate.status is not DecisionStatus.INSUFFICIENT:
            # Initial decision has no revision history entry.
            candidate.revision = 0
            candidate.revision_history = []

        if base is not None:
            revision_number = current_revision + 1
            if estimate is None:
                if base.estimate is None:
                    self._decision = candidate
                    return self._decision
                revision_new_estimate = base.estimate
            else:
                revision_new_estimate = estimate
            revision = RevisionRecord(
                revision_number=revision_number,
                previous_estimate=base.estimate,
                new_estimate=revision_new_estimate,
                logical_timestamp=logical_timestamp,
                reason=explanation,
                changed_evidence_ids=sorted(set(changed_ids)),
            )
            candidate.revision = revision_number
            candidate.revision_history = revision_history + [revision]
        self._decision = candidate
        return candidate
