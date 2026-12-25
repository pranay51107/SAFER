COLLECTION_NAMES = (
    "agents",
    "observations",
    "evidence",
    "validations",
    "trust_history",
    "network_events",
    "decisions",
    "experiments",
)


INDEXES = {
    "agents": [
        ([("run_id", 1), ("agent_id", 1)], {"unique": True, "name": "run_agent"}),
        ([("agent_id", 1)], {"name": "agent_id"}),
    ],
    "observations": [
        ([("run_id", 1), ("observation_id", 1)], {"unique": True, "name": "run_observation"}),
        ([("run_id", 1), ("timestamp", -1)], {"name": "run_timestamp"}),
    ],
    "evidence": [
        ([("run_id", 1), ("evidence_id", 1)], {"unique": True, "name": "run_evidence"}),
        ([("run_id", 1), ("timestamp", -1)], {"name": "evidence_timestamp"}),
    ],
    "validations": [
        ([("run_id", 1), ("validation_id", 1)], {"unique": True, "name": "run_validation"}),
        ([("run_id", 1), ("timestamp", -1)], {"name": "validation_timestamp"}),
    ],
    "trust_history": [
        ([("run_id", 1), ("agent_id", 1), ("timestamp", -1)], {"name": "run_agent_timestamp"}),
        ([("run_id", 1), ("agent_id", 1)], {"name": "run_agent"}),
    ],
    "network_events": [
        ([("run_id", 1), ("timestamp", -1)], {"name": "run_timestamp"}),
        ([("run_id", 1), ("sender", 1)], {"name": "run_sender"}),
    ],
    "decisions": [
        ([("run_id", 1), ("decision_id", 1)], {"unique": True, "name": "run_decision"}),
        ([("run_id", 1), ("logical_timestamp", -1)], {"name": "run_logical_timestamp"}),
    ],
    "experiments": [
        ([("run_id", 1)], {"unique": True, "name": "run_id"}),
        ([("experiment_name", 1), ("created_at", -1)], {"name": "experiment_created"}),
    ],
}
