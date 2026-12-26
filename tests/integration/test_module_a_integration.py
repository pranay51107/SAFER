from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from shared.config.simulation import FusionConfig, SimulationConfig
from backend.core.config import SAFERConfig
from backend.engine.safer_engine import SAFEREngine
from backend.integration.integration_adapter import ModuleIntegrationAdapter
from backend.simulation.engine import Simulation
from evaluation.benchmarks.benchmark import run_module_a_benchmark
from network.mesh.mesh_network import DecentralizedMeshNetwork


def make_simulation() -> Simulation:
    config = SimulationConfig(
        simulation_id="module_a_integration_test",
        seed=29,
        num_agents=5,
        num_steps=4,
        num_targets=2,
        num_hazards=1,
        agent_type_counts={"optical": 2, "thermal": 2, "radar": 1},
        fusion=FusionConfig(enabled=True, use_torch=False),
    )
    simulation = Simulation(config)
    simulation.initialize()
    simulation.run()
    return simulation


def test_module_a_shared_state_contract_keeps_trust_none():
    simulation = make_simulation()
    adapter = ModuleIntegrationAdapter(simulation)

    states = adapter.export_for_module_b()

    assert states
    assert all(state["trust_score"] is None for state in states)
    assert all(isinstance(state["timestamp"], int) for state in states)
    assert all(state["simulation_id"] == "module_a_integration_test"
               for state in states)


def test_module_a_observation_converts_to_safer_evidence():
    simulation = make_simulation()
    adapter = ModuleIntegrationAdapter(simulation)
    observations = [
        obs
        for obs in [
            simulation.get_observations()[index]
            for index in range(len(simulation.get_observations()))
        ]
    ]
    if not observations:
        return

    from backend.sensors.observation import Observation

    item = observations[0]
    observation = Observation(
        timestamp=int(item["timestamp"]),
        agent_id=item["agent_id"],
        sensor_type=item["sensor_type"],
        target_id=item["target_id"],
        x=float(item["x"]),
        y=float(item["y"]),
        confidence=float(item["confidence"]),
        covariance=item["covariance"],
        uncertainty=float(item["uncertainty"]),
        observation_id=item["observation_id"],
    )
    base = datetime(2026, 12, 24, tzinfo=timezone.utc)
    evidence = adapter.observation_to_evidence(observation, base)

    assert evidence.value == observation.x
    assert evidence.metadata["y"] == observation.y
    assert evidence.timestamp == base + timedelta(seconds=observation.timestamp)
    assert evidence.reporting_agent_id == observation.agent_id
    assert evidence.evidence_type.value == "INDEPENDENT"


def test_module_a_observations_submit_through_safer_api():
    simulation = make_simulation()
    adapter = ModuleIntegrationAdapter(simulation)
    engine = SAFEREngine(SAFERConfig())
    from backend.sensors.observation import Observation

    canonical = []
    for item in simulation.get_observations():
        canonical.append(Observation(
            timestamp=int(item["timestamp"]),
            agent_id=item["agent_id"],
            sensor_type=item["sensor_type"],
            target_id=item["target_id"],
            x=float(item["x"]),
            y=float(item["y"]),
            confidence=float(item["confidence"]),
            covariance=item["covariance"],
            uncertainty=float(item["uncertainty"]),
            observation_id=item["observation_id"],
        ))

    result = adapter.submit_observations_to_safer(
        engine,
        canonical,
        datetime(2026, 12, 24, tzinfo=timezone.utc),
    )

    assert result["submitted"] + result["duplicates"] == len(canonical)
    assert len(engine.get_evidence()) == len(canonical)
    assert all(
        evidence.timestamp.tzinfo is not None
        for evidence in engine.get_evidence()
    )


def test_module_c_neighbors_sync_back_to_module_a_agents():
    simulation = make_simulation()
    adapter = ModuleIntegrationAdapter(simulation)
    mesh = DecentralizedMeshNetwork(
        base_packet_loss=0.0,
        min_delay=1,
        max_delay=1,
        seed=29,
    )

    neighbor_map = adapter.sync_module_c_neighbors(
        mesh,
        comm_range=100.0,
    )

    assert len(neighbor_map) == 5
    assert all(
        set(agent.neighbors) == set(neighbor_map[agent.agent_id])
        for agent in simulation.agents
    )


def test_jamming_or_packet_loss_is_reported_by_module_c():
    mesh = DecentralizedMeshNetwork(
        base_packet_loss=1.0,
        min_delay=1,
        max_delay=1,
        seed=1,
    )
    simulation = make_simulation()
    adapter = ModuleIntegrationAdapter(simulation)
    adapter.sync_module_c_neighbors(mesh, comm_range=100.0)

    metrics = mesh.get_metrics()
    assert metrics["packet_delivery_ratio"] is None
    assert metrics["packet_loss_ratio"] is None

    mesh.add_jamming_zone(50.0, 50.0, radius=100.0, drop_boost=1.0)
    from backend.core.models import (
        MeshAgentState as AgentState,
        MeshAttackType as AttackType,
        MeshObservation as Observation,
        MeshSensorType as SensorType,
    )

    agents = {
        agent.agent_id: AgentState(
            agent_id=agent.agent_id,
            position=(float(agent.position[0]), float(agent.position[1])),
            velocity=(0.0, 0.0),
            sensor_type=SensorType.OPTICAL,
            sensor_range=100.0,
            comm_range=100.0,
            attack_type=AttackType.NONE,
        )
        for agent in simulation.agents
    }
    mesh.update_topology(agents)
    sender = next(iter(agents.values()))
    observation = Observation(
        agent_id=sender.agent_id,
        tick=1,
        target_id="target_01",
        estimated_pos=(50.0, 50.0),
        uncertainty_sigma=1.0,
        sensor_type=SensorType.OPTICAL,
    )
    mesh.broadcast(1, sender, observation, (50.0, 50.0), agents)
    metrics = mesh.get_metrics()
    assert "packet_delivery_ratio" in metrics
    assert "in_flight" in metrics


def test_module_e_benchmark_bundle_uses_real_module_a_outputs(tmp_path: Path):
    bundle = run_module_a_benchmark(
        "integration_e_benchmark",
        seed=31,
        ticks=3,
        num_agents=5,
        num_targets=2,
        output_dir=str(tmp_path),
    )

    assert bundle["simulation_id"] == "integration_e_benchmark"
    assert bundle["seed"] == 31
    assert bundle["ground_truth"]
    assert bundle["observations"] is not None
    assert bundle["metrics"]["simulation_id"] == "integration_e_benchmark"
    assert (tmp_path / "integration_e_benchmark_module_a_benchmark.json").exists()
