from datetime import datetime, timedelta, timezone

import pytest

from backend.core.config import SAFERConfig
from backend.core.exceptions import SAFERContractError
from backend.core.models import (
    AgentTrustState,
    DecisionStatus,
    EvidenceRecord,
    EvidenceType,
)
from backend.reconciliation.libra import LibraReconciler


NOW = datetime(2026, 12, 19, tzinfo=timezone.utc)


def evidence(
    evidence_id: str,
    value: float,
    *,
    agent: str = "agent-a",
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
        provenance_source=provenance or f"source-{evidence_id}",
        timestamp=NOW,
        evidence_type=evidence_type,
        parent_evidence_ids=[],
        lineage_ids=lineage or [],
        reference_cluster_id=cluster,
    )


def trust(
    agent: str,
    positive: int = 10,
    negative: int = 0,
) -> AgentTrustState:
    return AgentTrustState(
        agent_id=agent,
        alpha=1.0 + positive,
        beta=1.0 + negative,
        independent_positive_count=positive,
        independent_negative_count=negative,
    )


def test_basic_weighted_numeric_reconciliation():
    records = [
        evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1"),
        evidence("e2", 11.0, agent="b", provenance="p2", cluster="c2"),
    ]
    decision = LibraReconciler().reconcile(
        records,
        {"a": trust("a"), "b": trust("b")},
        NOW,
    )

    assert decision.status is DecisionStatus.CONFIDENT
    assert decision.estimate == pytest.approx(10.5)
    assert decision.uncertainty == pytest.approx(0.5)
    assert decision.n_independent_clusters == 2


def test_trust_weighted_contribution():
    records = [
        evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1"),
        evidence("e2", 11.0, agent="b", provenance="p2", cluster="c2"),
        evidence("e3", 10.5, agent="c", provenance="p3", cluster="c3"),
    ]
    a_trust = trust("a", positive=15)
    b_trust = trust("b", positive=10)
    c_trust = trust("c", positive=10)
    decision = LibraReconciler().reconcile(
        records,
        {"a": a_trust, "b": b_trust, "c": c_trust},
        NOW,
    )

    assert decision.estimate > 10.0
    assert decision.estimate < 11.0
    assert decision.allocations["e1"] > decision.allocations["e2"]


def test_ineligible_contributor_exclusion():
    config = SAFERConfig()
    config.libra.maximum_cluster_share = 1.0
    records = [
        evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1"),
        evidence("e2", 11.0, agent="b", provenance="p2", cluster="c2"),
    ]
    states = {
        "a": trust("a"),
        "b": AgentTrustState(
            agent_id="b",
            alpha=2.0,
            beta=8.0,
            independent_positive_count=1,
            independent_negative_count=9,
        ),
    }
    decision = LibraReconciler(config).reconcile(records, states, NOW)

    assert decision.status is DecisionStatus.PROVISIONAL
    assert decision.estimate == 10.0
    assert "e2" in decision.excluded


def test_copied_and_shared_lineage_protection():
    records = [
        evidence("original", 10.0, agent="a", provenance="p1", cluster="c1"),
        evidence(
            "copy",
            100.0,
            agent="b",
            provenance="p1",
            evidence_type=EvidenceType.COPIED,
            lineage=["original"],
            cluster="c1",
        ),
        evidence("independent", 11.0, agent="c", provenance="p2", cluster="c2"),
    ]
    decision = LibraReconciler().reconcile(
        records,
        {"a": trust("a"), "b": trust("b"), "c": trust("c")},
        NOW,
    )

    assert "copy" in decision.excluded
    assert "copy" not in decision.contributing_evidence_ids
    assert decision.n_independent_clusters == 2


def test_shared_lineage_does_not_get_extra_influence():
    config = SAFERConfig()
    config.libra.maximum_cluster_share = 0.50
    records = [
        evidence("e1", 10.0, agent="a", provenance="p1", lineage=["lineage-a"], cluster="c1"),
        evidence("e2", 12.0, agent="b", provenance="p1", lineage=["lineage-a"], cluster="c1"),
        evidence("e3", 11.0, agent="c", provenance="p2", cluster="c2"),
    ]
    decision = LibraReconciler(config).reconcile(
        records,
        {
            "a": trust("a"),
            "b": trust("b"),
            "c": trust("c"),
            "d": trust("d"),
            "e": trust("e"),
        },
        NOW,
    )

    assert sum(decision.allocations.values()) == pytest.approx(1.0)
    assert decision.n_independent_clusters == 2


def test_contribution_budget_caps_one_component():
    config = SAFERConfig()
    config.libra.maximum_cluster_share = 0.25
    records = [
        evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1"),
        evidence("e2", 11.0, agent="b", provenance="p1", cluster="c1"),
        evidence("e3", 11.0, agent="c", provenance="p2", cluster="c2"),
        evidence("e4", 11.0, agent="d", provenance="p3", cluster="c3"),
        evidence("e5", 11.0, agent="e", provenance="p4", cluster="c4"),
    ]
    decision = LibraReconciler(config).reconcile(
        records,
        {"a": trust("a"), "b": trust("b"), "c": trust("c")},
        NOW,
    )

    assert sum(
        allocation
        for evidence_id, allocation in decision.allocations.items()
        if evidence_id in {"e1", "e2"}
    ) <= 0.2500001


def test_insufficient_independent_evidence():
    config = SAFERConfig()
    config.libra.maximum_cluster_share = 1.0
    decision = LibraReconciler(config).reconcile(
        [evidence("e1", 10.0, provenance="p1", cluster="c1")],
        {"agent-a": trust("agent-a")},
        NOW,
    )

    assert decision.status is DecisionStatus.PROVISIONAL
    assert decision.estimate == 10.0
    assert decision.n_independent_clusters == 1


def test_conflict_exclusion_has_reason_and_diagnostics():
    records = [
        evidence("target", 5.0, agent="a", provenance="p1", cluster="c1"),
        evidence("conflict", 20.0, agent="b", provenance="p2", cluster="c2"),
    ]
    decision = LibraReconciler().reconcile(
        records,
        {"a": trust("a"), "b": trust("b")},
        NOW,
    )

    assert "target" in decision.excluded or "conflict" in decision.excluded
    reasons = decision.diagnostics["exclusion_reasons"]
    assert any("conflict" in reason.lower() for reason in reasons.values())


def test_anomaly_exclusion_is_not_misconduct_label():
    records = [
        evidence("normal", 10.0, agent="a", provenance="p1", cluster="c1"),
        evidence("normal2", 10.0, agent="b", provenance="p2", cluster="c2"),
        evidence("normal3", 10.0, agent="d", provenance="p4", cluster="c4"),
        evidence("outlier", 100.0, agent="c", provenance="p3", cluster="c3"),
    ]
    decision = LibraReconciler().reconcile(
        records,
        {
            "a": trust("a"),
            "b": trust("b"),
            "c": trust("c"),
            "d": trust("d"),
        },
        NOW,
    )

    assert "outlier" in decision.excluded
    reason = decision.diagnostics["exclusion_reasons"]["outlier"]
    assert "anomal" in reason.lower()
    assert "not proof of misconduct" in reason.lower()


def test_missing_trust_never_becomes_eligible():
    decision = LibraReconciler().reconcile(
        [evidence("e1", 10.0, agent="unknown", provenance="p1", cluster="c1")],
        {},
        NOW,
    )

    assert decision.status is DecisionStatus.INSUFFICIENT
    assert "e1" in decision.excluded
    assert "no m2 trust state" in decision.diagnostics["exclusion_reasons"]["e1"].lower()


def test_single_component_50_percent_budget_is_infeasible():
    config = SAFERConfig()
    config.libra.maximum_cluster_share = 0.50
    decision = LibraReconciler(config).reconcile(
        [evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1")],
        {"a": trust("a")},
        NOW,
    )

    assert decision.status is DecisionStatus.INFEASIBLE
    assert decision.estimate is None
    assert decision.allocations == {}
    assert "maximum_cluster_share" in decision.explanation
    assert decision.diagnostics["maximum_cluster_share"] == 0.50


def test_empty_input():
    decision = LibraReconciler().reconcile([], {}, NOW)

    assert decision.status is DecisionStatus.INSUFFICIENT
    assert decision.estimate is None
    assert decision.revision_history == []


def test_duplicate_input_does_not_create_revision():
    reconciler = LibraReconciler()
    records = [
        evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1"),
        evidence("e2", 11.0, agent="b", provenance="p2", cluster="c2"),
    ]
    first = reconciler.reconcile(
        records,
        {"a": trust("a"), "b": trust("b")},
        NOW,
    )
    second = reconciler.reconcile(
        [records[0]],
        {"a": trust("a"), "b": trust("b")},
        NOW + timedelta(seconds=1),
    )

    assert second.revision == first.revision
    assert second.revision_history == first.revision_history
    assert second.logical_timestamp == NOW + timedelta(seconds=1)


def test_decision_revision_tracks_new_evidence():
    config = SAFERConfig()
    config.libra.maximum_cluster_share = 1.0
    reconciler = LibraReconciler(config)
    states = {
        "a": trust("a"),
        "b": trust("b"),
    }
    first = reconciler.reconcile(
        [evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1")],
        states,
        NOW,
    )
    second = reconciler.reconcile(
        [evidence("e2", 11.0, agent="b", provenance="p2", cluster="c2")],
        states,
        NOW + timedelta(seconds=1),
    )

    assert second.status is DecisionStatus.CONFIDENT
    assert second.revision == first.revision + 1
    assert second.revision_history[-1].changed_evidence_ids == ["e2"]
    assert second.revision_history[-1].previous_estimate == 10.0


def test_out_of_order_timestamp_is_monotonic():
    reconciler = LibraReconciler()
    states = {"a": trust("a")}
    first = reconciler.reconcile(
        [evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1")],
        states,
        NOW + timedelta(seconds=10),
    )
    second = reconciler.reconcile(
        [],
        states,
        NOW,
    )

    assert second.logical_timestamp == NOW + timedelta(seconds=10)


def test_valid_late_out_of_order_evidence_is_not_discarded():
    reconciler = LibraReconciler()
    states = {
        "a": trust("a"),
        "b": trust("b"),
    }
    first = reconciler.reconcile(
        [evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1")],
        states,
        NOW + timedelta(seconds=10),
    )
    late = evidence("e2", 11.0, agent="b", provenance="p2", cluster="c2")
    late = late.model_copy(update={"timestamp": NOW - timedelta(seconds=20)})
    second = reconciler.reconcile(
        [late],
        states,
        NOW,
    )

    assert "e2" in second.contributing_evidence_ids
    assert second.estimate == pytest.approx(10.5)
    assert second.logical_timestamp == NOW + timedelta(seconds=10)
    assert second.revision == first.revision + 1


def test_uncertainty_is_normalized_population_standard_deviation():
    records = [
        evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1"),
        evidence("e2", 11.0, agent="b", provenance="p2", cluster="c2"),
    ]
    decision = LibraReconciler().reconcile(
        records,
        {"a": trust("a"), "b": trust("b")},
        NOW,
    )

    assert sum(decision.allocations.values()) == pytest.approx(1.0)
    assert decision.uncertainty is not None
    assert decision.uncertainty >= 0.0
    assert decision.uncertainty == pytest.approx(0.5)


def test_deterministic_repeated_runs():
    reconciler = LibraReconciler()
    records = [
        evidence("e2", 11.0, agent="b", provenance="p2", cluster="c2"),
        evidence("e1", 10.0, agent="a", provenance="p1", cluster="c1"),
    ]
    first = reconciler.reconcile(
        records,
        {"a": trust("a"), "b": trust("b")},
        NOW,
    )
    second = LibraReconciler().reconcile(
        list(reversed(records)),
        {"b": trust("b"), "a": trust("a")},
        NOW,
    )

    assert first.model_dump(exclude={"revision_history", "logical_timestamp"}) == (
        second.model_dump(exclude={"revision_history", "logical_timestamp"})
    )


def test_nonfinite_evidence_is_excluded():
    reconciler = LibraReconciler()
    record = evidence("e1", 10.0)
    invalid = record.model_copy(update={"value": float("nan")})
    decision = reconciler.reconcile([invalid], {"agent-a": trust("agent-a")}, NOW)

    assert decision.status is DecisionStatus.INSUFFICIENT
    assert "e1" in decision.excluded


def test_invalid_evidence_schema_is_rejected():
    with pytest.raises(SAFERContractError):
        LibraReconciler().reconcile(
            [{"id": "bad"}],
            {},
            NOW,
        )
