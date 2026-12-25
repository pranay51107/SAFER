"""Ground-truth simulated target models.

Ground truth targets are ONLY accessible to the simulator environment, sensor
observation generator, and evaluation/metrics components. Autonomous agents must
never receive `SimulatedTarget` objects directly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from shared.config.simulation import TargetMotionType


@dataclass
class SimulatedTarget:
    """Represents a synthetic entity moving or residing in the 2D simulation grid."""

    target_id: str
    position: np.ndarray
    velocity: np.ndarray
    motion_type: TargetMotionType = "moving"
    speed: float = 0.85
    target_class: str = "vehicle"
    active: bool = True
    waypoints: List[np.ndarray] = field(default_factory=list)
    current_waypoint_idx: int = 0
    orbit_center: Optional[np.ndarray] = None
    orbit_radius: float = 12.0
    orbit_angle: float = 0.0
    angular_speed: float = 0.04
    history: List[Tuple[int, float, float]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.position = np.asarray(self.position, dtype=np.float64).reshape(2)
        self.velocity = np.asarray(self.velocity, dtype=np.float64).reshape(2)
        self.waypoints = [np.asarray(wp, dtype=np.float64).reshape(2) for wp in self.waypoints]
        if self.orbit_center is not None:
            self.orbit_center = np.asarray(self.orbit_center, dtype=np.float64).reshape(2)

    def step(
        self,
        dt: float,
        grid_width: float,
        grid_height: float,
        rng: np.random.Generator,
        timestamp: int,
    ) -> None:
        """Advance ground-truth target state by one discrete step."""
        if not self.active:
            return

        if self.motion_type == "stationary":
            self.velocity[:] = 0.0
        elif self.motion_type == "circular" and self.orbit_center is not None:
            self.orbit_angle += self.angular_speed * dt
            next_pos = self.orbit_center + self.orbit_radius * np.array(
                [np.cos(self.orbit_angle), np.sin(self.orbit_angle)], dtype=np.float64
            )
            next_pos = np.clip(next_pos, [3.0, 3.0], [grid_width - 3.0, grid_height - 3.0])
            self.velocity = (next_pos - self.position) / max(dt, 1e-6)
            self.position = next_pos
        elif self.motion_type == "patrol" and self.waypoints:
            goal = self.waypoints[self.current_waypoint_idx]
            diff = goal - self.position
            dist = float(np.linalg.norm(diff))
            if dist <= max(1.5, self.speed * dt):
                self.current_waypoint_idx = (self.current_waypoint_idx + 1) % len(self.waypoints)
                goal = self.waypoints[self.current_waypoint_idx]
                diff = goal - self.position
                dist = float(np.linalg.norm(diff))
            if dist > 1e-6:
                self.velocity = (diff / dist) * self.speed
            else:
                self.velocity[:] = 0.0
            self.position = self.position + self.velocity * dt
            self._bounce_within_bounds(grid_width, grid_height)
        else:
            # Smooth random heading perturbation for realistic trajectories
            current_speed = float(np.linalg.norm(self.velocity))
            if current_speed < 1e-6:
                heading = float(rng.uniform(0.0, 2.0 * np.pi))
                current_speed = self.speed
            else:
                heading = float(np.arctan2(self.velocity[1], self.velocity[0]))
                heading += float(rng.normal(0.0, 0.14))
                current_speed = self.speed
            self.velocity = np.array(
                [np.cos(heading) * current_speed, np.sin(heading) * current_speed],
                dtype=np.float64,
            )
            self.position = self.position + self.velocity * dt
            self._bounce_within_bounds(grid_width, grid_height)

        self.history.append((timestamp, float(self.position[0]), float(self.position[1])))

    def _bounce_within_bounds(self, grid_width: float, grid_height: float, margin: float = 3.0) -> None:
        """Reflect target velocity smoothly at environment boundaries."""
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

    def to_dict(self) -> Dict[str, Any]:
        """Serialize ground-truth target snapshot for evaluation/export."""
        return {
            "target_id": self.target_id,
            "x": round(float(self.position[0]), 4),
            "y": round(float(self.position[1]), 4),
            "vx": round(float(self.velocity[0]), 4),
            "vy": round(float(self.velocity[1]), 4),
            "motion_type": self.motion_type,
            "target_class": self.target_class,
            "active": self.active,
        }


def create_default_targets(
    num_targets: int,
    stationary_count: int,
    grid_width: float,
    grid_height: float,
    rng: np.random.Generator,
) -> List[SimulatedTarget]:
    """Generate a reproducible set of moving, patrolling, circular, and stationary targets."""
    targets: List[SimulatedTarget] = []
    target_classes = ["beacon", "rover", "drone_proxy", "buoy", "relay_unit"]
    moving_types: List[TargetMotionType] = ["moving", "circular", "patrol", "moving"]

    for i in range(num_targets):
        target_id = f"target_{i + 1:02d}"
        margin_x = 0.16 * grid_width
        margin_y = 0.16 * grid_height
        pos = np.array(
            [
                rng.uniform(margin_x, grid_width - margin_x),
                rng.uniform(margin_y, grid_height - margin_y),
            ],
            dtype=np.float64,
        )
        if i < stationary_count:
            motion_type: TargetMotionType = "stationary"
            vel = np.zeros(2, dtype=np.float64)
            speed = 0.0
            waypoints: List[np.ndarray] = []
            orbit_center = None
            orbit_radius = 0.0
            orbit_angle = 0.0
            angular_speed = 0.0
        else:
            m_idx = i - stationary_count
            motion_type = moving_types[m_idx % len(moving_types)]
            speed = float(rng.uniform(0.55, 1.15))
            heading = float(rng.uniform(0.0, 2.0 * np.pi))
            vel = np.array([np.cos(heading) * speed, np.sin(heading) * speed], dtype=np.float64)
            waypoints = []
            orbit_center = None
            orbit_radius = 0.0
            orbit_angle = 0.0
            angular_speed = 0.0

            if motion_type == "circular":
                orbit_center = np.clip(
                    pos,
                    [0.24 * grid_width, 0.24 * grid_height],
                    [0.76 * grid_width, 0.76 * grid_height],
                )
                orbit_radius = float(rng.uniform(9.0, 16.0))
                orbit_angle = float(rng.uniform(0.0, 2.0 * np.pi))
                angular_speed = float(rng.choice([-1.0, 1.0]) * rng.uniform(0.035, 0.065))
                pos = orbit_center + orbit_radius * np.array(
                    [np.cos(orbit_angle), np.sin(orbit_angle)], dtype=np.float64
                )
            elif motion_type == "patrol":
                cx = float(rng.uniform(0.25 * grid_width, 0.75 * grid_width))
                cy = float(rng.uniform(0.25 * grid_height, 0.75 * grid_height))
                span_x = float(rng.uniform(12.0, 22.0))
                span_y = float(rng.uniform(10.0, 20.0))
                waypoints = [
                    np.clip(np.array([cx - span_x, cy - span_y]), 6.0, [grid_width - 6.0, grid_height - 6.0]),
                    np.clip(np.array([cx + span_x, cy - span_y]), 6.0, [grid_width - 6.0, grid_height - 6.0]),
                    np.clip(np.array([cx + span_x, cy + span_y]), 6.0, [grid_width - 6.0, grid_height - 6.0]),
                    np.clip(np.array([cx - span_x, cy + span_y]), 6.0, [grid_width - 6.0, grid_height - 6.0]),
                ]
                pos = waypoints[0].copy()

        target = SimulatedTarget(
            target_id=target_id,
            position=pos,
            velocity=vel,
            motion_type=motion_type,
            speed=speed,
            target_class=target_classes[i % len(target_classes)],
            waypoints=waypoints,
            orbit_center=orbit_center,
            orbit_radius=orbit_radius,
            orbit_angle=orbit_angle,
            angular_speed=angular_speed,
        )
        target.history.append((0, float(target.position[0]), float(target.position[1])))
        targets.append(target)

    return targets
