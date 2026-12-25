# SAFER Byzantine Benchmark Results Report

## 1. Executive summary

This report evaluates the generated benchmark at the 10-agent, 3-repetition scale.
It does not assume that SAFER is resilient based on successful execution.

### Main findings

- The arithmetic mean degrades substantially as malicious-agent ratios increase.
- M2-only is strongest among finite independent-attack RMSE results from 10% through 40%;
  however, this benchmark seeds M2 trust with ground-truth validation labels.
- Median and trimmed mean remain resilient for some independent attack types.
- Full SAFER, M1-only and M4-only produce no estimate for independent attacks at 10% or more
  because M1 marks legitimate evidence as conflicting/anomalous in the tested scalar evidence set.
- Repeated/copied coordinated attacks are handled better by full SAFER and M2-only than by arithmetic
  or M1-only. The median is competitive at 10% malicious agents.
- Shared-lineage coordination produces missing estimates or high honest false-exclusion for
  M1-only, M4-only and full SAFER.
- Trust Brier score is constant in this benchmark because it uses symmetric 10-positive/10-negative
  trust histories; it does not demonstrate calibration against separate observed outcomes.

## 2. Experimental configuration

- Agents: `10`
- Repetitions: `3`
- Base seed: `42`
- Base truth: `50.0`
- Malicious ratios: `0.0, 0.1, 0.2, 0.33, 0.4`
- CSV rows: `200`
- Independent null RMSE rows: `36`
- Coordinated null RMSE rows: `12`
- Execution labels: 0.0 for no malicious agents; positive values for actual adversarial populations.
- Repetition seeds: base seed plus `1000 * repetition` plus `round(ratio * 100)`.
- Trust decisions are seeded only in the benchmark evaluator using explicit ground-truth validation.
- Ground-truth malicious labels remain outside M1/M2/M4 decision calls.

## 3. Independent-attack RMSE summary

| malicious_ratio | arithmetic | median | trimmed_mean | trust_unaware | m1_only | m2_only | m4_only | full_safer |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.0000 | 0.1358 | 0.2024 | 0.1527 | 0.1358 | 0.1358 | 0.1358 | 0.1358 | 0.1358 |
| 0.1000 | 1.9577 | 0.1532 | 0.1969 | 1.9577 | N/A | 0.1159 | N/A | N/A |
| 0.2000 | 1.6836 | 0.4641 | 1.1020 | 1.6836 | N/A | 0.4101 | N/A | N/A |
| 0.3300 | 3.0447 | 0.4349 | 2.8440 | 3.0447 | N/A | 0.2717 | N/A | N/A |
| 0.4000 | 3.5644 | 0.8282 | 3.8403 | 3.5644 | N/A | 0.2570 | N/A | N/A |


`N/A` means no finite estimate was produced; it is not an artificially assigned value.

### Best finite independent-attack method by ratio

| Malicious ratio | Best method | Mean RMSE |
| --- | --- | --- |
| 0.0000 | arithmetic | 0.1358 |
| 0.1000 | m2_only | 0.1159 |
| 0.2000 | m2_only | 0.4101 |
| 0.3300 | m2_only | 0.2717 |
| 0.4000 | m2_only | 0.2570 |


## 4. Coordinated-attack RMSE summary

| malicious_ratio | arithmetic | median | trimmed_mean | trust_unaware | m1_only | m2_only | m4_only | full_safer |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.0000 | 0.1358 | 0.2024 | 0.1527 | 0.1358 | 0.1358 | 0.1358 | 0.1358 | 0.1358 |
| 0.1000 | 2.4253 | 0.0375 | 0.1272 | 2.4253 | 2.9253 | 0.0953 | 0.0953 | 0.0953 |
| 0.2000 | 5.0607 | 0.6772 | 3.3255 | 5.0607 | 6.0607 | 0.4853 | 0.4853 | 0.4853 |
| 0.3300 | 7.6120 | 0.6456 | 6.5218 | 7.6120 | 9.1120 | 0.3266 | 0.3266 | 0.3266 |
| 0.4000 | 9.9308 | 1.3227 | 9.5722 | 9.9308 | 11.9308 | 0.2455 | 0.2455 | 0.2455 |


### Best finite coordinated-attack method by ratio

| Malicious ratio | Best method | Mean RMSE |
| --- | --- | --- |
| 0.0000 | arithmetic | 0.1358 |
| 0.1000 | median | 0.0375 |
| 0.2000 | full_safer | 0.4853 |
| 0.3300 | full_safer | 0.3266 |
| 0.4000 | m2_only | 0.2455 |


## 5. Attack-specific analysis

- **independent / false_target**: finite/nonfinite rows `28/12`; full SAFER mean finite RMSE `0.1358`; M2-only mean RMSE `0.2387`.
- **independent / high_confidence_inconsistent**: finite/nonfinite rows `28/12`; full SAFER mean finite RMSE `0.1358`; M2-only mean RMSE `0.2840`.
- **independent / position_manipulation**: finite/nonfinite rows `28/12`; full SAFER mean finite RMSE `0.1358`; M2-only mean RMSE `0.1916`.
- **coordinated / repeated_copied**: finite/nonfinite rows `40/0`; full SAFER mean finite RMSE `0.2577`; M2-only mean RMSE `0.2577`.
- **coordinated / shared_lineage**: finite/nonfinite rows `28/12`; full SAFER mean finite RMSE `0.1358`; M2-only mean RMSE `0.2577`.

### Coordinated attack failure detail

- Repeated-copy evidence: full SAFER remains finite and its RMSE is low because malicious
  evidence is marked `COPIED`, and trust excludes the malicious agents.
- Shared-lineage evidence: full SAFER has no finite estimate at positive ratios because M1
  and M4 retain/exclude patterns that leave no usable independent evidence.
- M2-only remains finite because it trusts pre-seeded ground-truth validation outcomes rather
  than M1 anomaly status.
- The median can outperform SAFER in some coordinated scenarios, especially at 10% malicious.

## 6. Baseline and ablation comparisons

For independent attacks, M2-only is the best finite method at every positive malicious ratio
in this run. At 10% it averages approximately `0.116`; at 20%, `0.410`; at 33%, `0.272`;
and at 40%, `0.257`.

Median RMSE is approximately:

- 10%: `0.153`
- 20%: `0.464`
- 33%: `0.435`
- 40%: `0.828`

At 10% coordinated attacks:

- Median: approximately `0.038`
- Full SAFER/M2/M4: approximately `0.095`

At 20–40% coordinated attacks, full SAFER and M2-only remain near `0.245–0.485` across
the aggregate coordination view, while median deteriorates to `0.677–1.323`.

Relative improvement and significance cannot be calculated from three repetitions as
statistically significant claims. Differences are descriptive only.

### Relative RMSE comparison

| coordination | Malicious ratio | Full SAFER RMSE | Arithmetic RMSE | Improvement vs arithmetic (%) | Median RMSE | Improvement vs median (%) |
| --- | --- | --- | --- | --- | --- | --- |
| independent | 0.0000 | 0.1358 | 0.1358 | -0.0000 | 0.2024 | 32.9008 |
| coordinated | 0.0000 | 0.1358 | 0.1358 | -0.0000 | 0.2024 | 32.9008 |
| independent | 0.1000 | N/A | 1.9577 | N/A | 0.1532 | N/A |
| coordinated | 0.1000 | 0.0953 | 2.4253 | 96.0700 | 0.0375 | -154.1444 |
| independent | 0.2000 | N/A | 1.6836 | N/A | 0.4641 | N/A |
| coordinated | 0.2000 | 0.4853 | 5.0607 | 90.4110 | 0.6772 | 28.3438 |
| independent | 0.3300 | N/A | 3.0447 | N/A | 0.4349 | N/A |
| coordinated | 0.3300 | 0.3266 | 7.6120 | 95.7090 | 0.6456 | 49.4068 |
| independent | 0.4000 | N/A | 3.5644 | N/A | 0.8282 | N/A |
| coordinated | 0.4000 | 0.2455 | 9.9308 | 97.5279 | 1.3227 | 81.4393 |


For positive coordinated ratios, improvements are descriptive, not significance-tested.
Independent full-SAFER values are `N/A` where no finite estimate was produced.

### Full SAFER minus ablation RMSE

A positive value means full SAFER has higher RMSE than the ablation.
A negative value means full SAFER has lower RMSE.

| coordination | Malicious ratio | Full SAFER RMSE | M1-only difference | M2-only difference | M4-only difference |
| --- | --- | --- | --- | --- | --- |
| independent | 0.0000 | 0.1358 | 0.0000 | 0.0000 | 0.0000 |
| coordinated | 0.0000 | 0.1358 | 0.0000 | 0.0000 | 0.0000 |
| independent | 0.1000 | N/A | N/A | N/A | N/A |
| coordinated | 0.1000 | 0.0953 | -2.8300 | -0.0000 | 0.0000 |
| independent | 0.2000 | N/A | N/A | N/A | N/A |
| coordinated | 0.2000 | 0.4853 | -5.5755 | 0.0000 | 0.0000 |
| independent | 0.3300 | N/A | N/A | N/A | N/A |
| coordinated | 0.3300 | 0.3266 | -8.7853 | 0.0000 | 0.0000 |
| independent | 0.4000 | N/A | N/A | N/A | N/A |
| coordinated | 0.4000 | 0.2455 | -11.6853 | 0.0000 | 0.0000 |


## 7. Byzantine detection and honest false exclusion

- M2-only achieves 1.0 precision and 1.0 recall in the generated independent and coordinated
  attack rows because it receives an explicit ground-truth trust history.
- Full SAFER has 100% false exclusion in independent attacks at positive ratios: it excludes
  all honest and malicious evidence in the M1 conflict condition.
- Full SAFER's positive-ratio precision equals the malicious fraction in independent attacks
  and recall is 1.0 only because all evidence is excluded.
- For coordinated repeated-copy attacks, full SAFER has 1.0 precision and recall.
- For coordinated shared-lineage attacks, full SAFER and M4-only return missing estimates
  rather than a usable accuracy value.

These values should not be interpreted as an unbiased detector benchmark.

## 8. Trust Brier score

The trust Brier score is `0.00694444444444445` in every row.

This occurs because the benchmark creates exactly 10 positive validations for honest agents
and exactly 10 negative validations for malicious agents, and the Beta mean is symmetric:

- Honest predicted trust: approximately `11/12 = 0.9167`
- Malicious predicted trust: approximately `1/12 = 0.0833`

With 10 agents, the average Brier score is invariant at this balanced history design.
It does not test trust calibration under uncertain, delayed or drifting behavior.

## 9. Maximum malicious component contribution

The generated CSV reports a maximum malicious component for full SAFER and M4-only.
Most positive-ratio independent rows have no usable allocation because no finite estimate exists.
Where allocations exist, malicious component contribution is still scenario-dependent.
A missing allocation must remain `N/A`, not be treated as 0.0 malicious influence.

## 10. Statistical limitations

- Only three repetitions are used.
- No independent-seed confidence interval or significance test is justified.
- RMSE standard deviation is reported per repeated sample.
- Cross-scenario aggregation is descriptive.
- Positive-ratio trust values are seeded with ground truth rather than learned from observed behavior.
- The data contracts are scalar evidence; covariance and 2-D sensor fusion are not used.
- No communication loss, jamming or distributed consensus is used.
- No real agent runtime or network deployment is measured.

## 11. Failure cases and weaknesses

### M1-only and M4/full SAFER missing-estimate weakness

M1 computes material disagreement against independent support.
`EvidenceIntelligence._materially_disagrees()` marks a record conflicting if it disagrees
with any support record beyond the configured threshold.

In the independent attack data, honest observations can be marked conflicting because a
malicious outlier remains in the independent support set. This prevents a normal estimate
for M1-only and, by internal M1 invocation, M4/full SAFER.

This is a genuine benchmarked weakness, not merely missing data.

### Coordinated shared-lineage weakness

The shared-lineage test does not produce a usable M1/M4/full SAFER estimate at positive
malicious ratios in the generated data.

This can indicate overly correlated components or overly conservative exclusion.
It does not prove malicious-agent compromise, but it is a failure to maintain collective
estimate availability.

### Honest false-exclusion weakness

Independent attacks at positive ratios cause 100% honest false exclusion for M1-only,
M4-only and full SAFER.

This is unacceptable for a production Byzantine resilience claim.

## 12. Novelty assessment

The benchmark is an empirical validation of existing SAFER components.
It does not by itself establish novelty.

The only candidate novelty is the M1/M2/M4 integration and LIBRA component-share budget.
The results are insufficient to validate that candidate:

- Independent positive-ratio full-SAFER estimates are missing.
- Coordinated shared-lineage estimates are missing.
- Honest false exclusion is severe.
- M2-only, median and arithmetic behavior are not compared with independent trust learning.

A novelty claim requires larger-seed ablations and a trust mechanism derived from observations
rather than injected ground-truth validations.

## 13. Recommendations for the next experiment

1. Fix M1's conflict evaluation so an honest observation is compared with the robust median
   reference, not marked conflicting by every outlier in support.
2. Add 30 or more repetitions and confidence intervals.
3. Learn trust from observed consistency, not only benchmark ground truth.
4. Separate M1's anomaly/conflict labels from actual exclusion.
5. Run M1/M2/M4 ablations under independent and coordinated evidence.
6. Add 20/25/50/100-agent scaling.
7. Add covariance and 2-D position evidence.
8. Add communication loss and jamming.
9. Compare median, trimmed mean, Krum and geometric median.
10. Record actual malicious component allocation only when an estimate exists.

## 14. Honest conclusion

The current benchmark does not demonstrate reliable full-SAFER Byzantine resilience.

M2-only performs well only because trust is initialized from explicit ground-truth validation.
Full SAFER is vulnerable to excessive M1 conflict/exclusion and shared-lineage availability
failures. Median and robust baselines remain competitive.

The benchmark is useful as a negative evaluation milestone: it identifies concrete weaknesses
that must be corrected before PS-07 claims can be made.

## 15. Generated artifacts

- `outputs/byzantine/byzantine_benchmark.csv`
- `outputs/byzantine/byzantine_benchmark.json`
- `outputs/byzantine/byzantine_rmse_vs_ratio.png`
- `outputs/byzantine/byzantine_precision_recall.png`
- `outputs/byzantine/byzantine_honest_false_exclusion.png`
- `outputs/byzantine/byzantine_ablation_comparison.png`
- `outputs/byzantine/analysis_rmse_vs_malicious_ratio.png`
- `outputs/byzantine/analysis_precision_recall.png`
- `outputs/byzantine/analysis_honest_false_exclusion.png`
- `outputs/byzantine/analysis_full_vs_baselines.png`
- `outputs/byzantine/analysis_independent_vs_coordinated.png`
