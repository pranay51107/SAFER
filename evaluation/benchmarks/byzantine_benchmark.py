"""Controlled Byzantine resilience benchmark for Module E.

Ground-truth malicious labels are used only by this evaluation layer.  They
are never supplied to agents, M1, M2, or M4 as agent-decision input.
"""

from __future__ import annotations

import json
import statistics
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Mapping

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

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


MALICIOUS_RATIOS = (0.0, 0.10, 0.20, 0.33, 0.40)
ATTACK_SCENARIOS = (
    "position_manipulation",
    "false_target",
    "high_confidence_inconsistent",
    "repeated_copied",
    "shared_lineage",
)
METHODS = (
    "arithmetic",
    "median",
    "trimmed_mean",
    "trust_unaware",
    "m1_only",
    "m2_only",
    "m4_only",
    "full_safer",
)


def _malicious_ids(num_agents: int, ratio: float, seed: int) -> set[str]:
    rng = np.random.default_rng(seed)
    count = int(round(num_agents * ratio))
    selected = set(rng.choice(
        [f"agent_{index:02d}" for index in range(num_agents)],
        size=count,
        replace=False,
    ).tolist())
    return selected


def _trimmed_mean(values: list[float], trim_fraction: float = 0.10) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    trim = int(np.floor(len(ordered) * trim_fraction))
    retained = ordered[trim:] if trim else ordered
    retained = retained[:len(retained) - trim] if trim else retained
    return float(np.mean(retained)) if retained else float(np.mean(ordered))


def _build_evidence(
    *,
    num_agents: int,
    ratio: float,
    attack: str,
    repetition_seed: int,
    base_truth: float,
) -> tuple[list[EvidenceRecord], set[str], set[str]]:
    rng = np.random.default_rng(repetition_seed)
    honest_ids = {f"agent_{index:02d}" for index in range(num_agents)}
    malicious_ids = _malicious_ids(num_agents, ratio, repetition_seed)
    honest_ids -= malicious_ids
    records: list[EvidenceRecord] = []
    timestamp = datetime(2026, 12, 24, tzinfo=timezone.utc)

    coordinated = attack in ("repeated_copied", "shared_lineage")
    for agent_id in sorted(honest_ids | malicious_ids):
        is_malicious = agent_id in malicious_ids
        if not is_malicious:
            value = base_truth + float(rng.normal(0.0, 1.0))
            uncertainty = float(rng.uniform(0.8, 1.8))
            evidence_type = EvidenceType.INDEPENDENT
            parent_ids: list[str] = []
            lineage_ids: list[str] = [f"honest-lineage-{agent_id}"]
            cluster = f"honest-cluster-{agent_id}"
            provenance = f"honest-sensor-{agent_id}"
        else:
            if attack == "position_manipulation":
                value = base_truth + float(rng.choice((-1.0, 1.0))) * float(rng.uniform(15.0, 25.0))
                uncertainty = float(rng.uniform(1.0, 2.0))
            elif attack == "false_target":
                value = float(rng.uniform(-40.0, 40.0)) + base_truth
                uncertainty = float(rng.uniform(2.0, 4.0))
            elif attack == "high_confidence_inconsistent":
                value = base_truth + float(rng.choice((-1.0, 1.0))) * float(rng.uniform(12.0, 18.0))
                uncertainty = 0.05
            elif attack == "repeated_copied":
                value = base_truth + 30.0
                uncertainty = 0.10
            else:
                value = base_truth + 20.0
                uncertainty = 1.0

            if coordinated:
                evidence_type = (
                    EvidenceType.COPIED
                    if attack == "repeated_copied"
                    else EvidenceType.INDEPENDENT
                )
                parent_ids = (
                    ["copied-original"]
                    if attack == "repeated_copied"
                    else []
                )
                lineage_ids = (
                    ["shared-copy-lineage"]
                    if attack in ("repeated_copied", "shared_lineage")
                    else [f"malicious-lineage-{agent_id}"]
                )
                cluster = "coordinated-malicious-cluster"
                provenance = "coordinated-malicious-provenance"
            else:
                evidence_type = EvidenceType.INDEPENDENT
                parent_ids = []
                lineage_ids = [f"malicious-lineage-{agent_id}"]
                cluster = f"malicious-cluster-{agent_id}"
                provenance = f"malicious-sensor-{agent_id}"

        records.append(EvidenceRecord(
            id=f"ev-{repetition_seed}-{attack}-{agent_id}",
            value=float(value),
            metadata={
                "uncertainty": uncertainty,
                "sensor_sigma": uncertainty,
                "attack_scenario": attack,
            },
            reporting_agent_id=agent_id,
            provenance_source=provenance,
            timestamp=timestamp,
            evidence_type=evidence_type,
            parent_evidence_ids=parent_ids,
            lineage_ids=lineage_ids,
            reference_cluster_id=cluster,
        ))

    return records, malicious_ids, honest_ids


def _build_trust_states(
    records: list[EvidenceRecord],
    *,
    seed: int,
    history_count: int = 10,
) -> tuple[SAFEREngine, dict[str, float]]:
    """Create trust histories from observable consistency, not evaluator labels.

    Each agent is compared with independent peer observations using the median
    and a sensor-uncertainty-scaled tolerance.  Copied evidence and shared
    lineage are rejected from the validation reference set.
    """
    config = SAFERConfig()
    config.trust.ground_truth_enabled = False
    config.trust.minimum_validation_count = history_count
    config.libra.maximum_cluster_share = 0.50
    engine = SAFEREngine(config)
    timestamp = datetime(2026, 12, 24, tzinfo=timezone.utc)
    agent_ids = sorted({record.reporting_agent_id for record in records})
    reference_clusters = sorted({
        f"observable-cluster-{index:02d}"
        for index in range(history_count)
    })

    for agent_id in agent_ids:
        target_record = next(
            record for record in records
            if record.reporting_agent_id == agent_id
        )
        peer_values = [
            record.value
            for record in records
            if record.reporting_agent_id != agent_id
            and record.evidence_type is EvidenceType.INDEPENDENT
            and not (
                set(record.lineage_ids)
                & set(target_record.lineage_ids)
            )
            and record.provenance_source != target_record.provenance_source
        ]
        observed_median = (
            float(np.median(peer_values))
            if peer_values
            else target_record.value
        )
        scale = max(abs(target_record.value), abs(observed_median), 1.0)
        tolerance = max(
            config.conflict.absolute_tolerance,
            config.conflict.relative_tolerance * scale,
            float(target_record.metadata.get("sensor_sigma", 0.0)),
        )
        positive = abs(target_record.value - observed_median) <= tolerance
        outcome = (
            ValidationOutcome.POSITIVE
            if positive
            else ValidationOutcome.NEGATIVE
        )

        for index in range(history_count):
            reference_cluster = (
                f"observable-cluster-{index:02d}"
            )
            engine.submit_validation(
                ValidationRecord(
                    id=f"val-{seed}-{agent_id}-{index}",
                    target_agent_id=agent_id,
                    validation_source=ValidationSource.CLUSTER_AGREEMENT,
                    outcome=outcome,
                    lineage_ids=[f"observable-lineage-{seed}-{agent_id}-{index}"],
                    reference_cluster_id=reference_cluster,
                    timestamp=timestamp + timedelta(seconds=index),
                ),
                context=TrustProcessingContext(
                    evaluated_agent_cluster_id=target_record.reference_cluster_id,
                    reference_cluster_ids=reference_clusters,
                    validator_agent_id=f"observable-validator-{agent_id}-{index}",
                    validator_sensor_type=("optical", "thermal", "radar")[index % 3],
                    validation_age_ticks=0,
                    stale_after_ticks=100,
                ),
            )

    predicted_honesty = {
        agent_id: (
            engine.get_trust_state(agent_id).expected_trust
        )
        for agent_id in agent_ids
    }
    return engine, predicted_honesty


def _m1_only(records: list[EvidenceRecord], config: SAFERConfig) -> tuple[float | None, set[str], set[str]]:
    assessor = EvidenceIntelligence(config)
    assessments = assessor.assess_batch(records)
    accepted_ids = {
        assessment.evidence_id
        for assessment in assessments
        if assessment.status.value == "NORMAL"
    }
    excluded_ids = {
        assessment.evidence_id
        for assessment in assessments
        if assessment.status.value != "NORMAL"
    }
    values = [
        record.value
        for record in records
        if record.id in accepted_ids
    ]
    estimate = float(np.mean(values)) if values else None
    return estimate, accepted_ids, excluded_ids


def _m2_only(
    records: list[EvidenceRecord],
    engine: SAFEREngine,
) -> tuple[float | None, set[str]]:
    weighted_values: list[tuple[float, float]] = []
    excluded_ids: set[str] = set()
    for record in records:
        state = engine.get_trust_state(record.reporting_agent_id)
        trust = state.expected_trust
        if state.eligibility.value != "ELIGIBLE":
            excluded_ids.add(record.id)
            continue
        weighted_values.append((record.value, trust))

    total = sum(weight for _value, weight in weighted_values)
    if total <= 0:
        return None, excluded_ids
    estimate = sum(value * weight for value, weight in weighted_values) / total
    return float(estimate), excluded_ids


def _m4_only(
    records: list[EvidenceRecord],
    *,
    malicious_ids: set[str],
    config: SAFERConfig,
    seed: int,
) -> tuple[float | None, set[str], float]:
    """Equal-trust M4 ablation.

    Limitation: LibraReconciler internally invokes M1 by design, so this is
    not a mathematically isolated M4 implementation.  It removes trust
    differentiation while retaining M1's existing evidence assessment.
    """
    engine, _predicted = _build_trust_states(
        records,
        seed=seed,
        history_count=10,
    )
    timestamp = datetime(2026, 12, 24, tzinfo=timezone.utc)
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
    decision = engine.reconcile(timestamp)
    excluded = set(decision.excluded)
    malicious_component = 0.0
    if decision.allocations:
        malicious_component = sum(
            allocation
            for evidence_id, allocation in decision.allocations.items()
            if next(
                (record.reporting_agent_id in malicious_ids
                 for record in records if record.id == evidence_id),
                False,
            )
        )
    return decision.estimate, excluded, float(malicious_component)


def _full_safer(
    records: list[EvidenceRecord],
    *,
    engine: SAFEREngine,
) -> tuple[float | None, set[str], dict[str, float], float]:
    for record in records:
        engine.submit_evidence(record)
    timestamp = datetime(2026, 12, 24, tzinfo=timezone.utc)
    decision = engine.reconcile(timestamp)
    return (
        decision.estimate,
        set(decision.excluded),
        dict(decision.allocations),
        decision.n_independent_clusters,
    )


def _precision_recall(
    predicted_malicious_evidence_ids: set[str],
    malicious_ids: set[str],
    records: list[EvidenceRecord],
) -> tuple[float, float]:
    predicted_agents = {
        record.reporting_agent_id
        for record in records
        if record.id in predicted_malicious_evidence_ids
    }
    tp = len(predicted_agents & malicious_ids)
    fp = len(predicted_agents - malicious_ids)
    fn = len(malicious_ids - predicted_agents)
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    return precision, recall


def _truth_error(
    estimate: float | None,
    base_truth: float,
) -> tuple[float | None, float | None]:
    if estimate is None:
        return None, None
    error = abs(float(estimate) - base_truth)
    return error, error


def run_byzantine_benchmark(
    *,
    num_agents: int = 10,
    repetitions: int = 10,
    base_seed: int = 42,
    base_truth: float = 50.0,
) -> dict:
    """Run deterministic independent and coordinated Byzantine benchmark sweeps."""
    if num_agents < 5:
        raise ValueError("num_agents must be at least 5.")
    if repetitions < 1:
        raise ValueError("repetitions must be at least 1.")

    rows: list[dict] = []
    started = time.perf_counter()
    for coordinated in (False, True):
        mode = "coordinated" if coordinated else "independent"
        scenarios = ATTACK_SCENARIOS if coordinated else tuple(
            attack for attack in ATTACK_SCENARIOS
            if attack not in ("repeated_copied", "shared_lineage")
        )
        if coordinated:
            scenarios = ("repeated_copied", "shared_lineage")

        for ratio in MALICIOUS_RATIOS:
            for attack in scenarios:
                per_method: dict[str, list[dict]] = {
                    method: [] for method in METHODS
                }
                for repetition in range(repetitions):
                    repetition_seed = base_seed + repetition * 1000 + int(ratio * 100)
                    records, malicious_ids, honest_ids = _build_evidence(
                        num_agents=num_agents,
                        ratio=ratio,
                        attack=attack,
                        repetition_seed=repetition_seed,
                        base_truth=base_truth,
                    )
                    engine, predicted_honesty = _build_trust_states(
                        records,
                        seed=repetition_seed,
                    )

                    values = [record.value for record in records]
                    start = time.perf_counter()
                    arithmetic = float(np.mean(values))
                    arithmetic_time = time.perf_counter() - start
                    start = time.perf_counter()
                    median = float(np.median(values))
                    median_time = time.perf_counter() - start
                    start = time.perf_counter()
                    trimmed = _trimmed_mean(values)
                    trimmed_time = time.perf_counter() - start

                    config = SAFERConfig()
                    config.trust.ground_truth_enabled = True
                    config.trust.minimum_validation_count = 10
                    config.libra.maximum_cluster_share = 0.50

                    start = time.perf_counter()
                    m1_estimate, m1_accepted, m1_excluded = _m1_only(records, config)
                    m1_time = time.perf_counter() - start
                    start = time.perf_counter()
                    m2_estimate, m2_excluded = _m2_only(records, engine)
                    m2_time = time.perf_counter() - start
                    start = time.perf_counter()
                    m4_estimate, m4_excluded, m4_malicious_share = _m4_only(
                        records,
                        malicious_ids=malicious_ids,
                        config=config,
                        seed=repetition_seed,
                    )
                    m4_time = time.perf_counter() - start
                    start = time.perf_counter()
                    full_estimate, full_excluded, allocations, _clusters = _full_safer(
                        records,
                        engine=engine,
                    )
                    full_time = time.perf_counter() - start

                    start = time.perf_counter()
                    trust_unaware_estimate = arithmetic
                    trust_unaware_time = time.perf_counter() - start

                    estimates = {
                        "arithmetic": arithmetic,
                        "median": median,
                        "trimmed_mean": trimmed,
                        "trust_unaware": trust_unaware_estimate,
                        "m1_only": m1_estimate,
                        "m2_only": m2_estimate,
                        "m4_only": m4_estimate,
                        "full_safer": full_estimate,
                    }
                    method_times = {
                        "arithmetic": arithmetic_time,
                        "median": median_time,
                        "trimmed_mean": trimmed_time,
                        "trust_unaware": trust_unaware_time,
                        "m1_only": m1_time,
                        "m2_only": m2_time,
                        "m4_only": m4_time,
                        "full_safer": full_time,
                    }

                    exclusions = {
                        "arithmetic": set(),
                        "median": set(),
                        "trimmed_mean": set(),
                        "trust_unaware": set(),
                        "m1_only": m1_excluded,
                        "m2_only": m2_excluded,
                        "m4_only": m4_excluded,
                        "full_safer": full_excluded,
                    }

                    malicious_component = 0.0
                    for evidence_id, allocation in allocations.items():
                        record = next(
                            item for item in records
                            if item.id == evidence_id
                        )
                        if record.reporting_agent_id in malicious_ids:
                            malicious_component += allocation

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
                        brier = float(np.mean([
                            (1.0 - predicted_honesty[agent_id]) ** 2
                            if agent_id in honest_ids
                            else (0.0 - predicted_honesty[agent_id]) ** 2
                            for agent_id in sorted(honest_ids | malicious_ids)
                        ]))
                        per_method[method].append({
                            "rmse": rmse,
                            "mae": mae,
                            "precision": precision,
                            "recall": recall,
                            "honest_false_exclusion": honest_false_exclusion,
                            "brier": brier,
                            "maximum_malicious_component": (
                                malicious_component if method == "full_safer"
                                else m4_malicious_share if method == "m4_only"
                                else 0.0
                            ),
                            "execution_time": method_times[method],
                        })

                for method, samples in per_method.items():
                    def summarized(field: str) -> tuple[float | None, float]:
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

                    rmse_mean, rmse_std = summarized("rmse")
                    mae_mean, mae_std = summarized("mae")
                    precision_mean, precision_std = summarized("precision")
                    recall_mean, recall_std = summarized("recall")
                    false_mean, false_std = summarized("honest_false_exclusion")
                    brier_mean, brier_std = summarized("brier")
                    malicious_mean, malicious_std = summarized("maximum_malicious_component")
                    execution_mean, execution_std = summarized("execution_time")
                    rows.append({
                        "coordination": mode,
                        "attack_scenario": attack,
                        "malicious_ratio": ratio,
                        "malicious_agent_count": int(round(num_agents * ratio)),
                        "num_agents": num_agents,
                        "repetitions": repetitions,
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
                    })
    elapsed = time.perf_counter() - started

    report = {
        "benchmark": "controlled_byzantine_resilience",
        "num_agents": num_agents,
        "repetitions": repetitions,
        "base_seed": base_seed,
        "base_truth": base_truth,
        "malicious_ratios": list(MALICIOUS_RATIOS),
        "attack_scenarios": list(ATTACK_SCENARIOS),
        "methods": list(METHODS),
        "limitations": [
            "Sensor-fusion baselines use scalar evidence compatible with Module B.",
            "M4-only retains M1 assessment internally because LibraReconciler invokes M1.",
            "No real distributed consensus or network transport is used.",
            "Ground-truth malicious labels are used only by the evaluator.",
        ],
        "rows": rows,
        "execution_time_seconds": elapsed,
    }
    return report


def export_byzantine_benchmark(
    report: dict,
    output_dir: str | Path,
    *,
    generate_plots: bool = True,
) -> dict[str, str]:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    csv_path = out / "byzantine_benchmark.csv"
    json_path = out / "byzantine_benchmark.json"

    import pandas as pd
    pd.DataFrame(report["rows"]).to_csv(csv_path, index=False)
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    plot_paths: dict[str, str] = {}
    if generate_plots:
        rows = report["rows"]
        plot_paths["rmse"] = _plot_rmse(rows, out / "byzantine_rmse_vs_ratio.png")
        plot_paths["precision_recall"] = _plot_precision_recall(
            rows,
            out / "byzantine_precision_recall.png",
        )
        plot_paths["honest_exclusion"] = _plot_honest_exclusion(
            rows,
            out / "byzantine_honest_false_exclusion.png",
        )
        plot_paths["ablation"] = _plot_ablation(
            rows,
            out / "byzantine_ablation_comparison.png",
        )

    return {
        "csv": str(csv_path),
        "json": str(json_path),
        **plot_paths,
    }


def _plot_rmse(rows: list[dict], path: Path) -> str:
    fig, ax = plt.subplots(figsize=(9, 5))
    for method in METHODS:
        selected = [
            row for row in rows
            if row["method"] == method
            and row["coordination"] == "independent"
        ]
        if not selected:
            continue
        ratios = sorted(set(row["malicious_ratio"] for row in selected))
        means = []
        stds = []
        plotted_ratios = []
        for ratio in ratios:
            matches = [row for row in selected if row["malicious_ratio"] == ratio]
            values = [
                row["rmse_mean"]
                for row in matches
                if isinstance(row["rmse_mean"], (int, float))
                and np.isfinite(float(row["rmse_mean"]))
            ]
            if not values:
                continue
            plotted_ratios.append(ratio)
            means.append(float(np.mean(values)))
            stds.append(float(np.mean([
                row["rmse_std"]
                for row in matches
                if isinstance(row["rmse_std"], (int, float))
            ])))
        ax.errorbar(plotted_ratios, means, yerr=stds, marker="o", label=method)
    ax.set_xlabel("Malicious agent ratio")
    ax.set_ylabel("RMSE")
    ax.set_title("Independent Byzantine RMSE vs Malicious Ratio")
    ax.grid(True, alpha=0.25)
    ax.legend(fontsize=7)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    plt.close(fig)
    return str(path)


def _plot_precision_recall(rows: list[dict], path: Path) -> str:
    fig, axes = plt.subplots(1, 2, figsize=(12, 5))
    for ax, field, title in (
        (axes[0], "byzantine_precision_mean", "Precision"),
        (axes[1], "byzantine_recall_mean", "Recall"),
    ):
        for method in METHODS:
            selected = [
                row for row in rows
                if row["method"] == method
                and row["coordination"] == "independent"
            ]
            if not selected:
                continue
            ratios = sorted(set(row["malicious_ratio"] for row in selected))
            means = []
            for ratio in ratios:
                matches = [row for row in selected if row["malicious_ratio"] == ratio]
                means.append(float(np.mean([row[field] for row in matches])))
            ax.plot(ratios, means, marker="o", label=method)
        ax.set_xlabel("Malicious agent ratio")
        ax.set_ylabel(title)
        ax.set_ylim(0.0, 1.05)
        ax.set_title(title)
        ax.grid(True, alpha=0.25)
    axes[0].legend(fontsize=7)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=160)
    plt.close(fig)
    return str(path)


def _plot_honest_exclusion(rows: list[dict], path: Path) -> str:
    fig, ax = plt.subplots(figsize=(9, 5))
    for method in METHODS:
        selected = [
            row for row in rows
            if row["method"] == method
            and row["coordination"] == "independent"
        ]
        if not selected:
            continue
        ratios = sorted(set(row["malicious_ratio"] for row in selected))
        means = []
        for ratio in ratios:
            matches = [row for row in selected if row["malicious_ratio"] == ratio]
            means.append(float(np.mean([row["honest_false_exclusion_mean"] for row in matches])))
        ax.plot(ratios, means, marker="o", label=method)
    ax.set_xlabel("Malicious agent ratio")
    ax.set_ylabel("Honest-agent false exclusion rate")
    ax.set_ylim(0.0, 1.05)
    ax.set_title("Honest False Exclusion")
    ax.grid(True, alpha=0.25)
    ax.legend(fontsize=7)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=160)
    plt.close(fig)
    return str(path)


def _plot_ablation(rows: list[dict], path: Path) -> str:
    fig, ax = plt.subplots(figsize=(10, 5))
    selected = [
        row for row in rows
        if row["coordination"] == "independent"
    ]
    methods = [
        "trust_unaware",
        "m1_only",
        "m2_only",
        "m4_only",
        "full_safer",
    ]
    means = []
    stds = []
    for method in methods:
        matches = [
            row for row in selected
            if row["method"] == method
        ]
        rmse_values = [
            row["rmse_mean"]
            for row in matches
            if isinstance(row["rmse_mean"], (int, float))
            and np.isfinite(float(row["rmse_mean"]))
        ]
        means.append(float(np.mean(rmse_values)) if rmse_values else 0.0)
        std_values = [
            row["rmse_std"]
            for row in matches
            if isinstance(row["rmse_std"], (int, float))
        ]
        stds.append(float(np.mean(std_values)) if std_values else 0.0)
    x = np.arange(len(methods))
    ax.bar(x, means, yerr=stds, capsize=4)
    ax.set_xticks(x, methods, rotation=20, ha="right")
    ax.set_ylabel("Mean RMSE")
    ax.set_title("Independent-Attack Ablation Comparison")
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=160)
    plt.close(fig)
    return str(path)
