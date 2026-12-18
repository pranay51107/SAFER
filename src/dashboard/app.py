import streamlit as st
import pandas as pd
import numpy as np

from components import build_arena_figure, build_consensus_curve

st.set_page_config(page_title="PS07-SAFER Dashboard", layout="wide")

st.title("PS07 — SAFER Command Dashboard")
st.caption("Sensor-Aware Fault-tolerant Evidence Reconciliation | Multi-Agent Defense Simulation")

# Sidebar simulation controls
with st.sidebar:
    st.header("Simulation Controls")
    n_agents = st.slider("Number of Agents", min_value=5, max_value=20, value=10)
    n_byzantine = st.slider("Byzantine / Faulty Agents", min_value=0, max_value=max(1, n_agents // 2), value=2)
    comm_range = st.slider("Communication Range (m)", min_value=15, max_value=60, value=35)
    enable_jamming = st.checkbox("Enable Jamming Zone", value=True)
    seed = st.number_input("Random Seed", min_value=0, max_value=9999, value=42, step=1)
    run_step = st.button("Regenerate Snapshot", type="primary")


def generate_mock_state(n_agents: int, n_byzantine: int, comm_range: float, seed: int):
    rng = np.random.default_rng(seed)
    agents = []
    for i in range(n_agents):
        is_bad = i < n_byzantine
        agents.append(
            {
                "id": i,
                "x": float(rng.uniform(10, 90)),
                "y": float(rng.uniform(10, 90)),
                "status": "byzantine" if is_bad else "honest",
                "trust": float(rng.uniform(0.05, 0.30)) if is_bad else float(rng.uniform(0.75, 0.98)),
                "belief": float(rng.uniform(0.0, 0.25)) if is_bad else float(rng.uniform(0.70, 0.92)),
            }
        )

    links = []
    for i in range(n_agents):
        for j in range(i + 1, n_agents):
            dist = np.hypot(agents[i]["x"] - agents[j]["x"], agents[i]["y"] - agents[j]["y"])
            if dist <= comm_range:
                links.append((i, j))

    steps = list(range(1, 21))
    safer_err = [float(max(0.02, 0.35 * np.exp(-0.18 * t) + rng.uniform(-0.01, 0.01))) for t in steps]
    base_err = [float(max(0.18, 0.38 - 0.005 * t + rng.uniform(-0.03, 0.03))) for t in steps]
    return agents, links, steps, safer_err, base_err


if "seed_offset" not in st.session_state:
    st.session_state.seed_offset = 0
if run_step:
    st.session_state.seed_offset += 1

agents, links, steps, safer_err, base_err = generate_mock_state(
    n_agents, n_byzantine, comm_range, int(seed) + st.session_state.seed_offset
)

jamming_zone = {"x": 55.0, "y": 48.0, "radius": 18.0} if enable_jamming else None

# Top KPI row
honest_trust = np.mean([a["trust"] for a in agents if a["status"] == "honest"])
col1, col2, col3, col4 = st.columns(4)
col1.metric("Active Agents", n_agents)
col2.metric("Mesh Links", len(links))
col3.metric("Byzantine Nodes", n_byzantine)
col4.metric("Avg Honest Trust", f"{honest_trust:.2f}")

# Main layout
left_col, right_col = st.columns([3, 2])
with left_col:
    st.plotly_chart(build_arena_figure(agents, links, jamming_zone), use_container_width=True)
with right_col:
    st.plotly_chart(build_consensus_curve(steps, safer_err, base_err), use_container_width=True)
    with st.expander("Agent State Table", expanded=True):
        df = pd.DataFrame(agents)[["id", "status", "trust", "belief", "x", "y"]]
        st.dataframe(df.round(2), use_container_width=True, hide_index=True)
