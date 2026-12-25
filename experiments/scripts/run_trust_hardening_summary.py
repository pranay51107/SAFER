"""Create a consolidated trust-hardening summary from existing benchmark artifacts."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
ADVANCED_CSV = ROOT / "outputs" / "byzantine" / "advanced" / "advanced_benchmark.csv"
CORRECTED_CSV = ROOT / "outputs" / "byzantine" / "byzantine_benchmark.csv"
OUTPUT_DIR = ROOT / "outputs" / "final"


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    frames = []
    sources = []
    if CORRECTED_CSV.exists():
        frames.append(pd.read_csv(CORRECTED_CSV).assign(dataset="corrected"))
        sources.append(str(CORRECTED_CSV))
    if ADVANCED_CSV.exists():
        frames.append(pd.read_csv(ADVANCED_CSV).assign(dataset="advanced"))
        sources.append(str(ADVANCED_CSV))
    if not frames:
        raise FileNotFoundError("No corrected or advanced benchmark CSV exists.")

    combined = pd.concat(frames, ignore_index=True, sort=False)
    csv_path = OUTPUT_DIR / "trust_hardening_benchmark.csv"
    combined.to_csv(csv_path, index=False)

    json_payload = {
        "sources": sources,
        "combined_row_count": len(combined),
        "null_rmse_rows": int(combined["rmse_mean"].isna().sum()),
        "notes": [
            "Evaluator malicious labels are not part of M1/M2/M4 inputs.",
            "The corrected and advanced datasets remain separately identified.",
            "No real distributed consensus or cryptographic identity is claimed.",
        ],
    }
    json_path = OUTPUT_DIR / "trust_hardening_benchmark.json"
    json_path.write_text(json.dumps(json_payload, indent=2), encoding="utf-8")

    fig, ax = plt.subplots(figsize=(10, 5))
    for dataset in ("corrected", "advanced"):
        subset = combined[
            (combined["dataset"] == dataset)
            & (combined["method"] == "full_safer")
            & combined["rmse_mean"].notna()
        ]
        ratio_column = (
            "malicious_ratio"
            if "malicious_ratio" in subset.columns
            else "malicious_ratio"
        )
        grouped = subset.groupby(ratio_column)["rmse_mean"].mean()
        ax.plot(grouped.index, grouped.values, marker="o", label=dataset)
    ax.set_xlabel("Malicious-agent ratio")
    ax.set_ylabel("Full-SAFER RMSE")
    ax.set_title("Corrected and Advanced Full-SAFER Comparison")
    ax.grid(True, alpha=0.25)
    ax.legend()
    plot_path = OUTPUT_DIR / "trust_hardening_full_safer.png"
    fig.tight_layout()
    fig.savefig(plot_path, dpi=160)
    plt.close(fig)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
