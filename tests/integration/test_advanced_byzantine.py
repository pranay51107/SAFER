from __future__ import annotations

from pathlib import Path

import pandas as pd

from backend.core.models import ValidationOutcome
from evaluation.benchmarks.advanced_byzantine_benchmark import (
    MALICIOUS_RATIOS,
    POPULATIONS,
    export_advanced_benchmark,
    run_advanced_byzantine_benchmark,
    run_trust_manipulation_probe,
)


def test_advanced_benchmark_requested_populations_and_ratios():
    report = run_advanced_byzantine_benchmark(
        populations=(10,),
        repetitions=1,
        base_seed=4242,
        rep_scale=False,
    )

    assert report["populations"] == [10]
    assert report["malicious_ratios"] == list(MALICIOUS_RATIOS)
    assert report["rows"]
    assert all(row["population"] == 10 for row in report["rows"])
    assert all(row["repetitions"] == 1 for row in report["rows"])


def test_advanced_benchmark_seed_reproducible():
    first = run_advanced_byzantine_benchmark(
        populations=(10,),
        repetitions=2,
        base_seed=1234,
        rep_scale=False,
    )
    second = run_advanced_byzantine_benchmark(
        populations=(10,),
        repetitions=2,
        base_seed=1234,
        rep_scale=False,
    )

    def metric_rows(report):
        return [
            {
                key: value
                for key, value in row.items()
                if key not in (
                    "execution_time_seconds_mean",
                    "execution_time_seconds_std",
                    "runtime_per_tick_seconds_mean",
                    "runtime_per_tick_seconds_std",
                    "peak_memory_bytes_mean",
                    "peak_memory_bytes_std",
                )
            }
            for row in report["rows"]
        ]

    assert metric_rows(first) == metric_rows(second)


def test_coordinated_majority_and_collusion_scenarios_exist():
    report = run_advanced_byzantine_benchmark(
        populations=(25,),
        repetitions=1,
        base_seed=4242,
        rep_scale=False,
        attack_scenarios=(
            "coordinated_majority",
            "colluding_validation",
            "adaptive_attacker",
        ),
    )

    coordinated = {
        row["attack_scenario"]
        for row in report["rows"]
        if row["coordination"] == "coordinated"
    }
    assert "coordinated_majority" in coordinated
    assert "colluding_validation" in coordinated
    assert "adaptive_attacker" in coordinated


def test_trust_manipulation_and_recovery_probe():
    probe = run_trust_manipulation_probe(seed=4242)

    assert probe["labels_used"] is False
    assert 0.0 <= probe["initial_trust"] <= 1.0
    assert 0.0 <= probe["colluding_positive_trust"] <= 1.0
    assert 0.0 <= probe["after_negative_validation"] <= 1.0
    assert 0.0 <= probe["after_recovery_validations"] <= 1.0


def test_large_population_benchmark_is_bounded():
    report = run_advanced_byzantine_benchmark(
        populations=(100,),
        repetitions=1,
        base_seed=4242,
        rep_scale=False,
        malicious_ratios=(0.0, 0.20),
        attack_scenarios=("independent_position",),
    )

    assert report["rows"]
    assert all(row["population"] == 100 for row in report["rows"])
    assert all(row["evidence_processed_mean"] <= 100 for row in report["rows"])
    assert all(row["messages_processed_mean"] <= 100 for row in report["rows"])


def test_missing_and_insufficient_evidence_is_not_fabricated():
    report = run_advanced_byzantine_benchmark(
        populations=(10,),
        repetitions=1,
        base_seed=4242,
        rep_scale=False,
    )

    for row in report["rows"]:
        rmse = row["rmse_mean"]
        if rmse is not None:
            assert rmse >= 0.0


def test_advanced_exports_csv_json_report_and_plots(tmp_path: Path):
    report = run_advanced_byzantine_benchmark(
        populations=(10,),
        repetitions=1,
        base_seed=4242,
        rep_scale=False,
        malicious_ratios=(0.0, 0.20),
        attack_scenarios=("independent_position",),
    )
    probe = run_trust_manipulation_probe(seed=4242)

    paths = export_advanced_benchmark(
        report,
        tmp_path,
        trust_probe=probe,
    )

    assert Path(paths["csv"]).exists()
    assert Path(paths["json"]).exists()
    assert Path(paths["report"]).exists()
    for name in (
        "rmse_vs_ratio",
        "precision_recall",
        "honest_exclusion",
        "runtime_scaling",
        "memory_scaling",
        "coordinated_majority",
        "trust_manipulation",
    ):
        assert name in paths
        assert Path(paths[name]).exists()
        assert Path(paths[name]).stat().st_size > 0

    frame = pd.read_csv(paths["csv"])
    assert "runtime_per_tick_seconds_mean" in frame.columns
    assert "peak_memory_bytes_mean" in frame.columns
    assert "evidence_processed_mean" in frame.columns
    assert "messages_processed_mean" in frame.columns


def test_ground_truth_isolation_in_advanced_benchmark():
    report = run_advanced_byzantine_benchmark(
        populations=(10,),
        repetitions=1,
        base_seed=4242,
        rep_scale=False,
    )

    assert "labels_used" not in report
    assert all(
        "malicious" not in str(row["method"]).lower()
        for row in report["rows"]
    )
