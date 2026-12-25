"""Integration adapter connecting Module A with Modules B, C, D, and E.

Design philosophy
-----------------
- Module A remains completely runnable standalone without Modules B, C, D, or E.
- Module B (Byzantine & Dynamic Trust) filters/weights observations externally;
  Module A simply exposes raw states and accepts filtered/weighted observations
  into `fuse_observations_by_target`.
- Module C (Constrained Mesh Network & Async Consensus) supplies neighbor lists
  or NetworkX topologies; Module A never runs a global communication server.
- Module D (Interactive Dashboard) consumes step snapshots and can adjust
  selected runtime parameters cleanly.
- Module E (Baselines & Benchmarks) retrieves ground truth, observations, fused
  estimates, arithmetic baselines, and metrics with fixed seeds.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Mapping, Optional, Sequence, TYPE_CHECKING

import networkx as nx
import numpy as np

from backend.core.models import (
    EvidenceRecord,
    EvidenceType,
    ValidationOutcome,
    ValidationRecord,
    ValidationSource,
)
from backend.sensors.observation import Observation
from backend.fusion.sensor_fusion import FusionResult, fuse_observations_by_target
from .shared_state import SharedAgentState, to_json_dict, validate_shared_state_payload

if TYPE_CHECKING:
    from backend.simulation.engine import Simulation


class ModuleIntegrationAdapter:
    """Typed boundary interface for integrating Module A with sibling modules."""

    def __init__(self, simulation: "Simulation") -> None:
        self.simulation = simulation

    # ------------------------------------------------------------------
    # Module B: Byzantine & Dynamic Trust Engine
    # ------------------------------------------------------------------
    def export_for_module_b(self, timestamp: Optional[int] = None) -> List[Dict[str, Any]]:
        """Export shared JSON state dictionaries for Module B trust evaluation.

        `trust_score` is guaranteed to be `None` (`null`) when emitted by Module A.
        """
        states = self.simulation.get_shared_states(timestamp=timestamp)
        return [to_json_dict(s) for s in states]

    def observation_to_evidence(
        self,
        observation: Observation,
        base_datetime: datetime,
        *,
        evidence_id: Optional[str] = None,
        receiver_id: Optional[str] = None,
    ) -> EvidenceRecord:
        """Convert one integer-timestamp Module A observation to a SAFER evidence record."""
        obs_id = evidence_id or observation.observation_id or (
            f"obs_{observation.agent_id}_{observation.timestamp}_{observation.target_id or 'none'}"
        )
        metadata: Dict[str, Any] = {
            "target_id": observation.target_id,
            "y": float(observation.y),
            "uncertainty": float(observation.uncertainty),
            "confidence": float(observation.confidence),
            "covariance": [list(row) for row in observation.covariance],
            "sensor_type": observation.sensor_type,
            "module_a_observation_id": observation.observation_id,
        }
        if receiver_id is not None:
            metadata["receiver"] = receiver_id
        return EvidenceRecord(
            id=f"ev_{obs_id}",
            value=float(observation.x),
            metadata=metadata,
            reporting_agent_id=observation.agent_id,
            provenance_source=f"sensor_{observation.agent_id}_{observation.sensor_type}",
            timestamp=base_datetime + timedelta(seconds=int(observation.timestamp)),
            evidence_type=EvidenceType.INDEPENDENT,
            lineage_ids=[obs_id],
            reference_cluster_id=observation.target_id,
        )

    def submit_observations_to_safer(
        self,
        engine: Any,
        observations: Sequence[Observation],
        base_datetime: datetime,
        *,
        validation_outcomes: Optional[Mapping[str, ValidationOutcome]] = None,
    ) -> Dict[str, Any]:
        """Submit accepted observations using peer-consistency cluster validation."""
        submitted = 0
        duplicates = 0
        rejected = 0
        evidence_ids: List[str] = []

        observations_by_target: dict[str, list[Observation]] = {}
        for observation in observations:
            if observation.target_id is not None:
                observations_by_target.setdefault(
                    observation.target_id,
                    [],
                ).append(observation)
        target_medians = {
            target_id: float(np.median([
                observation.x
                for observation in target_observations
            ]))
            for target_id, target_observations in observations_by_target.items()
        }

        for observation in observations:
            if not observation.is_valid():
                rejected += 1
                continue
            evidence = self.observation_to_evidence(
                observation,
                base_datetime,
            )
            result = engine.submit_evidence(evidence)
            if result.accepted:
                submitted += 1
            elif result.duplicate:
                duplicates += 1
            else:
                rejected += 1
            evidence_ids.append(evidence.id)

            if observation.target_id is not None:
                median_x = target_medians[observation.target_id]
                tolerance = max(
                    observation.uncertainty,
                    0.10 * max(abs(observation.x), abs(median_x), 1.0),
                )
                outcome = (
                    ValidationOutcome.POSITIVE
                    if abs(observation.x - median_x) <= tolerance
                    else ValidationOutcome.NEGATIVE
                )
                reference_cluster = (
                    f"peer-{observation.target_id}-"
                    f"{observation.timestamp}"
                )
                validation = ValidationRecord(
                    id=f"val_{observation.timestamp}_{observation.observation_id}",
                    target_agent_id=observation.agent_id,
                    validation_source=ValidationSource.CLUSTER_AGREEMENT,
                    outcome=outcome,
                    lineage_ids=[observation.observation_id or evidence.id],
                    reference_cluster_id=reference_cluster,
                    timestamp=base_datetime
                    + timedelta(seconds=int(observation.timestamp)),
                )
                engine.submit_validation(
                    validation,
                    context={
                        "validator_agent_id": (
                            f"peer-validator-{observation.observation_id}"
                        ),
                        "validator_sensor_type": observation.sensor_type,
                        "evaluated_agent_cluster_id": observation.target_id,
                        "reference_cluster_ids": [
                            f"peer-{target_id}-{observation.timestamp}"
                            for target_id in sorted(observations_by_target)
                        ] + [
                            f"peer-independent-{observation.target_id}-"
                            f"{observation.timestamp}"
                        ],
                        "validation_age_ticks": 0,
                        "stale_after_ticks": 100,
                    },
                )

        return {
            "submitted": submitted,
            "duplicates": duplicates,
            "rejected": rejected,
            "evidence_ids": evidence_ids,
        }

    def fuse_from_module_b(
        self,
        filtered_states: Sequence[Dict[str, Any]],
        *,
        external_weights: Optional[Mapping[str, float]] = None,
        use_torch: Optional[bool] = None,
    ) -> Dict[str, FusionResult]:
        """Run uncertainty-aware fusion on observations filtered/weighted by Module B.

        If `external_weights` is omitted and Module B populated `trust_score` on the
        incoming `SharedAgentState` records, those external trust scores are passed
        directly as fusion weights without Module A recomputing or altering them.
        """
        observations: List[Observation] = []
        derived_weights: Dict[str, float] = {}

        for payload in filtered_states:
            state: SharedAgentState = validate_shared_state_payload(payload)
            if state.observation is None:
                continue
            obs = state.observation.to_observation(
                timestamp=state.timestamp,
                agent_id=state.agent_id,
                sensor_type=state.agent_type,
            )
            observations.append(obs)
            if external_weights is None and state.trust_score is not None:
                derived_weights[obs.observation_id] = float(state.trust_score)

        weights_to_use: Optional[Mapping[str, float]]
        if external_weights is not None:
            weights_to_use = external_weights
        elif derived_weights:
            weights_to_use = derived_weights
        else:
            weights_to_use = None

        fusion_cfg = self.simulation.config.fusion
        return fuse_observations_by_target(
            observations,
            method="inverse_covariance",
            weights=weights_to_use,
            regularization_eps=fusion_cfg.regularization_eps,
            min_eigenvalue=fusion_cfg.min_eigenvalue,
            max_condition_number=fusion_cfg.max_condition_number,
            max_variance_limit=fusion_cfg.max_variance_limit,
            conflict_mahalanobis_threshold=fusion_cfg.conflict_mahalanobis_threshold,
            use_torch=fusion_cfg.use_torch if use_torch is None else use_torch,
        )

    # ------------------------------------------------------------------
    # Module C: Constrained Mesh Network & Async Consensus
    # ------------------------------------------------------------------
    def export_for_module_c(self) -> Dict[str, Any]:
        """Provide agent coordinates, health, and latest observations to Module C."""
        agents_payload = [
            {
                "agent_id": agent.agent_id,
                "agent_type": agent.agent_type,
                "position": {"x": round(float(agent.position[0]), 4), "y": round(float(agent.position[1]), 4)},
                "health_status": agent.health_status,
                "latest_observations": [obs.to_dict() for obs in agent.latest_observations],
            }
            for agent in self.simulation.agents
        ]
        return {
            "simulation_id": self.simulation.config.simulation_id,
            "timestamp": self.simulation.current_step,
            "agents": agents_payload,
        }

    def sync_module_c_neighbors(
        self,
        mesh: Any,
        *,
        comm_range: Optional[float] = None,
    ) -> Dict[str, List[str]]:
        """Build Module C agent states from Module A, update topology, and sync neighbors back."""
        from backend.core.models import (
            MeshAgentState as AgentState,
            MeshAttackType as AttackType,
            MeshSensorType as SensorType,
        )

        effective_range = (
            float(comm_range)
            if comm_range is not None
            else float(self.simulation.config.communication_range_reference)
        )
        mesh_agents: Dict[str, AgentState] = {}
        for agent in self.simulation.agents:
            sensor_type = {
                "optical": SensorType.OPTICAL,
                "thermal": SensorType.THERMAL,
                "radar": SensorType.RADAR,
            }.get(agent.agent_type, SensorType.OPTICAL)
            mesh_agents[agent.agent_id] = AgentState(
                agent_id=agent.agent_id,
                position=(float(agent.position[0]), float(agent.position[1])),
                velocity=(float(agent.velocity[0]), float(agent.velocity[1])),
                sensor_type=sensor_type,
                sensor_range=float(agent.detection_range),
                comm_range=effective_range,
                attack_type=AttackType.NONE,
                collective_estimate=(
                    float(agent.position[0]),
                    float(agent.position[1]),
                ),
                trust_score=1.0,
            )

        mesh.update_topology(mesh_agents)
        neighbor_map = {
            agent_id: list(mesh.get_neighbors(agent_id))
            for agent_id in mesh_agents
        }
        self.apply_module_c_neighbors(neighbor_map)
        return neighbor_map

    def apply_module_c_neighbors(self, neighbor_map: Mapping[str, Sequence[str]]) -> None:
        """Apply an externally computed adjacency mapping to agents' `neighbors` lists."""
        agent_ids = {agent.agent_id for agent in self.simulation.agents}
        for agent in self.simulation.agents:
            raw_neighbors = neighbor_map.get(agent.agent_id, [])
            agent.neighbors = sorted(
                {nid for nid in raw_neighbors if nid in agent_ids and nid != agent.agent_id}
            )
        self.simulation.sync_external_topology_from_neighbors()

    def apply_module_c_topology(self, graph: nx.Graph) -> None:
        """Apply an externally constructed NetworkX topology graph from Module C."""
        neighbor_map: Dict[str, List[str]] = {}
        for node in graph.nodes:
            neighbor_map[str(node)] = [str(nb) for nb in graph.neighbors(node)]
        self.apply_module_c_neighbors(neighbor_map)

    def deliver_peer_observations(
        self,
        recipient_agent_id: str,
        observations: Sequence[Observation],
    ) -> bool:
        """Deliver peer observations routed by Module C into one agent's local belief."""
        agent = self.simulation.get_agent_by_id(recipient_agent_id)
        if agent is None:
            return False
        agent.fuse_peer_observations(observations)
        return True

    # ------------------------------------------------------------------
    # Module D: Interactive Dashboard
    # ------------------------------------------------------------------
    def get_dashboard_frame(self, timestamp: Optional[int] = None) -> Dict[str, Any]:
        """Return structured JSON-serializable state snapshot for live dashboard rendering."""
        return self.simulation.get_visualization_data(timestamp=timestamp)

    def update_simulation_parameters(
        self,
        *,
        enable_fusion: Optional[bool] = None,
        enable_failures: Optional[bool] = None,
        enable_dynamic_env: Optional[bool] = None,
        enable_occlusion: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Safely update supported runtime simulation toggles from Module D."""
        if enable_fusion is not None:
            self.simulation.config.fusion.enabled = bool(enable_fusion)
        if enable_failures is not None:
            self.simulation.config.sensor_failures.enabled = bool(enable_failures)
        if enable_dynamic_env is not None:
            self.simulation.config.dynamic_environment.enabled = bool(enable_dynamic_env)
        if enable_occlusion is not None:
            self.simulation.config.dynamic_environment.enable_occlusion = bool(enable_occlusion)

        return {
            "fusion_enabled": self.simulation.config.fusion.enabled,
            "failures_enabled": self.simulation.config.sensor_failures.enabled,
            "dynamic_environment_enabled": self.simulation.config.dynamic_environment.enabled,
            "occlusion_enabled": self.simulation.config.dynamic_environment.enable_occlusion,
        }

    # ------------------------------------------------------------------
    # Module E: Baselines & Benchmarks
    # ------------------------------------------------------------------
    def export_benchmark_bundle(self) -> Dict[str, Any]:
        """Export reproducible benchmark package containing ground truth, raw obs, fusion, and metrics."""
        return {
            "simulation_id": self.simulation.config.simulation_id,
            "seed": self.simulation.config.seed,
            "config": self.simulation.config.model_dump(mode="json"),
            "ground_truth": self.simulation.get_ground_truth(),
            "observations": self.simulation.get_observations(),
            "fused_estimates": self.simulation.get_fused_estimates(),
            "arithmetic_baseline": self.simulation.get_arithmetic_baseline_estimates(),
            "metrics": self.simulation.get_metrics(),
        }
