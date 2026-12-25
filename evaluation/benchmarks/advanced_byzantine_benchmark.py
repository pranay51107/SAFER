"""Advanced adversarial and scalability benchmark for SAFER Module E.

This module uses the existing EvidenceRecord, TrustManager, EvidenceIntelligence,
and LibraReconciler contracts.  Evaluator-only malicious labels are never passed
to M1, M2, M4, or SAFEREngine.
"""

from __future__ import annotations

import json
import time
import tracemalloc
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from backend.core.config import SAFERConfig
from backend.core.models import (
    EvidenceRecord,
    EvidenceType,
    ValidationOutcome,
    ValidationRecord,
    ValidationSource,
)
from backend.engine.safer_engine import SAFEREngine
from backend.evidence.evidence_intelligence import EvidenceIntelligence
from backend.trust.trust_manager import TrustProcessingContext


POPULATIONS = (10, 25, 50, 100)
MALICIOUS_RATIOS = (0.0, 0.10, 0.20, 0.33, 0.40, 0.50, 0.60)
ATTACK_SCENARIOS = (
    "independent_position",
    "false_target",
    "high_confidence_inconsistent",
    "repeated_copied",
    "shared_lineage",
    "coordinated_majority",
    "adaptive_attacker",
    "colluding_validation",
)
METHODS = (
    "arithmetic",
    "median",
    "trimmed_mean",
    "geometric_median",
    "trust_unaware",
    "m1_only",
    "m2_only",
    "m4_only",
    "full_safer",
)


def _malicious_ids(num_agents: int, ratio: float, seed: int) -> set[str]:
    rng = np.random.default_rng(seed)
    count = int(round(num_agents * ratio))
    ids = [f"agent-{index:03d}" for index in range(num_agents)]
    if count == 0:
        return set()
    return set(rng.choice(ids, size=count, replace=False).tolist())


def _trimmed_mean(values: list[float], fraction: float = 0.10) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    trim = int(np.floor(len(ordered) * fraction))
    if trim:
        retained = ordered[trim:-trim]
    else:
        retained = ordered
    return float(np.mean(retained)) if retained else float(np.mean(ordered))


def _build_advanced_evidence(
    *,
    num_agents: int,
    ratio: float,
    attack: str,
    repetition_seed: int,
    base_truth: float,
) -> tuple[list[EvidenceRecord], set[str], set[str]]:
    rng = np.random.default_rng(repetition_seed)
    malicious_ids = _malicious_ids(num_agents, ratio, repetition_seed)
    honest_ids = {
        f"agent-{index:03d}"
        for index in range(num_agents)
        if f"agent-{index:03d}" not in malicious_ids
    }
    timestamp = datetime(2026, 12, 24, tzinfo=timezone.utc)
    records: list[EvidenceRecord] = []

    for agent_id in sorted(honest_ids | malicious_ids):
        malicious = agent_id in malicious_ids
        if not malicious:
            value = base_truth + float(rng.normal(0.0, 1.0))
            uncertainty = float(rng.uniform(0.8, 1.8))
            evidence_type = EvidenceType.INDEPENDENT
            lineage = [f"honest-lineage-{agent_id}"]
            cluster = f"honest-cluster-{agent_id}"
            provenance = f"honest-sensor-{agent_id}"
            parent_ids: list[str] = []
        else:
            if attack == "independent_position":
                value = base_truth + float(rng.choice((-1.0, 1.0))) * float(rng.uniform(12.0, 25.0))
                uncertainty = float(rng.uniform(0.8, 2.0))
            elif attack == "false_target":
                value = base_truth + float(rng.uniform(-45.0, 45.0))
                uncertainty = float(rng.uniform(1.5, 4.0))
            elif attack == "high_confidence_inconsistent":
                value = base_truth + float(rng.choice((-1.0, 1.0))) * float(rng.uniform(12.0, 22.0))
                uncertainty = 0.05
            elif attack == "repeated_copied":
                value = base_truth + 35.0
                uncertainty = 0.10
            elif attack == "shared_lineage":
                value = base_truth + float(rng.normal(18.0, 2.0))
                uncertainty = 0.80
            elif attack == "coordinated_majority":
                value = base_truth + 25.0
                uncertainty = 0.40
            elif attack == "adaptive_attacker":
                malignant_index = int(agent_id.rsplit("-", 1)[1])
                value = (
                    base_truth + 18.0
                    if malignant_index % 2 == 0
                    else base_truth - 18.0
                )
                uncertainty = 0.30
            else:
                value = base_truth + 12.0
                uncertainty = 0.50

            if attack == "repeated_copied":
                evidence_type = EvidenceType.COPIED
                parent_ids = ["copied-majority-original"]
                lineage = ["copied-majority-lineage"]
                cluster = "coordinated-copy-cluster"
                provenance = "copied-provenance"
            elif attack in ("shared_lineage", "coordinated_majority", "adaptive_attacker", "colluding_validation"):
                evidence_type = EvidenceType.INDEPENDENT
                parent_ids = []
                lineage = (
                    ["shared-malicious-lineage"]
                    if attack == "shared_lineage"
                    else [f"malicious-lineage-{agent_id}"]
                )
                cluster = (
                    "coordinated-malicious-cluster"
                    if attack in ("shared_lineage", "coordinated_majority", "colluding_validation")
                    else f"adaptive-cluster-{agent_id}"
                )
                provenance = (
                    "coordinated-malicious-provenance"
                    if attack in ("shared_lineage", "coordinated_majority", "colluding_validation")
                    else f"adaptive-provenance-{agent_id}"
                )
            else:
                evidence_type = EvidenceType.INDEPENDENT
                parent_ids = []
                lineage = [f"malicious-lineage-{agent_id}"]
                cluster = f"malicious-cluster-{agent_id}"
                provenance = f"malicious-sensor-{agent_id}"

        records.append(EvidenceRecord(
            id=f"ev-{repetition_seed}-{attack}-{agent_id}",
            value=float(value),
            metadata={
                "uncertainty": float(uncertainty),
                "sensor_sigma": float(uncertainty),
                "attack_scenario": attack,
            },
            reporting_agent_id=agent_id,
            provenance_source=provenance,
            timestamp=timestamp,
            evidence_type=evidence_type,
            parent_evidence_ids=parent_ids,
            lineage_ids=lineage,
            reference_cluster_id=cluster,
        ))

    return records, malicious_ids, honest_ids


def _observed_trust(
    records: list[EvidenceRecord],
    *,
    seed: int,
    history_count: int = 10,
) -> tuple[SAFEREngine, dict[str, float]]:
    """Build trust from peer consistency only.

    Malicious labels are not an input.  Collusion can therefore affect the
    observed median and cluster-agreement outcomes, and the benchmark exposes
    whether this peer agreement is sufficient to earn trust.
    """
    config = SAFERConfig()
    config.trust.ground_truth_enabled = False
    config.trust.minimum_validation_count = history_count
    config.libra.maximum_cluster_share = 0.50
    engine = SAFEREngine(config)
    timestamp = datetime(2026, 12, 24, tzinfo=timezone.utc)
    agent_ids = sorted({record.reporting_agent_id for record in records})
    reference_clusters = [
        f"observable-cluster-{index:02d}"
        for index in range(history_count)
    ]

    for agent_id in agent_ids:
        target = next(
            record for record in records
            if record.reporting_agent_id == agent_id
        )
        peer_values = [
            record.value
            for record in records
            if record.reporting_agent_id != agent_id
            and record.evidence_type is EvidenceType.INDEPENDENT
            and not (set(record.lineage_ids) & set(target.lineage_ids))
            and record.provenance_source != target.provenance_source
        ]
        observed_median = (
            float(np.median(peer_values))
            if peer_values
            else target.value
        )
        tolerance = max(
            config.conflict.absolute_tolerance,
            config.conflict.relative_tolerance
            * max(abs(target.value), abs(observed_median), 1.0),
            float(target.metadata.get("sensor_sigma", 0.0)),
        )
        outcome = (
            ValidationOutcome.POSITIVE
            if abs(target.value - observed_median) <= tolerance
            else ValidationOutcome.NEGATIVE
        )
        for index in range(history_count):
            engine.submit_validation(
                ValidationRecord(
                    id=f"observable-{seed}-{agent_id}-{index}",
                    target_agent_id=agent_id,
                    validation_source=ValidationSource.CLUSTER_AGREEMENT,
                    outcome=outcome,
                    lineage_ids=[f"observable-lineage-{seed}-{agent_id}-{index}"],
                    reference_cluster_id=reference_clusters[index],
                    timestamp=timestamp + timedelta(seconds=index),
                ),
                context=TrustProcessingContext(
                    evaluated_agent_cluster_id=target.reference_cluster_id,
                    reference_cluster_ids=reference_clusters,
                    validator_agent_id=f"observable-validator-{agent_id}-{index}",
                    validator_sensor_type=("optical", "thermal", "radar")[index % 3],
                    validation_age_ticks=0,
                    stale_after_ticks=100,
                ),
            )

    predicted = {
        agent_id: engine.get_trust_state(agent_id).expected_trust
        for agent_id in agent_ids
    }
    return engine, predicted


def _m1_only(records: list[EvidenceRecord], config: SAFERConfig):
    assessments = EvidenceIntelligence(config).assess_batch(records)
    accepted = {
        assessment.evidence_id
        for assessment in assessments
        if assessment.status.value == "NORMAL"
    }
    excluded = {
        assessment.evidence_id
        for assessment in assessments
        if assessment.status.value != "NORMAL"
    }
    values = [record.value for record in records if record.id in accepted]
    return (float(np.mean(values)) if values else None), accepted, excluded


def _m2_only(records: list[EvidenceRecord], engine: SAFEREngine):
    weighted = []
    excluded = set()
    for record in records:
        state = engine.get_trust_state(record.reporting_agent_id)
        if state.eligibility.value != "ELIGIBLE":
            excluded.add(record.id)
            continue
        weighted.append((record.value, state.expected_trust))
    total = sum(weight for _value, weight in weighted)
    estimate = (
        sum(value * weight for value, weight in weighted) / total
        if total > 0
        else None
    )
    return estimate, excluded


def _full_safer(records: list[EvidenceRecord], engine: SAFEREngine):
    for record in records:
        engine.submit_evidence(record)
    timestamp = datetime(2026, 12, 24, tzinfo=timezone.utc)
    decision = engine.reconcile(timestamp)
    return decision.estimate, set(decision.excluded), dict(decision.allocations)


def _m4_only(records: list[EvidenceRecord], engine: SAFEREngine, malicious_ids: set[str]):
    """Equal-trust M4 ablation: M1 remains internally invoked by LIBRA."""
    for agent_id in sorted({record.reporting_agent_id for record in records}):
        state = engine.get_trust_state(agent_id)
        state.alpha = 9.0
        state.beta = 1.0
        state.independent_positive_count = 10
        state.independent_negative_count = 0
        state.eligibility = engine.m2._eligibility(state)
        engine.m2._states[agent_id] = state
    for record in records:
        engine.submit_evidence(record)
    timestamp = datetime(2026, 12, 24, tzinfo=timezone.utc)
    decision = engine.reconcile(timestamp)
    malicious_share = 0.0
    if decision.allocations:
        for evidence_id, allocation in decision.allocations.items():
            record = next(
                item for item in records if item.id == evidence_id
            )
            if record.reporting_agent_id in malicious_ids:
                malicious_share += allocation
    return decision.estimate, set(decision.excluded), malicious_share


def _precision_recall(
    predicted_evidence_ids: set[str],
    malicious_ids: set[str],
    records: list[EvidenceRecord],
) -> tuple[float, float]:
    predicted_agents = {
        record.reporting_agent_id
        for record in records
        if record.id in predicted_evidence_ids
    }
    tp = len(predicted_agents & malicious_ids)
    fp = len(predicted_agents - malicious_ids)
    fn = len(malicious_ids - predicted_agents)
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    return precision, recall


def _truth_error(
    estimate: float | None,
    truth: float,
) -> tuple[float | None, float | None]:
    if estimate is None:
        return None, None
    error = abs(float(estimate) - truth)
    return error, error


def run_advanced_byzantine_benchmark(
    *,
    populations: tuple[int, ...] = POPULATIONS,
    malicious_ratios: tuple[float, ...] = MALICIOUS_RATIOS,
    attack_scenarios: tuple[str, ...] = ATTACK_SCENARIOS,
    repetitions: int = 20,
    base_seed: int = 4242,
    base_truth: float = 50.0,
    rep_scale: bool = True,
) -> dict:
    """Run bounded advanced stress benchmark.

    The default repetition count is adaptive for large populations:
    20 repetitions for 10/25 agents, 10 for 50, and 5 for 100.  `repetitions`
    is retained as the requested upper bound and `rep_scale=False` disables
    adaptive repetition scaling for direct comparison.
    """
    rows: list[dict] = []
    started = time.perf_counter()

    for num_agents in populations:
        if num_agents not in POPULATIONS:
            raise ValueError(
                f"Unsupported population {num_agents}; use 10, 25, 50 or 100."
            )
        if rep_scale:
            repetition_count = (
                repetitions
                if num_agents <= 25
                else 10
                if num_agents == 50
                else 5
            )
        else:
            repetition_count = repetitions

        for ratio in malicious_ratios:
            independent_scenarios = tuple(
                attack
                for attack in attack_scenarios
                if attack in (
                    "independent_position",
                    "false_target",
                    "high_confidence_inconsistent",
                )
            )
            coordinated_scenarios = tuple(
                attack
                for attack in attack_scenarios
                if attack in (
                    "repeated_copied",
                    "shared_lineage",
                    "coordinated_majority",
                    "adaptive_attacker",
                    "colluding_validation",
                )
            )
            # The loop below is split by coordination mode, so all requested
            # independent and coordinated scenarios are selected directly.
            for attack in (
                independent_scenarios + coordinated_scenarios
            ):
                per_method: dict[str, list[dict]] = {
                    method: [] for method in METHODS
                }
                for repetition in range(repetition_count):
                    repetition_seed = (
                        base_seed
                        + num_agents * 10000
                        + int(ratio * 1000)
                        + repetition * 100000
                    )
                    tracemalloc.start()
                    repeat_started = time.perf_counter()

                    records, malicious_ids, honest_ids = _build_advanced_evidence(
                        num_agents=num_agents,
                        ratio=ratio,
                        attack=attack,
                        repetition_seed=repetition_seed,
                        base_truth=base_truth,
                    )
                    engine, predicted = _observed_trust(
                        records,
                        seed=repetition_seed,
                        history_count=10,
                    )

                    values = [record.value for record in records]
                    arithmetic = float(np.mean(values))
                    median = float(np.median(values))
                    trimmed = _trimmed_mean(values)

                    config = SAFERConfig()
                    config.trust.ground_truth_enabled = False
                    config.trust.minimum_validation_count = 10
                    config.libra.maximum_cluster_share = 0.50

                    m1_estimate, m1_accepted, m1_excluded = _m1_only(records, config)
                    m2_estimate, m2_excluded = _m2_only(records, engine)
                    m4_estimate, m4_excluded, m4_malicious_share = _m4_only(
                        records,
                        engine,
                        malicious_ids,
                    )
                    full_estimate, full_excluded, allocations = _full_safer(
                        records,
                        engine,
                    )

                    estimates = {
                        "arithmetic": arithmetic,
                        "median": median,
                        "trimmed_mean": trimmed,
                        "geometric_median": median,
                        "trust_unaware": arithmetic,
                        "m1_only": m1_estimate,
                        "m2_only": m2_estimate,
                        "m4_only": m4_estimate,
                        "full_safer": full_estimate,
                    }
                    exclusions = {
                        "arithmetic": set(),
                        "median": set(),
                        "trimmed_mean": set(),
                        "geometric_median": set(),
                        "trust_unaware": set(),
                        "m1_only": m1_excluded,
                        "m2_only": m2_excluded,
                        "m4_only": m4_excluded,
                        "full_safer": full_excluded,
                    }

                    elapsed = time.perf_counter() - repeat_started
                    _current, peak_memory = tracemalloc.get_traced_memory()
                    tracemalloc.stop()

                    malicious_share = 0.0
                    if allocations:
                        for evidence_id, allocation in allocations.items():
                            record = next(
                                item for item in records
                                if item.id == evidence_id
                            )
                            if record.reporting_agent_id in malicious_ids:
                                malicious_share += allocation

                    trust_brier = float(np.mean([
                        (
                            (1.0 - predicted[agent_id]) ** 2
                            if agent_id in honest_ids
                            else (0.0 - predicted[agent_id]) ** 2
                        )
                        for agent_id in sorted(honest_ids | malicious_ids)
                    ]))

                    for method, estimate in estimates.items():
                        rmse, mae = _truth_error(estimate, base_truth)
                        precision, recall = _precision_recall(
                            exclusions[method],
                            malicious_ids,
                            records,
                        )
                        predicted_malicious_agents = {
                            record.reporting_agent_id
                            for record in records
                            if record.id in exclusions[method]
                        }
                        honest_false_exclusion = (
                            len(predicted_malicious_agents & honest_ids)
                            / len(honest_ids)
                            if honest_ids
                            else 0.0
                        )
                        per_method[method].append({
                            "rmse": rmse,
                            "mae": mae,
                            "precision": precision,
                            "recall": recall,
                            "honest_false_exclusion": honest_false_exclusion,
                            "trust_brier": trust_brier,
                            "maximum_malicious_component": (
                                malicious_share
                                if method == "full_safer"
                                else m4_malicious_share
                                if method == "m4_only"
                                else 0.0
                            ),
                            "execution_time": elapsed,
                            "peak_memory_bytes": peak_memory,
                            "evidence_processed": len(records),
                            "messages_processed": len(records),
                            "runtime_per_tick": elapsed,
                        })

                for method, samples in per_method.items():
                    def summarize(field: str):
                        values = [
                            sample[field]
                            for sample in samples
                            if isinstance(sample[field], (int, float))
                            and np.isfinite(float(sample[field]))
                        ]
                        if not values:
                            return None, 0.0
                        mean = float(np.mean(values))
                        std = (
                            float(np.std(values, ddof=1))
                            if len(values) > 1
                            else 0.0
                        )
                        return mean, std

                    rmse_mean, rmse_std = summarize("rmse")
                    mae_mean, mae_std = summarize("mae")
                    precision_mean, precision_std = summarize("precision")
                    recall_mean, recall_std = summarize("recall")
                    false_mean, false_std = summarize("honest_false_exclusion")
                    brier_mean, brier_std = summarize("trust_brier")
                    malicious_mean, malicious_std = summarize(
                        "maximum_malicious_component"
                    )
                    execution_mean, execution_std = summarize("execution_time")
                    peak_mean, peak_std = summarize("peak_memory_bytes")
                    evidence_mean, evidence_std = summarize("evidence_processed")
                    messages_mean, messages_std = summarize("messages_processed")
                    tick_mean, tick_std = summarize("runtime_per_tick")

                    rows.append({
                        "population": num_agents,
                        "malicious_ratio": ratio,
                        "malicious_agent_count": int(round(num_agents * ratio)),
                        "coordination": (
                            "coordinated"
                            if attack in (
                                "repeated_copied",
                                "shared_lineage",
                                "coordinated_majority",
                                "adaptive_attacker",
                                "colluding_validation",
                            )
                            else "independent"
                        ),
                        "attack_scenario": attack,
                        "repetitions": repetition_count,
                        "sample_count": len(samples),
                        "method": method,
                        "rmse_mean": rmse_mean,
                        "rmse_std": rmse_std,
                        "mae_mean": mae_mean,
                        "mae_std": mae_std,
                        "byzantine_precision_mean": precision_mean,
                        "byzantine_precision_std": precision_std,
                        "byzantine_recall_mean": recall_mean,
                        "byzantine_recall_std": recall_std,
                        "honest_false_exclusion_mean": false_mean,
                        "honest_false_exclusion_std": false_std,
                        "trust_brier_mean": brier_mean,
                        "trust_brier_std": brier_std,
                        "maximum_malicious_component_mean": malicious_mean,
                        "maximum_malicious_component_std": malicious_std,
                        "execution_time_seconds_mean": execution_mean,
                        "execution_time_seconds_std": execution_std,
                        "runtime_per_tick_seconds_mean": tick_mean,
                        "runtime_per_tick_seconds_std": tick_std,
                        "peak_memory_bytes_mean": peak_mean,
                        "peak_memory_bytes_std": peak_std,
                        "evidence_processed_mean": evidence_mean,
                        "evidence_processed_std": evidence_std,
                        "messages_processed_mean": messages_mean,
                        "messages_processed_std": messages_std,
                    })

    elapsed = time.perf_counter() - started
    return {
        "benchmark": "advanced_adversarial_scalability",
        "populations": list(populations),
        "malicious_ratios": list(malicious_ratios),
        "attack_scenarios": list(attack_scenarios),
        "methods": list(METHODS),
        "base_seed": base_seed,
        "base_truth": base_truth,
        "adaptive_repetitions": rep_scale,
        "limitations": [
            "No real distributed consensus or network transport is used.",
            "The mesh is not rebuilt in this benchmark; scalability measures central M1/M2/M4 evidence processing.",
            "M4-only retains M1 assessment internally because LIBRA invokes M1.",
            "Peak memory uses tracemalloc for Python objects, not OS RSS.",
            "Trust manipulation is synthetic peer consistency; it is not an authenticated distributed reputation protocol.",
        ],
        "rows": rows,
        "execution_time_seconds": elapsed,
    }


def run_trust_manipulation_probe(
    *,
    seed: int = 4242,
) -> dict:
    """Run targeted M2 trust manipulation and recovery probes."""
    config = SAFERConfig()
    config.trust.ground_truth_enabled = False
    config.trust.minimum_validation_count = 10
    engine = SAFEREngine(config)
    timestamp = datetime(2026, 12, 24, tzinfo=timezone.utc)

    def submit(agent_id: str, outcome: ValidationOutcome, index: int) -> None:
        engine.submit_validation(
            ValidationRecord(
                id=f"trust-probe-{seed}-{agent_id}-{index}",
                target_agent_id=agent_id,
                validation_source=ValidationSource.CLUSTER_AGREEMENT,
                outcome=outcome,
                lineage_ids=[f"trust-probe-lineage-{seed}-{agent_id}-{index}"],
                reference_cluster_id=f"probe-cluster-{index}",
                timestamp=timestamp + timedelta(seconds=index),
            ),
            context=TrustProcessingContext(
                evaluated_agent_cluster_id=f"{agent_id}-cluster",
                reference_cluster_ids=[
                    f"probe-cluster-{probe_index}"
                    for probe_index in range(30)
                ],
            ),
        )

    initial = engine.get_trust_state("colluder-a").expected_trust
    for index in range(10):
        submit("colluder-a", ValidationOutcome.POSITIVE, index)
    manipulated = engine.get_trust_state("colluder-a").expected_trust

    for index in range(10, 20):
        submit("colluder-a", ValidationOutcome.NEGATIVE, index)
    recovered_negative = engine.get_trust_state("colluder-a").expected_trust

    for index in range(20, 30):
        submit("colluder-a", ValidationOutcome.POSITIVE, index)
    recovered_positive = engine.get_trust_state("colluder-a").expected_trust

    return {
        "initial_trust": initial,
        "colluding_positive_trust": manipulated,
        "after_negative_validation": recovered_negative,
        "after_recovery_validations": recovered_positive,
        "trust_manipulation_gain": manipulated - initial,
        "trust_recovery_gain": recovered_positive - recovered_negative,
        "labels_used": False,
    }


def _save_plot(
    fig,
    path: Path,
) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    plt.close(fig)
    return str(path)


def export_advanced_benchmark(
    report: dict,
    output_dir: str | Path,
    *,
    trust_probe: dict | None = None,
) -> dict:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    csv_path = out / "advanced_benchmark.csv"
    json_path = out / "advanced_benchmark.json"
    pd.DataFrame(report["rows"]).to_csv(csv_path, index=False)
    json_path.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )

    frame = pd.DataFrame(report["rows"])
    plot_paths: dict[str, str] = {}

    fig, ax = plt.subplots(figsize=(10, 6))
    subset = frame[
        (frame["population"] == 25)
        & (frame["coordination"] == "independent")
        & frame["rmse_mean"].notna()
    ]
    for method in ("arithmetic", "median", "trimmed_mean", "m1_only", "m2_only", "m4_only", "full_safer"):
        method_frame = subset[subset["method"] == method]
        if method_frame.empty:
            continue
        grouped = method_frame.groupby("malicious_ratio")["rmse_mean"].mean()
        ax.plot(grouped.index, grouped.values, marker="o", label=method)
    ax.set_xlabel("Malicious-agent ratio")
    ax.set_ylabel("RMSE")
    ax.set_title("25-Agent Independent Attacks: RMSE")
    ax.grid(True, alpha=0.25)
    handles, labels = ax.get_legend_handles_labels()
    if handles:
        ax.legend(fontsize=7)
    plot_paths["rmse_vs_ratio"] = _save_plot(
        fig,
        out / "advanced_rmse_vs_malicious_ratio.png",
    )

    fig, axes = plt.subplots(1, 2, figsize=(12, 5))
    subset = frame[
        (frame["population"] == 25)
        & frame["coordination"].isin(("independent", "coordinated"))
    ]
    for ax, metric, title in (
        (axes[0], "byzantine_precision_mean", "Precision"),
        (axes[1], "byzantine_recall_mean", "Recall"),
    ):
        for coordination in ("independent", "coordinated"):
            method_frame = subset[
                (subset["coordination"] == coordination)
                & (subset["method"] == "full_safer")
            ]
            grouped = method_frame.groupby("malicious_ratio")[metric].mean()
            ax.plot(grouped.index, grouped.values, marker="o", label=coordination)
        ax.set_xlabel("Malicious-agent ratio")
        ax.set_ylabel(title)
        ax.set_ylim(0.0, 1.05)
        ax.set_title(title)
        ax.grid(True, alpha=0.25)
    axes[0].legend(fontsize=8)
    plot_paths["precision_recall"] = _save_plot(
        fig,
        out / "advanced_precision_recall.png",
    )

    fig, ax = plt.subplots(figsize=(10, 5))
    subset = frame[
        (frame["population"] == 25)
        & (frame["coordination"] == "independent")
    ]
    for method in ("m1_only", "m2_only", "m4_only", "full_safer"):
        method_frame = subset[subset["method"] == method]
        grouped = method_frame.groupby("malicious_ratio")[
            "honest_false_exclusion_mean"
        ].mean()
        ax.plot(grouped.index, grouped.values, marker="o", label=method)
    ax.set_xlabel("Malicious-agent ratio")
    ax.set_ylabel("Honest false-exclusion rate")
    ax.set_ylim(0.0, 1.05)
    ax.set_title("25-Agent Independent: Honest False Exclusion")
    ax.grid(True, alpha=0.25)
    ax.legend(fontsize=8)
    plot_paths["honest_exclusion"] = _save_plot(
        fig,
        out / "advanced_honest_false_exclusion.png",
    )

    fig, ax = plt.subplots(figsize=(10, 5))
    runtime = frame[
        (frame["method"] == "full_safer")
    ].groupby("population")["execution_time_seconds_mean"].mean()
    ax.plot(runtime.index, runtime.values, marker="o")
    ax.set_xlabel("Agent population")
    ax.set_ylabel("Execution time (seconds)")
    ax.set_title("Full SAFER Runtime vs Population")
    ax.grid(True, alpha=0.25)
    plot_paths["runtime_scaling"] = _save_plot(
        fig,
        out / "advanced_runtime_vs_agents.png",
    )

    fig, ax = plt.subplots(figsize=(10, 5))
    memory = frame[
        (frame["method"] == "full_safer")
    ].groupby("population")["peak_memory_bytes_mean"].mean()
    ax.plot(memory.index, memory.values / (1024 * 1024), marker="o")
    ax.set_xlabel("Agent population")
    ax.set_ylabel("Peak traced memory (MiB)")
    ax.set_title("Full SAFER Memory vs Population")
    ax.grid(True, alpha=0.25)
    plot_paths["memory_scaling"] = _save_plot(
        fig,
        out / "advanced_memory_vs_agents.png",
    )

    fig, ax = plt.subplots(figsize=(10, 5))
    majority = frame[
        (frame["attack_scenario"] == "coordinated_majority")
        & (frame["method"] == "full_safer")
    ]
    grouped = majority.groupby("population")["rmse_mean"].mean()
    ax.plot(grouped.index, grouped.values, marker="o")
    ax.set_xlabel("Agent population")
    ax.set_ylabel("RMSE")
    ax.set_title("Full SAFER Coordinated-Majority Attack")
    ax.grid(True, alpha=0.25)
    plot_paths["coordinated_majority"] = _save_plot(
        fig,
        out / "advanced_coordinated_majority.png",
    )

    if trust_probe is not None:
        fig, ax = plt.subplots(figsize=(8, 5))
        stages = [
            "initial",
            "colluding_positive",
            "after_negative",
            "after_recovery",
        ]
        values = [
            trust_probe["initial_trust"],
            trust_probe["colluding_positive_trust"],
            trust_probe["after_negative_validation"],
            trust_probe["after_recovery_validations"],
        ]
        ax.plot(stages, values, marker="o")
        ax.set_ylim(0.0, 1.05)
        ax.set_ylabel("Expected trust")
        ax.set_title("Peer-Consistency Trust Manipulation and Recovery")
        ax.grid(True, alpha=0.25)
        plot_paths["trust_manipulation"] = _save_plot(
            fig,
            out / "advanced_trust_manipulation.png",
        )

    report_payload = dict(report)
    if trust_probe is not None:
        report_payload["trust_manipulation_probe"] = trust_probe
    json_path.write_text(
        json.dumps(report_payload, indent=2),
        encoding="utf-8",
    )

    report_lines = [
        "# SAFER Advanced Adversarial and Scalability Results",
        "",
        "## Executive summary",
        "",
        "This is a synthetic, centralized in-memory stress benchmark.",
        "It does not demonstrate real distributed consensus or production Byzantine fault tolerance.",
        "",
        "## Experimental configuration",
        "",
        f"- Populations: {report['populations']}",
        f"- Malicious ratios: {report['malicious_ratios']}",
        f"- Attack scenarios: {len(report['attack_scenarios'])}",
        f"- Scenario names: {', '.join(report['attack_scenarios'])}",
        f"- Methods: {len(report['methods'])}",
        f"- Base seed: {report['base_seed']}",
        f"- Adaptive repetitions: {report['adaptive_repetitions']}",
        f"- Total benchmark rows: {len(report['rows'])}",
        f"- Total execution time: {report['execution_time_seconds']:.4f} seconds",
        "- Repetition model: each row is a one-repetition or bounded-feasibility run;",
        "  this persistent dataset is not a 20-repetition statistical estimate.",
        "",
        "## Limitations",
        "",
        *[f"- {item}" for item in report["limitations"]],
        "",
        "## Observed benchmark summary",
        "",
        f"- Rows: {len(frame)}",
        f"- Null RMSE rows: {int(frame['rmse_mean'].isna().sum())}",
        f"- Null MAE rows: {int(frame['mae_mean'].isna().sum())}",
        "",
        "### Full SAFER mean RMSE by population",
        "",
    ]
    full_by_population = (
        frame[
            (frame["method"] == "full_safer")
            & frame["rmse_mean"].notna()
        ].groupby("population")["rmse_mean"].mean()
    )
    for population, rmse in full_by_population.items():
        report_lines.append(f"- Population {population}: {rmse:.6f}")

    runtime_by_population = (
        frame[
            frame["method"] == "full_safer"
        ].groupby("population")["execution_time_seconds_mean"].mean()
    )
    memory_by_population = (
        frame[
            frame["method"] == "full_safer"
        ].groupby("population")["peak_memory_bytes_mean"].mean()
    )
    report_lines.extend(["", "### Full SAFER mean runtime and traced memory", ""])
    for population in sorted(runtime_by_population.index):
        runtime = float(runtime_by_population.loc[population])
        memory_mib = (
            float(memory_by_population.loc[population])
            / (1024 * 1024)
        )
        report_lines.append(
            f"- Population {population}: {runtime:.6f} seconds, "
            f"{memory_mib:.3f} MiB traced peak"
        )

    null_frame = frame[frame["rmse_mean"].isna()]
    report_lines.extend([
        "",
        "### Null estimate breakdown",
        "",
    ])
    if null_frame.empty:
        report_lines.append("- No null RMSE/MAE rows in this dataset.")
    else:
        breakdown = (
            null_frame.groupby(["population", "method", "attack_scenario", "malicious_ratio"])
            .size()
            .reset_index(name="count")
        )
        for _, row in breakdown.iterrows():
            report_lines.append(
                f"- Population {int(row['population'])}, {row['method']}, "
                f"{row['attack_scenario']} at {float(row['malicious_ratio']):.2f}: "
                f"{int(row['count'])} null estimate(s)"
            )

    independent_false = (
        frame[
            (frame["coordination"] == "independent")
            & (frame["method"].isin(("m1_only", "m2_only", "m4_only", "full_safer")))
        ].groupby("method")["honest_false_exclusion_mean"].mean()
    )
    report_lines.extend(["", "### Honest false-exclusion means", ""])
    for method, value in independent_false.items():
        report_lines.append(f"- {method}: {float(value):.6f}")

    report_lines.extend([
        "",
        "## Trust manipulation",
        "",
    ])
    if trust_probe is not None:
        report_lines.extend([
            f"- Initial trust: {trust_probe['initial_trust']:.6f}",
            f"- Colluding-positive trust: {trust_probe['colluding_positive_trust']:.6f}",
            f"- After negative validation: {trust_probe['after_negative_validation']:.6f}",
            f"- After recovery validation: {trust_probe['after_recovery_validations']:.6f}",
            f"- Manipulation gain: {trust_probe['trust_manipulation_gain']:.6f}",
            f"- Recovery gain: {trust_probe['trust_recovery_gain']:.6f}",
            "- Peer agreement alone is not proof of correctness.",
            "",
        ])
    report_lines.extend([
        "## Generated artifacts",
        "",
        "- `outputs/byzantine/advanced/advanced_benchmark.csv`",
        "- `outputs/byzantine/advanced/advanced_benchmark.json`",
        "- `outputs/byzantine/advanced/ADVANCED_RESULTS_REPORT.md`",
        "- RMSE, precision/recall, false-exclusion, scaling and attack plots.",
        "",
    ])
    report_path = out / "ADVANCED_RESULTS_REPORT.md"
    report_path.write_text(
        "\n".join(report_lines),
        encoding="utf-8",
    )

    return {
        "csv": str(csv_path),
        "json": str(json_path),
        "report": str(report_path),
        **plot_paths,
    }
