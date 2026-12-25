from __future__ import annotations

from pathlib import Path

import pandas as pd

from evaluation.benchmarks.byzantine_benchmark import (
    MALICIOUS_RATIOS,
    METHODS,
    export_byzantine_benchmark,
    run_byzantine_benchmark,
)


def test_byzantine_benchmark_has_requested_ratios_and_methods():
    report = run_byzantine_benchmark(
        num_agents=10,
        repetitions=2,
        base_seed=42,
    )

    assert report["malicious_ratios"] == list(MALICIOUS_RATIOS)
    assert report["methods"] == list(METHODS)
    assert report["rows"]
    assert all(row["repetitions"] == 2 for row in report["rows"])
    assert all(
        row["rmse_mean"] is None
        or (row["rmse_mean"] >= 0.0)
        for row in report["rows"]
    )
    assert all(row["byzantine_precision_mean"] >= 0.0 for row in report["rows"])
    assert all(row["byzantine_recall_mean"] >= 0.0 for row in report["rows"])


def test_byzantine_benchmark_is_seed_reproducible():
    first = run_byzantine_benchmark(
        num_agents=10,
        repetitions=2,
        base_seed=123,
    )
    second = run_byzantine_benchmark(
        num_agents=10,
        repetitions=2,
        base_seed=123,
    )

    def deterministic_rows(report):
        rows = [
            {
                key: value
                for key, value in row.items()
                if key not in (
                    "execution_time_seconds_mean",
                    "execution_time_seconds_std",
                )
            }
            for row in report["rows"]
        ]
        return rows

    assert deterministic_rows(first) == deterministic_rows(second)
    assert first["execution_time_seconds"] >= 0.0


def test_byzantine_benchmark_exports_csv_json_and_plots(tmp_path: Path):
    report = run_byzantine_benchmark(
        num_agents=10,
        repetitions=2,
        base_seed=7,
    )

    paths = export_byzantine_benchmark(
        report,
        tmp_path,
        generate_plots=True,
    )

    assert (tmp_path / "byzantine_benchmark.csv").exists()
    assert (tmp_path / "byzantine_benchmark.json").exists()
    assert Path(paths["rmse"]).exists()
    assert Path(paths["precision_recall"]).exists()
    assert Path(paths["honest_exclusion"]).exists()
    assert Path(paths["ablation"]).exists()

    frame = pd.read_csv(paths["csv"])
    assert "rmse_mean" in frame.columns
    assert "byzantine_precision_mean" in frame.columns
    assert "byzantine_recall_mean" in frame.columns
    assert "honest_false_exclusion_mean" in frame.columns


def test_zero_malicious_ratio_has_no_malicious_agents():
    report = run_byzantine_benchmark(
        num_agents=10,
        repetitions=1,
        base_seed=42,
    )

    zero_rows = [
        row
        for row in report["rows"]
        if row["malicious_ratio"] == 0.0
    ]
    assert zero_rows
    assert all(row["malicious_agent_count"] == 0 for row in zero_rows)


def test_byzantine_report_and_additional_plots_exist():
    report_path = (
        Path(__file__).resolve().parents[2]
        / "outputs"
        / "byzantine"
        / "BYZANTINE_RESULTS_REPORT.md"
    )
    output_dir = report_path.parent

    assert report_path.exists()
    assert report_path.stat().st_size > 0
    for name in (
        "analysis_rmse_vs_malicious_ratio.png",
        "analysis_precision_recall.png",
        "analysis_honest_false_exclusion.png",
        "analysis_full_vs_baselines.png",
        "analysis_independent_vs_coordinated.png",
    ):
        path = output_dir / name
        assert path.exists()
        assert path.stat().st_size > 0
