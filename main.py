"""Command-line entry point for Module A: Multi-Agent Environment & Sensor Fusion."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Optional

from shared.config.simulation import FusionConfig, SimulationConfig
from experiments.scripts.run_experiments import run_all_experiments
from backend.simulation.engine import Simulation
from frontend.dashboard.components.plots import generate_all_simulation_plots
from backend.persistence.manager import PersistenceManager


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="AICUXORA 2027 PS-07 — Module A: Multi-Agent Environment & Uncertainty-Aware Sensor Fusion"
    )
    parser.add_argument("--config", type=str, default=None, help="Path to saved JSON SimulationConfig.")
    parser.add_argument("--sim-id", type=str, default="sim_001", help="Simulation identifier.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for reproducibility.")
    parser.add_argument("--agents", type=int, default=10, help="Number of heterogeneous agents [5..25].")
    parser.add_argument("--steps", type=int, default=200, help="Number of simulation steps.")
    parser.add_argument("--targets", type=int, default=5, help="Number of synthetic targets.")
    parser.add_argument("--hazards", type=int, default=3, help="Number of environmental hazards.")
    parser.add_argument("--use-torch", action="store_true", help="Enable optional PyTorch fusion backend.")
    parser.add_argument("--no-fusion", action="store_true", help="Disable cooperative sensor fusion.")
    parser.add_argument("--output-dir", type=str, default="outputs", help="Directory for exports and plots.")
    parser.add_argument("--skip-plots", action="store_true", help="Skip Matplotlib plot generation.")
    parser.add_argument(
        "--run-experiments",
        action="store_true",
        help="Run all 3 comparative experiments (optical only, hetero no fusion, hetero + IC fusion).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)

    if args.run_experiments:
        report = run_all_experiments(
            seed=args.seed,
            num_steps=args.steps,
            num_agents=args.agents,
            num_targets=args.targets,
            output_dir=args.output_dir,
            generate_plots=not args.skip_plots,
        )
        print("\n=== Experiment Comparison Complete ===")
        for row in report["summary_rows"]:
            print(
                f"  {row['experiment']:<28} | RMSE={row['rmse']} | "
                f"DetRate={row['detection_rate']} | Unc={row['mean_uncertainty']} | "
                f"GainVsArith={row['fusion_gain_vs_arithmetic_pct']}"
            )
        print(f"\nComparison CSV : {report['comparison_csv']}")
        print(f"Comparison JSON: {report['comparison_json']}")
        return 0

    if args.config:
        cfg = SimulationConfig.load_json(args.config)
    else:
        cfg = SimulationConfig(
            simulation_id=args.sim_id,
            seed=args.seed,
            num_agents=args.agents,
            num_steps=args.steps,
            num_targets=args.targets,
            num_hazards=args.hazards,
            fusion=FusionConfig(enabled=not args.no_fusion, use_torch=args.use_torch),
            output_dir=args.output_dir,
        )

    persistence = PersistenceManager()
    sim = Simulation(cfg, persistence=persistence)
    sim.initialize()
    metrics = sim.run()
    exported = sim.export_results(args.output_dir)

    plot_paths = {}
    if not args.skip_plots:
        plot_paths = generate_all_simulation_plots(sim, Path(args.output_dir) / "plots")

    overall = metrics["overall"]
    coop = metrics["cooperative_perception"]
    ic = coop["inverse_covariance_fusion"]
    avg = coop["arithmetic_mean_baseline"]

    print(f"\n=== Simulation Complete: {cfg.simulation_id} (seed={cfg.seed}, steps={cfg.num_steps}) ===")
    print(f"Agents               : {cfg.num_agents} ({cfg.agent_type_counts})")
    print(f"Valid Observations   : {overall['total_valid_observations']}")
    print(f"Detection Rate       : {overall['detection_rate']:.4f} (Missed: {overall['missed_detection_rate']:.4f})")
    print(f"FP Rate / Scan       : {overall['false_positive_rate_per_scan']:.4f}")
    print(f"Unfused Sensor RMSE  : {overall['rmse']}")
    arith_rmse = avg["rmse"] if avg["rmse"] is not None else "N/A"
    arith_multi = avg["multi_sensor_rmse"] if avg["multi_sensor_rmse"] is not None else "N/A"
    ic_rmse = ic["rmse"] if ic["rmse"] is not None else "N/A"
    ic_multi = ic["multi_sensor_rmse"] if ic["multi_sensor_rmse"] is not None else "N/A"
    arith_gain = coop["fusion_improvement_vs_arithmetic_rmse_pct"]
    arith_multi_gain = coop["fusion_improvement_vs_arithmetic_multi_sensor_rmse_pct"]
    print(
        f"Arith Mean RMSE      : {arith_rmse} "
        f"(Multi-sensor: {arith_multi})"
    )
    print(
        f"IC Fusion RMSE       : {ic_rmse} "
        f"(Multi-sensor: {ic_multi})"
    )
    print(
        f"IC Gain vs Arith     : "
        f"{arith_gain if arith_gain is not None else 'N/A'}% overall | "
        f"{arith_multi_gain if arith_multi_gain is not None else 'N/A'}% multi-sensor"
    )
    print(f"Exported artifacts   : {len(exported)} data/metric files, {len(plot_paths)} plots")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
