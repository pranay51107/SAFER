# SAFER PS-07

SAFER is a Python research prototype for resilient multi-agent cooperative
intelligence. It combines heterogeneous sensing, uncertainty-aware fusion,
evidence intelligence, dynamic trust, component-budgeted reconciliation,
simulated mesh communication, a Streamlit dashboard, and benchmark exports.

## Application structure

- `frontend/dashboard/` — Streamlit application and dashboard components.
- `backend/` — agents, sensors, fusion, evidence, trust, reconciliation,
  simulation and integration implementations.
- `network/mesh/` — simulated mesh delivery, loss, delay and jamming.
- `evaluation/benchmarks/` — controlled and advanced benchmark implementations.
- `shared/config/` — shared simulation configuration.
- `experiments/scripts/` — experiment and benchmark CLI scripts.
- `tests/unit/` and `tests/integration/` — focused unit and integration tests.
- `backend/persistence/` — optional local MongoDB persistence.
- `backend/api/` — versioned FastAPI service, native JWT authentication, RBAC, and scoped run APIs.
- `frontend/web/` — Vite + React + TypeScript web client. The Streamlit dashboard is retained.

## Web platform

The new web client and FastAPI service run alongside the original Streamlit
dashboard; they do not replace or delete it. The React application uses native email/password login. The FastAPI API issues
short-lived signed access tokens, hashes passwords with Argon2, and loads active
roles and organization membership from MongoDB. MongoDB and a native JWT secret
must be configured before authenticated use; missing configuration is reported
as unavailable and is never replaced with demo records.

For local development, create local-only environment files from the examples,
configure MongoDB and native authentication, and run these commands from the repository root:

```powershell
Copy-Item .env.example .env
Copy-Item frontend/web/.env.example frontend/web/.env
python -m uvicorn backend.api.app:app --reload --env-file .env --host 127.0.0.1 --port 8000
```

In another terminal:

```powershell
Set-Location frontend/web
npm.cmd ci
npm.cmd run dev
```

The API health check is `http://localhost:8000/healthz`; readiness remains
`503` until the native JWT secret and API database are configured. The React client runs at
`http://localhost:5173`. Required provider, database, role, and deployment setup
is documented in [DEPLOYMENT.md](./DEPLOYMENT.md).

The web simulation request executes the existing seeded Module C mesh to
SAFEREngine demonstration; it does not claim that this endpoint executes the
full Module A-to-Module E live dashboard pipeline. Run creation is explicit,
asynchronous, idempotency-keyed, and scoped to the authenticated owner and
organization. Historical records without verified ownership are not exposed
through the new API. This migration does not remove or change the Streamlit
dashboard workflow.

## Web API surface

The `/api/v1` service exposes authenticated profile/permissions, dashboard,
agents, trust, evidence, validation, decision, network, simulation, experiment,
report, and administrator-account routes. The machine-readable OpenAPI
document is available at `/openapi.json` outside production. Administrator
invitations are native, one-time setup tokens stored as hashes in `safer_api_users`.
The administrator role is provisioned through the bootstrap endpoint. The administrator role
does not grant access to evidence or simulation APIs.

## Requirements

- Python 3.11 or newer
- Node.js 22.12 or newer for the React client
- Windows, Linux or macOS

Install dependencies:

```powershell
python -m pip install -r requirements.txt
```

## Run the Module A simulation

```powershell
python main.py --sim-id demo_module_a_seed42 --seed 42 --steps 50 --agents 10 --targets 5 --hazards 3 --output-dir outputs/demo_runs/module_a_seed42
```

## Run the integrated SAFER terminal demonstration

```powershell
python run_integrated.py --ticks 10 --seed 42 --output-dir outputs/demo_runs/integrated_seed42
```

This runs Module C mesh delivery into the SAFEREngine and prints reconciliation
and trust state information. Both example commands use fresh output directories;
choose new paths for additional runs to avoid replacing historical artifacts.

## Run the dashboard

```powershell
python -m streamlit run frontend/dashboard/app.py --server.headless true --server.port 8501
```

Open `http://localhost:8501`.

The dashboard uses actual Module A and Module C simulation outputs plus Module B
trust and reconciliation state. It is a local snapshot/dashboard, not a real
distributed peer-to-peer consensus deployment.

## Run benchmarks

Standard Module A experiments:

```powershell
python experiments/scripts/run_experiments.py
```

Byzantine benchmark:

```powershell
python experiments/scripts/run_byzantine_benchmark.py --agents 10 --repetitions 3 --seed 42
```

Advanced adversarial and scalability benchmark:

```powershell
python experiments/scripts/run_advanced_byzantine_benchmark.py --repetitions 1 --no-adaptive-repetitions --populations 10 25 50 100 --seed 4242
```

The advanced run is computationally expensive. The included persistent outputs
were produced with a bounded 1-repetition subset.

## MongoDB persistence

Persistence is disabled by default. Local MongoDB setup is documented in
`MONGODB_SETUP.md`.

Enable it in `.env` or the process environment:

```text
MONGODB_URI=mongodb://localhost:27017/
MONGODB_DATABASE=safer_db
SAFER_PERSISTENCE_ENABLED=true
SAFER_MONGODB_TIMEOUT_MS=1500
```

For the API, also set `SAFER_API_MONGODB_ENABLED=true`, configure TLS for
production, and supply the native authentication variables described in
[DEPLOYMENT.md](./DEPLOYMENT.md). API run data is written to the dedicated
`safer_api_runs`, `safer_api_users`, and `safer_api_audit` collections. Existing
legacy records are not automatically assigned owners or migrated.

Set `SAFER_PERSISTENCE_ENABLED=false` to run normally without MongoDB.
Unavailable MongoDB never changes simulation, trust, evidence or reconciliation
behaviour.

## Test

```powershell
python -m pytest -q
```

React checks:

```powershell
Set-Location frontend/web
npm.cmd test
npm.cmd run build
```

## Outputs

- `outputs/simulation_data/` — Module A observations, ground truth and shared states
- `outputs/metrics/` — Module A and experiment metrics
- `outputs/plots/` — static Matplotlib plots
- `outputs/byzantine/` — Byzantine benchmark artifacts
- `outputs/byzantine/advanced/` — advanced adversarial and scaling artifacts
- `outputs/final/` — final technical report and demo guide

## Architecture limits

- SAFEREngine reconciliation is centralized in one process.
- The mesh is a deterministic in-process simulation.
- M2 cluster agreement is corroboration only and does not establish positive
  trust; negative peer disagreement can contribute evidence.
- Independent-evidence trust updates require accepted, M1-normal observations
  from distinct agents and sensor modalities, with separate evidence lineage
  and reference clusters. This is not cryptographic proof of correctness;
  coordinated agents can still collude using distinct-looking sources.
- Cluster agreement is a heuristic, not cryptographic validation.
- Ground-truth malicious labels are evaluator-only.
- Trust state and evidence are in memory.
- No public-key authentication or Sybil resistance is implemented.
- The live Streamlit path constructs typed Module A observations directly; it
  does not round-trip them through the serialized `SharedAgentState` contract.
  The adapter's JSON-compatible export/import helpers and contract tests exist,
  but they are not evidence that the live dashboard uses that serialization
  boundary. The new web API's run endpoint is the distinct Module C-to-engine
  demonstration described above.
- The Module A detection-rate metric can exceed 1.0 in some runs. Its numerator
  counts detected observations while its denominator recomputes in-range
  opportunities using agent positions at the end of the simulation for all
  prior timestamps. The quantities are not currently aligned. This behavior
  was investigated and deliberately not modified in this platform migration;
  treat detection-rate results as unavailable/unreliable until that metric is
  corrected and separately validated.
