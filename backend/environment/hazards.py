"""Static and dynamic environmental hazard models affecting sensor performance."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

import numpy as np

from shared.config.simulation import HazardType


@dataclass
class EnvironmentalHazard:
    """Represents a circular environmental interference or occlusion zone."""

    hazard_id: str
    hazard_type: HazardType
    position: np.ndarray
    radius: float
    intensity: float  # 0.0 to 1.0
    moving: bool = False
    velocity: np.ndarray = field(default_factory=lambda: np.zeros(2, dtype=np.float64))
    history: List[Tuple[int, float, float]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.position = np.asarray(self.position, dtype=np.float64).reshape(2)
        self.velocity = np.asarray(self.velocity, dtype=np.float64).reshape(2)
        self.radius = float(max(0.5, self.radius))
        self.intensity = float(np.clip(self.intensity, 0.0, 1.0))

    def step(
        self,
        dt: float,
        grid_width: float,
        grid_height: float,
        rng: np.random.Generator,
        timestamp: int,
    ) -> None:
        """Advance moving hazard position and record history."""
        if self.moving:
            speed = float(np.linalg.norm(self.velocity))
            if speed > 1e-6:
                heading = float(np.arctan2(self.velocity[1], self.velocity[0]))
                heading += float(rng.normal(0.0, 0.08))
                self.velocity = np.array([np.cos(heading) * speed, np.sin(heading) * speed], dtype=np.float64)
            self.position = self.position + self.velocity * dt
            margin = max(4.0, self.radius * 0.4)
            if self.position[0] < margin:
                self.position[0] = margin
                self.velocity[0] = abs(self.velocity[0])
            elif self.position[0] > grid_width - margin:
                self.position[0] = grid_width - margin
                self.velocity[0] = -abs(self.velocity[0])
            if self.position[1] < margin:
                self.position[1] = margin
                self.velocity[1] = abs(self.velocity[1])
            elif self.position[1] > grid_height - margin:
                self.position[1] = grid_height - margin
                self.velocity[1] = -abs(self.velocity[1])

        self.history.append((timestamp, float(self.position[0]), float(self.position[1])))

    def influence_at(self, point: np.ndarray) -> float:
        """Return smooth hazard intensity in [0, intensity] at a given 2D point."""
        dist = float(np.linalg.norm(np.asarray(point, dtype=np.float64) - self.position))
        if dist >= self.radius:
            return 0.0
        # Smooth radial falloff toward boundary
        return self.intensity * (1.0 - 0.55 * (dist / self.radius))

    def intersects_segment(self, start: np.ndarray, end: np.ndarray) -> bool:
        """Return True if the line segment [start, end] passes through this hazard circle."""
        p = np.asarray(start, dtype=np.float64)
        q = np.asarray(end, dtype=np.float64)
        pq = q - p
        denom = float(np.dot(pq, pq))
        if denom < 1e-12:
            return float(np.linalg.norm(p - self.position)) <= self.radius
        t = float(np.clip(np.dot(self.position - p, pq) / denom, 0.0, 1.0))
        closest = p + t * pq
        return float(np.linalg.norm(closest - self.position)) <= self.radius

    def to_dict(self) -> Dict[str, Any]:
        """Serialize hazard state for logging, evaluation, and dashboard rendering."""
        return {
            "hazard_id": self.hazard_id,
            "hazard_type": self.hazard_type,
            "x": round(float(self.position[0]), 4),
            "y": round(float(self.position[1]), 4),
            "radius": round(self.radius, 4),
            "intensity": round(self.intensity, 4),
            "moving": self.moving,
            "vx": round(float(self.velocity[0]), 4),
            "vy": round(float(self.velocity[1]), 4),
        }


def create_default_hazards(
    num_hazards: int,
    moving_count: int,
    grid_width: float,
    grid_height: float,
    rng: np.random.Generator,
    enable_occlusion: bool = True,
) -> List[EnvironmentalHazard]:
    """Create a diverse set of static and moving environmental hazards."""
    if num_hazards <= 0:
        return []

    cycle: List[HazardType] = (
        ["visibility_degradation", "thermal_interference", "occlusion", "radar_clutter"]
        if enable_occlusion
        else ["visibility_degradation", "thermal_interference", "radar_clutter"]
    )
    hazards: List[EnvironmentalHazard] = []

    for i in range(num_hazards):
        hazard_type = cycle[i % len(cycle)]
        pos = np.array(
            [
                rng.uniform(0.20 * grid_width, 0.80 * grid_width),
                rng.uniform(0.20 * grid_height, 0.80 * grid_height),
            ],
            dtype=np.float64,
        )
        radius = float(rng.uniform(10.0, 15.0))
        intensity = float(rng.uniform(0.55, 0.85))
        moving = i >= (num_hazards - moving_count)
        if moving:
            angle = float(rng.uniform(0.0, 2.0 * np.pi))
            speed = float(rng.uniform(0.25, 0.55))
            vel = np.array([np.cos(angle) * speed, np.sin(angle) * speed], dtype=np.float64)
        else:
            vel = np.zeros(2, dtype=np.float64)

        hazard = EnvironmentalHazard(
            hazard_id=f"hazard_{i + 1:02d}",
            hazard_type=hazard_type,
            position=pos,
            radius=radius,
            intensity=intensity,
            moving=moving,
            velocity=vel,
        )
        hazard.history.append((0, float(hazard.position[0]), float(hazard.position[1])))
        hazards.append(hazard)

    return hazards
