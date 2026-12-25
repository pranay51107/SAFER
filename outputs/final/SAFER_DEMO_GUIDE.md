# SAFER Demo Guide

## Installation

```powershell
python -m pip install -r requirements.txt
```

Python 3.11 or newer is recommended.

## Module A simulation

```powershell
python main.py --steps 50 --agents 10 --targets 5 --hazards 3
```

## Integrated terminal demonstration

```powershell
python run_integrated.py
```

## Streamlit dashboard

```powershell
python -m streamlit run src/dashboard/app.py --server.headless true --server.port 8501
```

Open `http://localhost:8501`.

## Byzantine benchmark

```powershell
python experiments/run_byzantine_benchmark.py --agents 10 --repetitions 3 --seed 42
```

## Advanced benchmark

The bounded persistent subset can be rerun with:

```powershell
python experiments/run_advanced_byzantine_benchmark.py --repetitions 1 --no-adaptive-repetitions --populations 10 25 50 100 --seed 4242
```

The run may take several minutes.

## Tests

```powershell
python -m pytest -q
```

## Primary output locations

- `outputs/simulation_data/`
- `outputs/metrics/`
- `outputs/plots/`
- `outputs/byzantine/`
- `outputs/byzantine/advanced/`
- `outputs/final/`

## Troubleshooting

- If Streamlit is missing, rerun dependency installation.
- If a benchmark appears slow, reduce repetitions or populations.
- `N/A` in a benchmark means no finite estimate was produced. It is not a fake zero.
- The dashboard and network are local simulations, not deployed distributed agents.

## Final verification commands

```powershell
python main.py --steps 4 --agents 5 --targets 2 --hazards 1 --seed 4242 --skip-plots
python run_integrated.py
python -m pytest -q
```
