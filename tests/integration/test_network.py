from backend.core.models import (
    MeshAgentState as AgentState,
    MeshAttackType as AttackType,
    MeshObservation as Observation,
    MeshSensorType as SensorType,
)
from network.mesh.mesh_network import DecentralizedMeshNetwork


def make_mock_agent(aid: str, x: float, y: float, comm_range: float = 250.0) -> AgentState:
    return AgentState(
        agent_id=aid,
        position=(x, y),
        velocity=(1.0, 0.0),
        sensor_type=SensorType.OPTICAL,
        sensor_range=150.0,
        comm_range=comm_range,
        attack_type=AttackType.NONE,
        collective_estimate=(500.0, 500.0),
    )


def test_mesh_delivery_and_jamming():
    net = DecentralizedMeshNetwork(base_packet_loss=0.0, min_delay=1, max_delay=2, seed=7)
    agents = {
        "A1": make_mock_agent("A1", 100.0, 100.0),
        "A2": make_mock_agent("A2", 200.0, 100.0),
        "A3": make_mock_agent("A3", 800.0, 800.0),
    }

    net.update_topology(agents)
    assert net.get_neighbors("A1") == ["A2"]
    assert net.get_neighbors("A3") == []
    assert net.get_metrics()["partitions"] == 2

    obs = Observation(
        agent_id="A1",
        tick=1,
        target_id="T1",
        estimated_pos=(500.0, 500.0),
        uncertainty_sigma=2.0,
        sensor_type=SensorType.OPTICAL,
    )
    sent = net.broadcast(
        tick=1,
        sender=agents["A1"],
        observation=obs,
        consensus_estimate=(500.0, 500.0),
        all_agents=agents,
    )
    assert sent == 1

    # Delayed 1-2 ticks, so tick 1 inbox must be empty
    assert net.deliver_due_messages(1) == {}

    # By tick 3, A2 must receive A1's message
    inboxes_tick_3 = net.deliver_due_messages(3)
    assert len(inboxes_tick_3.get("A2", [])) == 1

    # Jamming zone over A1-A2 midpoint (150, 100) with 100% drop boost
    net.add_jamming_zone(150.0, 100.0, radius=100.0, drop_boost=1.0)
    sent_jammed = net.broadcast(
        tick=5,
        sender=agents["A1"],
        observation=obs,
        consensus_estimate=(510.0, 505.0),
        all_agents=agents,
    )
    assert sent_jammed == 0