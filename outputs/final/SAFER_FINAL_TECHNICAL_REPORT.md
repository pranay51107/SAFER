# SAFER Final Technical Report

## 1. Project architecture

SAFER contains five integrated areas:

- Module A: agents, environment, observations, fusion and simulation.
- Module B: M1 evidence intelligence, M2 dynamic trust and M4 LIBRA reconciliation.
- Module C: simulated proximity mesh, jamming, delay and packet loss.
- Module D: Streamlit presentation and mesh/consensus visualization.
- Module E: benchmarks, metrics and reproducible output export.

## 2. Sensor fusion methodology

Module A observations use finite 2x2 covariance matrices. Sensor fusion uses
inverse-covariance weighting with eigenvalue stabilization and variance limits.
Arithmetic and median baselines remain available for comparison.

## 3. M1 evidence intelligence

M1 validates evidence, rejects copied/derived evidence, detects anomalies and
material conflict, and uses robust median consensus for conflict comparison.
Legitimate correlated observations are retained for support rather than being
automatically classified as malicious.

## 4. M2 trust estimation

M2 uses explicit validation records and an initial Beta(1,1) state. Trust is
bounded by the alpha/(alpha+beta) formula.

Trust hardening additions include:

- Self-validation rejection.
- Duplicate validation rejection.
- Duplicate validator-agent rejection.
- Repeated validator-sensor-modality rejection.
- Stale-validation rejection.
- Cluster and lineage overlap checks.
- Explicit accepted-validator and accepted-modality history.
- Trust decay toward Beta(1,1).
- Validation reason and diagnostic recording.

Peer agreement alone is not proof of correctness. A peer agreement signal can
raise trust, but it is conservative and does not receive evaluator malicious labels.

## 5. M4 LIBRA reconciliation

LIBRA builds correlation components from provenance, lineage and reference
clusters. It applies trust weights, caps correlated component share, and
produces explicit exclusion reasons and revisions.

An improvement was added so one usable component can remain available when
larger rejected evidence is present. A single remaining component with only one
usable record can still be `INFEASIBLE` under the existing maximum-share rule.

## 6. Communication model

Module C is an in-process network simulator. It provides:

- Dynamic proximity topology.
- Random packet loss.
- Jamming zones.
- Delay queues.
- Bandwidth/neighbor sampling.
- Throttling.
- Bytes and packet-delivery metrics.

Trust contexts can carry original/delivery timestamps and stale-validation age,
allowing delayed or stale evidence to be rejected where provided.

## 7. Byzantine benchmark results

The corrected benchmark archive and advanced benchmark are stored under
`outputs/byzantine/`.

The advanced bounded benchmark generated 864 rows across 10-, 25-, 50-, and
100-agent populations and ratios of 0%, 20%, 40%, and 60%. It found 12 null
RMSE/MAE rows, concentrated in false-target and 60%-collusion/coordinated
majority configurations.

## 8. Trust manipulation findings

The trust probe demonstrated that colluding positive cluster agreement can raise
trust from 0.500 to 0.916667. Negative validation returned it to 0.500 and
positive recovery returned it to 0.656250.

This proves that peer agreement requires independent modalities and external
source diversity before it can be considered strong corroboration.

## 9. Honest-agent false exclusion

Independent corrected and advanced benchmark data reported 0.031250 mean false
exclusion for the tested M1/M2/M4 methods. This is a substantial improvement
over the original 100% false-exclusion result, but it is not proof that every
coordinated or missing-observation scenario is safe.

## 10. Scalability

Measured in the bounded advanced run:

- 10 agents: 0.059232 seconds, 0.220 MiB traced peak
- 25 agents: 0.361221 seconds, 0.536 MiB traced peak
- 50 agents: 2.119483 seconds, 1.081 MiB traced peak
- 100 agents: 14.736848 seconds, 2.206 MiB traced peak

Runtime increases rapidly, consistent with pairwise correlation and topology
construction. No improved asymptotic complexity is claimed.

## 11. Novelty assessment

Candidate contribution:

- Independent cross-modal/cross-validator trust state hardening.
- Robust-median evidence conflict comparison.
- LIBRA lineage/component budget integration.
- Synthetic mesh evidence delivery and trust recovery.

The benchmark does not establish a production novel consensus theorem.

## 12. Known limitations

- No cryptographic public-key identity is implemented.
- The mesh is simulated, not deployed.
- Evidence and trust are held in memory.
- Sybil identities are prevented only by validator IDs and lineage checks.
- Full 20/10/5 adaptive repetition coverage was computationally infeasible in
  one bounded execution.
- Trust calibration requires longer real observations and independent labels.

## 13. Reproducibility

Run:

```powershell
python experiments/run_byzantine_benchmark.py --agents 10 --repetitions 3 --seed 42
python experiments/run_advanced_byzantine_benchmark.py --repetitions 1 --no-adaptive-repetitions --populations 10 25 50 100 --seed 4242
python -m pytest -q
```

## 14. Final verification

- Complete test suite: `148 passed`
- Dashboard startup: HTTP 200 at the configured Streamlit port
- Main 4-step demo: 15 observations, IC fusion RMSE 1.177 and 7.5412% improvement
  over arithmetic fusion in the final smoke run
- Integrated terminal demo: CONFIDENT reconciliation reached at tick 4
- Trust hardening: repeated-validator, self-validation, stale-validation,
  trust-decay and modality hardening tests passed
