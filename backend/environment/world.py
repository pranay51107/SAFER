"""2D simulated world environment managing targets, hazards, and dynamic conditions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List

import numpy as np

from shared.config.simulation import SimulationConfig
from .hazards import EnvironmentalHazard, create_default_hazards
from .targets import SimulatedTarget, create_default_targets


@dataclass(frozen=True)
class EnvironmentConditions:
    """Global dynamic environmental factors at a single simulation time step."""

    timestamp: int
    visibility_degradation: float  # 0.0 (clear) to 1.0 (heavy fog/dust)
    thermal_interference: float  # 0.0 (clean) to 1.0 (strong heat distortion)
    em_clutter: float  # 0.0 (quiet) to 1.0 (heavy clutter)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "visibility_degradation": round(self.visibility_degradation, 4),
            "thermal_interference": round(self.thermal_interference, 4),
            "em_clutter": round(self.em_clutter, 4),
        }


@dataclass(frozen=True)
class GroundTruthSnapshot:
    """Immutable snapshot of ground truth strictly for simulation, evaluation, and Module E."""

    simulation_id: str
    timestamp: int
    targets: List[Dict[str, Any]]
    hazards: List[Dict[str, Any]]
    conditions: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "simulation_id": self.simulation_id,
            "timestamp": self.timestamp,
            "targets": self.targets,
            "hazards": self.hazards,
            "conditions": self.conditions,
        }


class WorldEnvironment:
    """Manages the 2D coordinate grid, targets, hazards, and dynamic interference."""

    def __init__(self, config: SimulationConfig, rng: np.random.Generator) -> None:
        self.config = config
        self.width = config.grid_width
        self.height = config.grid_height
        self.rng = rng
        self.timestamp = 0

        self.targets: List[SimulatedTarget] = create_default_targets(
            num_targets=config.num_targets,
            stationary_count=config.stationary_target_count,
            grid_width=self.width,
            grid_height=self.height,
            rng=self.rng,
        )
        self.hazards: List[EnvironmentalHazard] = create_default_hazards(
            num_hazards=config.num_hazards,
            moving_count=config.moving_hazard_count,
            grid_width=self.width,
            grid_height=self.height,
            rng=self.rng,
            enable_occlusion=config.enable_occlusion_hazards,
        )
        self.conditions = self._compute_conditions(0)

    def _compute_conditions(self, timestamp: int) -> EnvironmentConditions:
        dyn = self.config.dynamic_environment
        if not dyn.enabled:
            return EnvironmentConditions(
                timestamp=timestamp,
                visibility_degradation=0.0,
                thermal_interference=0.0,
                em_clutter=0.0,
            )

        vis = dyn.base_visibility_degradation + dyn.visibility_wave_amplitude * (
            0.5 + 0.5 * np.sin(2.0 * np.pi * timestamp / dyn.visibility_wave_period)
        )
        therm = dyn.base_thermal_interference + dyn.thermal_wave_amplitude * (
            0.5 + 0.5 * np.sin(2.0 * np.pi * timestamp / dyn.thermal_wave_period + 1.1)
        )
        clutter = dyn.base_em_clutter + dyn.clutter_wave_amplitude * (
            0.5 + 0.5 * np.sin(2.0 * np.pi * timestamp / dyn.clutter_wave_period + 2.3)
        )
        return EnvironmentConditions(
            timestamp=timestamp,
            visibility_degradation=float(np.clip(vis, 0.0, 1.0)),
            thermal_interference=float(np.clip(therm, 0.0, 1.0)),
            em_clutter=float(np.clip(clutter, 0.0, 1.0)),
        )

    def step(self) -> None:
        """Advance targets, hazards, and global conditions by one step."""
        self.timestamp += 1
        for target in self.targets:
            target.step(self.config.dt, self.width, self.height, self.rng, self.timestamp)
        for hazard in self.hazards:
            hazard.step(self.config.dt, self.width, self.height, self.rng, self.timestamp)
        self.conditions = self._compute_conditions(self.timestamp)

    def compute_local_interference(
        self, sensor_pos: np.ndarray, target_pos: np.ndarray
    ) -> Dict[str, float]:
        """Compute effective interference factors along a sensor-target line of sight.

        Returns values in [0, 1] for visibility, thermal, clutter, and occlusion.
        """
        vis = self.conditions.visibility_degradation
        therm = self.conditions.thermal_interference
        clutter = self.conditions.em_clutter
        occlusion = 0.0

        for hazard in self.hazards:
            line_hit = hazard.intersects_segment(sensor_pos, target_pos)
            point_inf = max(hazard.influence_at(sensor_pos), hazard.influence_at(target_pos))
            if line_hit:
                point_inf = max(point_inf, hazard.intensity * 0.75)

            if hazard.hazard_type == "visibility_degradation":
                vis = max(vis, point_inf)
            elif hazard.hazard_type == "thermal_interference":
                therm = max(therm, point_inf)
            elif hazard.hazard_type == "radar_clutter":
                clutter = max(clutter, point_inf)
            elif hazard.hazard_type == "occlusion" and self.config.dynamic_environment.enable_occlusion:
                if line_hit:
                    occlusion = max(occlusion, hazard.intensity)

        return {
            "visibility": float(np.clip(vis, 0.0, 1.0)),
            "thermal": float(np.clip(therm, 0.0, 1.0)),
            "clutter": float(np.clip(clutter, 0.0, 1.0)),
            "occlusion": float(np.clip(occlusion, 0.0, 1.0)),
        }

    def get_ground_truth_snapshot(self) -> GroundTruthSnapshot:
        """Return an immutable dictionary-serializable ground truth snapshot."""
        return GroundTruthSnapshot(
            simulation_id=self.config.simulation_id,
            timestamp=self.timestamp,
            targets=[t.to_dict() for t in self.targets],
            hazards=[h.to_dict() for h in self.hazards],
            conditions=self.conditions.to_dict(),
        )

    def get_target_map(self) -> Dict[str, np.ndarray]:
        """Return a mapping of target_id -> copy of true 2D position (internal simulator use)."""
        return {t.target_id: t.position.copy() for t in self.targets if t.active}

    def clamp_position(self, pos: np.ndarray, margin: float = 0.5) -> np.ndarray:
        """Clamp a 2D coordinate strictly inside the world boundaries."""
        return np.clip(
            np.asarray(pos, dtype=np.float64).reshape(2),
            [margin, margin],
            [self.width - margin, self.height - margin],
        )
