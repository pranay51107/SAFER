"""Independent agent movement strategies with boundary clamping and collision avoidance."""

from __future__ import annotations

from typing import List, Optional, Sequence

import numpy as np

from shared.config.simulation import MovementConfig, MovementStrategyType


class MovementController:
    """Computes autonomous 2D kinematic updates for a single agent.

    Strategies supported:
    - `random_walk`: Smooth correlated random heading walk.
    - `waypoint`: Cycles through assigned 2D waypoints.
    - `coverage`: Sweeps assigned sector lawnmower path for systematic exploration.
    - `stationary`: Holds fixed position.
    """

    def __init__(
        self,
        strategy: MovementStrategyType,
        speed: float,
        movement_config: MovementConfig,
        grid_width: float,
        grid_height: float,
        waypoints: Optional[List[np.ndarray]] = None,
    ) -> None:
        self.strategy: MovementStrategyType = strategy
        self.speed = float(max(0.0, speed))
        self.cfg = movement_config
        self.grid_width = float(grid_width)
        self.grid_height = float(grid_height)
        self.waypoints: List[np.ndarray] = [
            np.asarray(wp, dtype=np.float64).reshape(2) for wp in (waypoints or [])
        ]
        self.current_waypoint_idx = 0

    @classmethod
    def create_coverage_waypoints(
        cls,
        agent_index: int,
        total_agents: int,
        grid_width: float,
        grid_height: float,
        margin: float = 8.0,
    ) -> List[np.ndarray]:
        """Generate a lawnmower sweep path inside an agent-assigned spatial strip."""
        cols = max(1, int(np.ceil(np.sqrt(max(1, total_agents)))))
        rows = max(1, int(np.ceil(total_agents / cols)))
        c_idx = agent_index % cols
        r_idx = (agent_index // cols) % rows

        x_min = margin + c_idx * (grid_width - 2 * margin) / cols
        x_max = margin + (c_idx + 1) * (grid_width - 2 * margin) / cols
        y_min = margin + r_idx * (grid_height - 2 * margin) / rows
        y_max = margin + (r_idx + 1) * (grid_height - 2 * margin) / rows
        y_mid = 0.5 * (y_min + y_max)

        pad_x = min(3.0, 0.15 * (x_max - x_min))
        pad_y = min(3.0, 0.15 * (y_max - y_min))
        return [
            np.array([x_min + pad_x, y_min + pad_y], dtype=np.float64),
            np.array([x_max - pad_x, y_min + pad_y], dtype=np.float64),
            np.array([x_max - pad_x, y_mid], dtype=np.float64),
            np.array([x_min + pad_x, y_mid], dtype=np.float64),
            np.array([x_min + pad_x, y_max - pad_y], dtype=np.float64),
            np.array([x_max - pad_x, y_max - pad_y], dtype=np.float64),
        ]

    @classmethod
    def create_patrol_waypoints(
        cls,
        rng: np.random.Generator,
        grid_width: float,
        grid_height: float,
        num_points: int = 4,
        margin: float = 10.0,
    ) -> List[np.ndarray]:
        """Generate reproducible random patrol waypoints inside the grid."""
        return [
            np.array(
                [
                    rng.uniform(margin, grid_width - margin),
                    rng.uniform(margin, grid_height - margin),
                ],
                dtype=np.float64,
            )
            for _ in range(max(2, num_points))
        ]

    def compute_step(
        self,
        position: np.ndarray,
        velocity: np.ndarray,
        other_positions: Sequence[np.ndarray],
        dt: float,
        rng: np.random.Generator,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Return `(new_position, new_velocity)` applying strategy, avoidance, and bounds."""
        pos = np.asarray(position, dtype=np.float64).reshape(2)
        vel = np.asarray(velocity, dtype=np.float64).reshape(2)

        if self.strategy == "stationary" or self.speed <= 0.0:
            return pos.copy(), np.zeros(2, dtype=np.float64)

        if self.strategy in ("waypoint", "coverage") and self.waypoints:
            goal = self.waypoints[self.current_waypoint_idx]
            to_goal = goal - pos
            dist = float(np.linalg.norm(to_goal))
            if dist <= self.cfg.waypoint_arrival_radius:
                self.current_waypoint_idx = (self.current_waypoint_idx + 1) % len(self.waypoints)
                goal = self.waypoints[self.current_waypoint_idx]
                to_goal = goal - pos
                dist = float(np.linalg.norm(to_goal))
            desired_vel = (to_goal / max(dist, 1e-6)) * self.speed
        else:
            # Correlated random walk
            cur_speed = float(np.linalg.norm(vel))
            if cur_speed < 1e-6:
                heading = float(rng.uniform(0.0, 2.0 * np.pi))
            else:
                heading = float(np.arctan2(vel[1], vel[0]))
                heading += float(rng.normal(0.0, self.cfg.random_walk_turn_std))
            desired_vel = np.array([np.cos(heading), np.sin(heading)], dtype=np.float64) * self.speed

        # Pairwise collision avoidance repulsion (uses only other agents' positions)
        avoid = np.zeros(2, dtype=np.float64)
        avoid_radius = self.cfg.collision_avoidance_radius
        if avoid_radius > 0.0 and other_positions:
            for other in other_positions:
                diff = pos - np.asarray(other, dtype=np.float64).reshape(2)
                dist = float(np.linalg.norm(diff))
                if 1e-6 < dist < avoid_radius:
                    weight = (avoid_radius - dist) / avoid_radius
                    avoid += (diff / dist) * weight

        combined_vel = desired_vel + self.cfg.collision_avoidance_strength * self.speed * avoid
        comb_norm = float(np.linalg.norm(combined_vel))
        if comb_norm > self.speed:
            combined_vel = (combined_vel / comb_norm) * self.speed

        new_pos = pos + combined_vel * dt
        margin = self.cfg.boundary_margin

        if new_pos[0] < margin:
            new_pos[0] = margin
            combined_vel[0] = abs(combined_vel[0])
        elif new_pos[0] > self.grid_width - margin:
            new_pos[0] = self.grid_width - margin
            combined_vel[0] = -abs(combined_vel[0])

        if new_pos[1] < margin:
            new_pos[1] = margin
            combined_vel[1] = abs(combined_vel[1])
        elif new_pos[1] > self.grid_height - margin:
            new_pos[1] = self.grid_height - margin
            combined_vel[1] = -abs(combined_vel[1])

        return new_pos, combined_vel
