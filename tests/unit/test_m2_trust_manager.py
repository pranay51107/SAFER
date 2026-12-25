from datetime import datetime, timezone

from backend.core.config import SAFERConfig
from backend.core.models import (
    AgentTrustState,
    EligibilityCategory,
    ValidationOutcome,
    ValidationRecord,
    ValidationSource,
)
from backend.trust.trust_manager import (
    TrustManager,
    TrustProcessingContext,
)


NOW = datetime(2026, 12, 19, tzinfo=timezone.utc)


def validation(
    validation_id: str,
    *,
    agent: str = "agent-a",
    outcome: ValidationOutcome = ValidationOutcome.POSITIVE,
    source: ValidationSource = ValidationSource.GROUND_TRUTH,
    lineage: list[str] | None = None,
    cluster: str | None = None,
) -> ValidationRecord:
    return ValidationRecord(
        id=validation_id,
        target_agent_id=agent,
        validation_source=source,
        outcome=outcome,
        lineage_ids=lineage or [],
        reference_cluster_id=cluster,
        timestamp=NOW,
        processed=False,
    )


def ground_truth_context() -> TrustProcessingContext:
    return TrustProcessingContext(
        evaluation_mode="EVALUATION",
    )


def test_initial_trust_is_half():
    manager = TrustManager()
    state = manager.get_state("agent-a")

    assert state.alpha == 1.0
    assert state.beta == 1.0
    assert state.expected_trust == 0.5


def test_positive_and_negative_updates():
    config = SAFERConfig()
    config.trust.ground_truth_enabled = True
    manager = TrustManager(config)

    positive = manager.process_validation(
        "agent-a",
        validation("v-positive"),
        context=ground_truth_context(),
    )
    negative = manager.process_validation(
        "agent-a",
        validation(
            "v-negative",
            outcome=ValidationOutcome.NEGATIVE,
        ),
        context=ground_truth_context(),
    )

    assert positive.alpha == 2.0
    assert positive.beta == 1.0
    assert negative.alpha == 2.0
    assert negative.beta == 2.0
    assert negative.expected_trust == 0.5


def test_expected_trust_calculation():
    state = AgentTrustState(agent_id="agent-a", alpha=3.0, beta=1.0)
    trust, eligibility = TrustManager().get_eligibility(state)

    assert trust == 0.75
    assert eligibility is EligibilityCategory.INSUFFICIENT_HISTORY


def test_duplicate_validation_is_not_counted():
    config = SAFERConfig()
    config.trust.ground_truth_enabled = True
    manager = TrustManager(config)
    record = validation("v-duplicate")

    first = manager.process_validation(
        "agent-a",
        record,
        context=ground_truth_context(),
    )
    second = manager.process_validation(
        "agent-a",
        record,
        context=ground_truth_context(),
    )

    assert first.independent_positive_count == 1
    assert second.independent_positive_count == 1
    assert second.alpha == 2.0


def test_shared_lineage_validation_is_excluded():
    config = SAFERConfig()
    config.trust.ground_truth_enabled = True
    manager = TrustManager(config)

    manager.process_validation(
        "agent-a",
        validation("v-1", lineage=["lineage-a"]),
        context=ground_truth_context(),
    )
    result = manager.process_validation_detailed(
        "agent-a",
        validation("v-2", lineage=["lineage-a"]),
        context=ground_truth_context(),
    )

    assert result.accepted is False
    assert "lineage" in result.reason.lower()
    assert result.state.independent_positive_count == 1


def test_shared_reference_cluster_is_excluded():
    config = SAFERConfig()
    config.trust.ground_truth_enabled = True
    manager = TrustManager(config)

    manager.process_validation(
        "agent-a",
        validation("v-1", cluster="cluster-a"),
        context=ground_truth_context(),
    )
    result = manager.process_validation_detailed(
        "agent-a",
        validation("v-2", cluster="cluster-a"),
        context=ground_truth_context(),
    )

    assert result.accepted is False
    assert "reference cluster" in result.reason


def test_insufficient_validation_history():
    state = AgentTrustState(
        agent_id="agent-a",
        alpha=6.0,
        beta=2.0,
        independent_positive_count=5,
        independent_negative_count=2,
    )
    trust, eligibility = TrustManager().get_eligibility(state)

    assert trust == 0.75
    assert eligibility is EligibilityCategory.INSUFFICIENT_HISTORY


def test_eligible_and_ineligible_thresholds():
    manager = TrustManager()

    eligible = AgentTrustState(
        agent_id="agent-a",
        alpha=10.0,
        beta=2.0,
        independent_positive_count=9,
        independent_negative_count=1,
    )
    ineligible = AgentTrustState(
        agent_id="agent-b",
        alpha=2.0,
        beta=8.0,
        independent_positive_count=1,
        independent_negative_count=9,
    )
    ambiguous = AgentTrustState(
        agent_id="agent-c",
        alpha=6.0,
        beta=4.0,
        independent_positive_count=5,
        independent_negative_count=5,
    )

    _, eligible_category = manager.get_eligibility(eligible)
    _, ineligible_category = manager.get_eligibility(ineligible)
    _, ambiguous_category = manager.get_eligibility(ambiguous)

    assert eligible_category is EligibilityCategory.ELIGIBLE
    assert ineligible_category is EligibilityCategory.INELIGIBLE
    assert ambiguous_category is EligibilityCategory.INSUFFICIENT_HISTORY


def test_ground_truth_disabled_by_default():
    manager = TrustManager()
    result = manager.process_validation_detailed(
        "agent-a",
        validation("v-ground"),
        context=ground_truth_context(),
    )

    assert result.accepted is False
    assert "disabled" in result.reason


def test_ground_truth_requires_explicit_evaluation_mode():
    config = SAFERConfig()
    config.trust.ground_truth_enabled = True
    manager = TrustManager(config)

    rejected = manager.process_validation_detailed(
        "agent-a",
        validation("v-no-mode"),
    )
    accepted = manager.process_validation_detailed(
        "agent-a",
        validation("v-evaluation"),
        context=ground_truth_context(),
    )

    assert rejected.accepted is False
    assert accepted.accepted is True


def test_none_source_does_not_update_trust():
    manager = TrustManager()
    result = manager.process_validation_detailed(
        "agent-a",
        validation(
            "v-none",
            source=ValidationSource.NONE,
        ),
    )

    assert result.accepted is False
    assert result.state.expected_trust == 0.5
    assert result.state.processed_validation_ids == set()


def test_cluster_agreement_requires_independent_reference_clusters():
    manager = TrustManager()
    result = manager.process_validation_detailed(
        "agent-a",
        validation(
            "v-cluster",
            source=ValidationSource.CLUSTER_AGREEMENT,
            cluster="cluster-b",
        ),
        context=TrustProcessingContext(
            evaluated_agent_cluster_id="cluster-a",
            reference_cluster_ids=["cluster-a", "cluster-b"],
        ),
    )

    assert result.accepted is False
    assert "at least 2" in result.reason


def test_cluster_agreement_accepts_two_reference_clusters_not_owned():
    manager = TrustManager()
    first = manager.process_validation_detailed(
        "agent-a",
        validation(
            "v-cluster-1",
            source=ValidationSource.CLUSTER_AGREEMENT,
            cluster="cluster-b",
        ),
        context=TrustProcessingContext(
            evaluated_agent_cluster_id="cluster-a",
            reference_cluster_ids=["cluster-b", "cluster-c"],
            validator_agent_id="validator-a",
            validator_sensor_type="optical",
        ),
    )
    second = manager.process_validation_detailed(
        "agent-a",
        validation(
            "v-cluster-2",
            source=ValidationSource.CLUSTER_AGREEMENT,
            cluster="cluster-c",
        ),
        context=TrustProcessingContext(
            evaluated_agent_cluster_id="cluster-a",
            reference_cluster_ids=["cluster-b", "cluster-c"],
            validator_agent_id="validator-b",
            validator_sensor_type="radar",
        ),
    )

    assert first.accepted is True
    assert second.accepted is True
    state = manager.get_state("agent-a")
    assert state.independent_positive_count == 0
    assert state.alpha == 1.0
    assert state.expected_trust == 0.5


def test_replayed_cluster_agreement_cannot_raise_trust():
    manager = TrustManager()
    for index in range(20):
        result = manager.process_validation_detailed(
            "agent-a",
            validation(
                f"v-replayed-{index}",
                source=ValidationSource.CLUSTER_AGREEMENT,
                outcome=ValidationOutcome.POSITIVE,
                cluster=f"cluster-{index}",
            ),
            context=TrustProcessingContext(
                evaluated_agent_cluster_id="cluster-own",
                reference_cluster_ids=[f"cluster-{index}", "independent-cluster"],
                validator_agent_id=f"validator-{index}",
                validator_sensor_type=("optical", "thermal", "radar")[index % 3],
            ),
        )
        assert result.accepted is True

    state = manager.get_state("agent-a")
    assert state.expected_trust == 0.5
    assert state.independent_positive_count == 0


def test_evaluated_agents_own_cluster_is_excluded():
    manager = TrustManager()
    result = manager.process_validation_detailed(
        "agent-a",
        validation(
            "v-own-cluster",
            source=ValidationSource.CLUSTER_AGREEMENT,
            cluster="cluster-a",
        ),
        context=TrustProcessingContext(
            evaluated_agent_cluster_id="cluster-a",
            reference_cluster_ids=["cluster-a", "cluster-b", "cluster-c"],
        ),
    )

    assert result.accepted is False
    assert "own cluster" in result.reason


def test_own_claim_is_not_counted():
    manager = TrustManager()
    result = manager.process_validation_detailed(
        "agent-a",
        validation("v-own", source=ValidationSource.GROUND_TRUTH),
        context=TrustProcessingContext(claimant_agent_id="agent-a"),
    )

    assert result.accepted is False
    assert "evaluated agent" in result.reason


def test_export_import_round_trip():
    config = SAFERConfig()
    config.trust.ground_truth_enabled = True
    manager = TrustManager(config)
    manager.process_validation(
        "agent-a",
        validation("v-1"),
        context=ground_truth_context(),
    )

    payload = manager.export_json("agent-a")
    restored = TrustManager(config)
    state = restored.import_json(payload)

    assert state.agent_id == "agent-a"
    assert state.alpha == 2.0
    assert state.processed_validation_ids == {"v-1"}
    assert len(restored.get_history("agent-a").events) == 1


def test_repeated_validator_cannot_inflate_trust():
    manager = TrustManager()
    context = TrustProcessingContext(
        validator_agent_id="colluder-a",
        validator_sensor_type="optical",
        evaluated_agent_cluster_id="cluster-a",
        reference_cluster_ids=["cluster-b", "cluster-c"],
    )
    first = manager.process_validation_detailed(
        "agent-a",
        validation(
            "v-validator-1",
            source=ValidationSource.CLUSTER_AGREEMENT,
            cluster="cluster-b",
        ),
        context=context,
    )
    second = manager.process_validation_detailed(
        "agent-a",
        validation(
            "v-validator-2",
            source=ValidationSource.CLUSTER_AGREEMENT,
            cluster="cluster-c",
        ),
        context=context,
    )

    assert first.accepted is True
    assert second.accepted is False
    assert "repeated validator" in second.reason.lower()
    assert manager.get_state("agent-a").independent_positive_count == 0


def test_repeated_validator_modality_cannot_inflate_trust():
    manager = TrustManager()
    context = TrustProcessingContext(
        validator_agent_id="independent-a",
        validator_sensor_type="radar",
        evaluated_agent_cluster_id="cluster-a",
        reference_cluster_ids=["cluster-b", "cluster-c"],
    )
    first = manager.process_validation_detailed(
        "agent-a",
        validation(
            "v-modality-1",
            source=ValidationSource.CLUSTER_AGREEMENT,
            cluster="cluster-b",
        ),
        context=context,
    )
    second_context = context.model_copy(
        update={"validator_agent_id": "independent-b"}
    )
    second = manager.process_validation_detailed(
        "agent-a",
        validation(
            "v-modality-2",
            source=ValidationSource.CLUSTER_AGREEMENT,
            cluster="cluster-c",
        ),
        context=second_context,
    )

    assert first.accepted is True
    assert second.accepted is True
    assert manager.get_state("agent-a").independent_positive_count == 0


def test_self_validation_and_stale_validation_are_rejected():
    manager = TrustManager()
    self_result = manager.process_validation_detailed(
        "agent-a",
        validation(
            "v-self",
            source=ValidationSource.CLUSTER_AGREEMENT,
            cluster="cluster-b",
        ),
        context=TrustProcessingContext(
            validator_agent_id="agent-a",
            evaluated_agent_cluster_id="cluster-a",
            reference_cluster_ids=["cluster-b", "cluster-c"],
        ),
    )
    stale_result = manager.process_validation_detailed(
        "agent-a",
        validation(
            "v-stale",
            source=ValidationSource.CLUSTER_AGREEMENT,
            cluster="cluster-b",
        ),
        context=TrustProcessingContext(
            validator_agent_id="observer-a",
            validation_age_ticks=20,
            stale_after_ticks=10,
            evaluated_agent_cluster_id="cluster-a",
            reference_cluster_ids=["cluster-b", "cluster-c"],
        ),
    )

    assert self_result.accepted is False
    assert "self-validation" in self_result.reason.lower()
    assert stale_result.accepted is False
    assert "stale" in stale_result.reason.lower()


def test_trust_decay_moves_state_toward_neutral():
    manager = TrustManager()
    first = manager.process_validation_detailed(
        "agent-a",
        validation(
            "v-decay",
            source=ValidationSource.CLUSTER_AGREEMENT,
            cluster="cluster-b",
        ),
        context=TrustProcessingContext(
            validator_agent_id="observer-a",
            validator_sensor_type="optical",
            evaluated_agent_cluster_id="cluster-a",
            reference_cluster_ids=["cluster-b", "cluster-c"],
        ),
    )
    second = manager.process_validation_detailed(
        "agent-a",
        validation(
            "v-decay-2",
            source=ValidationSource.CLUSTER_AGREEMENT,
            cluster="cluster-c",
        ),
        context=TrustProcessingContext(
            validator_agent_id="observer-b",
            validator_sensor_type="radar",
            evaluated_agent_cluster_id="cluster-a",
            reference_cluster_ids=["cluster-b", "cluster-c"],
        ),
    )
    assert first.accepted is True
    assert second.accepted is True
    before = manager.get_state("agent-a").expected_trust
    decayed = manager.apply_trust_decay("agent-a", 0.5)

    assert decayed.expected_trust == before == 0.5
    assert 0.0 < decayed.expected_trust < 1.0
