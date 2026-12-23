from datetime import datetime, timedelta, timezone
from typing import Dict, List
from core.config import SAFERConfig
from core.models import (
    EvidenceRecord,
    EvidenceType,
    ValidationOutcome,
    ValidationRecord,
    ValidationSource,
)
from engine.safer_engine import SAFEREngine
from src.core.schemas import AgentState, AttackType, Observation, SensorType
from src.network.mesh_network import DecentralizedMeshNetwork


def build_agents(n: int = 6) -> Dict[str, AgentState]:
    agents: Dict[str, AgentState] = {}
    for i in range(n):
        aid = f"A{i+1}"
        agents[aid] = AgentState(
            agent_id=aid,
            position=(100.0 + i * 70.0, 200.0 + (i % 2) * 35.0),
            velocity=(1.0, 0.0),
            sensor_type=SensorType.OPTICAL,
            sensor_range=150.0,
            comm_range=220.0,
            attack_type=AttackType.NONE,
            collective_estimate=(350.0, 220.0),
        )
    return agents


def run_integrated_simulation(ticks: int = 10, jammed: bool = True, seed: int = 42) -> None:
    net = DecentralizedMeshNetwork(
        base_packet_loss=0.05,
        min_delay=1,
        max_delay=3,
        max_msgs_per_tick=4,
        min_change_threshold=0.5,
        seed=seed,
    )
    cfg = SAFERConfig()
    cfg.trust.minimum_validation_count = 3
    cfg.trust.ground_truth_enabled = True
    engine = SAFEREngine(config=cfg)
    agents = build_agents(n=6)

    if jammed:
        net.add_jamming_zone(320.0, 220.0, radius=140.0, drop_boost=0.65)

    base_time = datetime(2026, 12, 23, 10, 0, 0, tzinfo=timezone.utc)
    seen_evidence_ids = set()

    print("=== PS07-SAFER Integrated Simulation (Module C Mesh -> Module B SAFEREngine) ===")

    for tick in range(1, ticks + 1):
        logical_ts = base_time + timedelta(seconds=tick)
        net.update_topology(agents)

        # 1. Agents broadcast observations over the decentralized mesh
        for aid, agent in agents.items():
            # Simulate a spoofed outlier from A6
            value_x = 900.0 if aid == "A6" else 350.0 + (tick % 3) * 0.8
            est = (value_x, 220.0)
            obs = Observation(
                agent_id=aid,
                tick=tick,
                target_id="T1",
                estimated_pos=est,
                uncertainty_sigma=2.0,
                sensor_type=SensorType.OPTICAL,
            )
            net.broadcast(tick, agent, obs, est, agents)

        # 2. Deliver due mesh messages for this tick
        delivered_map = net.deliver_due_messages(tick)

        # 3. Feed delivered observations into Pranay's SAFEREngine
        submitted_this_tick = 0
        for receiver_id, messages in delivered_map.items():
            for msg in messages:
                obs: Observation = msg.observation
                ev_id = f"ev_t{obs.tick}_{obs.agent_id}"
                if ev_id in seen_evidence_ids:
                    continue
                seen_evidence_ids.add(ev_id)

                record = EvidenceRecord(
                    id=ev_id,
                    value=float(obs.estimated_pos[0]),
                    metadata={"target_id": obs.target_id, "y": float(obs.estimated_pos[1]), "receiver": receiver_id},
                    reporting_agent_id=obs.agent_id,
                    provenance_source=f"sensor_{obs.agent_id}_{obs.sensor_type.value}",
                    timestamp=base_time + timedelta(seconds=obs.tick),
                    evidence_type=EvidenceType.INDEPENDENT,
                )
                engine.submit_evidence(record)
                submitted_this_tick += 1

                # Seed minimal validation history so LIBRA can weigh trust
                outcome = ValidationOutcome.NEGATIVE if obs.agent_id == "A6" else ValidationOutcome.POSITIVE
                val = ValidationRecord(
                    id=f"val_t{obs.tick}_{obs.agent_id}",
                    target_agent_id=obs.agent_id,
                    validation_source=ValidationSource.GROUND_TRUTH,
                    outcome=outcome,
                    lineage_ids=[ev_id],
                    timestamp=logical_ts,
                )
                engine.submit_validation(val, context={"evaluation_mode": "EVALUATION"})

        # 4. Run LIBRA reconciliation for this tick
        decision = engine.reconcile(logical_timestamp=logical_ts)
        est_str = f"{decision.estimate:.2f}" if decision.estimate is not None else "None"
        print(
            f"Tick {tick:02d} | Submitted: {submitted_this_tick:<2} "
            f"| Status: {decision.status.value:<12} | Estimate: {est_str:<8} "
            f"| Excluded: {len(decision.excluded)}"
        )

    # Flush final metrics
    metrics = net.get_metrics()
    trust_states = engine.get_trust_states()

    print("\n--- Final Mesh Metrics (Module C) ---")
    print(
        f"PDR: {metrics['packet_delivery_ratio']:.3f} | "
        f"Bytes: {metrics['total_bytes']} | "
        f"Throttled: {metrics['total_throttled']} | "
        f"Partitions: {metrics['partitions']}"
    )

    print("\n--- Final Agent Trust States (Module B) ---")
    for aid, st in sorted(trust_states.items()):
        print(f"  {aid}: trust={st.expected_trust:.3f} | eligibility={st.eligibility.value}")


if __name__ == "__main__":
    run_integrated_simulation()