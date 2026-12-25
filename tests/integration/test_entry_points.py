from __future__ import annotations

import json
from pathlib import Path

import main
import run_integrated
from experiments.scripts.run_experiments import (
    _heterogeneous_agent_counts,
    run_all_experiments,
)


def test_heterogeneous_agent_counts_default_and_custom_sizes():
    assert _heterogeneous_agent_counts(10) == {
        "optical": 4,
        "thermal": 3,
        "radar": 3,
    }
    counts = _heterogeneous_agent_counts(5)
    assert sum(counts.values()) == 5
    assert counts == {"optical": 2, "thermal": 2, "radar": 1}


def test_main_cli_runs_short_complete_simulation(tmp_path: Path):
    result = main.main([
        "--steps", "2",
        "--agents", "5",
        "--targets", "1",
        "--hazards", "1",
        "--seed", "9",
        "--output-dir", str(tmp_path),
        "--skip-plots",
    ])

    assert result == 0
    assert (tmp_path / "simulation_data" / "sim_001_config.json").exists()
    assert (tmp_path / "simulation_data" / "sim_001_observations.json").exists()
    assert (tmp_path / "simulation_data" / "sim_001_fused_estimates.json").exists()


def test_integrated_cli_uses_requested_output_directory(
    tmp_path: Path,
    monkeypatch,
):
    monkeypatch.setenv("SAFER_PERSISTENCE_ENABLED", "false")
    result = run_integrated.main([
        "--ticks", "2",
        "--seed", "9",
        "--no-jamming",
        "--output-dir", str(tmp_path),
    ])

    metrics_path = tmp_path / "integrated_demo_metrics.json"
    assert result == 0
    assert metrics_path.exists()
    payload = json.loads(metrics_path.read_text(encoding="utf-8"))
    assert payload["seed"] == 9
    assert payload["ticks"] == 2
    assert payload["jamming_enabled"] is False


def test_experiment_runner_supports_short_fixed_seed_run(tmp_path: Path):
    report = run_all_experiments(
        seed=9,
        num_steps=2,
        num_agents=5,
        num_targets=1,
        output_dir=tmp_path,
        generate_plots=False,
    )

    assert len(report["summary_rows"]) == 4
    assert report["summary_rows"][0]["experiment"] == "Exp 1: Optical Only"
    assert report["summary_rows"][1]["experiment"] == "Exp 2: Hetero (No Fusion)"
    assert report["summary_rows"][3]["experiment"] == "Exp 3: Hetero + IC Fusion"
    assert (tmp_path / "metrics" / "experiment_comparison.csv").exists()
    assert (tmp_path / "metrics" / "experiment_comparison.json").exists()


def test_experiment_runs_are_fixed_seed_reproducible(tmp_path: Path):
    first = run_all_experiments(
        seed=17,
        num_steps=1,
        num_agents=5,
        num_targets=1,
        output_dir=tmp_path / "first",
        generate_plots=False,
    )
    second = run_all_experiments(
        seed=17,
        num_steps=1,
        num_agents=5,
        num_targets=1,
        output_dir=tmp_path / "second",
        generate_plots=False,
    )

    assert first["summary_rows"] == second["summary_rows"]
