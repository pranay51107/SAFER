"""Base autonomous heterogeneous agent class and local belief state.

Strict separation of concerns:
- Agents maintain independent local perception states.
- Agents NEVER access ground-truth target positions.
- Agents NEVER calculate trust scores (`trust_score` stays `None` for Module B).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, List, Optional, Sequence

import numpy as np

from shared.config.simulation import AgentSensorType, MovementStrategyType, SensorProfileConfig
from backend.sensors.observation import Observation
from backend.fusion.sensor_fusion import fuse_observations
from .movement import MovementController


@dataclass
class LocalTargetBelief:
    """An agent's local probabilistic belief about one detected target."""

    target_id: str
    estimated_x: float
    estimated_y: float
    covariance: List[List[float]]
    last_timestamp: int
    observation_count: int
    sensor_source: str
    confidence: float
    uncertainty: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "target_id": self.target_id,
            "estimated_x": round(float(self.estimated_x), 4),
            "estimated_y": round(float(self.estimated_y), 4),
            "covariance": [
                [round(float(self.covariance[0][0]), 6), round(float(self.covariance[0][1]), 6)],
                [round(float(self.covariance[1][0]), 6), round(float(self.covariance[1][1]), 6)],
            ],
            "last_timestamp": int(self.last_timestamp),
            "observation_count": int(self.observation_count),
            "sensor_source": self.sensor_source,
            "confidence": round(float(self.confidence), 4),
            "uncertainty": round(float(self.uncertainty), 4),
        }


class BaseAgent:
    """Base class for heterogeneous autonomous sensor agents."""

    def __init__(
        self,
        agent_id: str,
        agent_type: AgentSensorType,
        position: Sequence[float],
        sensor_profile: SensorProfileConfig,
        movement_controller: MovementController,
        *,
        velocity: Optional[Sequence[float]] = None,
        sensor_accuracy: Optional[float] = None,
        detection_range: Optional[float] = None,
        measurement_noise: Optional[float] = None,
        detection_probability: Optional[float] = None,
        false_positive_rate: Optional[float] = None,
        history_maxlen: int = 250,
    ) -> None:
        self.agent_id = agent_id
        self.agent_type: AgentSensorType = agent_type
        self.sensor_type: AgentSensorType = sensor_profile.sensor_type
        self.sensor_profile = sensor_profile
        self.position = np.asarray(position, dtype=np.float64).reshape(2)
        self.velocity = (
            np.asarray(velocity, dtype=np.float64).reshape(2)
            if velocity is not None
            else np.zeros(2, dtype=np.float64)
        )

        # Agent-specific sensor characteristics (heterogeneous across agents)
        self.sensor_accuracy = float(
            np.clip(
                sensor_accuracy if sensor_accuracy is not None else sensor_profile.sensor_accuracy,
                0.05,
                1.0,
            )
        )
        self.detection_range = float(
            max(1.0, detection_range if detection_range is not None else sensor_profile.detection_range)
        )
        self.measurement_noise = float(
            max(
                0.05,
                measurement_noise if measurement_noise is not None else sensor_profile.measurement_noise_std,
            )
        )
        self.detection_probability = float(
            np.clip(
                detection_probability
                if detection_probability is not None
                else sensor_profile.detection_probability,
                0.05,
                0.995,
            )
        )
        self.false_positive_rate = float(
            np.clip(
                false_positive_rate
                if false_positive_rate is not None
                else sensor_profile.false_positive_rate,
                0.0,
                0.9,
            )
        )

        self.movement_controller = movement_controller
        self.health_status: str = "active"
        self.observation_history: Deque[Observation] = deque(maxlen=history_maxlen)
        self.local_belief_state: Dict[str, LocalTargetBelief] = {}
        self.latest_observations: List[Observation] = []
        self.position_history: List[tuple[int, float, float]] = [
            (0, float(self.position[0]), float(self.position[1]))
        ]
        # Neighbors populated ONLY externally (e.g., via Module C network adapter)
        self.neighbors: List[str] = []

    @property
    def movement_strategy(self) -> MovementStrategyType:
        return self.movement_controller.strategy

    def move(
        self,
        other_positions: Sequence[np.ndarray],
        dt: float,
        rng: np.random.Generator,
        timestamp: int,
    ) -> None:
        """Move independently using the agent's assigned movement controller."""
        new_pos, new_vel = self.movement_controller.compute_step(
            position=self.position,
            velocity=self.velocity,
            other_positions=other_positions,
            dt=dt,
            rng=rng,
        )
        self.position = new_pos
        self.velocity = new_vel
        self.position_history.append((timestamp, float(self.position[0]), float(self.position[1])))

    def ingest_observations(self, observations: Sequence[Observation]) -> None:
        """Store local observations and update the agent's independent belief state.

        This method only ever receives noisy `Observation` objects — never ground truth.
        """
        self.latest_observations = list(observations)
        for obs in observations:
            self.observation_history.append(obs)
            self._update_belief_with_observation(obs, source_label=f"{self.agent_id}:{obs.sensor_type}")

    def fuse_peer_observations(self, peer_observations: Sequence[Observation]) -> None:
        """Optionally update local belief from peer observations delivered by Module C.

        Performs simple local inverse-covariance update against this agent's current
        belief for matching `target_id`. Does NOT assign trust scores.
        """
        for obs in peer_observations:
            if obs.agent_id == self.agent_id or obs.target_id is None:
                continue
            self._update_belief_with_observation(obs, source_label=f"peer:{obs.agent_id}:{obs.sensor_type}")

    def _update_belief_with_observation(self, obs: Observation, source_label: str) -> None:
        if obs.target_id is None or not obs.is_valid():
            return

        tid = obs.target_id
        existing = self.local_belief_state.get(tid)
        if existing is None:
            self.local_belief_state[tid] = LocalTargetBelief(
                target_id=tid,
                estimated_x=obs.x,
                estimated_y=obs.y,
                covariance=obs.covariance,
                last_timestamp=obs.timestamp,
                observation_count=1,
                sensor_source=source_label,
                confidence=obs.confidence,
                uncertainty=obs.uncertainty,
            )
            return

        # Mild temporal process noise inflation since the last local observation
        elapsed = max(0, obs.timestamp - existing.last_timestamp)
        prior_cov = np.asarray(existing.covariance, dtype=np.float64) + (0.45 * elapsed) * np.eye(2)
        prior_obs = Observation(
            timestamp=existing.last_timestamp,
            agent_id=self.agent_id,
            sensor_type=self.sensor_type,
            target_id=tid,
            x=existing.estimated_x,
            y=existing.estimated_y,
            confidence=existing.confidence,
            covariance=prior_cov.tolist(),
            uncertainty=float(np.sqrt(max(0.0, np.trace(prior_cov)))),
        )
        fused = fuse_observations([prior_obs, obs], target_id=tid)
        if fused is not None:
            self.local_belief_state[tid] = LocalTargetBelief(
                target_id=tid,
                estimated_x=fused.fused_x,
                estimated_y=fused.fused_y,
                covariance=fused.fused_covariance,
                last_timestamp=obs.timestamp,
                observation_count=existing.observation_count + 1,
                sensor_source=source_label,
                confidence=fused.fused_confidence,
                uncertainty=fused.fused_uncertainty,
            )

    def get_profile_summary(self) -> Dict[str, Any]:
        """Return a JSON-serializable summary of this agent's state and sensor profile."""
        return {
            "agent_id": self.agent_id,
            "agent_type": self.agent_type,
            "sensor_type": self.sensor_type,
            "position": {"x": round(float(self.position[0]), 4), "y": round(float(self.position[1]), 4)},
            "velocity": {"vx": round(float(self.velocity[0]), 4), "vy": round(float(self.velocity[1]), 4)},
            "movement_strategy": self.movement_strategy,
            "sensor_accuracy": round(self.sensor_accuracy, 4),
            "detection_range": round(self.detection_range, 4),
            "measurement_noise": round(self.measurement_noise, 4),
            "detection_probability": round(self.detection_probability, 4),
            "false_positive_rate": round(self.false_positive_rate, 4),
            "noise_model": self.sensor_profile.noise_model,
            "health_status": self.health_status,
            "neighbors": list(self.neighbors),
            "trust_score": None,  # Module B populates trust scores
            "observation_count": len(self.observation_history),
            "local_belief_state": {
                tid: belief.to_dict() for tid, belief in self.local_belief_state.items()
            },
        }
