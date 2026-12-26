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


def test_integrated_runner_uses_configured_byzantine_behavior_and_reports_real_progress(tmp_path):
    progress = []
    result = run_integrated_simulation(
        ticks=4,
        jammed=False,
        seed=17,
        num_agents=5,
        byzantine_agents=2,
        progress_callback=progress.append,
        output_dir=tmp_path,
        persistence=PersistenceManager(PersistenceConfig(enabled=False)),
        write_output=False,
        verbose=False,
    )

    byzantine_agents = [agent for agent in result["agents"] if agent["is_byzantine"]]
    assert len(result["agents"]) == 5
    assert len(byzantine_agents) == 2
    assert {agent["sensor_type"] for agent in result["agents"]} == {
        "optical",
        "thermal",
        "radar",
    }
    assert any(
        evidence["metadata"]["source_attack_type"] == "byzantine"
        and evidence["value"] == 900.0
        for evidence in result["evidence"]
    )
    assert {
        "agent_observations",
        "network_communication",
        "evidence_assessment",
        "trust_updates",
        "decision_reconciliation",
    } <= {event["stage"] for event in progress}
    assert progress[-1] == {"current_tick": 4, "stage": "decision_reconciliation"}
    assert list(tmp_path.iterdir()) == []
