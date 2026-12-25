from __future__ import annotations

from pathlib import Path

import numpy as np

from shared.config.simulation import FusionConfig, SimulationConfig
from backend.integration.integration_adapter import ModuleIntegrationAdapter
from backend.simulation.engine import Simulation


def short_config(**overrides) -> SimulationConfig:
    values = {
        "simulation_id": "test_module_a",
        "seed": 123,
        "num_agents": 5,
        "num_steps": 8,
        "num_targets": 2,
        "num_hazards": 1,
        "agent_type_counts": {
            "optical": 2,
            "thermal": 2,
            "radar": 1,
        },
        "fusion": FusionConfig(enabled=True, use_torch=False),
    }
    values.update(overrides)
    return SimulationConfig(**values)


def test_initialize_creates_heterogeneous_agents_and_world():
    simulation = Simulation(short_config())

    simulation.initialize()

    assert simulation.world is not None
    assert len(simulation.agents) == 5
    assert simulation.current_step == 0
    assert {agent.agent_type for agent in simulation.agents} == {
        "optical",
        "thermal",
        "radar",
    }
    assert all(agent.get_profile_summary()["trust_score"] is None
               for agent in simulation.agents)


def test_run_is_deterministic_and_produces_metrics():
    first = Simulation(short_config())
    second = Simulation(short_config())

    first.initialize()
    second.initialize()
    first_metrics = first.run()
    second_metrics = second.run()

    assert first_metrics["overall"]["total_scans"] == 40
    assert first_metrics["overall"]["detection_rate"] >= 0.0
    assert first_metrics["overall"]["false_positive_rate_per_scan"] >= 0.0
    assert first.get_observations() == second.get_observations()
    assert first.get_fused_estimates() == second.get_fused_estimates()


def test_observations_are_module_a_observations_and_keep_integer_timestamps():
    simulation = Simulation(short_config(
        dynamic_environment={
            "enabled": False,
            "enable_occlusion": False,
        },
        sensor_failures={
            "enabled": False,
            "degrade_probability_per_step": 0.0,
            "offline_probability_per_step": 0.0,
            "recovery_probability_per_step": 0.0,
        },
    ))
    simulation.initialize()
    simulation.run()

    observations = simulation.get_observations()
    assert all(isinstance(item["timestamp"], int) for item in observations)
    assert all(item["observation_id"].startswith("obs_") for item in observations)
    assert all(item["target_id"] is None or isinstance(item["target_id"], str)
               for item in observations)


def test_ground_truth_is_separate_from_agents():
    simulation = Simulation(short_config())
    simulation.initialize()

    ground_truth = simulation.get_ground_truth()

    assert ground_truth
    assert "targets" in ground_truth[0]
    assert all("trust_score" not in agent.get_profile_summary()
               or agent.get_profile_summary()["trust_score"] is None
               for agent in simulation.agents)
    assert all(target["target_id"].startswith("target_")
               for target in ground_truth[0]["targets"])


def test_shared_states_keep_trust_score_none():
    simulation = Simulation(short_config())
    simulation.initialize()
    simulation.run()

    states = simulation.get_shared_states()
    assert states
    assert all(state["trust_score"] is None for state in states)


def test_visualization_and_external_neighbor_adapter_api():
    simulation = Simulation(short_config())
    simulation.initialize()
    adapter = ModuleIntegrationAdapter(simulation)

    neighbor_map = {
        simulation.agents[0].agent_id: [
            simulation.agents[1].agent_id,
            "unknown-agent",
        ]
    }
    adapter.apply_module_c_neighbors(neighbor_map)

    assert simulation.agents[0].neighbors == [
        simulation.agents[1].agent_id
    ]
    frame = adapter.get_dashboard_frame(timestamp=0)
    assert frame["simulation_id"] == "test_module_a"
    assert frame["timestamp"] == 0
    assert len(frame["agents"]) == 5


def test_export_results_writes_existing_artifact_names(tmp_path: Path):
    simulation = Simulation(short_config())
    simulation.initialize()
    simulation.run()

    exported = simulation.export_results(tmp_path)

    assert len(exported) >= 8
    assert (tmp_path / "simulation_data" / "test_module_a_config.json").exists()
    assert (tmp_path / "simulation_data" / "test_module_a_ground_truth.json").exists()
    assert (tmp_path / "simulation_data" / "test_module_a_observations.json").exists()
    assert (tmp_path / "simulation_data" / "test_module_a_fused_estimates.json").exists()
    assert (tmp_path / "simulation_data" / "test_module_a_shared_states.json").exists()
    assert (tmp_path / "simulation_data" / "test_module_a_observations.csv").exists()
    assert (tmp_path / "simulation_data" / "test_module_a_fused_estimates.csv").exists()
    assert (tmp_path / "metrics" / "test_module_a_metrics.json").exists()
