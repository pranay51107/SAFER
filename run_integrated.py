import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any, Callable, Dict
from backend.core.config import SAFERConfig
from backend.core.models import (
    EvidenceRecord,
    EvidenceType,
)
from backend.engine.safer_engine import SAFEREngine
from backend.core.models import (
    MeshAgentState as AgentState,
    MeshAttackType as AttackType,
    MeshObservation as Observation,
    MeshSensorType as SensorType,
)
from network.mesh.mesh_network import DecentralizedMeshNetwork
from backend.persistence.manager import PersistenceManager
from evaluation.metrics import calculate_error_metrics


def build_agents(n: int = 6, byzantine_agents: int = 0) -> Dict[str, AgentState]:
    if n < 1 or byzantine_agents < 0 or byzantine_agents > n:
        raise ValueError("Byzantine agent count must be between zero and total agents")
    ids = [f"A{i + 1}" for i in range(n)]
    attack_priority = (["A6"] if "A6" in ids else []) + [
        agent_id for agent_id in ids if agent_id != "A6"
    ]
    byzantine_ids = set(attack_priority[:byzantine_agents])
    agents: Dict[str, AgentState] = {}
    for i in range(n):
        aid = f"A{i+1}"
        sensor_type = (SensorType.OPTICAL, SensorType.THERMAL, SensorType.RADAR)[i % 3]
        agents[aid] = AgentState(
            agent_id=aid,
            position=(100.0 + i * 70.0, 200.0 + (i % 2) * 35.0),
            velocity=(1.0, 0.0),
            sensor_type=sensor_type,
            sensor_range=150.0,
            comm_range=220.0,
            attack_type=AttackType.BYZANTINE if aid in byzantine_ids else AttackType.NONE,
            collective_estimate=(350.0, 220.0),
        )
    return agents


def run_integrated_simulation(
    ticks: int = 10,
    jammed: bool = True,
    seed: int = 42,
    output_dir: str | Path = Path("outputs") / "final" / "demo_integrated",
    *,
    num_agents: int = 10,
    byzantine_agents: int = 1,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    persistence: PersistenceManager | None = None,
    write_output: bool = True,
    verbose: bool = True,
) -> dict:
    if not 5 <= num_agents <= 25:
        raise ValueError("Total agents must be between 5 and 25")
    if not 0 <= byzantine_agents <= num_agents:
        raise ValueError("Byzantine agents cannot exceed total agents")
    persistence = persistence or PersistenceManager()
    persistence.begin_run(
        experiment_name="integrated_mesh_demo",
        seed=seed,
        configuration={
            "ticks": ticks,
            "jamming_enabled": jammed,
            "total_agents": num_agents,
            "byzantine_agents": byzantine_agents,
        },
        agent_count=num_agents,
    )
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
    cfg.trust.ground_truth_enabled = False
    engine = SAFEREngine(config=cfg, persistence=persistence)
    agents = build_agents(n=num_agents, byzantine_agents=byzantine_agents)
    for agent_id, agent in agents.items():
        persistence.persist_agent(
            agent_id,
            agent.sensor_type.value,
            {
                "position": list(agent.position),
                "comm_range": agent.comm_range,
                "attack_type": agent.attack_type.value,
            },
        )

    if jammed:
        net.add_jamming_zone(320.0, 220.0, radius=140.0, drop_boost=0.65)

    base_time = datetime(2026, 12, 23, 10, 0, 0, tzinfo=timezone.utc)
    seen_evidence_ids = set()
    validation_attempted_evidence_ids = set()
    safer_estimates: list[float | None] = []
    baseline_estimates: list[float | None] = []
    reference_estimates: list[float | None] = []
    decision_history: list[dict] = []
    validation_history: list[dict] = []

    if verbose:
        print("=== PS07-SAFER Integrated Simulation (Module C Mesh -> Module B SAFEREngine) ===")

    for tick in range(1, ticks + 1):
        if progress_callback is not None:
            progress_callback({"current_tick": tick, "stage": "agent_observations"})
        logical_ts = base_time + timedelta(seconds=tick)
        net.update_topology(agents)
        dropped_before_broadcast = net.total_dropped

        # 1. Agents broadcast observations over the decentralized mesh
        for aid, agent in agents.items():
            value_x = (
                900.0
                if agent.attack_type is AttackType.BYZANTINE
                else 350.0 + (tick % 3) * 0.8
            )
            est = (value_x, 220.0)
            obs = Observation(
                agent_id=aid,
                tick=tick,
                target_id="T1",
                estimated_pos=est,
                uncertainty_sigma=(1.5, 2.5, 3.5)[tick % 3],
                sensor_type=agent.sensor_type,
            )
            persistence.persist_observation(
                observation_id=f"obs_t{tick}_{aid}",
                agent_id=aid,
                sensor_type=agent.sensor_type.value,
                measurement={
                    "x": float(est[0]),
                    "y": float(est[1]),
                    "uncertainty": float(obs.uncertainty_sigma),
                    "target_id": obs.target_id,
                    "position": [float(est[0]), float(est[1])],
                },
                timestamp=base_time + timedelta(seconds=tick),
            )
            net.broadcast(tick, agent, obs, est, agents)
        if progress_callback is not None:
            progress_callback({"current_tick": tick, "stage": "network_communication"})

        dropped_after_broadcast = net.total_dropped
        dropped_this_tick = dropped_after_broadcast - dropped_before_broadcast
        if dropped_this_tick > 0:
            persistence.persist_network_event(
                sender="mesh",
                receiver=None,
                delivery_status="dropped",
                packet_loss=(
                    dropped_this_tick
                    / max(1, net.total_sent)
                ),
                jamming={
                    "enabled": jammed,
                    "zone_count": len(net.jamming_zones),
                },
                partitions=net.get_metrics()["partitions"],
            )

        # 2. Deliver due mesh messages for this tick
        delivered_map = net.deliver_due_messages(tick)
        delivered_observations = [
            msg.observation
            for messages in delivered_map.values()
            for msg in messages
        ]
        for messages in delivered_map.values():
            for msg in messages:
                persistence.persist_network_event(
                    sender=msg.sender_id,
                    receiver=msg.receiver_id,
                    delivery_status="delivered",
                    delay=msg.deliver_tick - msg.sent_tick,
                    packet_loss=net.base_packet_loss,
                    jamming={
                        "enabled": jammed,
                        "zone_count": len(net.jamming_zones),
                    },
                    partitions=net.get_metrics()["partitions"],
                )
        # 3. Feed delivered observations into SAFEREngine
        submitted_this_tick = 0
        for messages in delivered_map.values():
            for msg in messages:
                obs: Observation = msg.observation
                ev_id = f"ev_t{obs.tick}_{obs.agent_id}"
                if ev_id in seen_evidence_ids:
                    continue
                seen_evidence_ids.add(ev_id)

                record = EvidenceRecord(
                    id=ev_id,
                    value=float(obs.estimated_pos[0]),
                    metadata={
                        "target_id": obs.target_id,
                        "tick": obs.tick,
                        "sensor_type": obs.sensor_type.value,
                        "sensor_sigma": float(obs.uncertainty_sigma),
                        "y": float(obs.estimated_pos[1]),
                        "source_attack_type": agents[obs.agent_id].attack_type.value,
                    },
                    reporting_agent_id=obs.agent_id,
                    provenance_source=f"sensor_{obs.agent_id}_{obs.sensor_type.value}",
                    timestamp=base_time + timedelta(seconds=obs.tick),
                    evidence_type=EvidenceType.INDEPENDENT,
                    lineage_ids=[ev_id],
                    reference_cluster_id=ev_id,
                )
                engine.submit_evidence(record)
                submitted_this_tick += 1

        if progress_callback is not None:
            progress_callback({"current_tick": tick, "stage": "evidence_assessment"})
        current_evidence = engine.get_evidence()
        due_evidence = [
            record
            for record in current_evidence
            if int(record.metadata.get("tick", ticks + 1)) + net.max_delay <= tick
            and record.id not in validation_attempted_evidence_ids
        ]
        for subject in due_evidence:
            validation_attempted_evidence_ids.add(subject.id)
            accepted_validator_ids = engine.get_trust_state(
                subject.reporting_agent_id
            ).accepted_validator_ids
            candidates = [
                record
                for record in current_evidence
                if record.id != subject.id
                and record.reporting_agent_id != subject.reporting_agent_id
                and record.reporting_agent_id not in accepted_validator_ids
                and record.metadata.get("target_id")
                == subject.metadata.get("target_id")
                and record.metadata.get("tick") == subject.metadata.get("tick")
                and record.evidence_type is EvidenceType.INDEPENDENT
            ]
            candidates.sort(key=lambda record: record.id)

            selected_references = []
            selected_agents = set()
            remaining_candidates = list(candidates)
            while remaining_candidates:
                selected_modalities = {
                    str(record.metadata.get("sensor_type", ""))
                    for record in selected_references
                }
                candidate_index = next(
                    (
                        index
                        for index, record in enumerate(remaining_candidates)
                        if str(record.metadata.get("sensor_type", ""))
                        not in selected_modalities
                    ),
                    0,
                )
                candidate = remaining_candidates.pop(candidate_index)
                if candidate.reporting_agent_id in selected_agents:
                    continue
                assessment = engine.m1.assess(candidate, current_evidence)
                if assessment.status.value != "NORMAL":
                    continue
                selected_references.append(candidate)
                selected_agents.add(candidate.reporting_agent_id)
                selected_modalities = {
                    str(record.metadata.get("sensor_type", ""))
                    for record in selected_references
                }
                if (
                    len(selected_references)
                    >= cfg.trust.minimum_independent_validators
                    and len(selected_modalities)
                    >= cfg.trust.minimum_validator_modalities
                ):
                    break

            if (
                len(selected_references)
                < cfg.trust.minimum_independent_validators
                or len({
                    record.metadata.get("sensor_type")
                    for record in selected_references
                })
                < cfg.trust.minimum_validator_modalities
                or len({
                    record.reference_cluster_id
                    for record in selected_references
                    if record.reference_cluster_id is not None
                })
                < cfg.trust.minimum_reference_clusters
            ):
                continue
            independence = engine.m1.assess_independence(selected_references)
            reference_ids = [
                record.id
                for record in selected_references
                if record.id in independence["independent"]
            ]
            if len(reference_ids) != len(selected_references):
                continue
            validation_result = engine.submit_independent_validation(
                subject.id,
                reference_ids,
                logical_timestamp=logical_ts,
            )
            validation_history.append(
                {
                    "subject_evidence_id": subject.id,
                    "reference_evidence_ids": reference_ids,
                    "accepted": validation_result.accepted,
                    "reason": validation_result.reason,
                    "timestamp": logical_ts.isoformat(),
                }
            )

        if progress_callback is not None:
            progress_callback({"current_tick": tick, "stage": "trust_updates"})
        # 4. Run LIBRA reconciliation for this tick
        decision = engine.reconcile(logical_timestamp=logical_ts)
        decision_history.append(decision.model_dump(mode="json"))
        if progress_callback is not None:
            progress_callback({"current_tick": tick, "stage": "decision_reconciliation"})
        true_estimate = 350.0
        safer_estimate = (
            float(decision.estimate)
            if decision.estimate is not None
            else None
        )
        delivered_x = [
            float(obs.estimated_pos[0])
            for obs in delivered_observations
        ]
        baseline_estimate = (
            sum(delivered_x) / len(delivered_x)
            if delivered_x
            else None
        )
        safer_estimates.append(safer_estimate)
        baseline_estimates.append(baseline_estimate)
        reference_estimates.append(true_estimate)
        est_str = f"{decision.estimate:.2f}" if decision.estimate is not None else "None"
        if verbose:
            print(
                f"Tick {tick:02d} | Submitted: {submitted_this_tick:<2} "
                f"| Status: {decision.status.value:<12} | Estimate: {est_str:<8} "
                f"| Excluded: {len(decision.excluded)}"
            )

    # Flush final metrics
    metrics = net.get_metrics()
    trust_states = engine.get_trust_states()

    if verbose:
        print("\n--- Final Mesh Metrics (Module C) ---")
        print(
            f"PDR: {metrics['packet_delivery_ratio']:.3f} | "
            f"Bytes: {metrics['total_bytes']} | "
            f"Throttled: {metrics['total_throttled']} | "
            f"Partitions: {metrics['partitions']}"
        )
    persistence.persist_network_event(
        sender="mesh",
        receiver=None,
        delivery_status="summary",
        packet_loss=metrics["packet_loss_ratio"],
        jamming={"enabled": jammed},
        partitions=int(metrics["partitions"]),
    )

    if verbose:
        print("\n--- Final Agent Trust States (Module B) ---")
        for aid, st in sorted(trust_states.items()):
            print(f"  {aid}: trust={st.expected_trust:.3f} | eligibility={st.eligibility.value}")

    safer_performance = calculate_error_metrics(
        safer_estimates,
        reference_estimates,
    )
    baseline_performance = calculate_error_metrics(
        baseline_estimates,
        reference_estimates,
    )
    if verbose:
        print("\n--- SAFER vs Arithmetic Baseline ---")
        print(
            f"SAFER MAE: {safer_performance['mae']:.3f}"
            if safer_performance["mae"] is not None
            else "SAFER MAE: N/A"
        )
        print(
            f"Arithmetic Mean MAE: {baseline_performance['mae']:.3f}"
            if baseline_performance["mae"] is not None
            else "Arithmetic Mean MAE: N/A"
        )

    payload = {
        "seed": seed,
        "ticks": ticks,
        "jamming_enabled": jammed,
        "mesh_metrics": metrics,
        "network_events": [
            {
                "sender": "mesh",
                "receiver": None,
                "delivery_status": "summary",
                "packet_loss": metrics["packet_loss_ratio"],
                "jamming": {"enabled": jammed},
                "partition_count": int(metrics["partitions"]),
                "timestamp": (base_time + timedelta(seconds=ticks)).isoformat(),
            }
        ],
        "trust_states": {
            aid: {
                "expected_trust": st.expected_trust,
                "eligibility": st.eligibility.value,
            }
            for aid, st in sorted(trust_states.items())
        },
        "agents": [
            {
                "agent_id": aid,
                "sensor_type": agent.sensor_type.value,
                "position": list(agent.position),
                "communication_range": agent.comm_range,
                "attack_type": agent.attack_type.value,
                "is_byzantine": agent.attack_type is AttackType.BYZANTINE,
            }
            for aid, agent in sorted(agents.items())
        ],
        "evidence": [
            record.model_dump(mode="json")
            for record in engine.get_evidence()
        ],
        "assessments": {
            evidence_id: assessment.model_dump(mode="json")
            for evidence_id, assessment in engine.get_assessments().items()
        },
        "decisions": decision_history,
        "validations": validation_history,
        "safer_mae": safer_performance["mae"],
        "safer_rmse": safer_performance["rmse"],
        "safer_valid_estimate_count": safer_performance["count"],
        "arithmetic_mean_mae": baseline_performance["mae"],
        "arithmetic_mean_rmse": baseline_performance["rmse"],
        "baseline_valid_estimate_count": baseline_performance["count"],
    }
    if write_output:
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "integrated_demo_metrics.json").write_text(
            json.dumps(payload, indent=2),
            encoding="utf-8",
        )
    persistence.complete_experiment(payload, status="completed")
    if verbose and write_output:
        print(f"\nDemo metrics written to {output_dir / 'integrated_demo_metrics.json'}")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the seeded Module C mesh to SAFEREngine demonstration."
    )
    parser.add_argument("--ticks", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--no-jamming", action="store_true")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("outputs") / "final" / "demo_integrated",
        help="Directory for demo metrics; use a new path to preserve prior results.",
    )
    args = parser.parse_args(argv)
    run_integrated_simulation(
        ticks=args.ticks,
        jammed=not args.no_jamming,
        seed=args.seed,
        output_dir=args.output_dir,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())