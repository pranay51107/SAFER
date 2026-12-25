"""Canonical Module A sensor observation model."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from shared.config.simulation import AgentSensorType


class Observation(BaseModel):
    """A timestamped, uncertainty-aware observation from one Module A sensor."""

    model_config = ConfigDict(extra="forbid")

    timestamp: StrictInt = Field(ge=0)
    agent_id: str = Field(min_length=1)
    sensor_type: AgentSensorType
    target_id: str | None = None
    x: float
    y: float
    confidence: float = Field(ge=0.0, le=1.0)
    covariance: list[list[float]]
    uncertainty: float = Field(ge=0.0)
    observation_id: str | None = None

    @field_validator("agent_id")
    @classmethod
    def validate_agent_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("agent_id must not be empty.")
        return value

    @field_validator("target_id")
    @classmethod
    def validate_target_id(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("target_id must not be empty.")
        return value

    @field_validator("x", "y", "confidence", "uncertainty")
    @classmethod
    def validate_finite_scalars(cls, value: float) -> float:
        if not math.isfinite(float(value)):
            raise ValueError("Observation numeric fields must be finite.")
        return float(value)

    @field_validator("observation_id")
    @classmethod
    def validate_observation_id(cls, value: str | None) -> str | None:
        if value is not None:
            value = value.strip()
            if not value:
                raise ValueError("observation_id must not be empty.")
        return value

    @field_validator("covariance")
    @classmethod
    def validate_covariance(cls, covariance: list[list[float]]) -> list[list[float]]:
        if len(covariance) != 2:
            raise ValueError("covariance must be a 2x2 matrix.")
        if any(len(row) != 2 for row in covariance):
            raise ValueError("covariance must be a 2x2 matrix.")

        cleaned: list[list[float]] = []
        for row in covariance:
            cleaned_row: list[float] = []
            for entry in row:
                entry_float = float(entry)
                if not math.isfinite(entry_float):
                    raise ValueError("covariance entries must be finite.")
                cleaned_row.append(entry_float)
            cleaned.append(cleaned_row)

        tolerance = 1e-12
        c00, c01 = cleaned[0]
        c10, c11 = cleaned[1]
        if c00 < -tolerance or c11 < -tolerance:
            raise ValueError("covariance diagonal entries must be non-negative.")
        if not math.isclose(c01, c10, rel_tol=1e-9, abs_tol=tolerance):
            raise ValueError("covariance must be symmetric.")
        determinant = c00 * c11 - c01 * c10
        if determinant < -tolerance:
            raise ValueError("covariance must be positive semidefinite.")

        return cleaned

    @model_validator(mode="after")
    def validate_uncertainty_consistency(self) -> "Observation":
        if not self.is_valid():
            raise ValueError("Observation contains invalid values.")
        return self

    def model_post_init(self, __context: Any) -> None:
        if self.observation_id is None:
            identity = {
                "timestamp": self.timestamp,
                "agent_id": self.agent_id,
                "sensor_type": self.sensor_type,
                "target_id": self.target_id,
                "x": round(self.x, 12),
                "y": round(self.y, 12),
                "confidence": round(self.confidence, 12),
                "covariance": [
                    [round(value, 12) for value in row]
                    for row in self.covariance
                ],
                "uncertainty": round(self.uncertainty, 12),
            }
            payload = json.dumps(identity, sort_keys=True, separators=(",", ":"))
            digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
            self.observation_id = f"obs_{digest}"

    def to_dict(self) -> dict[str, Any]:
        """Serialize the complete Module A observation."""
        return {
            "timestamp": self.timestamp,
            "agent_id": self.agent_id,
            "sensor_type": self.sensor_type,
            "target_id": self.target_id,
            "x": self.x,
            "y": self.y,
            "confidence": self.confidence,
            "covariance": [list(row) for row in self.covariance],
            "uncertainty": self.uncertainty,
            "observation_id": self.observation_id,
        }

    def to_shared_observation_dict(self) -> dict[str, Any]:
        """Serialize only the canonical nested shared-observation fields.

        The observation ID belongs to Module A and is deliberately excluded.
        Cross-module trust is not represented here and remains None.
        """
        return {
            "target_id": self.target_id,
            "x": self.x,
            "y": self.y,
            "confidence": self.confidence,
            "uncertainty": self.uncertainty,
            "covariance": [list(row) for row in self.covariance],
        }

    def is_valid(self) -> bool:
        """Return whether all scalar and covariance values are finite and valid."""
        try:
            if not isinstance(self.timestamp, int) or isinstance(self.timestamp, bool):
                return False
            if self.timestamp < 0:
                return False
            if not self.agent_id.strip():
                return False
            if self.sensor_type not in ("optical", "thermal", "radar"):
                return False
            if not math.isfinite(float(self.x)) or not math.isfinite(float(self.y)):
                return False
            if not math.isfinite(float(self.confidence)):
                return False
            if not 0.0 <= float(self.confidence) <= 1.0:
                return False
            if not math.isfinite(float(self.uncertainty)):
                return False
            if float(self.uncertainty) < 0.0:
                return False
            if len(self.covariance) != 2:
                return False
            if any(len(row) != 2 for row in self.covariance):
                return False

            c00, c01 = self.covariance[0]
            c10, c11 = self.covariance[1]
            for entry in (c00, c01, c10, c11):
                if not math.isfinite(float(entry)):
                    return False
            if c00 < 0.0 or c11 < 0.0:
                return False
            if not math.isclose(c01, c10, rel_tol=1e-9, abs_tol=1e-12):
                return False
            if c00 * c11 - c01 * c10 < -1e-12:
                return False
            return True
        except (AttributeError, TypeError, ValueError):
            return False
