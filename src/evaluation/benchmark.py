import csv
import json
from pathlib import Path
from typing import Dict, List
from src.core.schemas import AgentState, AttackType, Observation, SensorType
from src.network.mesh_network import DecentralizedMeshNetwork


def _build_agents(n: int = 8) -> Dict[str, AgentState]:
    agents: Dict[str, AgentState] = {}
    for i in range(n):
        aid = f"A{i+1}"
        agents[aid] = AgentState(
            agent_id=aid,
            position=(100.0 + i * 70.0, 200.0 + (i % 2) * 40.0),
            velocity=(1.0, 0.0),
            sensor_type=SensorType.OPTICAL,
            sensor_range=150.0,
            comm_range=220.0,
            attack_type=AttackType.NONE,
            collective_estimate=(350.0, 220.0),
        )
    return agents


def run_scenario(
    name: str,
    ticks: int = 40,
    base_packet_loss: float = 0.05,
    jammed: bool = False,
    seed: int = 42,
) -> Dict:
    net = DecentralizedMeshNetwork(
        base_packet_loss=base_packet_loss,
        min_delay=1,
        max_delay=4,
        max_msgs_per_tick=4,
        min_change_threshold=0.75,
        seed=seed,
    )
    agents = _build_agents(n=8)
    if jammed:
        net.add_jamming_zone(350.0, 220.0, radius=180.0, drop_boost=0.80)

    for tick in range(1, ticks + 1):
        net.update_topology(agents)
        for aid, agent in agents.items():
            # Slightly drift estimate so throttling logic is exercised realistically
            est = (350.0 + (tick % 3) * 0.5, 220.0 + (tick % 2) * 0.5)
            obs = Observation(
                agent_id=aid,
                tick=tick,
                target_id="T1",
                estimated_pos=est,
                uncertainty_sigma=2.0,
                sensor_type=SensorType.OPTICAL,
            )
            net.broadcast(tick, agent, obs, est, agents)
        net.deliver_due_messages(tick)

    # Flush remaining in-flight messages
    net.deliver_due_messages(ticks + 10)
    metrics = net.get_metrics()
    return {
        "scenario": name,
        "ticks": ticks,
        "jammed": jammed,
        "packet_delivery_ratio": metrics["packet_delivery_ratio"],
        "total_bytes": metrics["total_bytes"],
        "total_throttled": metrics["total_throttled"],
        "partitions": metrics["partitions"],
    }


def run_all_benchmarks(output_dir: str = "results") -> List[Dict]:
    results = [
        run_scenario("baseline_clean", ticks=40, base_packet_loss=0.05, jammed=False, seed=42),
        run_scenario("high_loss_25pct", ticks=40, base_packet_loss=0.25, jammed=False, seed=42),
        run_scenario("jammed_center", ticks=40, base_packet_loss=0.05, jammed=True, seed=42),
    ]

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    json_path = out / "benchmark_summary.json"
    with json_path.open("w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    csv_path = out / "benchmark_summary.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        writer.writeheader()
        writer.writerows(results)

    return results


if __name__ == "__main__":
    summary = run_all_benchmarks()
    print("\n=== PS07-SAFER Module E Benchmark Summary ===")
    for row in summary:
        print(
            f"{row['scenario']:<18} | PDR: {row['packet_delivery_ratio']:.3f} "
            f"| Bytes: {row['total_bytes']:<6} | Throttled: {row['total_throttled']:<4} "
            f"| Partitions: {row['partitions']}"
        )
    print("\nSaved results to results/benchmark_summary.json and results/benchmark_summary.csv")