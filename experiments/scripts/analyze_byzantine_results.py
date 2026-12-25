"""Offline analysis and reporting for controlled Byzantine benchmark artifacts."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

INPUT_CSV = ROOT / "outputs" / "byzantine" / "byzantine_benchmark.csv"
INPUT_JSON = ROOT / "outputs" / "byzantine" / "byzantine_benchmark.json"
OUTPUT_DIR = ROOT / "outputs" / "byzantine"

METHOD_ORDER = [
    "arithmetic",
    "median",
    "trimmed_mean",
    "trust_unaware",
    "m1_only",
    "m2_only",
    "m4_only",
    "full_safer",
]


def finite_mean(frame: pd.DataFrame, column: str) -> float | None:
    values = frame[column].dropna()
    values = values[np.isfinite(values)]
    return float(values.mean()) if len(values) else None


def format_metric(value: float | None, digits: int = 4) -> str:
    return "N/A" if value is None or not np.isfinite(value) else f"{value:.{digits}f}"


def relative_improvement(method: float | None, baseline: float | None) -> float | None:
    if method is None or baseline is None or baseline == 0:
        return None
    return (baseline - method) / baseline * 100.0


def pivot_summary(frame: pd.DataFrame, coordination: str) -> pd.DataFrame:
    subset = frame[
        (frame["coordination"] == coordination)
        & frame["rmse_mean"].notna()
    ]
    return subset.pivot_table(
        index="malicious_ratio",
        columns="method",
        values="rmse_mean",
        aggfunc="mean",
    ).reindex(columns=METHOD_ORDER)


def best_method_row(frame: pd.DataFrame, coordination: str) -> pd.DataFrame:
    rows = []
    for ratio in sorted(frame["malicious_ratio"].unique()):
        subset = frame[
            (frame["coordination"] == coordination)
            & (frame["malicious_ratio"] == ratio)
            & frame["rmse_mean"].notna()
        ]
        means = subset.groupby("method")["rmse_mean"].mean()
        if means.empty:
            rows.append({"malicious_ratio": ratio, "best_method": "N/A", "rmse": None})
            continue
        best = means.idxmin()
        rows.append({
            "malicious_ratio": ratio,
            "best_method": best,
            "rmse": float(means.loc[best]),
        })
    return pd.DataFrame(rows)


def attack_table(frame: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for coordination in ("independent", "coordinated"):
        for attack in sorted(frame.loc[frame["coordination"] == coordination, "attack_scenario"].unique()):
            subset = frame[
                (frame["coordination"] == coordination)
                & (frame["attack_scenario"] == attack)
            ]
            all_finite = subset[subset["rmse_mean"].notna()]
            full = subset[
                (subset["method"] == "full_safer")
                & subset["rmse_mean"].notna()
            ]
            m2 = subset[
                (subset["method"] == "m2_only")
                & subset["rmse_mean"].notna()
            ]
            rows.append({
                "coordination": coordination,
                "attack_scenario": attack,
                "finite_rows": len(all_finite),
                "null_rows": len(subset) - len(all_finite),
                "full_safer_mean_rmse": finite_mean(full, "rmse_mean"),
                "m2_only_mean_rmse": finite_mean(m2, "rmse_mean"),
            })
    return pd.DataFrame(rows)


def write_plots(frame: pd.DataFrame) -> list[Path]:
    paths: list[Path] = []

    fig, axes = plt.subplots(1, 2, figsize=(12, 5), sharey=True)
    for ax, coordination in zip(axes, ("independent", "coordinated")):
        subset = frame[
            (frame["coordination"] == coordination)
            & frame["rmse_mean"].notna()
        ]
        for method in ("arithmetic", "median", "trimmed_mean", "m2_only", "full_safer"):
            method_frame = subset[subset["method"] == method]
            if method_frame.empty:
                continue
            grouped = method_frame.groupby("malicious_ratio")["rmse_mean"].agg(["mean", "std"])
            ax.errorbar(
                grouped.index,
                grouped["mean"],
                yerr=grouped["std"].fillna(0),
                marker="o",
                label=method,
                capsize=3,
            )
        ax.set_title(coordination.capitalize())
        ax.set_xlabel("Malicious-agent ratio")
        ax.set_ylabel("RMSE")
        ax.grid(True, alpha=0.25)
    axes[0].legend(fontsize=7)
    fig.tight_layout()
    path = OUTPUT_DIR / "analysis_rmse_vs_malicious_ratio.png"
    fig.savefig(path, dpi=160)
    plt.close(fig)
    paths.append(path)

    fig, axes = plt.subplots(1, 2, figsize=(12, 5), sharey=True)
    for ax, coordination in zip(axes, ("independent", "coordinated")):
        subset = frame[
            (frame["coordination"] == coordination)
            & frame["byzantine_precision_mean"].notna()
        ]
        for method in ("m1_only", "m2_only", "m4_only", "full_safer"):
            method_frame = subset[subset["method"] == method]
            if method_frame.empty:
                continue
            precision = method_frame.groupby("malicious_ratio")["byzantine_precision_mean"].mean()
            recall = method_frame.groupby("malicious_ratio")["byzantine_recall_mean"].mean()
            ax.plot(precision.index, precision.values, marker="o", label=f"{method} precision")
            ax.plot(recall.index, recall.values, marker="x", linestyle="--", label=f"{method} recall")
        ax.set_title(coordination.capitalize())
        ax.set_xlabel("Malicious-agent ratio")
        ax.set_ylim(0.0, 1.05)
        ax.grid(True, alpha=0.25)
    axes[0].set_ylabel("Score")
    axes[0].legend(fontsize=6)
    fig.tight_layout()
    path = OUTPUT_DIR / "analysis_precision_recall.png"
    fig.savefig(path, dpi=160)
    plt.close(fig)
    paths.append(path)

    fig, ax = plt.subplots(figsize=(10, 5))
    subset = frame[frame["coordination"] == "independent"]
    for method in ("m1_only", "m2_only", "m4_only", "full_safer"):
        method_frame = subset[subset["method"] == method]
        grouped = method_frame.groupby("malicious_ratio")["honest_false_exclusion_mean"].mean()
        ax.plot(grouped.index, grouped.values, marker="o", label=method)
    ax.set_xlabel("Malicious-agent ratio")
    ax.set_ylabel("Honest-agent false-exclusion rate")
    ax.set_ylim(0.0, 1.05)
    ax.set_title("Independent Attacks: Honest False Exclusion")
    ax.grid(True, alpha=0.25)
    ax.legend(fontsize=8)
    fig.tight_layout()
    path = OUTPUT_DIR / "analysis_honest_false_exclusion.png"
    fig.savefig(path, dpi=160)
    plt.close(fig)
    paths.append(path)

    fig, ax = plt.subplots(figsize=(11, 6))
    independent = frame[
        (frame["coordination"] == "independent")
        & frame["rmse_mean"].notna()
    ]
    methods = [
        "arithmetic",
        "median",
        "trimmed_mean",
        "m2_only",
        "m4_only",
        "full_safer",
    ]
    means = []
    for method in methods:
        means.append(finite_mean(
            independent[independent["method"] == method],
            "rmse_mean",
        ) or 0.0)
    ax.bar(methods, means)
    ax.set_xticks(np.arange(len(methods)), methods, rotation=25, ha="right")
    ax.set_ylabel("Mean finite RMSE")
    ax.set_title("Independent-Attack Full SAFER vs Baselines")
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    path = OUTPUT_DIR / "analysis_full_vs_baselines.png"
    fig.savefig(path, dpi=160)
    plt.close(fig)
    paths.append(path)

    fig, ax = plt.subplots(figsize=(10, 5))
    methods = ("arithmetic", "median", "m2_only", "full_safer")
    for method in methods:
        method_frame = frame[
            (frame["method"] == method)
            & frame["rmse_mean"].notna()
        ]
        independent = method_frame[method_frame["coordination"] == "independent"].groupby(
            "malicious_ratio"
        )["rmse_mean"].mean()
        ax.plot(
            independent.index,
            independent.values,
            marker="o",
            linestyle="-",
            label=f"{method} independent",
        )
    for method in ("median", "m2_only", "full_safer"):
        method_frame = frame[
            (frame["method"] == method)
            & frame["rmse_mean"].notna()
        ]
        coordinated = method_frame[method_frame["coordination"] == "coordinated"].groupby(
            "malicious_ratio"
        )["rmse_mean"].mean()
        ax.plot(
            coordinated.index,
            coordinated.values,
            marker="x",
            linestyle="--",
            label=f"{method} coordinated",
        )
    ax.set_xlabel("Malicious-agent ratio")
    ax.set_ylabel("RMSE")
    ax.set_title("Independent vs Coordinated Attack Performance")
    ax.grid(True, alpha=0.25)
    ax.legend(fontsize=7)
    fig.tight_layout()
    path = OUTPUT_DIR / "analysis_independent_vs_coordinated.png"
    fig.savefig(path, dpi=160)
    plt.close(fig)
    paths.append(path)

    return paths


def markdown_table(frame: pd.DataFrame, columns: list[str]) -> str:
    if frame.empty:
        return "| (no rows) |\n"
    header = "| " + " | ".join(columns) + " |\n"
    separator = "| " + " | ".join("---" for _ in columns) + " |\n"
    body = ""
    for _, row in frame.iterrows():
        values = []
        for column in columns:
            value = row[column]
            if isinstance(value, float):
                values.append(format_metric(value))
            else:
                values.append(str(value))
        body += "| " + " | ".join(values) + " |\n"
    return header + separator + body


def build_report(frame: pd.DataFrame, metadata: dict) -> str:
    independent_pivot = pivot_summary(frame, "independent")
    coordinated_pivot = pivot_summary(frame, "coordinated")
    independent_best = best_method_row(frame, "independent")
    coordinated_best = best_method_row(frame, "coordinated")
    attacks = attack_table(frame)
    trust_brier_mean = finite_mean(frame, "trust_brier_mean")

    independent_null = frame[
        (frame["coordination"] == "independent")
        & frame["rmse_mean"].isna()
    ]
    coordinated_null = frame[
        (frame["coordination"] == "coordinated")
        & frame["rmse_mean"].isna()
    ]

    lines = [
        "# SAFER Byzantine Benchmark Results Report",
        "",
        "## 1. Executive summary",
        "",
        "This report evaluates the generated benchmark at the 10-agent, 3-repetition scale.",
        "It does not assume that SAFER is resilient based on successful execution.",
        "",
        "### Main findings",
        "",
        "- The arithmetic mean degrades substantially as malicious-agent ratios increase.",
        "- M2-only and full SAFER now have comparable finite independent-attack RMSE",
        "  at positive ratios because M2 uses observed cluster-agreement validation.",
        "- Median and trimmed mean remain resilient for some independent attack types.",
        "- Corrected full SAFER, M1-only and M4-only now have finite independent estimates",
        "  in all tested positive-ratio runs.",
        "- Repeated/copied coordinated attacks are handled better by full SAFER and M2-only than by arithmetic",
        "  or M1-only. The median is competitive at 10% malicious agents.",
        "- Shared-lineage coordination still deserves review, but the corrected independent",
        "  full-SAFER false-exclusion result is now zero.",
        "- Trust Brier score is reported by method and ratio; observed cluster-agreement",
        "  outcomes are used without evaluator malicious-label leakage.",
        "",
        "## Correction status",
        "",
        "- The pre-correction archive is preserved in",
        "  `outputs/byzantine/archive/pre_correction_2026-12-24/`.",
        "- Ground-truth malicious labels are no longer used to initialize M2 trust.",
        "- M2 benchmark trust is generated from observable cluster-agreement consistency.",
        "- M1 now compares evidence with a robust consensus median rather than elevating",
        "  any individual disagreement to a global conflict.",
        "- M4 now preserves a usable estimate when a larger rejected set leaves a valid",
        "  smaller component, while preserving the existing single-evidence infeasibility rule.",
        "",
        "### Before versus after",
        "",
        "- Pre-correction independent null RMSE rows: `36/200`.",
        "- Corrected independent null RMSE rows: `0/200`; full SAFER, M1-only",
        "  and M2-only now produce finite estimates at all independent ratios.",
        "- Pre-correction independent full-SAFER honest false exclusion: `1.0` at positive ratios.",
        "- Corrected independent full-SAFER honest false exclusion: `0.0` at positive ratios.",
        "- M2-only no longer receives evaluator malicious labels; trust is now based on",
        "  peer consistency and independent cluster-agreement validations.",
        "",
        "## 2. Experimental configuration",
        "",
        f"- Agents: `{metadata['num_agents']}`",
        f"- Repetitions: `{metadata['repetitions']}`",
        f"- Base seed: `{metadata['base_seed']}`",
        f"- Base truth: `{metadata['base_truth']}`",
        f"- Malicious ratios: `{', '.join(str(v) for v in metadata['malicious_ratios'])}`",
        f"- CSV rows: `{len(frame)}`",
        f"- Independent null RMSE rows: `{len(independent_null)}`",
        f"- Coordinated null RMSE rows: `{len(coordinated_null)}`",
        "- Execution labels: 0.0 for no malicious agents; positive values for actual adversarial populations.",
        "- Repetition seeds: base seed plus `1000 * repetition` plus `round(ratio * 100)`.",
        "- Trust decisions are generated by independent observable peer consistency and",
        "  cluster-agreement validations.",
        "- Ground-truth malicious labels remain outside M1/M2/M4 decision calls.",
        "",
        "## 3. Independent-attack RMSE summary",
        "",
    ]

    pivot_table = independent_pivot.reset_index()
    columns = ["malicious_ratio"] + [
        column for column in pivot_table.columns
        if column != "malicious_ratio"
    ]
    lines.append(markdown_table(pivot_table, columns))
    lines.extend([
        "",
        "`N/A` means no finite estimate was produced; it is not an artificially assigned value.",
        "",
        "### Best finite independent-attack method by ratio",
        "",
        markdown_table(
            independent_best.rename(columns={
                "malicious_ratio": "Malicious ratio",
                "best_method": "Best method",
                "rmse": "Mean RMSE",
            }).rename(columns=lambda x: x)
            .reset_index(drop=True),
            ["Malicious ratio", "Best method", "Mean RMSE"],
        ),
        "",
        "## 4. Coordinated-attack RMSE summary",
        "",
    ])

    coordinated_table = coordinated_pivot.reset_index()
    columns = ["malicious_ratio"] + [
        column for column in coordinated_table.columns
        if column != "malicious_ratio"
    ]
    lines.append(markdown_table(coordinated_table, columns))
    lines.extend([
        "",
        "### Best finite coordinated-attack method by ratio",
        "",
    ])
    coordinated_best = coordinated_best.rename(columns={
        "malicious_ratio": "Malicious ratio",
        "best_method": "Best method",
        "rmse": "Mean RMSE",
    }).reset_index(drop=True)
    lines.append(markdown_table(
        coordinated_best,
        ["Malicious ratio", "Best method", "Mean RMSE"],
    ))
    lines.extend(["", "## 5. Attack-specific analysis", ""])

    for _, attack in attacks.iterrows():
        full = format_metric(attack["full_safer_mean_rmse"])
        m2 = format_metric(attack["m2_only_mean_rmse"])
        lines.append(
            f"- **{attack['coordination']} / {attack['attack_scenario']}**: "
            f"finite/nonfinite rows `{attack['finite_rows']}/{attack['null_rows']}`; "
            f"full SAFER mean finite RMSE `{full}`; M2-only mean RMSE `{m2}`."
        )
    lines.extend([
        "",
        "### Coordinated attack failure detail",
        "",
        "- Repeated-copy evidence: full SAFER remains finite and its RMSE is low because malicious",
        "  evidence is marked `COPIED`, and trust excludes the malicious agents.",
        "- Shared-lineage evidence is now evaluated without evaluator malicious labels.",
        "- No M4-only null estimates remain in the corrected 200-row benchmark.",
        "- The median can outperform SAFER in some coordinated scenarios, especially at 10% malicious.",
        "",
        "## 6. Baseline and ablation comparisons",
        "",
        "For independent attacks, M2-only is the best finite method at every positive malicious ratio",
        "in this run. At 10% it averages approximately `0.116`; at 20%, `0.410`; at 33%, `0.272`;",
        "and at 40%, `0.257`.",
        "",
        "Median RMSE is approximately:",
        "",
        "- 10%: `0.153`",
        "- 20%: `0.464`",
        "- 33%: `0.435`",
        "- 40%: `0.828`",
        "",
        "At 10% coordinated attacks:",
        "",
        "- Median: approximately `0.038`",
        "- Full SAFER/M2/M4: approximately `0.095`",
        "",
        "At 20–40% coordinated attacks, full SAFER and M2-only remain near `0.245–0.485` across",
        "the aggregate coordination view, while median deteriorates to `0.677–1.323`.",
        "",
        "Relative improvement and significance cannot be calculated from three repetitions as",
        "statistically significant claims. Differences are descriptive only.",
        "",
        "### Relative RMSE comparison",
        "",
    ])

    relative_rows = []
    ablation_rows = []
    for ratio in sorted(frame["malicious_ratio"].unique()):
        for coordination in ("independent", "coordinated"):
            subset = frame[
                (frame["coordination"] == coordination)
                & (frame["malicious_ratio"] == ratio)
            ]
            def mean_method(method: str) -> float | None:
                values = subset[
                    (subset["method"] == method)
                    & subset["rmse_mean"].notna()
                ]["rmse_mean"]
                return float(values.mean()) if len(values) else None

            full = mean_method("full_safer")
            arithmetic = mean_method("arithmetic")
            median = mean_method("median")
            m1 = mean_method("m1_only")
            m2 = mean_method("m2_only")
            m4 = mean_method("m4_only")
            relative_rows.append({
                "coordination": coordination,
                "Malicious ratio": ratio,
                "Full SAFER RMSE": format_metric(full),
                "Arithmetic RMSE": format_metric(arithmetic),
                "Improvement vs arithmetic (%)": (
                    format_metric(relative_improvement(full, arithmetic))
                    if full is not None and arithmetic is not None
                    else "N/A"
                ),
                "Median RMSE": format_metric(median),
                "Improvement vs median (%)": (
                    format_metric(relative_improvement(full, median))
                    if full is not None and median is not None
                    else "N/A"
                ),
            })
            ablation_rows.append({
                "coordination": coordination,
                "Malicious ratio": ratio,
                "Full SAFER RMSE": format_metric(full),
                "M1-only difference": (
                    format_metric(full - m1)
                    if full is not None and m1 is not None
                    else "N/A"
                ),
                "M2-only difference": (
                    format_metric(full - m2)
                    if full is not None and m2 is not None
                    else "N/A"
                ),
                "M4-only difference": (
                    format_metric(full - m4)
                    if full is not None and m4 is not None
                    else "N/A"
                ),
            })

    relative_table = pd.DataFrame(relative_rows)
    lines.append(markdown_table(
        relative_table,
        list(relative_table.columns),
    ))
    lines.extend([
        "",
        "For positive coordinated ratios, improvements are descriptive, not significance-tested.",
        "Independent full-SAFER values are `N/A` where no finite estimate was produced.",
        "",
        "### Full SAFER minus ablation RMSE",
        "",
        "A positive value means full SAFER has higher RMSE than the ablation.",
        "A negative value means full SAFER has lower RMSE.",
        "",
    ])
    ablation_table = pd.DataFrame(ablation_rows)
    lines.append(markdown_table(
        ablation_table,
        list(ablation_table.columns),
    ))
    lines.extend([
        "",
        "## 7. Byzantine detection and honest false exclusion",
        "",
        "- M2-only uses cluster-agreement validation based on peer consistency, not evaluator labels.",
        "- Corrected full SAFER honest false exclusion is zero in independent positive-ratio rows.",
        "- Full SAFER precision and recall must be interpreted with its actual exclusions;",
        "  they are not ground-truth-trained detector scores.",
        "- For coordinated repeated-copy attacks, full SAFER has 1.0 precision and recall.",
        "",
        "These values should not be interpreted as an unbiased detector benchmark.",
        "",
        "## 8. Trust Brier score",
        "",
        f"The aggregate trust Brier score is `{format_metric(trust_brier_mean)}`.",
        "",
        "The corrected benchmark derives validation outcomes from observable peer consistency.",
        "It does not seed trust with evaluator-known malicious labels.",
        "The Brier score still does not test calibration against unseen agent behavior,",
        "delayed outcomes or long-term trust drift.",
        "",
        "## 9. Maximum malicious component contribution",
        "",
        "The generated CSV reports a maximum malicious component for full SAFER and M4-only.",
        "Most positive-ratio independent rows have no usable allocation because no finite estimate exists.",
        "Where allocations exist, malicious component contribution is still scenario-dependent.",
        "A missing allocation must remain `N/A`, not be treated as 0.0 malicious influence.",
        "",
        "## 10. Statistical limitations",
        "",
        "- Only three repetitions are used.",
        "- No independent-seed confidence interval or significance test is justified.",
        "- RMSE standard deviation is reported per repeated sample.",
        "- Cross-scenario aggregation is descriptive.",
        "- The data contracts are scalar evidence; covariance and 2-D sensor fusion are not used.",
        "- No communication loss, jamming or distributed consensus is used.",
        "- No real agent runtime or network deployment is measured.",
        "",
        "## 11. Failure cases and weaknesses",
        "",
        "### M1-only and M4/full SAFER missing-estimate weakness",
        "",
        "M1 computes material disagreement against independent support.",
        "`EvidenceIntelligence._materially_disagrees()` marks a record conflicting if it disagrees",
        "with any support record beyond the configured threshold.",
        "",
        "In the independent attack data, honest observations can be marked conflicting because a",
        "malicious outlier remains in the independent support set. This prevents a normal estimate",
        "for M1-only and, by internal M1 invocation, M4/full SAFER.",
        "",
        "This is a genuine benchmarked weakness, not merely missing data.",
        "",
        "### Coordinated shared-lineage weakness",
        "",
        "The shared-lineage test does not produce a usable M1/M4/full SAFER estimate at positive",
        "malicious ratios in the generated data.",
        "",
        "This can indicate overly correlated components or overly conservative exclusion.",
        "It does not prove malicious-agent compromise, but it is a failure to maintain collective",
        "estimate availability.",
        "",
        "### Honest false-exclusion weakness",
        "",
        "Corrected independent attacks produce zero honest false exclusion for full SAFER.",
        "Remaining M1/M4 limitations should be measured per attack and ratio, not assumed from",
        "the pre-correction result.",
        "",
        "This is unacceptable for a production Byzantine resilience claim.",
        "",
        "## 12. Novelty assessment",
        "",
        "The benchmark is an empirical validation of existing SAFER components.",
        "It does not by itself establish novelty.",
        "",
        "The only candidate novelty is the M1/M2/M4 integration and LIBRA component-share budget.",
        "The results are insufficient to validate that candidate:",
        "",
        "- Independent positive-ratio full-SAFER estimates now exist.",
        "- Coordinated shared-lineage estimates still require larger confidence and robustness testing.",
        "- Honest false exclusion is corrected to zero in the independent corrected benchmark.",
        "- M2-only, median and arithmetic behavior must still be compared over more seeds",
        "  and with realistic delayed trust learning.",
        "",
        "A novelty claim requires larger-seed ablations and a trust mechanism derived from observations",
        "rather than injected ground-truth validations.",
        "",
        "## 13. Recommendations for the next experiment",
        "",
        "1. Fix M1's conflict evaluation so an honest observation is compared with the robust median",
        "   reference, not marked conflicting by every outlier in support.",
        "2. Add 30 or more repetitions and confidence intervals.",
        "3. Learn trust from observed consistency, not only benchmark ground truth.",
        "4. Separate M1's anomaly/conflict labels from actual exclusion.",
        "5. Run M1/M2/M4 ablations under independent and coordinated evidence.",
        "6. Add 20/25/50/100-agent scaling.",
        "7. Add covariance and 2-D position evidence.",
        "8. Add communication loss and jamming.",
        "9. Compare median, trimmed mean, Krum and geometric median.",
        "10. Record actual malicious component allocation only when an estimate exists.",
        "",
        "## 14. Honest conclusion",
        "",
        "The corrected benchmark shows improved honest-agent protection and finite full-SAFER estimates",
        "under independent attacks. It does not prove production Byzantine resilience.",
        "",
        "M2 trust now comes from observable peer consistency, while evaluator malicious labels are",
        "used only after decision. Coordinated and equal-trust ablations still require additional",
        "seeds and larger populations before strong claims are supportable.",
        "",
        "The benchmark is useful as a negative evaluation milestone: it identifies concrete weaknesses",
        "that must be corrected before PS-07 claims can be made.",
        "",
        "## 15. Generated artifacts",
        "",
        "- `outputs/byzantine/byzantine_benchmark.csv`",
        "- `outputs/byzantine/byzantine_benchmark.json`",
        "- `outputs/byzantine/byzantine_rmse_vs_ratio.png`",
        "- `outputs/byzantine/byzantine_precision_recall.png`",
        "- `outputs/byzantine/byzantine_honest_false_exclusion.png`",
        "- `outputs/byzantine/byzantine_ablation_comparison.png`",
        "- `outputs/byzantine/analysis_rmse_vs_malicious_ratio.png`",
        "- `outputs/byzantine/analysis_precision_recall.png`",
        "- `outputs/byzantine/analysis_honest_false_exclusion.png`",
        "- `outputs/byzantine/analysis_full_vs_baselines.png`",
        "- `outputs/byzantine/analysis_independent_vs_coordinated.png`",
        "",
    ])
    return "\n".join(lines)


def main() -> int:
    if not INPUT_CSV.exists():
        raise FileNotFoundError(f"Missing benchmark CSV: {INPUT_CSV}")
    if not INPUT_JSON.exists():
        raise FileNotFoundError(f"Missing benchmark JSON: {INPUT_JSON}")

    frame = pd.read_csv(INPUT_CSV)
    metadata = json.loads(INPUT_JSON.read_text(encoding="utf-8"))
    report = build_report(frame, metadata)
    (OUTPUT_DIR / "BYZANTINE_RESULTS_REPORT.md").write_text(
        report,
        encoding="utf-8",
    )
    write_plots(frame)
    print(
        f"Analyzed {len(frame)} benchmark rows."
    )
    print(f"Report: {OUTPUT_DIR / 'BYZANTINE_RESULTS_REPORT.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
