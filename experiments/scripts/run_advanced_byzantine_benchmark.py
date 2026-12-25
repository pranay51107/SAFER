"""CLI for advanced adversarial and scalability benchmark."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_MODULE_ROOT = Path(__file__).resolve().parents[2]
if str(_MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(_MODULE_ROOT))

from evaluation.benchmarks.advanced_byzantine_benchmark import (
    export_advanced_benchmark,
    run_advanced_byzantine_benchmark,
    run_trust_manipulation_probe,
)
from backend.persistence.manager import PersistenceManager


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run advanced SAFER adversarial and scalability benchmark."
    )
    parser.add_argument("--repetitions", type=int, default=20)
    parser.add_argument("--seed", type=int, default=4242)
    parser.add_argument("--truth", type=float, default=50.0)
    parser.add_argument(
        "--populations",
        type=int,
        nargs="+",
        default=[10, 25, 50, 100],
    )
    parser.add_argument("--output-dir", type=str, default="outputs/byzantine/advanced")
    parser.add_argument("--no-adaptive-repetitions", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    populations = tuple(args.populations)
    persistence = PersistenceManager()
    persistence.begin_run(
        experiment_name="advanced_byzantine",
        seed=args.seed,
        configuration={"populations": list(populations), "repetitions": args.repetitions},
    )
    report = run_advanced_byzantine_benchmark(
        populations=populations,
        repetitions=args.repetitions,
        base_seed=args.seed,
        base_truth=args.truth,
        rep_scale=not args.no_adaptive_repetitions,
    )
    trust_probe = run_trust_manipulation_probe(seed=args.seed)
    paths = export_advanced_benchmark(
        report,
        args.output_dir,
        trust_probe=trust_probe,
    )
    print("=== SAFER Advanced Adversarial and Scalability Benchmark ===")
    print(
        f"Populations: {populations} | Requested repetitions: {args.repetitions}"
    )
    print(f"Execution time: {report['execution_time_seconds']:.4f} seconds")
    print(f"CSV: {paths['csv']}")
    print(f"JSON: {paths['json']}")
    print(f"Report: {paths['report']}")
    for name, path in paths.items():
        if name not in ("csv", "json", "report"):
            print(f"{name}: {path}")
    persistence.complete_experiment(report, status="completed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
