"""Inverse-covariance sensor fusion for Module A."""

from __future__ import annotations

import math
from collections import OrderedDict
from typing import Any, Mapping, Sequence

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from backend.sensors.observation import Observation


class FusionResult(BaseModel):
    """A deterministic result from uncertainty-aware observation fusion."""

    model_config = ConfigDict(extra="forbid")

    target_id: str | None = None
    fused_x: float | None = None
    fused_y: float | None = None
    fused_covariance: list[list[float]] | None = None
    fused_uncertainty: float | None = None
    fused_confidence: float | None = None
    accepted_observation_ids: list[str] = Field(default_factory=list)
    rejected_observations: dict[str, str] = Field(default_factory=dict)
    source_observation_ids: list[str] = Field(default_factory=list)
    mahalanobis_distances: dict[str, float] = Field(default_factory=dict)
    conflict_flagged_count: int = 0
    conflict_mahalanobis_threshold: float = Field(default=3.0, ge=0.0)


def _observation_id(obs: Observation) -> str:
    return (
        obs.observation_id
        if obs.observation_id is not None
        else f"obs_{obs.agent_id}_{obs.timestamp}_{obs.target_id or 'none'}"
    )


def _stabilize_covariance(
    covariance: Sequence[Sequence[float]],
    *,
    regularization_eps: float,
    min_eigenvalue: float,
    max_condition_number: float,
    max_variance_limit: float,
    use_torch: bool,
) -> np.ndarray:
    """Symmetrize and stabilize a covariance matrix before fusion."""
    if use_torch:
        try:
            import torch

            matrix = torch.as_tensor(covariance, dtype=torch.float64)
            matrix = 0.5 * (matrix + matrix.transpose(0, 1))
            matrix = matrix + torch.eye(2, dtype=torch.float64) * float(regularization_eps)
            eigenvalues, eigenvectors = torch.linalg.eigh(matrix)
            eigenvalues = torch.clamp(eigenvalues, min=float(min_eigenvalue))
            largest = torch.max(eigenvalues)
            if largest > 0:
                minimum_for_condition = float(largest.item()) / float(max_condition_number)
                eigenvalues = torch.clamp(
                    eigenvalues,
                    min=max(float(min_eigenvalue), minimum_for_condition),
                )
            stabilized = eigenvectors @ torch.diag(eigenvalues) @ eigenvectors.transpose(0, 1)
            result = stabilized.detach().cpu().numpy()
        except (ImportError, RuntimeError):
            result = None
    else:
        result = None

    if result is None:
        matrix = np.asarray(covariance, dtype=np.float64)
        matrix = 0.5 * (matrix + matrix.T)
        matrix = matrix + np.eye(2, dtype=np.float64) * float(regularization_eps)
        eigenvalues, eigenvectors = np.linalg.eigh(matrix)
        eigenvalues = np.clip(eigenvalues, float(min_eigenvalue), None)
        largest = float(np.max(eigenvalues))
        if largest > 0.0:
            minimum_for_condition = largest / float(max_condition_number)
            eigenvalues = np.maximum(
                eigenvalues,
                max(float(min_eigenvalue), minimum_for_condition),
            )
        result = eigenvectors @ np.diag(eigenvalues) @ eigenvectors.T

    result = 0.5 * (result + result.T)
    if not np.all(np.isfinite(result)):
        raise ValueError("Stabilized covariance contains nonfinite values.")
    if float(np.max(np.diag(result))) > float(max_variance_limit):
        raise ValueError(
            f"Covariance variance exceeds configured limit {max_variance_limit:g}."
        )
    return result


def _validate_observation(
    obs: Observation,
    *,
    max_variance_limit: float,
) -> str | None:
    if not isinstance(obs, Observation) or not obs.is_valid():
        return "observation is invalid or nonfinite"

    covariance = np.asarray(obs.covariance, dtype=np.float64)
    if covariance.shape != (2, 2):
        return "covariance must be a 2x2 matrix"
    if not np.all(np.isfinite(covariance)):
        return "covariance contains nonfinite values"
    if not np.allclose(covariance, covariance.T, rtol=1e-9, atol=1e-12):
        return "covariance must be symmetric"

    eigenvalues = np.linalg.eigvalsh(covariance)
    if float(np.min(eigenvalues)) < -1e-12:
        return "covariance must be positive semidefinite"
    if float(np.max(np.diag(covariance))) > float(max_variance_limit):
        return (
            f"covariance variance exceeds configured limit {max_variance_limit:g}"
        )
    if not math.isfinite(float(obs.x)) or not math.isfinite(float(obs.y)):
        return "observation coordinates are nonfinite"
    if not math.isfinite(float(obs.confidence)):
        return "observation confidence is nonfinite"
    if not math.isfinite(float(obs.uncertainty)):
        return "observation uncertainty is nonfinite"
    return None


def fuse_observations(
    observations: Sequence[Observation],
    *,
    target_id: str | None = None,
    method: str = "inverse_covariance",
    weights: Mapping[str, float] | None = None,
    regularization_eps: float = 1e-6,
    min_eigenvalue: float = 1e-5,
    max_condition_number: float = 1e8,
    max_variance_limit: float = 1e4,
    conflict_mahalanobis_threshold: float = 3.0,
    use_torch: bool = False,
) -> FusionResult | None:
    """Fuse observations using trust-weighted inverse-covariance precision."""
    if method != "inverse_covariance":
        raise ValueError(f"Unsupported fusion method: {method}")

    if regularization_eps <= 0:
        raise ValueError("regularization_eps must be positive")
    if min_eigenvalue <= 0:
        raise ValueError("min_eigenvalue must be positive")
    if max_condition_number <= 1:
        raise ValueError("max_condition_number must be greater than 1")
    if max_variance_limit <= 0:
        raise ValueError("max_variance_limit must be positive")
    if conflict_mahalanobis_threshold < 0:
        raise ValueError("conflict_mahalanobis_threshold must be non-negative")

    rejected: dict[str, str] = {}
    valid_entries: list[
        tuple[Observation, np.ndarray, np.ndarray, float, str]
    ] = []

    for obs in observations:
        obs_id = (
            _observation_id(obs)
            if isinstance(obs, Observation)
            else f"invalid_{len(rejected) + len(valid_entries)}"
        )
        if not isinstance(obs, Observation):
            rejected[obs_id] = "observation is not a Module A Observation"
            continue

        if target_id is not None and obs.target_id != target_id:
            rejected[obs_id] = "observation belongs to a different target"
            continue

        reason = _validate_observation(
            obs,
            max_variance_limit=max_variance_limit,
        )
        if reason is not None:
            rejected[obs_id] = reason
            continue

        raw_weight = 1.0
        if weights is not None:
            if obs_id in weights:
                raw_weight = float(weights[obs_id])
            elif obs.agent_id in weights:
                raw_weight = float(weights[obs.agent_id])
        if not math.isfinite(raw_weight) or raw_weight < 0.0:
            rejected[obs_id] = "external trust weight must be finite and non-negative"
            continue
        if raw_weight == 0.0:
            rejected[obs_id] = "external trust weight is zero"
            continue

        try:
            covariance = _stabilize_covariance(
                obs.covariance,
                regularization_eps=regularization_eps,
                min_eigenvalue=min_eigenvalue,
                max_condition_number=max_condition_number,
                max_variance_limit=max_variance_limit,
                use_torch=use_torch,
            )
            precision = np.linalg.inv(covariance)
        except (ValueError, np.linalg.LinAlgError) as exc:
            rejected[obs_id] = str(exc)
            continue

        position = np.array([obs.x, obs.y], dtype=np.float64)
        valid_entries.append((obs, covariance, precision, raw_weight, obs_id))

    accepted_ids = [entry[4] for entry in valid_entries]
    source_ids = list(accepted_ids)

    if not valid_entries:
        return FusionResult(
            target_id=target_id,
            accepted_observation_ids=[],
            rejected_observations=rejected,
            source_observation_ids=[],
            conflict_mahalanobis_threshold=conflict_mahalanobis_threshold,
        )

    precision_sum = np.zeros((2, 2), dtype=np.float64)
    weighted_position_sum = np.zeros(2, dtype=np.float64)
    confidence_numerator = 0.0
    confidence_denominator = 0.0

    for obs, covariance, precision, trust_weight, _obs_id in valid_entries:
        effective_weight = trust_weight
        weighted_precision = effective_weight * precision
        position = np.array([obs.x, obs.y], dtype=np.float64)

        precision_sum += weighted_precision
        weighted_position_sum += weighted_precision @ position
        confidence_numerator += effective_weight * float(obs.confidence)
        confidence_denominator += effective_weight

    try:
        fused_covariance = np.linalg.inv(precision_sum)
    except np.linalg.LinAlgError:
        for _obs, covariance, _precision, trust_weight, obs_id in valid_entries:
            rejected[obs_id] = "precision matrix could not be inverted"
        accepted_ids = []
        source_ids = []
        return FusionResult(
            target_id=target_id,
            accepted_observation_ids=[],
            rejected_observations=rejected,
            source_observation_ids=[],
            conflict_mahalanobis_threshold=conflict_mahalanobis_threshold,
        )

    fused_covariance = 0.5 * (fused_covariance + fused_covariance.T)
    eigenvalues = np.linalg.eigvalsh(fused_covariance)
    if float(np.min(eigenvalues)) < 0.0:
        fused_covariance = fused_covariance + (
            np.eye(2) * (abs(float(np.min(eigenvalues))) + float(regularization_eps))
        )

    fused_position = fused_covariance @ weighted_position_sum
    fused_uncertainty = float(math.sqrt(max(0.0, float(np.trace(fused_covariance)))))
    fused_confidence = (
        float(np.clip(confidence_numerator / confidence_denominator, 0.0, 1.0))
        if confidence_denominator > 0.0
        else 0.0
    )

    mahalanobis_distances: dict[str, float] = {}
    conflict_count = 0
    for obs, covariance, _precision, _trust_weight, obs_id in valid_entries:
        difference = np.array([obs.x, obs.y], dtype=np.float64) - fused_position
        try:
            eigenvalues = np.linalg.eigvalsh(covariance)
            if float(np.min(eigenvalues)) <= 0.0:
                covariance_precision = np.linalg.pinv(covariance)
            else:
                covariance_precision = np.linalg.inv(covariance)
            distance = float(
                math.sqrt(max(0.0, difference @ covariance_precision @ difference))
            )
        except np.linalg.LinAlgError:
            distance = float("inf")

        mahalanobis_distances[obs_id] = distance
        if distance >= float(conflict_mahalanobis_threshold):
            conflict_count += 1

    return FusionResult(
        target_id=target_id,
        fused_x=float(fused_position[0]),
        fused_y=float(fused_position[1]),
        fused_covariance=[[float(v) for v in row] for row in fused_covariance],
        fused_uncertainty=fused_uncertainty,
        fused_confidence=fused_confidence,
        accepted_observation_ids=accepted_ids,
        rejected_observations=rejected,
        source_observation_ids=source_ids,
        mahalanobis_distances=OrderedDict(
            (key, mahalanobis_distances[key])
            for key in sorted(mahalanobis_distances)
        ),
        conflict_flagged_count=conflict_count,
        conflict_mahalanobis_threshold=conflict_mahalanobis_threshold,
    )


def fuse_observations_by_target(
    observations: Sequence[Observation],
    *,
    method: str = "inverse_covariance",
    weights: Mapping[str, float] | None = None,
    regularization_eps: float = 1e-6,
    min_eigenvalue: float = 1e-5,
    max_condition_number: float = 1e8,
    max_variance_limit: float = 1e4,
    conflict_mahalanobis_threshold: float = 3.0,
    use_torch: bool = False,
) -> dict[str, FusionResult]:
    """Group observations by target and run one deterministic fusion per target."""
    target_groups: dict[str, list[Observation]] = {}
    for obs in observations:
        if not isinstance(obs, Observation):
            continue
        if obs.target_id is None:
            continue
        target_groups.setdefault(obs.target_id, []).append(obs)

    return {
        target: fuse_observations(
            target_observations,
            target_id=target,
            method=method,
            weights=weights,
            regularization_eps=regularization_eps,
            min_eigenvalue=min_eigenvalue,
            max_condition_number=max_condition_number,
            max_variance_limit=max_variance_limit,
            conflict_mahalanobis_threshold=conflict_mahalanobis_threshold,
            use_torch=use_torch,
        )
        for target, target_observations in sorted(target_groups.items())
    }
