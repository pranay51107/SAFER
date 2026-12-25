"""Complete Module A heterogeneous sensor and environment simulation engine."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

from backend.agents.base_agent import BaseAgent
from backend.agents.movement import MovementController
from backend.agents.optical_agent import OpticalAgent
from backend.agents.radar_agent import RadarAgent
from backend.agents.thermal_agent import ThermalAgent
from shared.config.simulation import AgentOverridesConfig, AgentSensorType, SimulationConfig
from backend.environment.world import WorldEnvironment
from backend.integration.shared_state import build_shared_states_from_observations
from backend.sensors.observation import Observation
from backend.fusion.sensor_fusion import fuse_observations, fuse_observations_by_target
from backend.persistence.manager import PersistenceManager


class Simulation:
    """Runs an autonomous multi-agent sensing and uncertainty-aware fusion simulation."""

    def __init__(
        self,
        config: SimulationConfig,
        persistence: PersistenceManager | None = None,
    ) -> None:
        self.config = config
        self.persistence = persistence
        self.run_id: str | None = None
        self.rng = np.random.default_rng(config.seed)
        self.world: WorldEnvironment | None = None
        self.agents: list[BaseAgent] = []
        self.current_step = 0
        self._ground_truth: list[dict[str, Any]] = []
        self._observations: list[Observation] = []
        self._observations_by_step: dict[int, list[Observation]] = {}
        self._fused_estimates: list[dict[str, Any]] = []
        self._arithmetic_estimates: list[dict[str, Any]] = []
        self._fused_by_step: dict[int, list[dict[str, Any]]] = {}
        self._arithmetic_by_step: dict[int, list[dict[str, Any]]] = {}
        self._shared_states: list[dict[str, Any]] = []
        self._metrics: dict[str, Any] | None = None
        self._failure_states: dict[str, str] = {}

    def initialize(self) -> None:
        """Initialize the world, agents, and reproducible random state."""
        self.rng = np.random.default_rng(self.config.seed)
        self.world = WorldEnvironment(self.config, self.rng)
        self.agents = []
        self.current_step = 0
        self._ground_truth = []
        self._observations = []
        self._observations_by_step = {}
        self._fused_estimates = []
        self._arithmetic_estimates = []
        self._fused_by_step = {}
        self._arithmetic_by_step = {}
        self._shared_states = []
        self._metrics = None
        self._failure_states = {}

        self._initialize_agents()
        if self.persistence is not None:
            if self.persistence.run_id is None:
                self.run_id = self.persistence.begin_run(
                    experiment_name="module_a_simulation",
                    seed=self.config.seed,
                    configuration=self.config.model_dump(mode="json"),
                    agent_count=self.config.num_agents,
                )
            else:
                self.run_id = self.persistence.run_id
            for agent in self.agents:
                self.persistence.persist_agent(
                    agent.agent_id,
                    agent.agent_type,
                    {
                        "position": [float(agent.position[0]), float(agent.position[1])],
                        "detection_range": float(agent.detection_range),
                        "health_status": self._failure_states.get(agent.agent_id, "active"),
                    },
                )
        self._ground_truth.append(
            self.world.get_ground_truth_snapshot().to_dict()
        )

    def _initialize_agents(self) -> None:
        if self.world is None:
            raise RuntimeError("Simulation world is not initialized.")

        for index in range(self.config.num_agents):
            override: AgentOverridesConfig | None = None
            if self.config.agent_overrides is not None:
                override = self.config.agent_overrides[index]
                sensor_type: AgentSensorType = override.agent_type
            else:
                sensor_type = self._sensor_type_for_index(index)

            profile = self.config.sensor_profiles[sensor_type].model_copy(deep=True)
            if override is None:
                jitter = float(self.rng.uniform(
                    1.0 - self.config.heterogeneity_jitter,
                    1.0 + self.config.heterogeneity_jitter,
                ))
                profile.sensor_accuracy = float(np.clip(profile.sensor_accuracy * jitter, 0.05, 1.0))
                profile.measurement_noise_std = max(
                    0.05,
                    profile.measurement_noise_std * jitter,
                )
                profile.detection_range = max(
                    1.0,
                    profile.detection_range * float(
                        np.clip(jitter, 0.85, 1.15)
                    ),
                )
                profile.detection_probability = float(
                    np.clip(profile.detection_probability * jitter, 0.05, 0.995)
                )
            else:
                if override.measurement_noise_std is not None:
                    profile.measurement_noise_std = override.measurement_noise_std
                if override.detection_range is not None:
                    profile.detection_range = override.detection_range
                if override.detection_probability is not None:
                    profile.detection_probability = override.detection_probability
                if override.false_positive_rate is not None:
                    profile.false_positive_rate = override.false_positive_rate

            if override is not None and override.position is not None:
                position = np.asarray(override.position, dtype=np.float64)
            else:
                position = np.array(
                    [
                        self.rng.uniform(
                            0.05 * self.world.width,
                            0.95 * self.world.width,
                        ),
                        self.rng.uniform(
                            0.05 * self.world.height,
                            0.95 * self.world.height,
                        ),
                    ],
                    dtype=np.float64,
                )

            if override is not None and override.movement_strategy is not None:
                strategy = override.movement_strategy
            else:
                strategy = (
                    "stationary"
                    if index % 7 == 6
                    else "coverage"
                    if index % 3 == 0
                    else "waypoint"
                )

            if strategy in ("coverage", "waypoint"):
                waypoints = (
                    MovementController.create_coverage_waypoints(
                        index,
                        self.config.num_agents,
                        self.world.width,
                        self.world.height,
                    )
                    if strategy == "coverage"
                    else MovementController.create_patrol_waypoints(
                        self.rng,
                        self.world.width,
                        self.world.height,
                    )
                )
            else:
                waypoints = None

            movement = MovementController(
                strategy=strategy,
                speed=override.speed if override is not None and override.speed is not None
                else profile.default_speed,
                movement_config=self.config.movement,
                grid_width=self.world.width,
                grid_height=self.world.height,
                waypoints=waypoints,
            )

            agent_id = (
                override.agent_id
                if override is not None and override.agent_id is not None
                else f"agent_{index + 1:02d}"
            )
            kwargs: dict[str, Any] = {
                "agent_id": agent_id,
                "position": position,
                "sensor_profile": profile,
                "movement_controller": movement,
            }
            if override is not None:
                kwargs.update({
                    "sensor_accuracy": profile.sensor_accuracy,
                    "detection_range": profile.detection_range,
                    "measurement_noise": profile.measurement_noise_std,
                    "detection_probability": profile.detection_probability,
                    "false_positive_rate": profile.false_positive_rate,
                })

            if sensor_type == "optical":
                agent = OpticalAgent(**kwargs)
            elif sensor_type == "thermal":
                agent = ThermalAgent(**kwargs)
            else:
                agent = RadarAgent(**kwargs)

            self.agents.append(agent)
            self._failure_states[agent.agent_id] = "active"

    def _sensor_type_for_index(self, index: int) -> AgentSensorType:
        counts = self.config.agent_type_counts
        positions: list[AgentSensorType] = []
        for sensor_type in ("optical", "thermal", "radar"):
            positions.extend([sensor_type] * int(counts.get(sensor_type, 0)))
        if not positions:
            return "optical"
        return positions[index % len(positions)]

    def run(self) -> dict[str, Any]:
        """Execute all configured timesteps and return the metrics dictionary."""
        if self.world is None:
            self.initialize()

        for _ in range(self.config.num_steps):
            self._step()
        self._metrics = self._calculate_metrics()
        if self.persistence is not None:
            self.persistence.complete_experiment(
                self._metrics,
                status="completed",
            )
        return self._metrics

    def _step(self) -> None:
        if self.world is None:
            raise RuntimeError("Simulation world is not initialized.")

        self.world.step()
        self.current_step = self.world.timestamp

        other_positions = [agent.position.copy() for agent in self.agents]
        for agent in self.agents:
            if self._failure_states.get(agent.agent_id) == "offline":
                agent.health_status = "offline"
            else:
                agent.health_status = "active"
            agent.move(
                [position for position in other_positions if not np.array_equal(position, agent.position)],
                self.config.dt,
                self.rng,
                self.current_step,
            )

        other_positions = [agent.position.copy() for agent in self.agents]
        step_observations: list[Observation] = []
        target_map = self.world.get_target_map()

        for agent in self.agents:
            self._update_failure_state(agent)
            local_observations = self._generate_observations(agent, target_map)
            agent.ingest_observations(local_observations)
            step_observations.extend(local_observations)

            # Shared-state records are one-per-observation, or one null observation.
            agent_states = build_shared_states_from_observations(
                simulation_id=self.config.simulation_id,
                timestamp=self.current_step,
                agent_id=agent.agent_id,
                agent_type=agent.agent_type,
                x=float(agent.position[0]),
                y=float(agent.position[1]),
                observations=local_observations,
                neighbors=agent.neighbors,
                health_status=agent.health_status,
            )
            self._shared_states.extend(
                state.model_dump(mode="json")
                for state in agent_states
            )

        self._observations.extend(step_observations)
        self._observations_by_step[self.current_step] = list(step_observations)
        if self.persistence is not None:
            for observation in step_observations:
                covariance = observation.covariance.tolist() if hasattr(observation.covariance, "tolist") else observation.covariance
                self.persistence.persist_observation(
                    observation.observation_id,
                    observation.agent_id,
                    observation.sensor_type,
                    {
                        "x": float(observation.x),
                        "y": float(observation.y),
                        "confidence": float(observation.confidence),
                        "uncertainty": float(observation.uncertainty),
                        "target_id": observation.target_id,
                        "covariance": covariance,
                        "position": [float(observation.x), float(observation.y)],
                    },
                    int(observation.timestamp),
                )
        self._ground_truth.append(
            self.world.get_ground_truth_snapshot().to_dict()
        )

        arithmetic = self._calculate_arithmetic_baseline(step_observations)
        self._arithmetic_estimates.extend(arithmetic)
        self._arithmetic_by_step[self.current_step] = arithmetic

        if self.config.fusion.enabled:
            fused = self._calculate_inverse_covariance_fusion(step_observations)
        else:
            fused = []
        self._fused_estimates.extend(fused)
        self._fused_by_step[self.current_step] = fused

    def _update_failure_state(self, agent: BaseAgent) -> None:
        if not self.config.sensor_failures.enabled:
            self._failure_states[agent.agent_id] = "active"
            agent.health_status = "active"
            return

        state = self._failure_states.get(agent.agent_id, "active")
        failure_cfg = self.config.sensor_failures

        if state == "offline":
            if self.rng.random() < failure_cfg.recovery_probability_per_step:
                state = "active"
        elif state == "degraded":
            if self.rng.random() < failure_cfg.recovery_probability_per_step:
                state = "active"
            elif self.rng.random() < failure_cfg.offline_probability_per_step:
                state = "offline"
        else:
            roll = float(self.rng.random())
            if roll < failure_cfg.offline_probability_per_step:
                state = "offline"
            elif roll < (
                failure_cfg.offline_probability_per_step
                + failure_cfg.degrade_probability_per_step
            ):
                state = "degraded"

        self._failure_states[agent.agent_id] = state
        agent.health_status = state

    def _generate_observations(
        self,
        agent: BaseAgent,
        target_map: Mapping[str, np.ndarray],
    ) -> list[Observation]:
        if self.world is None:
            return []

        health = self._failure_states.get(agent.agent_id, "active")
        if health == "offline":
            return []

        observations: list[Observation] = []
        profile = agent.sensor_profile
        failure_cfg = self.config.sensor_failures
        degradation_multiplier = (
            failure_cfg.degraded_noise_multiplier
            if health == "degraded"
            else 1.0
        )
        detection_multiplier = (
            failure_cfg.degraded_detection_multiplier
            if health == "degraded"
            else 1.0
        )

        in_range_count = 0
        for target_id, truth_position in target_map.items():
            distance = float(np.linalg.norm(agent.position - truth_position))
            if distance > agent.detection_range:
                continue
            in_range_count += 1

            interference = self.world.compute_local_interference(
                agent.position,
                truth_position,
            )
            degradation = (
                profile.visibility_sensitivity * interference["visibility"]
                + profile.thermal_sensitivity * interference["thermal"]
                + profile.clutter_sensitivity * interference["clutter"]
                + profile.occlusion_sensitivity * interference["occlusion"]
            ) / (
                profile.visibility_sensitivity
                + profile.thermal_sensitivity
                + profile.clutter_sensitivity
                + profile.occlusion_sensitivity
                + 1e-12
            )
            detection_probability = float(
                np.clip(
                    profile.detection_probability
                    * detection_multiplier
                    * (1.0 - 0.75 * degradation),
                    0.05,
                    0.995,
                )
            )

            if self.rng.random() > detection_probability:
                continue

            noise_std = (
                profile.measurement_noise_std
                * degradation_multiplier
                * (1.0 + 0.75 * degradation)
            )
            noise_std *= float(
                np.clip(distance / max(agent.detection_range, 1e-6), 0.25, 1.75)
            )

            if profile.noise_model == "polar_gaussian":
                range_std = profile.range_noise_std * noise_std
                bearing_std = profile.bearing_noise_std_rad
                measured_range = max(
                    0.05,
                    distance + float(self.rng.normal(0.0, range_std)),
                )
                bearing = float(np.arctan2(
                    truth_position[1] - agent.position[1],
                    truth_position[0] - agent.position[0],
                ))
                bearing += float(self.rng.normal(0.0, bearing_std))
                estimate = agent.position + measured_range * np.array(
                    [np.cos(bearing), np.sin(bearing)],
                    dtype=np.float64,
                )
                radial_std = range_std
                tangential_std = max(
                    range_std,
                    measured_range * bearing_std,
                )
                unit = np.array([np.cos(bearing), np.sin(bearing)])
                tangent = np.array([-unit[1], unit[0]])
                covariance = (
                    radial_std * radial_std * np.outer(unit, unit)
                    + tangential_std * tangential_std * np.outer(tangent, tangent)
                )
            elif profile.noise_model == "student_t":
                scale = noise_std
                draw = np.sqrt((profile.student_t_df - 2.0) / profile.student_t_df)
                noise = np.array(
                    [
                        self.rng.standard_t(profile.student_t_df) * scale * draw,
                        self.rng.standard_t(profile.student_t_df) * scale * draw,
                    ],
                    dtype=np.float64,
                )
                estimate = truth_position + noise
                covariance = np.eye(2) * (noise_std * noise_std)
            else:
                anisotropy = profile.anisotropy_ratio
                covariance = np.array(
                    [
                        [noise_std * noise_std, 0.0],
                        [0.0, noise_std * noise_std * anisotropy],
                    ],
                    dtype=np.float64,
                )
                angle = float(self.rng.uniform(0.0, 2.0 * np.pi))
                rotation = np.array(
                    [[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]],
                    dtype=np.float64,
                )
                covariance = rotation @ covariance @ rotation.T
                noise = self.rng.multivariate_normal(
                    mean=np.zeros(2),
                    cov=covariance,
                )
                estimate = truth_position + noise

            estimate = np.clip(
                estimate,
                [0.5, 0.5],
                [self.world.width - 0.5, self.world.height - 0.5],
            )
            confidence = float(
                np.clip(
                    agent.sensor_accuracy
                    * (1.0 - 0.55 * degradation)
                    * (1.0 - 0.30 * distance / max(agent.detection_range, 1e-6)),
                    0.05,
                    0.995,
                )
            )
            uncertainty = float(
                np.sqrt(max(0.0, float(np.trace(covariance))))
            )

            observations.append(
                Observation(
                    timestamp=self.current_step,
                    agent_id=agent.agent_id,
                    sensor_type=agent.agent_type,
                    target_id=target_id,
                    x=float(estimate[0]),
                    y=float(estimate[1]),
                    confidence=confidence,
                    covariance=covariance.tolist(),
                    uncertainty=uncertainty,
                )
            )

        false_positive_probability = float(
            np.clip(
                profile.false_positive_rate
                * (1.0 + 1.5 * (
                    interference["clutter"]
                    if "interference" in locals()
                    else 0.0
                )),
                0.0,
                0.9,
            )
        )
        if in_range_count > 0 and self.rng.random() < false_positive_probability:
            noise_std = profile.measurement_noise_std * 2.0 * degradation_multiplier
            observations.append(
                Observation(
                    timestamp=self.current_step,
                    agent_id=agent.agent_id,
                    sensor_type=agent.agent_type,
                    target_id=None,
                    x=float(self.rng.uniform(0.0, self.world.width)),
                    y=float(self.rng.uniform(0.0, self.world.height)),
                    confidence=float(np.clip(profile.false_positive_rate * 0.5, 0.05, 0.5)),
                    covariance=(np.eye(2) * noise_std * noise_std).tolist(),
                    uncertainty=float(noise_std * np.sqrt(2.0)),
                )
            )

        return observations

    def _calculate_arithmetic_baseline(
        self,
        observations: Sequence[Observation],
    ) -> list[dict[str, Any]]:
        estimates: list[dict[str, Any]] = []
        groups: dict[str, list[Observation]] = {}
        for obs in observations:
            if obs.target_id is not None:
                groups.setdefault(obs.target_id, []).append(obs)

        for target_id in sorted(groups):
            target_observations = groups[target_id]
            positions = np.asarray(
                [[obs.x, obs.y] for obs in target_observations],
                dtype=np.float64,
            )
            mean_position = np.mean(positions, axis=0)
            covariance = np.mean(
                [
                    np.asarray(obs.covariance, dtype=np.float64)
                    for obs in target_observations
                ],
                axis=0,
            )
            uncertainty = float(
                np.sqrt(max(0.0, float(np.trace(covariance))))
            )
            confidence = float(
                np.clip(
                    np.mean([obs.confidence for obs in target_observations]),
                    0.0,
                    1.0,
                )
            )
            estimates.append({
                "target_id": target_id,
                "timestamp": self.current_step,
                "x": round(float(mean_position[0]), 4),
                "y": round(float(mean_position[1]), 4),
                "covariance": [
                    [round(float(value), 6) for value in row]
                    for row in covariance
                ],
                "uncertainty": round(uncertainty, 4),
                "confidence": round(confidence, 4),
                "observation_count": len(target_observations),
                "rejected_count": 0,
                "source_agent_ids": [
                    obs.agent_id for obs in target_observations
                ],
                "source_sensor_types": [
                    obs.sensor_type for obs in target_observations
                ],
                "source_observation_ids": [
                    obs.observation_id or ""
                    for obs in target_observations
                ],
                "method": "arithmetic_mean",
                "is_conflicting": False,
                "max_mahalanobis_distance": 0.0,
                "nis_statistic": 0.0,
                "weights_used": [1.0] * len(target_observations),
            })
        return estimates

    def _calculate_inverse_covariance_fusion(
        self,
        observations: Sequence[Observation],
    ) -> list[dict[str, Any]]:
        results = fuse_observations_by_target(
            observations,
            method="inverse_covariance",
            weights=None,
            regularization_eps=self.config.fusion.regularization_eps,
            min_eigenvalue=self.config.fusion.min_eigenvalue,
            max_condition_number=self.config.fusion.max_condition_number,
            max_variance_limit=self.config.fusion.max_variance_limit,
            conflict_mahalanobis_threshold=self.config.fusion.conflict_mahalanobis_threshold,
            use_torch=self.config.fusion.use_torch,
        )

        estimates: list[dict[str, Any]] = []
        obs_by_id = {
            obs.observation_id: obs
            for obs in observations
            if obs.observation_id is not None
        }
        for target_id in sorted(results):
            result = results[target_id]
            if result.fused_x is None or result.fused_y is None:
                continue
            source_observations = [
                obs_by_id[obs_id]
                for obs_id in result.source_observation_ids
                if obs_id in obs_by_id
            ]
            distances = list(result.mahalanobis_distances.values())
            max_distance = max(distances) if distances else 0.0
            nis = sum(
                distance * distance
                for distance in distances
                if np.isfinite(distance)
            )
            estimates.append({
                "target_id": target_id,
                "timestamp": self.current_step,
                "x": round(float(result.fused_x), 4),
                "y": round(float(result.fused_y), 4),
                "covariance": [
                    [round(float(value), 6) for value in row]
                    for row in (result.fused_covariance or [[0.0, 0.0], [0.0, 0.0]])
                ],
                "uncertainty": round(float(result.fused_uncertainty or 0.0), 4),
                "confidence": round(float(result.fused_confidence or 0.0), 4),
                "observation_count": len(source_observations),
                "rejected_count": len(result.rejected_observations),
                "source_agent_ids": [
                    obs.agent_id for obs in source_observations
                ],
                "source_sensor_types": [
                    obs.sensor_type for obs in source_observations
                ],
                "source_observation_ids": list(result.source_observation_ids),
                "method": "inverse_covariance",
                "is_conflicting": result.conflict_flagged_count > 0,
                "max_mahalanobis_distance": round(float(max_distance), 4),
                "nis_statistic": round(float(nis), 4),
                "weights_used": [1.0] * len(source_observations),
            })
        return estimates

    def get_shared_states(
        self,
        timestamp: int | None = None,
    ) -> list[dict[str, Any]]:
        if timestamp is None:
            return [dict(state) for state in self._shared_states]
        return [
            dict(state)
            for state in self._shared_states
            if int(state["timestamp"]) == int(timestamp)
        ]

    def get_ground_truth(self) -> list[dict[str, Any]]:
        return [dict(snapshot) for snapshot in self._ground_truth]

    def get_observations(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for obs in self._observations:
            item = obs.to_dict()
            item["noise_model"] = (
                self.config.sensor_profiles[obs.sensor_type].noise_model
            )
            item["metadata"] = {
                "health_status": self._failure_states.get(
                    obs.agent_id,
                    "active",
                ),
                "estimated_range": None,
            }
            result.append(item)
        return result

    def get_fused_estimates(self) -> list[dict[str, Any]]:
        return [dict(estimate) for estimate in self._fused_estimates]

    def get_arithmetic_baseline_estimates(self) -> list[dict[str, Any]]:
        return [dict(estimate) for estimate in self._arithmetic_estimates]

    def get_metrics(self) -> dict[str, Any]:
        if self._metrics is None:
            if self.world is None:
                self.initialize()
            return self._calculate_metrics()
        return self._metrics

    def get_visualization_data(
        self,
        timestamp: int | None = None,
    ) -> dict[str, Any]:
        if timestamp is None:
            timestamp = self.current_step
        ground_truth = next(
            (
                snapshot
                for snapshot in reversed(self._ground_truth)
                if int(snapshot["timestamp"]) == int(timestamp)
            ),
            None,
        )
        return {
            "simulation_id": self.config.simulation_id,
            "timestamp": int(timestamp),
            "agents": [
                agent.get_profile_summary()
                for agent in self.agents
            ],
            "observations": [
                obs.to_dict()
                for obs in self._observations_by_step.get(timestamp, [])
            ],
            "fused_estimates": [
                estimate
                for estimate in self._fused_by_step.get(timestamp, [])
            ],
            "arithmetic_baseline": [
                estimate
                for estimate in self._arithmetic_by_step.get(timestamp, [])
            ],
            "ground_truth": ground_truth,
            "shared_states": self.get_shared_states(timestamp),
        }

    def get_agent_by_id(self, agent_id: str) -> BaseAgent | None:
        for agent in self.agents:
            if agent.agent_id == agent_id:
                return agent
        return None

    def sync_external_topology_from_neighbors(self) -> None:
        """Record that topology is synchronized; Module C remains the owner."""
        return None

    def export_results(self, output_dir: str | Path) -> list[str]:
        """Export experiment-compatible JSON and CSV artifacts."""
        out = Path(output_dir)
        data_dir = out / "simulation_data"
        metrics_dir = out / "metrics"
        data_dir.mkdir(parents=True, exist_ok=True)
        metrics_dir.mkdir(parents=True, exist_ok=True)

        prefix = self.config.simulation_id
        files: list[str] = []

        def write_json(name: str, payload: Any) -> None:
            path = data_dir / name
            path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            files.append(str(path))

        write_json(f"{prefix}_config.json", self.config.model_dump(mode="json"))
        write_json(f"{prefix}_ground_truth.json", self.get_ground_truth())
        write_json(f"{prefix}_observations.json", self.get_observations())
        write_json(f"{prefix}_fused_estimates.json", self.get_fused_estimates())
        write_json(f"{prefix}_shared_states.json", self.get_shared_states())

        sample_states = [
            state
            for state in self.get_shared_states()
            if state["timestamp"] in (1, max(1, self.current_step))
        ]
        write_json(f"{prefix}_sample_shared_states.json", sample_states)

        obs_df = pd.DataFrame([
            {
                "observation_id": item["observation_id"],
                "timestamp": item["timestamp"],
                "agent_id": item["agent_id"],
                "sensor_type": item["sensor_type"],
                "target_id": item["target_id"],
                "x": item["x"],
                "y": item["y"],
                "confidence": item["confidence"],
                "uncertainty": item["uncertainty"],
                "cov_xx": item["covariance"][0][0],
                "cov_xy": item["covariance"][0][1],
                "cov_yy": item["covariance"][1][1],
                "noise_model": item["noise_model"],
            }
            for item in self.get_observations()
        ])
        obs_csv = data_dir / f"{prefix}_observations.csv"
        obs_df.to_csv(obs_csv, index=False)
        files.append(str(obs_csv))

        fused_df = pd.DataFrame([
            {
                "target_id": item["target_id"],
                "timestamp": item["timestamp"],
                "x": item["x"],
                "y": item["y"],
                "uncertainty": item["uncertainty"],
                "confidence": item["confidence"],
                "observation_count": item["observation_count"],
                "is_conflicting": item["is_conflicting"],
                "max_mahalanobis_distance": item["max_mahalanobis_distance"],
                "method": item["method"],
                "source_agents": ",".join(item["source_agent_ids"]),
            }
            for item in self.get_fused_estimates()
        ])
        fused_csv = data_dir / f"{prefix}_fused_estimates.csv"
        fused_df.to_csv(fused_csv, index=False)
        files.append(str(fused_csv))

        metrics = self.get_metrics()
        metrics_path = metrics_dir / f"{prefix}_metrics.json"
        metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
        files.append(str(metrics_path))

        return files

    def _calculate_metrics(self) -> dict[str, Any]:
        truth_by_step: dict[int, dict[str, np.ndarray]] = {}
        for snapshot in self._ground_truth:
            timestamp = int(snapshot["timestamp"])
            truth_by_step[timestamp] = {
                target["target_id"]: np.array([target["x"], target["y"]], dtype=np.float64)
                for target in snapshot["targets"]
                if target["active"]
            }

        def metric_for_observations(
            selected: Iterable[Observation],
            sensor_filter: str | None = None,
        ) -> dict[str, Any]:
            selected_list = [
                obs
                for obs in selected
                if sensor_filter is None or obs.sensor_type == sensor_filter
            ]
            true_positive = [
                obs for obs in selected_list
                if obs.target_id is not None
                and obs.target_id in truth_by_step.get(obs.timestamp, {})
            ]
            false_positive = [
                obs for obs in selected_list
                if obs.target_id is None
            ]

            errors_x: list[float] = []
            errors_y: list[float] = []
            euclidean_errors: list[float] = []
            uncertainties: list[float] = []
            confidences: list[float] = []
            mahalanobis: list[float] = []
            nees: list[float] = []

            for obs in true_positive:
                truth = truth_by_step[obs.timestamp][obs.target_id]
                estimate = np.array([obs.x, obs.y], dtype=np.float64)
                error = estimate - truth
                euclidean = float(np.linalg.norm(error))
                covariance = np.asarray(obs.covariance, dtype=np.float64)
                try:
                    covariance_precision = np.linalg.inv(covariance)
                    mahalanobis_distance = float(
                        np.sqrt(max(0.0, error @ covariance_precision @ error))
                    )
                    nees_value = float(error @ covariance_precision @ error)
                except np.linalg.LinAlgError:
                    mahalanobis_distance = euclidean
                    nees_value = euclidean * euclidean

                errors_x.append(float(error[0]))
                errors_y.append(float(error[1]))
                euclidean_errors.append(euclidean)
                uncertainties.append(float(obs.uncertainty))
                confidences.append(float(obs.confidence))
                mahalanobis.append(mahalanobis_distance)
                nees.append(nees_value)

            mae_x = float(np.mean(np.abs(errors_x))) if errors_x else 0.0
            mae_y = float(np.mean(np.abs(errors_y))) if errors_y else 0.0
            mae_combined = float(
                np.mean([abs(x) + abs(y) for x, y in zip(errors_x, errors_y)])
            ) if errors_x else 0.0
            rmse = float(
                np.sqrt(np.mean([
                    x * x + y * y
                    for x, y in zip(errors_x, errors_y)
                ]))
            ) if errors_x else 0.0
            mean_euclidean = float(np.mean(euclidean_errors)) if euclidean_errors else 0.0
            median_euclidean = float(np.median(euclidean_errors)) if euclidean_errors else 0.0
            mean_uncertainty = float(np.mean(uncertainties)) if uncertainties else 0.0
            mean_confidence = float(np.mean(confidences)) if confidences else 0.0

            in_range = 0
            occluded_misses = 0
            if sensor_filter is None:
                agents = self.agents
            else:
                agents = [
                    agent for agent in self.agents
                    if agent.sensor_type == sensor_filter
                ]
            for timestamp in range(1, self.current_step + 1):
                truths = truth_by_step.get(timestamp, {})
                for agent in agents:
                    if timestamp in self._observations_by_step:
                        pass
                    for truth in truths.values():
                        distance = float(np.linalg.norm(agent.position - truth))
                        if distance <= agent.detection_range:
                            in_range += 1

            total_scans = len(agents) * self.current_step
            missed = max(0, in_range - len(true_positive))
            detection_rate = (
                len(true_positive) / in_range
                if in_range > 0
                else 0.0
            )
            false_positive_rate = (
                len(false_positive) / total_scans
                if total_scans > 0
                else 0.0
            )

            uncertainty_error_ratio = (
                mean_euclidean / mean_uncertainty
                if mean_uncertainty > 0
                else 0.0
            )
            uncertainty_error_correlation = self._safe_correlation(
                uncertainties,
                euclidean_errors,
            )
            confidence_error_correlation = self._safe_correlation(
                confidences,
                euclidean_errors,
            )
            brier = (
                float(np.mean([
                    (confidence - 1.0) ** 2
                    for confidence in confidences
                ]))
                if confidences
                else 0.0
            )

            return {
                "true_positive_count": len(true_positive),
                "false_positive_count": float(len(false_positive)),
                "mae_x": round(mae_x, 4),
                "mae_y": round(mae_y, 4),
                "mae_combined": round(mae_combined, 4),
                "rmse": round(rmse, 4),
                "mean_euclidean_error": round(mean_euclidean, 4),
                "median_euclidean_error": round(median_euclidean, 4),
                "mean_predicted_uncertainty": round(mean_uncertainty, 4),
                "error_to_uncertainty_ratio": round(uncertainty_error_ratio, 4),
                "uncertainty_error_correlation": round(
                    uncertainty_error_correlation,
                    4,
                ),
                "mean_mahalanobis_error": round(
                    float(np.mean(mahalanobis)) if mahalanobis else 0.0,
                    4,
                ),
                "mean_nees_2d": round(
                    float(np.mean(nees)) if nees else 0.0,
                    4,
                ),
                "mean_confidence": round(mean_confidence, 4),
                "confidence_error_correlation": round(
                    confidence_error_correlation,
                    4,
                ),
                "confidence_brier_score": round(brier, 4),
                "in_range_opportunities": float(in_range),
                "detections": float(len(true_positive)),
                "missed_detections": float(missed),
                "occluded_misses": float(occluded_misses),
                "detection_rate": round(detection_rate, 4),
                "missed_detection_rate": round(1.0 - detection_rate, 4),
                "false_positive_rate_per_scan": round(false_positive_rate, 4),
                "false_positive_fraction": round(
                    len(false_positive) / len(selected_list)
                    if selected_list
                    else 0.0,
                    4,
                ),
                "total_scans": float(total_scans),
            }

        overall_observations = list(self._observations)
        overall = metric_for_observations(overall_observations)
        overall["total_valid_observations"] = len(overall_observations)

        by_sensor: dict[str, dict[str, Any]] = {}
        for sensor_type in ("optical", "thermal", "radar"):
            if any(obs.sensor_type == sensor_type for obs in overall_observations):
                sensor_metric = metric_for_observations(
                    overall_observations,
                    sensor_filter=sensor_type,
                )
                sensor_metric["total_valid_observations"] = len([
                    obs for obs in overall_observations
                    if obs.sensor_type == sensor_type
                ])
                by_sensor[sensor_type] = sensor_metric

        ic_errors: list[float] = []
        ic_uncertainties: list[float] = []
        ic_confidences: list[float] = []
        ic_mahalanobis: list[float] = []
        ic_nees: list[float] = []
        ic_multi_errors: list[float] = []
        arith_errors: list[float] = []
        arith_uncertainties: list[float] = []
        arith_confidences: list[float] = []
        arith_mahalanobis: list[float] = []
        arith_nees: list[float] = []
        arith_multi_errors: list[float] = []

        for estimate in self._fused_estimates:
            truth = truth_by_step.get(
                int(estimate["timestamp"]),
                {},
            ).get(estimate["target_id"])
            if truth is None:
                continue
            error_vector = np.array(
                [estimate["x"], estimate["y"]],
                dtype=np.float64,
            ) - truth
            euclidean = float(np.linalg.norm(error_vector))
            ic_errors.append(euclidean)
            ic_uncertainties.append(float(estimate["uncertainty"]))
            ic_confidences.append(float(estimate["confidence"]))
            ic_mahalanobis.append(float(estimate["max_mahalanobis_distance"]))
            ic_nees.append(float(estimate["nis_statistic"]))
            if int(estimate["observation_count"]) > 1:
                ic_multi_errors.append(euclidean)

        for estimate in self._arithmetic_estimates:
            truth = truth_by_step.get(
                int(estimate["timestamp"]),
                {},
            ).get(estimate["target_id"])
            if truth is None:
                continue
            euclidean = float(np.linalg.norm(
                np.array([estimate["x"], estimate["y"]], dtype=np.float64)
                - truth
            ))
            arith_errors.append(euclidean)
            arith_uncertainties.append(float(estimate["uncertainty"]))
            arith_confidences.append(float(estimate["confidence"]))
            arith_mahalanobis.append(float(estimate["max_mahalanobis_distance"]))
            arith_nees.append(float(estimate["nis_statistic"]))
            if int(estimate["observation_count"]) > 1:
                arith_multi_errors.append(euclidean)

        def fusion_metric(
            errors: list[float],
            uncertainties: list[float],
            confidences: list[float],
            mahalanobis: list[float],
            nees: list[float],
            multi_errors: list[float],
            estimates: list[dict[str, Any]],
        ) -> dict[str, Any]:
            rmse = float(np.sqrt(np.mean(np.square(errors)))) if errors else None
            mean_error = float(np.mean(errors)) if errors else None
            multi_rmse = (
                float(np.sqrt(np.mean(np.square(multi_errors))))
                if multi_errors
                else None
            )
            multi_mean = float(np.mean(multi_errors)) if multi_errors else None
            return {
                "fused_estimate_count": len(estimates),
                "multi_sensor_fused_count": sum(
                    1 for estimate in estimates
                    if int(estimate["observation_count"]) > 1
                ),
                "total_observations_fused": sum(
                    int(estimate["observation_count"])
                    for estimate in estimates
                ),
                "total_rejected_observations": sum(
                    int(estimate["rejected_count"])
                    for estimate in estimates
                ),
                "conflict_flagged_count": sum(
                    1 for estimate in estimates
                    if estimate["is_conflicting"]
                ),
                "rmse": round(rmse, 4) if rmse is not None else None,
                "mean_euclidean_error": round(mean_error, 4) if mean_error is not None else None,
                "multi_sensor_rmse": round(multi_rmse, 4) if multi_rmse is not None else None,
                "multi_sensor_mean_error": round(multi_mean, 4) if multi_mean is not None else None,
                "mean_predicted_uncertainty": round(
                    float(np.mean(uncertainties)), 4
                ) if uncertainties else None,
                "mean_mahalanobis_error": round(
                    float(np.mean(mahalanobis)), 4
                ) if mahalanobis else None,
                "mean_nees_2d": round(
                    float(np.mean(nees)), 4
                ) if nees else None,
                "mean_confidence": round(
                    float(np.mean(confidences)), 4
                ) if confidences else None,
            }

        ic_metric = fusion_metric(
            ic_errors,
            ic_uncertainties,
            ic_confidences,
            ic_mahalanobis,
            ic_nees,
            ic_multi_errors,
            self._fused_estimates,
        )
        arith_metric = fusion_metric(
            arith_errors,
            arith_uncertainties,
            arith_confidences,
            arith_mahalanobis,
            arith_nees,
            arith_multi_errors,
            self._arithmetic_estimates,
        )

        ic_rmse = ic_metric["rmse"]
        arith_rmse = arith_metric["rmse"]
        ic_multi_rmse = ic_metric["multi_sensor_rmse"]
        arith_multi_rmse = arith_metric["multi_sensor_rmse"]
        unfused_rmse = overall["rmse"]

        improvement_arith = (
            (arith_rmse - ic_rmse) / arith_rmse * 100.0
            if arith_rmse not in (None, 0.0) and ic_rmse is not None
            else None
        )
        improvement_multi = (
            (arith_multi_rmse - ic_multi_rmse) / arith_multi_rmse * 100.0
            if arith_multi_rmse not in (None, 0.0) and ic_multi_rmse is not None
            else None
        )
        improvement_unfused = (
            (unfused_rmse - ic_rmse) / unfused_rmse * 100.0
            if unfused_rmse not in (None, 0.0) and ic_rmse is not None
            else None
        )

        cooperative = {
            "inverse_covariance_fusion": ic_metric,
            "arithmetic_mean_baseline": arith_metric,
            "fusion_improvement_vs_arithmetic_rmse_pct": (
                round(improvement_arith, 4)
                if improvement_arith is not None
                else None
            ),
            "fusion_improvement_vs_arithmetic_multi_sensor_rmse_pct": (
                round(improvement_multi, 4)
                if improvement_multi is not None
                else None
            ),
            "fusion_improvement_vs_unfused_rmse_pct": (
                round(improvement_unfused, 4)
                if improvement_unfused is not None
                else None
            ),
        }

        return {
            "simulation_id": self.config.simulation_id,
            "num_steps": self.config.num_steps,
            "overall": overall,
            "by_sensor_type": by_sensor,
            "cooperative_perception": cooperative,
        }

    @staticmethod
    def _safe_correlation(first: Sequence[float], second: Sequence[float]) -> float:
        if len(first) < 2 or len(first) != len(second):
            return 0.0
        first_array = np.asarray(first, dtype=np.float64)
        second_array = np.asarray(second, dtype=np.float64)
        if float(np.std(first_array)) == 0.0 or float(np.std(second_array)) == 0.0:
            return 0.0
        return float(np.corrcoef(first_array, second_array)[0, 1])
