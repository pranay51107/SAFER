from __future__ import annotations

from pathlib import Path

from shared.config.simulation import FusionConfig, SimulationConfig
from backend.simulation.engine import Simulation
from frontend.dashboard.components.plots import (
    generate_all_simulation_plots,
    plot_experiment_comparison,
)


def make_short_simulation() -> Simulation:
    config = SimulationConfig(
        simulation_id="visualization_test",
        seed=7,
        num_agents=5,
        num_steps=3,
        num_targets=2,
        num_hazards=1,
        agent_type_counts={"optical": 2, "thermal": 2, "radar": 1},
        fusion=FusionConfig(enabled=True, use_torch=False),
    )
    simulation = Simulation(config)
    simulation.initialize()
    simulation.run()
    return simulation


def test_generate_all_simulation_plots(tmp_path: Path):
    simulation = make_short_simulation()

    plots = generate_all_simulation_plots(
        simulation,
        tmp_path,
    )

    expected_keys = {
        "environment_snapshot",
        "detection_performance",
        "sensor_accuracy_comparison",
        "target_trajectories",
        "uncertainty_ellipses",
        "fusion_comparison",
    }
    assert set(plots) == expected_keys
    for key in expected_keys:
        path = Path(plots[key])
        assert path.exists()
        assert path.stat().st_size > 0
        assert path.name == f"visualization_test_{key}.png"


def test_plot_experiment_comparison(tmp_path: Path):
    output_path = tmp_path / "experiment_comparison.png"

    result = plot_experiment_comparison(
        [
            {
                "experiment": "Optical",
                "rmse": 1.2,
                "mean_uncertainty": 1.1,
            },
            {
                "experiment": "Heterogeneous",
                "rmse": 1.0,
                "mean_uncertainty": 0.9,
            },
        ],
        output_path,
    )

    assert result == output_path
    assert output_path.exists()
    assert output_path.stat().st_size > 0


def test_empty_experiment_comparison_is_handled(tmp_path: Path):
    output_path = tmp_path / "empty_comparison.png"

    result = plot_experiment_comparison([], output_path)

    assert result == output_path
    assert output_path.exists()
    assert output_path.stat().st_size > 0


def test_empty_simulation_plots_are_handled(tmp_path: Path):
    config = SimulationConfig(
        simulation_id="empty_visualization",
        seed=11,
        num_agents=5,
        num_steps=1,
        num_targets=1,
        num_hazards=0,
        agent_type_counts={"optical": 5, "thermal": 0, "radar": 0},
        dynamic_environment={
            "enabled": False,
            "enable_occlusion": False,
        },
        sensor_failures={
            "enabled": False,
            "degrade_probability_per_step": 0.0,
            "offline_probability_per_step": 0.0,
            "recovery_probability_per_step": 0.0,
        },
        fusion=FusionConfig(enabled=False),
    )
    simulation = Simulation(config)
    simulation.initialize()

    plots = generate_all_simulation_plots(simulation, tmp_path)

    assert len(plots) == 6
    assert all(Path(path).exists() for path in plots.values())
