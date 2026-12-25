from __future__ import annotations

import numpy as np

from backend.sensors.observation import Observation
from backend.fusion.sensor_fusion import (
    fuse_observations,
    fuse_observations_by_target,
)


def make_observation(
    *,
    observation_id: str,
    target_id: str = "target_01",
    agent_id: str = "agent_01",
    x: float = 10.0,
    y: float = 20.0,
    covariance: list[list[float]] | None = None,
    confidence: float = 0.9,
    uncertainty: float = 1.0,
) -> Observation:
    return Observation(
        timestamp=1,
        agent_id=agent_id,
        sensor_type="optical",
        target_id=target_id,
        x=x,
        y=y,
        confidence=confidence,
        covariance=covariance or [[1.0, 0.0], [0.0, 1.0]],
        uncertainty=uncertainty,
        observation_id=observation_id,
    )


def test_single_observation_is_preserved():
    observation = make_observation(observation_id="one")

    result = fuse_observations([observation])

    assert result is not None
    assert result.fused_x == 10.0
    assert result.fused_y == 20.0
    assert result.accepted_observation_ids == ["one"]
    assert result.source_observation_ids == ["one"]
    assert result.fused_covariance is not None
    assert result.fused_uncertainty is not None


def test_zero_observations_return_empty_result():
    result = fuse_observations([])

    assert result is not None
    assert result.fused_x is None
    assert result.fused_y is None
    assert result.accepted_observation_ids == []
    assert result.rejected_observations == {}


def test_equal_covariance_inverse_fusion_is_arithmetic_mean():
    first = make_observation(observation_id="a", x=10.0, y=20.0)
    second = make_observation(
        observation_id="b",
        agent_id="agent_02",
        x=14.0,
        y=24.0,
    )

    result = fuse_observations([first, second])

    assert result is not None
    assert np.allclose([result.fused_x, result.fused_y], [12.0, 22.0])
    assert np.allclose(
        result.fused_covariance,
        [[0.5000005, 0.0], [0.0, 0.5000005]],
        rtol=1e-5,
    )


def test_external_weights_change_the_weighted_result():
    first = make_observation(
        observation_id="trusted",
        agent_id="agent_01",
        x=10.0,
        y=10.0,
        confidence=0.8,
    )
    second = make_observation(
        observation_id="untrusted",
        agent_id="agent_02",
        x=30.0,
        y=30.0,
        confidence=0.2,
    )

    result = fuse_observations(
        [first, second],
        weights={"trusted": 0.9, "untrusted": 0.1},
    )

    assert result is not None
    assert np.allclose([result.fused_x, result.fused_y], [12.0, 12.0])
    assert np.isclose(result.fused_confidence, 0.74)


def test_zero_external_weight_rejects_observation():
    observation = make_observation(observation_id="zero")

    result = fuse_observations(
        [observation],
        weights={"zero": 0.0},
    )

    assert result is not None
    assert result.accepted_observation_ids == []
    assert "zero" in result.rejected_observations
    assert "weight is zero" in result.rejected_observations["zero"]


def test_covariance_variance_limit_rejects_observation():
    observation = make_observation(
        observation_id="large",
        covariance=[[10001.0, 0.0], [0.0, 1.0]],
    )

    result = fuse_observations(
        [observation],
        max_variance_limit=1000.0,
    )

    assert result is not None
    assert result.accepted_observation_ids == []
    assert "large" in result.rejected_observations
    assert "limit" in result.rejected_observations["large"]


def test_nonfinite_observation_is_rejected():
    observation = make_observation(observation_id="bad").model_copy(
        update={"x": float("nan")}
    )

    result = fuse_observations([observation])

    assert result is not None
    assert result.accepted_observation_ids == []
    assert "bad" in result.rejected_observations


def test_ill_conditioned_covariance_is_stabilized():
    observation = make_observation(
        observation_id="ill",
        covariance=[[1.0, 0.999999], [0.999999, 1.0]],
    )

    result = fuse_observations(
        [observation],
        regularization_eps=1e-6,
        min_eigenvalue=1e-5,
        max_condition_number=1e8,
    )

    assert result is not None
    assert result.accepted_observation_ids == ["ill"]
    assert result.fused_covariance is not None
    assert np.isfinite(np.asarray(result.fused_covariance)).all()


def test_conflict_diagnostics_are_reported_deterministically():
    close = make_observation(
        observation_id="close",
        x=10.0,
        y=10.0,
        covariance=[[0.25, 0.0], [0.0, 0.25]],
    )
    distant = make_observation(
        observation_id="distant",
        agent_id="agent_02",
        x=30.0,
        y=30.0,
        covariance=[[0.25, 0.0], [0.0, 0.25]],
    )

    result = fuse_observations(
        [distant, close],
        conflict_mahalanobis_threshold=3.0,
    )

    assert result is not None
    assert list(result.mahalanobis_distances) == ["close", "distant"]
    assert result.conflict_flagged_count >= 1
    assert set(result.source_observation_ids) == {"close", "distant"}


def test_fusion_groups_observations_by_target():
    first = make_observation(
        observation_id="t1-a",
        target_id="target_01",
        x=10.0,
        y=10.0,
    )
    second = make_observation(
        observation_id="t1-b",
        target_id="target_01",
        agent_id="agent_02",
        x=12.0,
        y=12.0,
    )
    third = make_observation(
        observation_id="t2-a",
        target_id="target_02",
        agent_id="agent_03",
        x=50.0,
        y=60.0,
    )

    results = fuse_observations_by_target([third, first, second])

    assert list(results) == ["target_01", "target_02"]
    assert np.allclose(
        [results["target_01"].fused_x, results["target_01"].fused_y],
        [11.0, 11.0],
    )
    assert np.allclose(
        [results["target_02"].fused_x, results["target_02"].fused_y],
        [50.0, 60.0],
    )
