"""Matplotlib plots generated from real simulation outputs."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Ellipse


def _close_and_save(fig: plt.Figure, output_path: Path) -> str:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(output_path, dpi=160, bbox_inches="tight")
    plt.close(fig)
    return str(output_path)


def _latest_ground_truth(simulation: Any) -> dict[str, Any] | None:
    snapshots = simulation.get_ground_truth()
    if not snapshots:
        return None
    if simulation.current_step:
        for snapshot in reversed(snapshots):
            if int(snapshot.get("timestamp", -1)) == int(simulation.current_step):
                return snapshot
    return snapshots[-1]


def _environment_snapshot(simulation: Any, output_path: Path) -> str:
    frame = simulation.get_visualization_data(simulation.current_step)
    snapshot = frame.get("ground_truth")
    config = simulation.config

    fig, ax = plt.subplots(figsize=(8, 7))
    ax.set_xlim(0, config.grid_width)
    ax.set_ylim(0, config.grid_height)
    ax.set_aspect("equal", adjustable="box")
    ax.set_title(f"Environment Snapshot - {config.simulation_id}")
    ax.set_xlabel("X")
    ax.set_ylabel("Y")

    if snapshot:
        for target in snapshot.get("targets", []):
            if target.get("active", True):
                ax.scatter(
                    target["x"],
                    target["y"],
                    marker="X",
                    s=90,
                    color="#d62728",
                    label="_nolegend_",
                    zorder=4,
                )
                ax.annotate(
                    target["target_id"],
                    (target["x"], target["y"]),
                    xytext=(4, 4),
                    textcoords="offset points",
                    fontsize=7,
                    zorder=5,
                )

        for hazard in snapshot.get("hazards", []):
            center = (hazard["x"], hazard["y"])
            circle = plt.Circle(
                center,
                hazard["radius"],
                color="#8c8c8c",
                alpha=0.18,
                ec="#555555",
                lw=1,
            )
            ax.add_patch(circle)

    colors = {"optical": "#1f77b4", "thermal": "#ff7f0e", "radar": "#2ca02c"}
    for agent in simulation.agents:
        position = agent.position
        ax.scatter(
            float(position[0]),
            float(position[1]),
            marker="o",
            s=55,
            color=colors.get(agent.agent_type, "#9467bd"),
            edgecolors="white",
            linewidths=0.5,
            zorder=6,
        )

    handles = [
        plt.Line2D([0], [0], marker="X", color="w", markerfacecolor="#d62728", markersize=8),
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor="#1f77b4", markersize=7),
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor="#ff7f0e", markersize=7),
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor="#2ca02c", markersize=7),
        plt.Rectangle((0, 0), 1, 1, fc="#8c8c8c", alpha=0.18, ec="#555555"),
    ]
    ax.legend(
        handles,
        ["Targets", "Optical", "Thermal", "Radar", "Hazards"],
        loc="upper right",
        fontsize=8,
    )
    ax.grid(True, alpha=0.2)
    return _close_and_save(fig, output_path)


def _detection_performance(simulation: Any, output_path: Path) -> str:
    metrics = simulation.get_metrics()
    by_sensor = metrics.get("by_sensor_type", {})
    sensor_names = sorted(by_sensor)

    fig, ax = plt.subplots(figsize=(8, 5))
    if not sensor_names:
        ax.text(0.5, 0.5, "No sensor observations", ha="center", va="center")
        ax.set_axis_off()
        return _close_and_save(fig, output_path)

    detection = [float(by_sensor[name]["detection_rate"]) for name in sensor_names]
    missed = [float(by_sensor[name]["missed_detection_rate"]) for name in sensor_names]
    false_positive = [
        float(by_sensor[name]["false_positive_rate_per_scan"])
        for name in sensor_names
    ]

    x = np.arange(len(sensor_names))
    width = 0.25
    ax.bar(x - width, detection, width, label="Detection")
    ax.bar(x, missed, width, label="Missed")
    ax.bar(x + width, false_positive, width, label="False positive / scan")
    ax.set_xticks(x, sensor_names)
    ax.set_ylim(0, max(1.0, max(detection + missed + false_positive) * 1.15))
    ax.set_ylabel("Rate")
    ax.set_title("Detection Performance by Sensor")
    ax.legend()
    ax.grid(axis="y", alpha=0.2)
    return _close_and_save(fig, output_path)


def _sensor_accuracy_comparison(simulation: Any, output_path: Path) -> str:
    metrics = simulation.get_metrics()
    by_sensor = metrics.get("by_sensor_type", {})
    sensor_names = sorted(by_sensor)

    fig, ax = plt.subplots(figsize=(8, 5))
    if not sensor_names:
        ax.text(0.5, 0.5, "No sensor observations", ha="center", va="center")
        ax.set_axis_off()
        return _close_and_save(fig, output_path)

    rmse = [float(by_sensor[name]["rmse"]) for name in sensor_names]
    mae = [float(by_sensor[name]["mae_combined"]) for name in sensor_names]
    x = np.arange(len(sensor_names))
    width = 0.38
    ax.bar(x - width / 2, rmse, width, label="RMSE")
    ax.bar(x + width / 2, mae, width, label="MAE")
    ax.set_xticks(x, sensor_names)
    ax.set_ylabel("Position error")
    ax.set_title("Sensor Accuracy Comparison")
    ax.legend()
    ax.grid(axis="y", alpha=0.2)
    return _close_and_save(fig, output_path)


def _target_trajectories(simulation: Any, output_path: Path) -> str:
    ground_truth = simulation.get_ground_truth()
    trajectory: dict[str, list[tuple[float, float]]] = {}
    for snapshot in ground_truth:
        for target in snapshot.get("targets", []):
            if target.get("active", True):
                trajectory.setdefault(target["target_id"], []).append(
                    (float(target["x"]), float(target["y"]))
                )

    fig, ax = plt.subplots(figsize=(8, 7))
    if not trajectory:
        ax.text(0.5, 0.5, "No target trajectories", ha="center", va="center")
        ax.set_axis_off()
        return _close_and_save(fig, output_path)

    cmap = plt.colormaps["tab20"]
    for index, (target_id, points) in enumerate(sorted(trajectory.items())):
        points_array = np.asarray(points, dtype=np.float64)
        color = cmap(index % 20)
        ax.plot(
            points_array[:, 0],
            points_array[:, 1],
            marker=".",
            markersize=2,
            linewidth=1.2,
            color=color,
            label=target_id,
        )
        ax.scatter(
            points_array[-1, 0],
            points_array[-1, 1],
            marker="X",
            s=55,
            color=color,
            zorder=4,
        )

    ax.set_xlim(0, simulation.config.grid_width)
    ax.set_ylim(0, simulation.config.grid_height)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("X")
    ax.set_ylabel("Y")
    ax.set_title("Ground-Truth Target Trajectories")
    ax.grid(True, alpha=0.2)
    ax.legend(fontsize=7)
    return _close_and_save(fig, output_path)


def _uncertainty_ellipses(simulation: Any, output_path: Path) -> str:
    estimates = simulation.get_fused_estimates()
    ground_truth = _latest_ground_truth(simulation)

    fig, ax = plt.subplots(figsize=(8, 7))
    ax.set_xlim(0, simulation.config.grid_width)
    ax.set_ylim(0, simulation.config.grid_height)
    ax.set_aspect("equal", adjustable="box")

    if ground_truth:
        for target in ground_truth.get("targets", []):
            if target.get("active", True):
                ax.scatter(
                    target["x"],
                    target["y"],
                    marker="X",
                    s=70,
                    color="#d62728",
                    zorder=5,
                )

    latest_step = simulation.current_step
    latest_estimates = [
        estimate
        for estimate in estimates
        if int(estimate["timestamp"]) == int(latest_step)
    ]
    if not latest_estimates:
        ax.text(0.5, 0.5, "No fused estimates", ha="center", va="center")
        ax.set_axis_off()
        return _close_and_save(fig, output_path)

    for estimate in latest_estimates:
        covariance = np.asarray(
            estimate.get("covariance", [[0.0, 0.0], [0.0, 0.0]]),
            dtype=np.float64,
        )
        if covariance.shape != (2, 2) or not np.isfinite(covariance).all():
            continue
        eigenvalues, eigenvectors = np.linalg.eigh(
            0.5 * (covariance + covariance.T)
        )
        eigenvalues = np.clip(eigenvalues, 1e-12, None)
        angle = np.degrees(
            np.arctan2(eigenvectors[1, 0], eigenvectors[0, 0])
        )
        width = 2.0 * np.sqrt(eigenvalues[1])
        height = 2.0 * np.sqrt(eigenvalues[0])
        ellipse = Ellipse(
            (estimate["x"], estimate["y"]),
            width=width,
            height=height,
            angle=angle,
            facecolor="none",
            edgecolor="#1f77b4",
            linewidth=1.2,
            alpha=0.85,
        )
        ax.add_patch(ellipse)
        ax.scatter(
            estimate["x"],
            estimate["y"],
            marker="o",
            s=25,
            color="#1f77b4",
        )
        ax.annotate(
            estimate["target_id"],
            (estimate["x"], estimate["y"]),
            xytext=(4, 4),
            textcoords="offset points",
            fontsize=7,
        )

    ax.set_title("Fused Uncertainty Ellipses")
    ax.set_xlabel("X")
    ax.set_ylabel("Y")
    ax.grid(True, alpha=0.2)
    return _close_and_save(fig, output_path)


def _fusion_comparison(simulation: Any, output_path: Path) -> str:
    cooperative = simulation.get_metrics().get("cooperative_perception", {})
    inverse = cooperative.get("inverse_covariance_fusion", {})
    arithmetic = cooperative.get("arithmetic_mean_baseline", {})

    fig, ax = plt.subplots(figsize=(8, 5))
    labels = ["Inverse covariance", "Arithmetic mean"]
    rmse_values = [
        inverse.get("rmse"),
        arithmetic.get("rmse"),
    ]
    usable = [
        value
        for value in rmse_values
        if isinstance(value, (int, float))
        and np.isfinite(float(value))
    ]
    if not usable:
        ax.text(0.5, 0.5, "No fused estimates", ha="center", va="center")
        ax.set_axis_off()
        return _close_and_save(fig, output_path)

    bars = ax.bar(
        labels,
        [float(value) if value is not None else 0.0 for value in rmse_values],
        color=["#1f77b4", "#ff7f0e"],
    )
    ax.set_ylabel("RMSE")
    ax.set_title("Fusion Methods Comparison")
    ax.grid(axis="y", alpha=0.2)
    for bar, value in zip(bars, rmse_values):
        if value is not None:
            ax.annotate(
                f"{float(value):.4f}",
                (bar.get_x() + bar.get_width() / 2, bar.get_height()),
                ha="center",
                va="bottom",
                fontsize=9,
            )
    return _close_and_save(fig, output_path)


def generate_all_simulation_plots(
    simulation: Any,
    output_dir: str | Path,
) -> dict[str, str]:
    """Generate the six standard simulation plots from real simulation outputs."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    prefix = str(getattr(simulation.config, "simulation_id", "simulation"))

    return {
        "environment_snapshot": _environment_snapshot(
            simulation,
            out / f"{prefix}_environment_snapshot.png",
        ),
        "detection_performance": _detection_performance(
            simulation,
            out / f"{prefix}_detection_performance.png",
        ),
        "sensor_accuracy_comparison": _sensor_accuracy_comparison(
            simulation,
            out / f"{prefix}_sensor_accuracy_comparison.png",
        ),
        "target_trajectories": _target_trajectories(
            simulation,
            out / f"{prefix}_target_trajectories.png",
        ),
        "uncertainty_ellipses": _uncertainty_ellipses(
            simulation,
            out / f"{prefix}_uncertainty_ellipses.png",
        ),
        "fusion_comparison": _fusion_comparison(
            simulation,
            out / f"{prefix}_fusion_comparison.png",
        ),
    }


def plot_experiment_comparison(
    summary_rows: Sequence[Mapping[str, Any]] | Iterable[Mapping[str, Any]],
    output_path: str | Path,
) -> Path:
    """Plot RMSE and uncertainty from the experiment summary rows."""
    rows = list(summary_rows)
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    fig, axes = plt.subplots(1, 2, figsize=(12, 5))
    if not rows:
        for ax in axes:
            ax.text(0.5, 0.5, "No experiment results", ha="center", va="center")
            ax.set_axis_off()
        fig.tight_layout()
        fig.savefig(path, dpi=160, bbox_inches="tight")
        plt.close(fig)
        return path

    names = [str(row.get("experiment", f"Experiment {index + 1}"))
             for index, row in enumerate(rows)]
    rmse = [
        float(row["rmse"])
        if isinstance(row.get("rmse"), (int, float))
        else 0.0
        for row in rows
    ]
    uncertainty = [
        float(row["mean_uncertainty"])
        if isinstance(row.get("mean_uncertainty"), (int, float))
        else 0.0
        for row in rows
    ]

    x = np.arange(len(names))
    axes[0].bar(x, rmse, color="#1f77b4")
    axes[0].set_xticks(x, names, rotation=25, ha="right", fontsize=8)
    axes[0].set_ylabel("RMSE")
    axes[0].set_title("Experiment RMSE")
    axes[0].grid(axis="y", alpha=0.2)

    axes[1].bar(x, uncertainty, color="#ff7f0e")
    axes[1].set_xticks(x, names, rotation=25, ha="right", fontsize=8)
    axes[1].set_ylabel("Mean uncertainty")
    axes[1].set_title("Experiment Uncertainty")
    axes[1].grid(axis="y", alpha=0.2)

    fig.tight_layout()
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)
    return path
