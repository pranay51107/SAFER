import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

# Ensure the project root is on sys.path for all Streamlit launch locations.
ROOT_DIR = Path(__file__).resolve().parents[3]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from frontend.dashboard.components.components import (
    build_arena_figure,
    build_consensus_curve,
    build_trust_history_figure,
    build_trust_history_over_time,
)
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
from shared.config.simulation import FusionConfig, SimulationConfig
from backend.integration.integration_adapter import ModuleIntegrationAdapter
from backend.simulation.engine import Simulation
from backend.sensors.observation import Observation as ModuleAObservation
from backend.persistence.manager import PersistenceManager
from evaluation.metrics import calculate_error_metrics

st.set_page_config(page_title="PS07-SAFER Dashboard", layout="wide")

st.markdown(
    """
    <style>
    .stApp { background: #0b1220; color: #dbe4ef; }
    section[data-testid="stMain"] .block-container {
        padding-top: 1.1rem;
        padding-bottom: 2rem;
        max-width: 1680px;
    }
    section[data-testid="stSidebar"] { background: #101827; border-right: 1px solid #263449; }
    [data-testid="stMetric"] {
        background: #111b2d;
        border: 1px solid #263449;
        border-radius: 7px;
        padding: 8px 11px;
        min-height: 82px;
    }
    [data-testid="stMetricLabel"] { color: #98a8bc; font-size: 0.78rem; }
    [data-testid="stMetricValue"] { color: #f4f7fb; font-size: 1.35rem; }
    .stTabs [data-baseweb="tab-list"] { gap: 3px; border-bottom: 1px solid #263449; }
    .stTabs [data-baseweb="tab"] { color: #98a8bc; padding: 8px 10px; }
    .stTabs [aria-selected="true"] { color: #61a8ff; border-bottom-color: #61a8ff; }
    h1, h2, h3, h4 { color: #eef4fb; letter-spacing: -0.02em; }
    h3, h4 { margin-bottom: 0.45rem; }
    div[data-testid="stCaptionContainer"] { color: #91a0b3; }
    div[data-testid="stDataFrame"] { border: 1px solid #263449; border-radius: 6px; }
    div[data-testid="stExpander"] { border-color: #263449; border-radius: 6px; }
    div.st-key-current_decision_kpi [data-testid="stMetricValue"] {
        font-size: 1rem;
    }
    .safer-status {
        border: 1px solid #263449; border-radius: 8px; padding: 10px 12px;
        background: #111b2d; color: #dbe4ef; font-size: 0.86rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("SAFER")
st.caption("Operations and Intelligence Console")

view_mode = st.radio(
    "Viewing mode",
    ["Simple View", "Technical View"],
    horizontal=True,
    help="Simple View presents key metrics and summaries. Technical View adds detailed records.",
)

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


def _format_timestamp(value: object) -> str:
    if value is None:
        return "N/A"
    timestamp = pd.to_datetime(value, errors="coerce", utc=True)
    if pd.isna(timestamp):
        return "N/A"
    return timestamp.strftime("%Y-%m-%d %H:%M:%S UTC")


def _format_metric(value: object, precision: int = 3) -> str:
    if isinstance(value, (int, float, np.number)) and np.isfinite(float(value)):
        return f"{float(value):.{precision}f}"
    return "N/A"


def _format_short_timestamp(value: object) -> str:
    timestamp = pd.to_datetime(value, errors="coerce", utc=True)
    if pd.isna(timestamp):
        return "N/A"
    return timestamp.strftime("%m-%d %H:%M:%S")


def _short_identifier(value: object, limit: int = 20) -> str:
    text = str(value) if value is not None else ""
    if len(text) <= limit:
        return text or "N/A"
    return f"{text[:limit - 1]}…"


def _compact_text(value: object, limit: int = 64) -> str:
    text = str(value) if value is not None else ""
    if len(text) <= limit:
        return text or "N/A"
    return f"{text[:limit - 1]}…"


def _historical_run_rows(
    runs: list[dict],
    decisions: list[dict],
    *,
    technical: bool = False,
) -> list[dict]:
    decision_by_run = {
        record.get("run_id"): record
        for record in decisions
        if record.get("run_id")
    }
    rows = []
    for run in runs:
        metrics = run.get("metrics") or {}
        decision = decision_by_run.get(run.get("run_id"), {})
        safer_count = metrics.get("safer_valid_estimate_count")
        baseline_count = metrics.get("baseline_valid_estimate_count")
        safer_metrics_available = safer_count is not None and safer_count > 0
        baseline_metrics_available = (
            baseline_count is not None and baseline_count > 0
        )
        safer_mae = metrics.get("safer_mae", metrics.get("safer_mean_error"))
        safer_rmse = metrics.get("safer_rmse")
        baseline_mae = metrics.get("baseline_mae", metrics.get("baseline_mean_error"))
        baseline_rmse = metrics.get("baseline_rmse")
        row = {
            "Run date (UTC)": _format_timestamp(
                run.get("created_at", run.get("timestamp"))
            ),
            "Agents": str(run.get("agent_count", "N/A")),
            "Decision": decision.get("status", "N/A"),
            "SAFER MAE (m)": (
                _format_metric(safer_mae)
                if safer_metrics_available and safer_mae is not None
                else "N/A"
            ),
            "SAFER RMSE (m)": (
                _format_metric(safer_rmse)
                if safer_metrics_available and safer_rmse is not None
                else "N/A"
            ),
            "Run status": run.get("execution_status", "N/A"),
        }
        if technical:
            row = {
                **row,
                "Run ID": run.get("run_id", "N/A"),
                "Experiment": run.get("experiment_name", "N/A"),
                "Random seed": run.get("random_seed", "N/A"),
                "Baseline MAE (m)": (
                    _format_metric(baseline_mae)
                    if baseline_metrics_available and baseline_mae is not None
                    else "N/A"
                ),
                "Baseline RMSE (m)": (
                    _format_metric(baseline_rmse)
                    if baseline_metrics_available and baseline_rmse is not None
                    else "N/A"
                ),
            }
        rows.append(row)
    rows.sort(key=lambda row: row["Run date (UTC)"], reverse=True)
    return rows


def _evidence_table_rows(
    evidence_records: list[dict],
    validations: list[dict],
    trust_history: list[dict],
    *,
    technical: bool = False,
) -> list[dict]:
    trust_by_validation = {}
    for event in trust_history:
        validation_event = event.get("validation_event") or {}
        validation_id = validation_event.get("validation_id")
        if validation_id:
            trust_by_validation[validation_id] = validation_event

    validation_by_evidence = {}
    for validation in validations:
        evidence_id = validation.get("evidence_id")
        if not evidence_id:
            continue
        trust_event = trust_by_validation.get(validation.get("validation_id"), {})
        if "accepted" in trust_event:
            validation_status = (
                "Accepted" if trust_event["accepted"] else "Rejected"
            )
        else:
            validation_status = "Recorded"
        validation_by_evidence.setdefault(evidence_id, {
            "status": validation_status,
            "outcome": validation.get("validation_result", "N/A"),
            "reason": trust_event.get(
                "reason",
                validation.get("validation_reason", "N/A"),
            ),
        })

    rows = []
    for record in evidence_records:
        evidence_data = record.get("evidence_data") or {}
        metadata = evidence_data.get("metadata") or {}
        evidence_id = record.get("evidence_id")
        validation = validation_by_evidence.get(evidence_id, {})
        confidence = record.get("confidence")
        row = {
            "Evidence ID": evidence_id
            if technical
            else _short_identifier(evidence_id),
            "Source agent": record.get("source_agent", "N/A"),
            "Sensor type": metadata.get("sensor_type", "N/A"),
            "Assessment": record.get("assessment_status") or "N/A",
            "Confidence": _format_metric(confidence) if confidence is not None else "N/A",
            "Validation": validation.get("status", "No validation"),
            "Timestamp (UTC)": (
                _format_timestamp(record.get("timestamp"))
                if technical
                else _format_short_timestamp(record.get("timestamp"))
            ),
        }
        if technical:
            row["Validation outcome"] = validation.get("outcome", "N/A")
            row["Validation reason"] = validation.get("reason", "N/A")
        rows.append(row)
    return rows


def _network_event_rows(events: list[dict]) -> list[dict]:
    rows = []
    for event in events:
        jamming = event.get("jamming")
        jamming_enabled = (
            jamming.get("enabled")
            if isinstance(jamming, dict)
            else None
        )
        rows.append(
            {
                "Timestamp (UTC)": _format_short_timestamp(event.get("timestamp")),
                "Sender": event.get("sender") or "Mesh",
                "Receiver": event.get("receiver") or "Mesh summary",
                "Delivery": event.get("delivery_status", "N/A"),
                "Delay (ticks)": (
                    str(event["delay"])
                    if event.get("delay") is not None
                    else "N/A"
                ),
                "Packet loss": (
                    f"{float(event['packet_loss']):.1%}"
                    if isinstance(event.get("packet_loss"), (int, float))
                    else "N/A"
                ),
                "Jamming": (
                    "On" if jamming_enabled is True
                    else "Off" if jamming_enabled is False
                    else "N/A"
                ),
                "Partitions": (
                    str(event["partition_count"])
                    if event.get("partition_count") is not None
                    else "N/A"
                ),
            }
        )
    return rows


def _record_identifier(record: dict, index: int) -> str:
    for field in (
        "observation_id",
        "evidence_id",
        "validation_id",
        "decision_id",
        "agent_id",
        "run_id",
    ):
        value = record.get(field)
        if value:
            return str(value)
    return f"Record {index + 1}"


def _decision_evidence_rows(
    decision: dict | None,
    evidence_records: list[dict],
    *,
    technical: bool = False,
) -> list[dict]:
    if decision is None:
        return []
    evidence_by_id = {
        record.get("evidence_id"): record
        for record in evidence_records
        if record.get("evidence_id")
    }
    reasons = decision.get("exclusion_reasons", {})
    rows = []
    for evidence_id in decision.get("contributing", []):
        record = evidence_by_id.get(evidence_id, {})
        evidence_data = record.get("evidence_data") or {}
        metadata = evidence_data.get("metadata") or {}
        rows.append(
            {
                "Evidence ID": evidence_id
                if technical
                else _short_identifier(evidence_id),
                "Source agent": record.get("source_agent", "N/A"),
                "Sensor type": metadata.get("sensor_type", "N/A"),
                "Status": "Accepted",
                "Reason": "Included in estimate",
            }
        )
    for evidence_id in decision.get("excluded", []):
        record = evidence_by_id.get(evidence_id, {})
        evidence_data = record.get("evidence_data") or {}
        metadata = evidence_data.get("metadata") or {}
        rows.append(
            {
                "Evidence ID": evidence_id
                if technical
                else _short_identifier(evidence_id),
                "Source agent": record.get("source_agent", "N/A"),
                "Sensor type": metadata.get("sensor_type", "N/A"),
                "Status": "Excluded",
                "Reason": (
                    reasons.get(evidence_id, "Reason unavailable")
                    if technical
                    else _compact_text(
                        reasons.get(evidence_id, "Reason unavailable")
                    )
                ),
            }
        )
    return rows


def _agent_table_rows(agents: list[dict]) -> list[dict]:
    rows = []
    for agent in sorted(
        agents,
        key=lambda item: (-float(item["trust"]), str(item["agent_id"])),
    ):
        rows.append(
            {
                "Agent ID": agent["agent_id"],
                "Sensor": agent["sensor_type"],
                "Configured status": (
                    "Byzantine" if agent["status"] != "honest" else "Cooperative"
                ),
                "Trust": agent["trust"],
                "Position (m)": f"{agent['x']:.1f}, {agent['y']:.1f}",
            }
        )
    return rows


def run_live_simulation(
    n_agents: int,
    n_byzantine: int,
    comm_range: float,
    enable_jamming: bool,
    seed: int,
    ticks: int = 12,
):
    persistence = PersistenceManager()
    persistence.begin_run(
        experiment_name="dashboard_live_simulation",
        seed=seed,
        configuration={
            "num_agents": n_agents,
            "byzantine_agents": n_byzantine,
            "communication_range": comm_range,
            "jamming_enabled": enable_jamming,
            "ticks": ticks,
        },
        agent_count=n_agents,
        malicious_ratio=float(n_byzantine) / float(n_agents),
    )
    counts = {"optical": 0, "thermal": 0, "radar": 0}
    for i in range(n_agents):
        counts[("optical", "thermal", "radar")[i % 3]] += 1

    cfg_a = SimulationConfig(
        simulation_id="dashboard_module_a",
        seed=seed,
        num_agents=n_agents,
        num_steps=ticks,
        num_targets=3,
        num_hazards=2,
        agent_type_counts=counts,
        fusion=FusionConfig(enabled=True, use_torch=False),
        communication_range_reference=float(comm_range),
    )
    simulation = Simulation(cfg_a, persistence=persistence)
    simulation.initialize()
    simulation.run()
    adapter = ModuleIntegrationAdapter(simulation)

    byzantine_ids = {
        agent.agent_id
        for agent in simulation.agents[:n_byzantine]
    }

    # Wire the real observed agents into the communication mesh.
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
    cfg.trust.ground_truth_enabled = False
    engine = SAFEREngine(config=cfg, persistence=persistence)
    neighbor_map = adapter.sync_module_c_neighbors(net, comm_range=comm_range)

    mesh_agents = {}
    for agent in simulation.agents:
        mesh_agents[agent.agent_id] = AgentState(
            agent_id=agent.agent_id,
            position=(float(agent.position[0]), float(agent.position[1])),
            velocity=(float(agent.velocity[0]), float(agent.velocity[1])),
            sensor_type={
                "optical": SensorType.OPTICAL,
                "thermal": SensorType.THERMAL,
                "radar": SensorType.RADAR,
            }.get(agent.agent_type, SensorType.OPTICAL),
            sensor_range=float(agent.detection_range),
            comm_range=float(comm_range),
            attack_type=(
                AttackType.BYZANTINE
                if agent.agent_id in byzantine_ids
                else AttackType.NONE
            ),
            collective_estimate=(float(agent.position[0]), float(agent.position[1])),
        )

    base_time = datetime(2026, 12, 23, 10, 0, 0, tzinfo=timezone.utc)

    steps = []
    safer_err: list[float | None] = []
    base_err: list[float | None] = []
    safer_estimates: list[float | None] = []
    baseline_estimates: list[float | None] = []
    reference_values: list[float | None] = []
    last_belief: dict[str, float] = {}
    decision_results: list[dict] = []
    validation_attempted_evidence_ids: set[str] = set()

    for tick in range(1, ticks + 1):
        logical_ts = base_time + timedelta(seconds=tick)
        net.update_topology(mesh_agents)
        adapter.sync_module_c_neighbors(net, comm_range=comm_range)

        tick_observations = [
            ModuleAObservation(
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
            for item in simulation.get_observations()
            if int(item["timestamp"]) == tick
        ]
        for obs in tick_observations:
            est = (float(obs.x), float(obs.y))
            last_belief[obs.agent_id] = float(obs.x)
            mesh_obs = Observation(
                agent_id=obs.agent_id,
                tick=tick,
                target_id=obs.target_id or "NONE",
                estimated_pos=est,
                uncertainty_sigma=obs.uncertainty,
                sensor_type={
                    "optical": SensorType.OPTICAL,
                    "thermal": SensorType.THERMAL,
                    "radar": SensorType.RADAR,
                }.get(obs.sensor_type, SensorType.OPTICAL),
                observation_id=obs.observation_id,
            )
            net.broadcast(
                tick,
                mesh_agents[obs.agent_id],
                mesh_obs,
                est,
                mesh_agents,
            )

        delivered_map = net.deliver_due_messages(tick)
        for receiver_id, messages in delivered_map.items():
            for msg in messages:
                persistence.persist_network_event(
                    sender=msg.sender_id,
                    receiver=msg.receiver_id,
                    delivery_status="delivered",
                    delay=msg.deliver_tick - msg.sent_tick,
                    packet_loss=net.base_packet_loss,
                    jamming={
                        "enabled": enable_jamming,
                        "zone_count": len(net.jamming_zones),
                    },
                    partitions=net.get_metrics()["partitions"],
                )
        for receiver_id, messages in delivered_map.items():
            for msg in messages:
                obs: Observation = msg.observation
                observation_id = obs.observation_id or (
                    f"tick-{obs.tick}-{obs.agent_id}-{obs.target_id}"
                )
                evidence = EvidenceRecord(
                    id=f"ev_{observation_id}",
                    value=float(obs.estimated_pos[0]),
                    metadata={
                        "target_id": obs.target_id,
                        "tick": obs.tick,
                        "observation_id": observation_id,
                        "sensor_type": obs.sensor_type.value,
                        "sensor_sigma": float(obs.uncertainty_sigma),
                        "y": obs.estimated_pos[1],
                    },
                    reporting_agent_id=obs.agent_id,
                    provenance_source=f"sensor_{obs.agent_id}_{obs.sensor_type.value}",
                    timestamp=base_time + timedelta(seconds=obs.tick),
                    evidence_type=EvidenceType.INDEPENDENT,
                    reference_cluster_id=observation_id,
                )
                engine.submit_evidence(evidence)

        current_evidence = engine.get_evidence()
        due_evidence = [
            record
            for record in current_evidence
            if int(record.metadata.get("tick", ticks + 1)) + net.max_delay <= tick
            and record.id not in validation_attempted_evidence_ids
        ]
        for subject in due_evidence:
            validation_attempted_evidence_ids.add(subject.id)
            target_id = subject.metadata.get("target_id")
            subject_tick = subject.metadata.get("tick")
            if target_id in (None, "NONE"):
                continue
            target_state = engine.get_trust_state(subject.reporting_agent_id)
            candidates = [
                record
                for record in current_evidence
                if record.id != subject.id
                and record.reporting_agent_id != subject.reporting_agent_id
                and record.reporting_agent_id
                not in target_state.accepted_validator_ids
                and record.metadata.get("target_id") == target_id
                and record.metadata.get("tick") == subject_tick
                and record.evidence_type is EvidenceType.INDEPENDENT
            ]
            candidates.sort(key=lambda record: record.id)

            selected_references = []
            selected_agents: set[str] = set()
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

            validator_modalities = {
                str(record.metadata.get("sensor_type", ""))
                for record in selected_references
            }
            validator_clusters = {
                record.reference_cluster_id
                for record in selected_references
                if record.reference_cluster_id is not None
            }
            if (
                len(selected_references)
                < cfg.trust.minimum_independent_validators
                or len(validator_modalities)
                < cfg.trust.minimum_validator_modalities
                or len(validator_clusters)
                < cfg.trust.minimum_reference_clusters
            ):
                continue

            independence = engine.m1.assess_independence(selected_references)
            independent_reference_ids = independence["independent"]
            if len(independent_reference_ids) != len(selected_references):
                continue
            reference_ids = [
                record.id
                for record in selected_references
                if record.id in independent_reference_ids
            ]
            engine.submit_independent_validation(
                subject.id,
                reference_ids,
                logical_timestamp=logical_ts,
            )

        decision = engine.reconcile(logical_timestamp=logical_ts)
        decision_results.append(
            {
                "tick": tick,
                "status": decision.status.value,
                "estimate": decision.estimate,
                "uncertainty": decision.uncertainty,
                "excluded": list(decision.excluded),
                "contributing": list(decision.contributing_evidence_ids),
                "independent_sources": decision.n_independent_clusters,
                "exclusion_reasons": dict(
                    decision.diagnostics.get("exclusion_reasons", {})
                ),
                "explanation": decision.explanation,
            }
        )
        truth_snapshot = next(
            (
                snapshot
                for snapshot in reversed(simulation.get_ground_truth())
                if int(snapshot["timestamp"]) == tick
            ),
            None,
        )
        true_target_x = (
            float(truth_snapshot["targets"][0]["x"])
            if truth_snapshot and truth_snapshot["targets"]
            else None
        )
        safer_est = decision.estimate
        arithmetic_estimates = [
            estimate
            for estimate in simulation.get_arithmetic_baseline_estimates()
            if int(estimate["timestamp"]) == tick
            and estimate["target_id"] == "target_01"
        ]
        naive_avg = (
            float(arithmetic_estimates[0]["x"])
            if arithmetic_estimates
            else None
        )

        steps.append(tick)
        safer_estimates.append(safer_est)
        baseline_estimates.append(naive_avg)
        reference_values.append(true_target_x)
        safer_err.append(
            abs(safer_est - true_target_x)
            if safer_est is not None and true_target_x is not None
            else None
        )
        base_err.append(
            abs(naive_avg - true_target_x)
            if naive_avg is not None and true_target_x is not None
            else None
        )

    safer_performance = calculate_error_metrics(
        safer_estimates,
        reference_values,
    )
    baseline_performance = calculate_error_metrics(
        baseline_estimates,
        reference_values,
    )

    # Build dashboard-compatible agent list
    trust_states = engine.get_trust_states()
    agents_out = []
    aggregate_beliefs = [
        float(value)
        for value in last_belief.values()
        if np.isfinite(value)
    ]
    belief_center = (
        float(np.median(aggregate_beliefs))
        if aggregate_beliefs
        else 50.0
    )
    for idx, agent in enumerate(simulation.agents):
        st_obj = trust_states.get(agent.agent_id)
        trust_val = float(st_obj.expected_trust) if st_obj is not None else 0.5
        raw_b = last_belief.get(agent.agent_id, float(agent.position[0]))
        belief_score = float(
            max(0.0, min(1.0, 1.0 - abs(raw_b - belief_center) / 60.0))
        )
        agents_out.append(
            {
                "id": idx,
                "agent_id": agent.agent_id,
                "x": float(agent.position[0]),
                "y": float(agent.position[1]),
                "status": "byzantine" if agent.agent_id in byzantine_ids else "honest",
                "trust": trust_val,
                "belief": belief_score,
                "sensor_type": agent.agent_type,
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
    network_counts = {
        "sent": net.total_sent,
        "delivered": net.total_delivered,
        "dropped": net.total_dropped,
    }
    evidence_summary = {
        "accepted_evidence": len(engine.get_evidence()),
        "rejected_evidence": len(engine.get_rejected_inputs()),
        "assessed_evidence": len(engine.get_assessments()),
        "rejected_ids": sorted(engine.get_rejected_inputs()),
    }
    persistence.persist_network_event(
        sender="mesh",
        receiver=None,
        delivery_status="summary",
        packet_loss=max(0.0, 1.0 - float(metrics["packet_delivery_ratio"])),
        jamming={"enabled": enable_jamming, "center": [55.0, 48.0], "radius": 18.0}
        if enable_jamming else {},
        partitions=int(metrics["partitions"]),
    )
    persistence.complete_experiment(
        {
            **metrics,
            "safer_mean_error": safer_performance["mae"],
            "safer_mae": safer_performance["mae"],
            "safer_rmse": safer_performance["rmse"],
            "safer_valid_estimate_count": safer_performance["count"],
            "baseline_mean_error": baseline_performance["mae"],
            "baseline_mae": baseline_performance["mae"],
            "baseline_rmse": baseline_performance["rmse"],
            "baseline_valid_estimate_count": baseline_performance["count"],
        },
        status="completed",
    )
    persistence_status = persistence.dashboard_status()
    historical = {
        "runs": persistence.list_runs(limit=20),
        "observations": persistence.history("observations", limit=100),
        "evidence": persistence.history("evidence", limit=1000),
        "validations": persistence.history("validations", limit=100),
        "trust_history": persistence.history("trust_history", limit=100),
        "network_events": persistence.history("network_events", limit=100),
        "decisions": persistence.history("decisions", limit=100),
        "experiments": persistence.history("experiments", limit=100),
    }
    historical["database_history"] = {
        collection: (
            repository.find({}, limit=1000)
            if persistence.available
            and (repository := persistence.repositories.get(collection)) is not None
            else []
        )
        for collection in (
            "observations",
            "evidence",
            "validations",
            "trust_history",
            "network_events",
            "decisions",
            "experiments",
        )
    }
    run_ids = [
        item["run_id"]
        for item in historical["runs"]
        if item.get("run_id")
    ]
    decision_repository = persistence.repositories.get("decisions")
    historical["run_decisions"] = (
        decision_repository.find(
            {"run_id": {"$in": run_ids}},
            limit=100,
        )
        if persistence.available and decision_repository is not None and run_ids
        else []
    )
    return (
        agents_out,
        links,
        steps,
        safer_err,
        base_err,
        metrics,
        decision_results,
        evidence_summary,
        persistence_status,
        historical,
        network_counts,
        {
            "safer": safer_performance,
            "baseline": baseline_performance,
        },
    )


if "seed_offset" not in st.session_state:
    st.session_state.seed_offset = 0
if run_step:
    st.session_state.seed_offset += 1

(
    agents,
    links,
    steps,
    safer_err,
    base_err,
    mesh_metrics,
    decision_results,
    evidence_summary,
    persistence_status,
    historical,
    network_counts,
    performance,
) = run_live_simulation(
    n_agents,
    n_byzantine,
    comm_range,
    enable_jamming,
    int(seed) + st.session_state.seed_offset,
)

jamming_zone = {"x": 55.0, "y": 48.0, "radius": 18.0} if enable_jamming else None

trust_values = [agent["trust"] for agent in agents]
average_agent_trust = float(np.mean(trust_values)) if trust_values else 0.0
compromised_count = sum(1 for agent in agents if agent["status"] != "honest")
latest_decision = decision_results[-1] if decision_results else None
decision_status = latest_decision["status"] if latest_decision else "INSUFFICIENT"
estimate_available = latest_decision is not None and latest_decision["estimate"] is not None
accepted_count = evidence_summary["accepted_evidence"]
rejected_count = evidence_summary["rejected_evidence"]
evidence_total = accepted_count + rejected_count
acceptance_rate = accepted_count / evidence_total if evidence_total else None
pdr = float(mesh_metrics["packet_delivery_ratio"])
partitions = int(mesh_metrics["partitions"])

# Compact KPI strip
k1, k2, k3, k4, k5, k6 = st.columns([1, 1, 1, 1, 1, 1.5])
k1.metric("Agents", f"{n_agents}", help="Agents participating in the current run")
k2.metric(
    "Byz. cfg",
    f"{compromised_count}",
    help="Scenario configuration only; not a runtime diagnosis.",
)
k3.metric("Trust", f"{average_agent_trust:.3f}", help="Mean trust score across all agents")
k4.metric("PDR", f"{pdr:.1%}", help="Successful mesh message delivery rate")
k5.metric(
    "Accept",
    f"{acceptance_rate:.1%}" if acceptance_rate is not None else "N/A",
    help="Accepted evidence as a share of accepted and rejected submissions",
)
with k6.container(key="current_decision_kpi"):
    st.metric("Decision", decision_status)

tabs = st.tabs([
    "Overview",
    "Agent Network",
    "Trust Analytics",
    "Evidence Intelligence",
    "Consensus & Fusion",
    "Network Analytics",
    "Decision Intelligence",
    "Data & Experiments",
])

with tabs[0]:
    c1, c2 = st.columns([1.55, 1])
    with c1:
        st.plotly_chart(
            build_arena_figure(agents, links, jamming_zone),
            width="stretch",
            key="overview_agent_network_chart",
        )
    with c2:
        st.markdown("#### Latest Decision")
        st.metric("Status", decision_status)
        st.metric(
            "Estimate",
            f"{latest_decision['estimate']:.3f} m"
            if estimate_available
            else "N/A",
        )
        st.metric(
            "Independent sources",
            latest_decision.get("independent_sources", 0)
            if latest_decision
            else 0,
        )
        if latest_decision:
            st.caption(latest_decision["explanation"])
        st.divider()
        st.markdown("#### Run Snapshot")
        snapshot1, snapshot2 = st.columns(2)
        snapshot1.metric("Mesh links", len(links))
        snapshot2.metric("Partitions", partitions)
        snapshot1.metric("Accepted evidence", accepted_count)
        snapshot2.metric("Excluded inputs", rejected_count)

    chart1, chart2 = st.columns(2)
    with chart1:
        st.plotly_chart(
            build_consensus_curve(steps, safer_err, base_err),
            width="stretch",
            key="overview_consensus_error_chart",
        )
    with chart2:
        st.plotly_chart(
            build_trust_history_figure(agents),
            width="stretch",
            key="overview_trust_history_chart",
        )

with tabs[1]:
    status_options = ["Cooperative", "Byzantine"]
    sensor_options = sorted({agent["sensor_type"] for agent in agents})
    f1, f2 = st.columns(2)
    status_filter = f1.multiselect(
        "Configured status",
        status_options,
        default=status_options,
        key="agent_network_status_filter",
    )
    sensor_filter = f2.multiselect(
        "Sensor type",
        sensor_options,
        default=sensor_options,
        key="agent_network_sensor_filter",
    )
    filtered_agents = [
        agent for agent in agents
        if (
            ("Byzantine" if agent["status"] != "honest" else "Cooperative")
            in status_filter
            and agent["sensor_type"] in sensor_filter
        )
    ]
    filtered_ids = {agent["id"] for agent in filtered_agents}
    filtered_positions = {
        original_id: new_index
        for new_index, agent in enumerate(filtered_agents)
        for original_id in [agent["id"]]
    }
    filtered_links = [
        (filtered_positions[link[0]], filtered_positions[link[1]])
        for link in links
        if link[0] in filtered_ids and link[1] in filtered_ids
    ]
    st.plotly_chart(
        build_arena_figure(filtered_agents, filtered_links, jamming_zone),
        width="stretch",
        key="agent_network_topology_chart",
    )
    agent_df = pd.DataFrame(filtered_agents)
    if not agent_df.empty:
        st.dataframe(
            pd.DataFrame(_agent_table_rows(filtered_agents)),
            width="stretch",
            hide_index=True,
        )
    if view_mode == "Technical View":
        with st.expander("Agent state details"):
            st.dataframe(agent_df, width="stretch", hide_index=True)

with tabs[2]:
    trust_values = [float(agent["trust"]) for agent in agents]
    trust_kpis = st.columns(4)
    trust_kpis[0].metric(
        "Mean trust",
        f"{np.mean(trust_values):.3f}" if trust_values else "N/A",
    )
    trust_kpis[1].metric(
        "Eligible threshold",
        f"{SAFERConfig().trust.eligible_trust_threshold:.2f}",
    )
    trust_kpis[2].metric(
        "Ineligible threshold",
        f"{SAFERConfig().trust.ineligible_trust_threshold:.2f}",
    )
    trust_kpis[3].metric(
        "Configured Byzantine",
        compromised_count,
        help="Scenario configuration, not an inference from trust.",
    )
    st.plotly_chart(
        build_trust_history_figure(agents),
        width="stretch",
        key="trust_analytics_history_chart",
    )
    trust_table = pd.DataFrame(_agent_table_rows(agents)).rename(
        columns={"Trust": "Trust score"}
    )
    st.dataframe(trust_table, width="stretch", hide_index=True)

    trust_history_records = []
    for event in historical["trust_history"]:
        timestamp = pd.to_datetime(
            event.get("timestamp"),
            errors="coerce",
            utc=True,
        )
        trust_value = pd.to_numeric(event.get("trust_value"), errors="coerce")
        if (
            event.get("agent_id")
            and not pd.isna(timestamp)
            and not pd.isna(trust_value)
        ):
            trust_history_records.append(
                {
                    "agent_id": event["agent_id"],
                    "timestamp": timestamp,
                    "trust_value": float(trust_value),
                }
            )
    st.plotly_chart(
        build_trust_history_over_time(trust_history_records),
        width="stretch",
        key="trust_analytics_history_over_time_chart",
    )
    if view_mode == "Technical View":
        with st.expander("Validation history"):
            validation_df = pd.DataFrame(historical["validations"])
            if not validation_df.empty:
                st.dataframe(validation_df, width="stretch", hide_index=True)
            else:
                st.caption("No validation records are available for this run.")

with tabs[3]:
    e1, e2, e3, e4 = st.columns(4)
    e1.metric("Total Evidence", evidence_total)
    e2.metric("Accepted", accepted_count)
    e3.metric("Rejected", rejected_count)
    e4.metric(
        "Acceptance Rate",
        f"{acceptance_rate:.1%}" if acceptance_rate is not None else "N/A",
    )
    evidence_rows = historical["evidence"]
    evidence_display = _evidence_table_rows(
        evidence_rows,
        historical["validations"],
        historical["trust_history"],
        technical=view_mode == "Technical View",
    )
    if evidence_display:
        st.dataframe(
            pd.DataFrame(evidence_display),
            width="stretch",
            hide_index=True,
            height=420,
            column_config={
                "Evidence ID": st.column_config.TextColumn(
                    "Evidence ID",
                    width="small",
                ),
                "Source agent": st.column_config.TextColumn(
                    "Source agent",
                    width="small",
                ),
                "Sensor type": st.column_config.TextColumn(
                    "Sensor type",
                    width="small",
                ),
                "Assessment": st.column_config.TextColumn(
                    "Assessment",
                    width="small",
                ),
                "Confidence": st.column_config.TextColumn(
                    "Confidence",
                    width="small",
                ),
                "Validation": st.column_config.TextColumn(
                    "Validation",
                    width="small",
                ),
                "Timestamp (UTC)": st.column_config.TextColumn(
                    "Timestamp (UTC)",
                    width="small",
                ),
                "Validation outcome": st.column_config.TextColumn(
                    "Validation outcome",
                    width="small",
                ),
                "Validation reason": st.column_config.TextColumn(
                    "Validation reason",
                    width="medium",
                ),
            },
        )
        if view_mode == "Technical View" and evidence_rows:
            with st.expander("Evidence record detail"):
                selected_index = st.selectbox(
                    "Evidence record",
                    range(len(evidence_rows)),
                    format_func=lambda index: _short_identifier(
                        evidence_rows[index].get("evidence_id")
                    ),
                    key="evidence_record_detail_selector",
                )
                st.json(evidence_rows[selected_index])
    else:
        st.caption("No persisted evidence records are available for this view.")

with tabs[4]:
    decision_kpis = st.columns(4)
    decision_kpis[0].metric("Status", decision_status)
    decision_kpis[1].metric(
        "Estimate",
        f"{latest_decision['estimate']:.3f} m" if estimate_available else "N/A",
    )
    uncertainty_available = (
        estimate_available and latest_decision.get("uncertainty") is not None
    )
    decision_kpis[2].metric(
        "Uncertainty",
        f"{latest_decision['uncertainty']:.3f} m"
        if uncertainty_available
        else "N/A",
    )
    decision_kpis[3].metric(
        "Independent sources",
        latest_decision.get("independent_sources", 0)
        if latest_decision
        else 0,
    )
    perf1, perf2 = st.columns(2)
    safer_metrics = performance["safer"]
    baseline_metrics = performance["baseline"]
    with perf1:
        st.markdown("#### SAFER performance")
        maec, rmsec = st.columns(2)
        maec.metric(
            "MAE (m)",
            f"{safer_metrics['mae']:.3f}"
            if safer_metrics["mae"] is not None
            else "N/A",
        )
        rmsec.metric(
            "RMSE (m)",
            f"{safer_metrics['rmse']:.3f}"
            if safer_metrics["rmse"] is not None
            else "N/A",
        )
        st.caption(
            f"Valid estimates: {safer_metrics['count']} of {len(steps)} ticks"
        )
    with perf2:
        st.markdown("#### Arithmetic baseline")
        maec, rmsec = st.columns(2)
        maec.metric(
            "MAE (m)",
            f"{baseline_metrics['mae']:.3f}"
            if baseline_metrics["mae"] is not None
            else "N/A",
        )
        rmsec.metric(
            "RMSE (m)",
            f"{baseline_metrics['rmse']:.3f}"
            if baseline_metrics["rmse"] is not None
            else "N/A",
        )
        st.caption(
            f"Valid estimates: {baseline_metrics['count']} of {len(steps)} ticks"
        )
    st.plotly_chart(
        build_consensus_curve(steps, safer_err, base_err),
        width="stretch",
        key="consensus_fusion_error_chart",
    )
    if latest_decision and latest_decision["status"] == "INSUFFICIENT":
        st.warning("INSUFFICIENT — SAFER deliberately withheld an unsupported estimate.")

with tabs[5]:
    network_kpis = st.columns(4)
    network_kpis[0].metric("Delivery rate", f"{pdr:.1%}")
    network_kpis[1].metric("Packet loss", f"{max(0.0, 1.0-pdr):.1%}")
    network_kpis[2].metric("Partitions", partitions)
    network_kpis[3].metric(
        "Transmitted bytes",
        f"{int(mesh_metrics['total_bytes']):,}",
    )
    traffic_kpis = st.columns(4)
    traffic_kpis[0].metric("Messages sent", f"{network_counts['sent']:,}")
    traffic_kpis[1].metric("Delivered", f"{network_counts['delivered']:,}")
    traffic_kpis[2].metric("Dropped", f"{network_counts['dropped']:,}")
    traffic_kpis[3].metric("Jamming", "Enabled" if enable_jamming else "Disabled")

    network_df = pd.DataFrame(historical["network_events"])
    if not network_df.empty:
        st.markdown("#### Persisted network events · current run")
        st.dataframe(
            pd.DataFrame(
                _network_event_rows(historical["network_events"][:30])
            ),
            width="stretch",
            hide_index=True,
            height=420,
        )
    else:
        st.caption("No persisted network events are available.")
    if view_mode == "Technical View" and historical["network_events"]:
        with st.expander("Network event detail"):
            selected_index = st.selectbox(
                "Network event",
                range(len(historical["network_events"])),
                format_func=lambda index: (
                    f"{historical['network_events'][index].get('delivery_status', 'N/A')} · "
                    f"{_format_short_timestamp(historical['network_events'][index].get('timestamp'))}"
                ),
                key="network_event_detail_selector",
            )
            st.json(historical["network_events"][selected_index])

with tabs[6]:
    d1, d2, d3, d4 = st.columns(4)
    d1.metric("Decision status", decision_status)
    d2.metric(
        "Estimate",
        f"{latest_decision['estimate']:.3f} m" if estimate_available else "N/A",
    )
    d3.metric(
        "Uncertainty",
        f"{latest_decision['uncertainty']:.3f} m"
        if uncertainty_available
        else "N/A",
    )
    d4.metric(
        "Independent sources",
        latest_decision.get("independent_sources", 0)
        if latest_decision
        else 0,
    )
    if latest_decision:
        st.caption(f"Decision tick: {latest_decision.get('tick', 'N/A')}")
        st.markdown("**Decision explanation**")
        st.write(latest_decision["explanation"])
        decision_rows = _decision_evidence_rows(
            latest_decision,
            historical["evidence"],
            technical=view_mode == "Technical View",
        )
        accepted_decision_rows = [
            row for row in decision_rows if row["Status"] == "Accepted"
        ]
        excluded_decision_rows = [
            row for row in decision_rows if row["Status"] == "Excluded"
        ]
        c1, c2 = st.columns(2)
        with c1:
            st.markdown(f"#### Accepted evidence · {len(accepted_decision_rows)}")
            if accepted_decision_rows:
                st.dataframe(
                    pd.DataFrame(accepted_decision_rows),
                    width="stretch",
                    hide_index=True,
                )
            else:
                st.caption("No evidence contributed to this decision.")
        with c2:
            st.markdown(f"#### Excluded evidence · {len(excluded_decision_rows)}")
            if excluded_decision_rows:
                st.dataframe(
                    pd.DataFrame(excluded_decision_rows),
                    width="stretch",
                    hide_index=True,
                )
            else:
                st.caption("No evidence was excluded.")
        if view_mode == "Technical View":
            with st.expander("Full decision record"):
                st.json(latest_decision)

with tabs[7]:
    p1, p2, p3 = st.columns(3)
    p1.metric("MongoDB", persistence_status["status"].replace("_", " ").title())
    p2.metric("Database", persistence_status["database"])
    p3.metric("Historical Runs", len(historical["runs"]))
    st.caption(
        f"Live simulation run: {persistence_status['run_id'] or 'Not persisted'}"
    )
    st.markdown("#### Persisted run history")
    st.dataframe(
        pd.DataFrame(
            _historical_run_rows(
                historical["runs"],
                historical["run_decisions"],
                technical=view_mode == "Technical View",
            )
        ),
        width="stretch",
        hide_index=True,
    )
    history_counts = pd.DataFrame(
        [
            {
                "Collection": collection.replace("_", " ").title(),
                "Loaded records (max 1,000)": len(records),
            }
            for collection, records in historical["database_history"].items()
        ]
    )
    st.markdown("#### Stored data coverage")
    st.dataframe(history_counts, width="stretch", hide_index=True)
    if view_mode == "Technical View":
        st.caption(
            "Expanded records are database history, separate from the live "
            "simulation snapshot above."
        )
        available_collections = [
            (title, key)
            for title, key in (
                ("Historical observations", "observations"),
                ("Historical evidence", "evidence"),
                ("Historical validations", "validations"),
                ("Historical trust events", "trust_history"),
                ("Historical network events", "network_events"),
                ("Historical decisions", "decisions"),
                ("Historical experiments", "experiments"),
            )
            if historical["database_history"][key]
        ]
        if available_collections:
            selected_title = st.selectbox(
                "Technical collection",
                [title for title, _ in available_collections],
                key="historical_collection_selector",
            )
            selected_key = dict(available_collections)[selected_title]
            selected_records = historical["database_history"][selected_key]
            record_limit = st.slider(
                "Records to display",
                min_value=10,
                max_value=min(1000, max(10, len(selected_records))),
                value=min(100, max(10, len(selected_records))),
                step=10,
                key="historical_record_limit",
            )
            st.caption(
                f"{len(selected_records):,} recent records loaded; "
                "database history is separate from the live simulation."
            )
            st.dataframe(
                pd.json_normalize(selected_records[:record_limit]),
                width="stretch",
                hide_index=True,
            )
            if st.checkbox(
                "Show a raw MongoDB record",
                value=False,
                key="show_raw_mongodb_documents",
            ):
                detail_index = st.selectbox(
                    "MongoDB record",
                    range(len(selected_records)),
                    format_func=lambda index: _short_identifier(
                        _record_identifier(selected_records[index], index)
                    ),
                    key="database_record_detail_selector",
                )
                st.json(selected_records[detail_index])
        else:
            st.caption("No historical MongoDB records are available.")