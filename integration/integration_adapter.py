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

from typing import Any, Dict, List, Mapping, Optional, Sequence, TYPE_CHECKING

import networkx as nx

from sensors.observation import Observation
from sensors.sensor_fusion import FusionResult, fuse_observations_by_target
from .shared_state import SharedAgentState, to_json_dict, validate_shared_state_payload

if TYPE_CHECKING:
    from simulation.engine import Simulation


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
