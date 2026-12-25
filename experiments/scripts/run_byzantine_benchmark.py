"""CLI for the controlled SAFER Byzantine resilience benchmark."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_MODULE_ROOT = Path(__file__).resolve().parents[2]
if str(_MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(_MODULE_ROOT))

from evaluation.benchmarks.byzantine_benchmark import (
    export_byzantine_benchmark,
    run_byzantine_benchmark,
)
from backend.persistence.manager import PersistenceManager


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run controlled independent and coordinated Byzantine benchmark."
    )
    parser.add_argument("--agents", type=int, default=10)
    parser.add_argument("--repetitions", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--truth", type=float, default=50.0)
    parser.add_argument("--output-dir", type=str, default="outputs/byzantine")
    parser.add_argument("--skip-plots", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    persistence = PersistenceManager()
    persistence.begin_run(
        experiment_name="controlled_byzantine",
        seed=args.seed,
        configuration={"num_agents": args.agents, "repetitions": args.repetitions},
        agent_count=args.agents,
    )
    report = run_byzantine_benchmark(
        num_agents=args.agents,
        repetitions=args.repetitions,
        base_seed=args.seed,
        base_truth=args.truth,
    )
    paths = export_byzantine_benchmark(
        report,
        args.output_dir,
        generate_plots=not args.skip_plots,
    )
    print("=== SAFER Controlled Byzantine Benchmark ===")
    print(
        f"Agents: {args.agents} | Repetitions: {args.repetitions} "
        f"| Seed: {args.seed}"
    )
    print(f"Execution time: {report['execution_time_seconds']:.4f} seconds")
    print(f"CSV: {paths['csv']}")
    print(f"JSON: {paths['json']}")
    for name, path in paths.items():
        if name not in ("csv", "json"):
            print(f"{name}: {path}")
    persistence.complete_experiment(report, status="completed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
