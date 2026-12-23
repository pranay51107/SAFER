import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

# Ensure repo root is on sys.path when launched via `streamlit run src/dashboard/app.py`
ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from components import build_arena_figure, build_consensus_curve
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

st.set_page_config(page_title="PS07-SAFER Dashboard", layout="wide")

st.title("PS07 — SAFER Command Dashboard")
st.caption("Sensor-Aware Fault-tolerant Evidence Reconciliation | Live Module C + Module B Simulation")

# Sidebar simulation controls
with st.sidebar:
    st.header("Simulation Controls")
    n_agents = st.slider("Number of Agents", min_value=5, max_value=20, value=10)
    n_byzantine = st.slider(
        "Byzantine / Faulty Agents",
        min_value=0,
        max_value=max(1, n_agents // 2),
        value=2,
    )
    comm_range = st.slider("Communication Range (m)", min_value=15, max_value=60, value=35)
    enable_jamming = st.checkbox("Enable Jamming Zone", value=True)
    seed = st.number_input("Random Seed", min_value=0, max_value=9999, value=42, step=1)
    run_step = st.button("Regenerate Snapshot", type="primary")


def run_live_simulation(
    n_agents: int,
    n_byzantine: int,
    comm_range: float,
    enable_jamming: bool,
    seed: int,
    ticks: int = 12,
):
    rng = np.random.default_rng(seed)
    true_target_x = 50.0
    true_target_y = 50.0

    # Place agents in the 0-100 arena
    agent_objs: dict[str, AgentState] = {}
    id_list: list[str] = []
    for i in range(n_agents):
        aid = f"A{i + 1}"
        id_list.append(aid)
        x = float(rng.uniform(10, 90))
        y = float(rng.uniform(10, 90))
        agent_objs[aid] = AgentState(
            agent_id=aid,
            position=(x, y),
            velocity=(0.0, 0.0),
            sensor_type=SensorType.OPTICAL,
            sensor_range=45.0,
            comm_range=float(comm_range),
            attack_type=AttackType.NONE,
            collective_estimate=(true_target_x, true_target_y),
        )

    byzantine_ids = set(id_list[:n_byzantine])

    # Wire up Module C (Mesh) + Module B (SAFEREngine)
    net = DecentralizedMeshNetwork(
        base_packet_loss=0.05,
        min_delay=1,
        max_delay=2,
        max_msgs_per_tick=max(4, n_agents),
        min_change_threshold=0.2,
        seed=seed,
    )
    if enable_jamming:
        net.add_jamming_zone(55.0, 48.0, radius=18.0, drop_boost=0.65)

    cfg = SAFERConfig()
    cfg.trust.minimum_validation_count = 3
    cfg.trust.ground_truth_enabled = True
    engine = SAFEREngine(config=cfg)

    base_time = datetime(2026, 12, 23, 10, 0, 0, tzinfo=timezone.utc)
    seen_evidence_ids = set()

    steps = []
    safer_err = []
    base_err = []
    last_belief: dict[str, float] = {}

    for tick in range(1, ticks + 1):
        logical_ts = base_time + timedelta(seconds=tick)
        net.update_topology(agent_objs)

        tick_raw_values = []
        for aid, agent in agent_objs.items():
            if aid in byzantine_ids:
                val_x = float(true_target_x + rng.uniform(35.0, 55.0))
            else:
                val_x = float(true_target_x + rng.normal(0.0, 1.2))
            est = (val_x, true_target_y)
            last_belief[aid] = val_x
            tick_raw_values.append(val_x)

            obs = Observation(
                agent_id=aid,
                tick=tick,
                target_id="T1",
                estimated_pos=est,
                uncertainty_sigma=1.5,
                sensor_type=SensorType.OPTICAL,
            )
            net.broadcast(tick, agent, obs, est, agent_objs)

        delivered_map = net.deliver_due_messages(tick)
        for receiver_id, messages in delivered_map.items():
            for msg in messages:
                obs: Observation = msg.observation
                ev_id = f"ev_t{obs.tick}_{obs.agent_id}"
                if ev_id in seen_evidence_ids:
                    continue
                seen_evidence_ids.add(ev_id)

                engine.submit_evidence(
                    EvidenceRecord(
                        id=ev_id,
                        value=float(obs.estimated_pos[0]),
                        metadata={"target_id": obs.target_id, "receiver": receiver_id},
                        reporting_agent_id=obs.agent_id,
                        provenance_source=f"sensor_{obs.agent_id}_{obs.sensor_type.value}",
                        timestamp=base_time + timedelta(seconds=obs.tick),
                        evidence_type=EvidenceType.INDEPENDENT,
                    )
                )

                outcome = (
                    ValidationOutcome.NEGATIVE
                    if obs.agent_id in byzantine_ids
                    else ValidationOutcome.POSITIVE
                )
                engine.submit_validation(
                    ValidationRecord(
                        id=f"val_t{obs.tick}_{obs.agent_id}",
                        target_agent_id=obs.agent_id,
                        validation_source=ValidationSource.GROUND_TRUTH,
                        outcome=outcome,
                        lineage_ids=[ev_id],
                        timestamp=logical_ts,
                    ),
                    context={"evaluation_mode": "EVALUATION"},
                )

        decision = engine.reconcile(logical_timestamp=logical_ts)
        naive_avg = float(np.mean(tick_raw_values))
        safer_est = decision.estimate if decision.estimate is not None else naive_avg

        steps.append(tick)
        safer_err.append(abs(safer_est - true_target_x))
        base_err.append(abs(naive_avg - true_target_x))

    # Build dashboard-compatible agent list
    trust_states = engine.get_trust_states()
    agents_out = []
    for idx, aid in enumerate(id_list):
        st_obj = trust_states.get(aid)
        trust_val = float(st_obj.expected_trust) if st_obj is not None else 0.5
        raw_b = last_belief.get(aid, true_target_x)
        # Normalize belief to 0-1 closeness to true target for table display
        belief_score = float(max(0.0, min(1.0, 1.0 - abs(raw_b - true_target_x) / 60.0)))
        agents_out.append(
            {
                "id": idx,
                "x": agent_objs[aid].position[0],
                "y": agent_objs[aid].position[1],
                "status": "byzantine" if aid in byzantine_ids else "honest",
                "trust": trust_val,
                "belief": belief_score,
            }
        )

    # Compute mesh links matching comm_range
    links = []
    for i in range(n_agents):
        for j in range(i + 1, n_agents):
            dist = np.hypot(
                agents_out[i]["x"] - agents_out[j]["x"],
                agents_out[i]["y"] - agents_out[j]["y"],
            )
            if dist <= comm_range:
                links.append((i, j))

    metrics = net.get_metrics()
    return agents_out, links, steps, safer_err, base_err, metrics


if "seed_offset" not in st.session_state:
    st.session_state.seed_offset = 0
if run_step:
    st.session_state.seed_offset += 1

agents, links, steps, safer_err, base_err, mesh_metrics = run_live_simulation(
    n_agents,
    n_byzantine,
    comm_range,
    enable_jamming,
    int(seed) + st.session_state.seed_offset,
)

jamming_zone = {"x": 55.0, "y": 48.0, "radius": 18.0} if enable_jamming else None

# Top KPI row
honest_trust_vals = [a["trust"] for a in agents if a["status"] == "honest"]
honest_trust = float(np.mean(honest_trust_vals)) if honest_trust_vals else 0.0

col1, col2, col3, col4, col5 = st.columns(5)
col1.metric("Active Agents", n_agents)
col2.metric("Mesh Links", len(links))
col3.metric("Byzantine Nodes", n_byzantine)
col4.metric("Avg Honest Trust", f"{honest_trust:.2f}")
col5.metric("Mesh PDR", f"{mesh_metrics['packet_delivery_ratio']:.2f}")

# Main layout
left_col, right_col = st.columns([3, 2])
with left_col:
    st.plotly_chart(build_arena_figure(agents, links, jamming_zone), use_container_width=True)
with right_col:
    st.plotly_chart(build_consensus_curve(steps, safer_err, base_err), use_container_width=True)
    with st.expander("Agent State Table", expanded=True):
        df = pd.DataFrame(agents)[["id", "status", "trust", "belief", "x", "y"]]
        st.dataframe(df.round(2), use_container_width=True, hide_index=True)