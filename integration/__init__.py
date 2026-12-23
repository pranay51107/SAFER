"""Integration package providing the shared JSON state contract and module adapters."""

from .integration_adapter import ModuleIntegrationAdapter
from .shared_state import (
    Position2D,
    SharedAgentState,
    SharedObservation,
    build_shared_state,
    build_shared_states_from_observations,
    export_json_schema,
    from_json_dict,
    from_json_str,
    load_shared_states,
    save_shared_states,
    to_json_dict,
    to_json_str,
    validate_shared_state_payload,
)

__all__ = [
    "ModuleIntegrationAdapter",
    "Position2D",
    "SharedAgentState",
    "SharedObservation",
    "build_shared_state",
    "build_shared_states_from_observations",
    "export_json_schema",
    "from_json_dict",
    "from_json_str",
    "load_shared_states",
    "save_shared_states",
    "to_json_dict",
    "to_json_str",
    "validate_shared_state_payload",
]
