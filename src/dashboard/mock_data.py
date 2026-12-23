import random
import math


def generate_mock_step(
    tick: int,
    num_agents: int = 12,
    comm_range: float = 35.0,
    packet_drop: float = 0.15,
    attack_scenario: str = "Spoofing",
    jam_radius: float = 18.0,
    seed: int = 42,
):
    rng = random.Random(seed + tick)
    jam_center = (50.0, 50.0) if attack_scenario in ("Jamming Zone", "Mixed") else None

    agents = []
    for i in range(num_agents):
        role = "Honest"
        if attack_scenario in ("Spoofing", "Mixed") and i in (2, 7):
            role = "Spoofer"
        elif attack_scenario in ("Collusion", "Mixed") and i in (4, 9):
            role = "Colluder"

        # Smooth circular drift so agents look alive across ticks
        angle = (2 * math.pi * i / num_agents) + tick * 0.08
        radius = 28 + 10 * math.sin(tick * 0.1 + i)
        x = 50 + radius * math.cos(angle)
        y = 50 + radius * math.sin(angle)

        trust = rng.uniform(0.82, 0.99) if role == "Honest" else max(0.05, 0.65 - tick * 0.03)
        agents.append({
            "id": f"A{i}",
            "x": x,
            "y": y,
            "role": role,
            "trust": round(trust, 2),
            "isolated": role != "Honest" and trust < 0.3,
        })

    # Active mesh links within comm_range
    edges = []
    dropped = 0
    delivered = 0
    for i in range(num_agents):
        for j in range(i + 1, num_agents):
            a, b = agents[i], agents[j]
            dist = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
            if dist <= comm_range:
                in_jam = False
                if jam_center:
                    da = math.hypot(a["x"] - jam_center[0], a["y"] - jam_center[1])
                    db = math.hypot(b["x"] - jam_center[0], b["y"] - jam_center[1])
                    in_jam = da < jam_radius or db < jam_radius

                if in_jam or rng.random() < packet_drop:
                    dropped += 1
                else:
                    delivered += 1
                    edges.append((a, b))

    total_msgs = delivered + dropped
    pdr = (delivered / total_msgs * 100.0) if total_msgs else 100.0
    safer_err = max(0.02, 0.45 * math.exp(-0.08 * tick) + rng.uniform(-0.01, 0.01))
    base_err = min(0.85, 0.35 + (0.01 * tick if attack_scenario != "None" else -0.005 * tick))

    return {
        "tick": tick,
        "agents": agents,
        "edges": edges,
        "jam_center": jam_center,
        "jam_radius": jam_radius,
        "metrics": {
            "consensus_accuracy": round((1 - safer_err) * 100, 1),
            "active_links": len(edges),
            "pdr": round(pdr, 1),
            "isolated": sum(1 for a in agents if a["isolated"]),
            "safer_err": round(safer_err, 3),
            "base_err": round(max(0.02, base_err), 3),
        },
        "events": [
            f"[t={tick}] Packet drop rate: {100 - pdr:.1f}% ({dropped}/{total_msgs} dropped)",
            *[
                f"[t={tick}] Isolated {a['role']} node {a['id']} (trust={a['trust']})"
                for a in agents if a["isolated"]
            ],
        ],
    }
