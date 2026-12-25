# SAFER Advanced Adversarial and Scalability Results

## Executive summary

This is a synthetic, centralized in-memory stress benchmark.
It does not demonstrate real distributed consensus or production Byzantine fault tolerance.

## Experimental configuration

- Populations: [10, 25, 50, 100]
- Malicious ratios: [0.0, 0.2, 0.4, 0.6]
- Attack scenarios: 6
- Scenario names: independent_position, false_target, repeated_copied, coordinated_majority, adaptive_attacker, colluding_validation
- Methods: 9
- Base seed: 4242
- Adaptive repetitions: False
- Total benchmark rows: 864
- Total execution time: 414.7697 seconds
- Repetition model: each row is a one-repetition or bounded-feasibility run;
  this persistent dataset is not a 20-repetition statistical estimate.

## Limitations

- No real distributed consensus or network transport is used.
- The mesh is not rebuilt in this benchmark; scalability measures central M1/M2/M4 evidence processing.
- M4-only retains M1 assessment internally because LIBRA invokes M1.
- Peak memory uses tracemalloc for Python objects, not OS RSS.
- Trust manipulation is synthetic peer consistency; it is not an authenticated distributed reputation protocol.

## Observed benchmark summary

- Rows: 864
- Null RMSE rows: 12
- Null MAE rows: 12

### Full SAFER mean RMSE by population

- Population 10: 0.390029
- Population 25: 0.104283
- Population 50: 0.124278
- Population 100: 0.090760

### Full SAFER mean runtime and traced memory

- Population 10: 0.059232 seconds, 0.220 MiB traced peak
- Population 25: 0.361221 seconds, 0.536 MiB traced peak
- Population 50: 2.119483 seconds, 1.081 MiB traced peak
- Population 100: 14.736848 seconds, 2.206 MiB traced peak

### Null estimate breakdown

- Population 10, full_safer, false_target at 0.60: 1 null estimate(s)
- Population 10, m1_only, false_target at 0.60: 1 null estimate(s)
- Population 10, m2_only, colluding_validation at 0.60: 1 null estimate(s)
- Population 10, m2_only, coordinated_majority at 0.60: 1 null estimate(s)
- Population 10, m2_only, false_target at 0.60: 1 null estimate(s)
- Population 10, m4_only, false_target at 0.60: 1 null estimate(s)
- Population 25, m2_only, colluding_validation at 0.60: 1 null estimate(s)
- Population 25, m2_only, coordinated_majority at 0.60: 1 null estimate(s)
- Population 50, m2_only, colluding_validation at 0.60: 1 null estimate(s)
- Population 50, m2_only, coordinated_majority at 0.60: 1 null estimate(s)
- Population 100, m2_only, colluding_validation at 0.60: 1 null estimate(s)
- Population 100, m2_only, coordinated_majority at 0.60: 1 null estimate(s)

### Honest false-exclusion means

- full_safer: 0.031250
- m1_only: 0.031250
- m2_only: 0.031250
- m4_only: 0.031250

## Trust manipulation

- Initial trust: 0.500000
- Colluding-positive trust: 0.916667
- After negative validation: 0.500000
- After recovery validation: 0.656250
- Manipulation gain: 0.416667
- Recovery gain: 0.156250
- Peer agreement alone is not proof of correctness.

## Generated artifacts

- `outputs/byzantine/advanced/advanced_benchmark.csv`
- `outputs/byzantine/advanced/advanced_benchmark.json`
- `outputs/byzantine/advanced/ADVANCED_RESULTS_REPORT.md`
- RMSE, precision/recall, false-exclusion, scaling and attack plots.
