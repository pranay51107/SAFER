from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.sensors.observation import Observation


def make_observation(**overrides):
    values = {
        "timestamp": 12,
        "agent_id": "agent_01",
        "sensor_type": "optical",
        "target_id": "target_01",
        "x": 25.5,
        "y": 40.25,
        "confidence": 0.91,
        "covariance": [[0.25, 0.01], [0.01, 0.36]],
        "uncertainty": 0.35,
    }
    values.update(overrides)
    return Observation(**values)


def test_observation_model_and_serialization():
    observation = make_observation()

    assert observation.timestamp == 12
    assert isinstance(observation.timestamp, int)
    assert observation.sensor_type == "optical"
    assert observation.is_valid()
    assert observation.observation_id.startswith("obs_")
    assert observation.to_dict()["observation_id"] == observation.observation_id


def test_observation_generates_deterministic_id():
    first = make_observation()
    second = make_observation()

    assert first.observation_id == second.observation_id


def test_explicit_observation_id_is_preserved():
    observation = make_observation(observation_id=" external-id ")

    assert observation.observation_id == "external-id"


@pytest.mark.parametrize(
    "covariance",
    [
        [[1.0]],
        [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
        [[1.0, 0.0], [0.0, float("nan")]],
        [[1.0, 0.0], [0.0, float("inf")]],
        [[1.0, 0.0], [0.0, -1.0]],
        [[1.0, 0.2], [0.3, 1.0]],
    ],
)
def test_invalid_covariance_is_rejected(covariance):
    with pytest.raises(ValidationError):
        make_observation(covariance=covariance)


@pytest.mark.parametrize(
    "field,value",
    [
        ("confidence", -0.01),
        ("confidence", 1.01),
        ("confidence", float("nan")),
        ("uncertainty", -0.01),
        ("uncertainty", float("inf")),
    ],
)
def test_invalid_confidence_or_uncertainty_is_rejected(field, value):
    with pytest.raises(ValidationError):
        make_observation(**{field: value})


def test_timestamp_must_remain_an_integer():
    with pytest.raises(ValidationError):
        make_observation(timestamp=12.5)

    with pytest.raises(ValidationError):
        make_observation(timestamp=-1)


def test_to_shared_observation_dict_has_no_trust_score():
    observation = make_observation()

    shared = observation.to_shared_observation_dict()
    assert "trust_score" not in shared
    assert "observation_id" not in shared
    assert shared["target_id"] == "target_01"
    assert shared["covariance"] == [[0.25, 0.01], [0.01, 0.36]]


def test_shared_observation_boundary_keeps_trust_score_implicit():
    observation = make_observation()
    shared = observation.to_shared_observation_dict()

    assert "trust_score" not in shared
