from __future__ import annotations

import json

from backend.persistence.config import PersistenceConfig
from backend.persistence.manager import PersistenceManager
from run_integrated import run_integrated_simulation


def test_api_runner_payload_is_actual_serializable_and_does_not_export_files(tmp_path):
    result = run_integrated_simulation(
        ticks=3,
        jammed=False,
        seed=17,
        output_dir=tmp_path,
        persistence=PersistenceManager(PersistenceConfig(enabled=False)),
        write_output=False,
        verbose=False,
    )

    encoded = json.dumps(result, allow_nan=False)
    assert json.loads(encoded)["seed"] == 17
    assert len(result["agents"]) == 10
    assert len(result["decisions"]) == 3
    assert result["jamming_enabled"] is False
    assert len(result["network_events"]) == 1
    assert result["network_events"][0]["delivery_status"] == "summary"
    assert list(tmp_path.iterdir()) == []
