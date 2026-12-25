"""Standardized shared JSON state schema for cross-module integration.

Shared by all AICUXORA 2027 PS-07 modules (Modules A, B, C, D, and E).

Canonical JSON payload produced by Module A:
{
  "simulation_id": "sim_001",
  "timestamp": 10,
  "agent_id": "agent_01",
  "agent_type": "optical",
  "position": {"x": 25.4, "y": 40.2},
  "observation": {
    "target_id": "target_01",
    "x": 28.5,
    "y": 42.1,
    "confidence": 0.91,
    "uncertainty": 0.35,
    "covariance": [[0.25, 0.0], [0.0, 0.25]]
  },
  "neighbors": [],
  "trust_score": null,
  "health_status": "active"
}

Ownership rules:
- `trust_score`: MUST remain `null` when emitted by Module A. Module B supplies it.
- `neighbors`: Remains `[]` unless populated externally via Module C's interface.
- `observation`: May be `null` when an agent produced no observation at that timestamp.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Sequence

from pydantic import BaseModel, Field, field_validator

from backend.sensors.observation import Observation

AgentType = Literal["optical", "thermal", "radar"]
HealthStatus = Literal["active", "degraded", "offline"]


class Position2D(BaseModel):
    """2D Cartesian coordinates in simulation world units."""

    x: float
    y: float

    @field_validator("x", "y")
    @classmethod
    def check_finite(cls, value: float) -> float:
        import math

        if not math.isfinite(value):
            raise ValueError(f"Coordinate must be finite, got {value}.")
        return round(float(value), 4)


class SharedObservation(BaseModel):
    """Standardized noisy sensor observation nested inside `SharedAgentState`."""

    target_id: Optional[str] = None
    x: float
    y: float
    confidence: float = Field(ge=0.0, le=1.0)
    uncertainty: float = Field(ge=0.0)
    covariance: List[List[float]]

    @field_validator("x", "y", "confidence", "uncertainty")
    @classmethod
    def check_finite_scalars(cls, value: float) -> float:
        import math

        if not math.isfinite(value):
            raise ValueError(f"Observation numeric field must be finite, got {value}.")
        return round(float(value), 4)

    @field_validator("covariance")
    @classmethod
    def check_covariance_shape(cls, cov: List[List[float]]) -> List[List[float]]:
        import math

        if len(cov) != 2 or len(cov[0]) != 2 or len(cov[1]) != 2:
            raise ValueError("covariance must be a 2x2 matrix.")
        cleaned: List[List[float]] = []
        for row in cov:
            cleaned_row: List[float] = []
            for val in row:
                fval = float(val)
                if not math.isfinite(fval):
                    raise ValueError(f"covariance entries must be finite, got {val}.")
                cleaned_row.append(round(fval, 6))
            cleaned.append(cleaned_row)
        return cleaned

    def to_observation(
        self,
        *,
        timestamp: int,
        agent_id: str,
        sensor_type: str,
        observation_id: Optional[str] = None,
    ) -> Observation:
        """Convert this shared schema block back into a core `Observation` object."""
        kwargs: Dict[str, Any] = {
            "timestamp": timestamp,
            "agent_id": agent_id,
            "sensor_type": sensor_type,
            "target_id": self.target_id,
            "x": self.x,
            "y": self.y,
            "confidence": self.confidence,
            "covariance": self.covariance,
            "uncertainty": self.uncertainty,
        }
        if observation_id is not None:
            kwargs["observation_id"] = observation_id
        return Observation(**kwargs)


class SharedAgentState(BaseModel):
    """Canonical cross-module state exchange record."""

    simulation_id: str = Field(min_length=1)
    timestamp: int = Field(ge=0)
    agent_id: str = Field(min_length=1)
    agent_type: AgentType
    position: Position2D
    observation: Optional[SharedObservation] = None
    neighbors: List[str] = Field(default_factory=list)
    trust_score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    health_status: HealthStatus = "active"


def build_shared_state(
    *,
    simulation_id: str,
    timestamp: int,
    agent_id: str,
    agent_type: AgentType,
    x: float,
    y: float,
    observation: Optional[Observation] = None,
    neighbors: Optional[Sequence[str]] = None,
    health_status: HealthStatus = "active",
    trust_score: Optional[float] = None,
) -> SharedAgentState:
    """Create a validated `SharedAgentState` instance.

    Note: Module A always passes `trust_score=None`. Only external Module B
    adapters should ever populate `trust_score`.
    """
    shared_obs = (
        SharedObservation(**observation.to_shared_observation_dict())
        if observation is not None
        else None
    )
    return SharedAgentState(
        simulation_id=simulation_id,
        timestamp=timestamp,
        agent_id=agent_id,
        agent_type=agent_type,
        position=Position2D(x=x, y=y),
        observation=shared_obs,
        neighbors=list(neighbors) if neighbors is not None else [],
        trust_score=trust_score,
        health_status=health_status,
    )


def build_shared_states_from_observations(
    *,
    simulation_id: str,
    timestamp: int,
    agent_id: str,
    agent_type: AgentType,
    x: float,
    y: float,
    observations: Sequence[Observation],
    neighbors: Optional[Sequence[str]] = None,
    health_status: HealthStatus = "active",
) -> List[SharedAgentState]:
    """Emit one shared state record per observation, or one record with `observation=None`."""
    if not observations:
        return [
            build_shared_state(
                simulation_id=simulation_id,
                timestamp=timestamp,
                agent_id=agent_id,
                agent_type=agent_type,
                x=x,
                y=y,
                observation=None,
                neighbors=neighbors,
                health_status=health_status,
                trust_score=None,
            )
        ]

    return [
        build_shared_state(
            simulation_id=simulation_id,
            timestamp=timestamp,
            agent_id=agent_id,
            agent_type=agent_type,
            x=x,
            y=y,
            observation=obs,
            neighbors=neighbors,
            health_status=health_status,
            trust_score=None,
        )
        for obs in observations
    ]


def to_json_dict(state: SharedAgentState) -> Dict[str, Any]:
    """Serialize a `SharedAgentState` to a JSON-compatible dictionary."""
    if isinstance(state, dict):
        return dict(state)
    return state.model_dump(mode="json")


def to_json_str(state: SharedAgentState, indent: Optional[int] = None) -> str:
    """Serialize a `SharedAgentState` to a JSON string."""
    return state.model_dump_json(indent=indent)


def from_json_dict(data: Dict[str, Any]) -> SharedAgentState:
    """Deserialize and validate a `SharedAgentState` from a dictionary."""
    return SharedAgentState.model_validate(data)


def from_json_str(raw_json: str) -> SharedAgentState:
    """Deserialize and validate a `SharedAgentState` from a JSON string."""
    return SharedAgentState.model_validate_json(raw_json)


def validate_shared_state_payload(payload: Dict[str, Any]) -> SharedAgentState:
    """Validate an untrusted external payload against the canonical schema."""
    return SharedAgentState.model_validate(payload)


def save_shared_states(states: Sequence[SharedAgentState], path: str | Path) -> Path:
    """Write a sequence of validated shared state records to a JSON file."""
    target_path = Path(path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    data = [to_json_dict(state) for state in states]
    target_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return target_path


def load_shared_states(path: str | Path) -> List[SharedAgentState]:
    """Read and validate a sequence of shared state records from a JSON file."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        return [from_json_dict(raw)]
    if not isinstance(raw, list):
        raise ValueError("Expected JSON list or object of SharedAgentState records.")
    return [from_json_dict(item) for item in raw]


def export_json_schema(path: Optional[str | Path] = None) -> Dict[str, Any]:
    """Return (and optionally persist) the standard JSON Schema for `SharedAgentState`."""
    schema = SharedAgentState.model_json_schema()
    if path is not None:
        target_path = Path(path)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(json.dumps(schema, indent=2), encoding="utf-8")
    return schema
