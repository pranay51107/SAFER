"""Central configuration for Module A: Multi-Agent Environment & Sensor Fusion.

All simulation, agent, sensor, hazard, fusion, and export parameters are defined
here using Pydantic models so configurations are validated, serializable to JSON,
and easily shared with Modules B, C, D, and E.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, field_validator, model_validator

AgentSensorType = Literal["optical", "thermal", "radar"]
NoiseModelType = Literal["gaussian", "laplace", "student_t", "polar_gaussian"]
MovementStrategyType = Literal["random_walk", "waypoint", "coverage", "stationary"]
HazardType = Literal["visibility_degradation", "thermal_interference", "radar_clutter", "occlusion"]
TargetMotionType = Literal["moving", "stationary", "circular", "patrol"]


class SensorProfileConfig(BaseModel):
    """Base sensor profile configuration for one agent sensor category."""

    sensor_type: AgentSensorType
    sensor_accuracy: float = Field(gt=0.0, le=1.0, description="Nominal accuracy score in (0, 1].")
    detection_range: float = Field(gt=0.0, description="Maximum sensing radius in world units.")
    measurement_noise_std: float = Field(gt=0.0, description="Base positional noise std dev (x/y).")
    anisotropy_ratio: float = Field(
        default=1.0,
        ge=1.0,
        description="Major-to-minor axis noise ratio for realistic directional uncertainty.",
    )
    range_noise_std: float = Field(
        default=1.2,
        gt=0.0,
        description="Range noise std dev used when noise_model == 'polar_gaussian'.",
    )
    bearing_noise_std_rad: float = Field(
        default=0.045,
        gt=0.0,
        description="Bearing noise std dev (radians) used when noise_model == 'polar_gaussian'.",
    )
    detection_probability: float = Field(
        gt=0.0, le=1.0, description="Base probability of detecting an in-range target."
    )
    false_positive_rate: float = Field(
        ge=0.0, le=1.0, description="Expected false-positive clutter probability per scan step."
    )
    noise_model: NoiseModelType = "gaussian"
    student_t_df: float = Field(
        default=5.0, gt=2.0, description="Degrees of freedom when noise_model == 'student_t'."
    )
    visibility_sensitivity: float = Field(
        ge=0.0, le=1.0, description="Sensitivity to visibility degradation hazards/weather."
    )
    thermal_sensitivity: float = Field(
        ge=0.0, le=1.0, description="Sensitivity to thermal interference hazards/conditions."
    )
    clutter_sensitivity: float = Field(
        ge=0.0, le=1.0, description="Sensitivity to radar/EM clutter hazards/conditions."
    )
    occlusion_sensitivity: float = Field(
        ge=0.0, le=1.0, description="Sensitivity to line-of-sight occlusion obstacles."
    )
    default_speed: float = Field(gt=0.0, description="Nominal agent travel speed per time step.")


def default_sensor_profiles() -> Dict[AgentSensorType, SensorProfileConfig]:
    """Return realistic heterogeneous default profiles for all three sensor types."""
    return {
        "optical": SensorProfileConfig(
            sensor_type="optical",
            sensor_accuracy=0.94,
            detection_range=29.0,
            measurement_noise_std=0.52,
            anisotropy_ratio=1.15,
            range_noise_std=0.45,
            bearing_noise_std_rad=0.015,
            detection_probability=0.92,
            false_positive_rate=0.04,
            noise_model="gaussian",
            visibility_sensitivity=0.85,
            thermal_sensitivity=0.10,
            clutter_sensitivity=0.05,
            occlusion_sensitivity=0.95,
            default_speed=1.35,
        ),
        "thermal": SensorProfileConfig(
            sensor_type="thermal",
            sensor_accuracy=0.80,
            detection_range=34.0,
            measurement_noise_std=1.08,
            anisotropy_ratio=1.35,
            range_noise_std=0.95,
            bearing_noise_std_rad=0.032,
            detection_probability=0.86,
            false_positive_rate=0.08,
            noise_model="gaussian",
            visibility_sensitivity=0.25,
            thermal_sensitivity=0.80,
            clutter_sensitivity=0.10,
            occlusion_sensitivity=0.75,
            default_speed=1.20,
        ),
        "radar": SensorProfileConfig(
            sensor_type="radar",
            sensor_accuracy=0.66,
            detection_range=46.0,
            measurement_noise_std=1.85,
            anisotropy_ratio=1.80,
            range_noise_std=1.10,
            bearing_noise_std_rad=0.055,
            detection_probability=0.82,
            false_positive_rate=0.12,
            noise_model="polar_gaussian",
            visibility_sensitivity=0.08,
            thermal_sensitivity=0.08,
            clutter_sensitivity=0.55,
            occlusion_sensitivity=0.35,
            default_speed=1.05,
        ),
    }


class AgentOverridesConfig(BaseModel):
    """Optional explicit override for an individual agent."""

    agent_id: Optional[str] = None
    agent_type: AgentSensorType
    position: Optional[Tuple[float, float]] = None
    movement_strategy: Optional[MovementStrategyType] = None
    speed: Optional[float] = Field(default=None, gt=0.0)
    detection_range: Optional[float] = Field(default=None, gt=0.0)
    measurement_noise_std: Optional[float] = Field(default=None, gt=0.0)
    detection_probability: Optional[float] = Field(default=None, gt=0.0, le=1.0)
    false_positive_rate: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class DynamicEnvironmentConfig(BaseModel):
    """Controls time-varying environmental interference affecting sensors."""

    enabled: bool = True
    base_visibility_degradation: float = Field(default=0.12, ge=0.0, le=1.0)
    visibility_wave_amplitude: float = Field(default=0.32, ge=0.0, le=1.0)
    visibility_wave_period: float = Field(default=90.0, gt=0.0)
    base_thermal_interference: float = Field(default=0.10, ge=0.0, le=1.0)
    thermal_wave_amplitude: float = Field(default=0.28, ge=0.0, le=1.0)
    thermal_wave_period: float = Field(default=110.0, gt=0.0)
    base_em_clutter: float = Field(default=0.08, ge=0.0, le=1.0)
    clutter_wave_amplitude: float = Field(default=0.18, ge=0.0, le=1.0)
    clutter_wave_period: float = Field(default=75.0, gt=0.0)
    enable_occlusion: bool = True


class SensorFailureConfig(BaseModel):
    """Controls stochastic transient sensor degradation / outage events."""

    enabled: bool = True
    degrade_probability_per_step: float = Field(default=0.015, ge=0.0, le=1.0)
    offline_probability_per_step: float = Field(default=0.005, ge=0.0, le=1.0)
    recovery_probability_per_step: float = Field(default=0.18, ge=0.0, le=1.0)
    degraded_noise_multiplier: float = Field(default=2.0, ge=1.0)
    degraded_detection_multiplier: float = Field(default=0.65, gt=0.0, le=1.0)


class FusionConfig(BaseModel):
    """Controls inverse-covariance weighted sensor fusion."""

    enabled: bool = True
    use_torch: bool = False
    regularization_eps: float = Field(
        default=1e-6, gt=0.0, description="Tikhonov jitter added if covariance is ill-conditioned."
    )
    min_eigenvalue: float = Field(
        default=1e-5, gt=0.0, description="Lower bound for covariance eigenvalue stabilization."
    )
    max_condition_number: float = Field(
        default=1e8, gt=1.0, description="Condition number threshold triggering stabilization."
    )
    conflict_mahalanobis_threshold: float = Field(
        default=3.0,
        gt=0.0,
        description="Diagnostic threshold for flagging conflicting observations (no filtering).",
    )
    max_variance_limit: float = Field(
        default=1e4,
        gt=0.0,
        description="Upper sanity bound on covariance diagonal to reject corrupted observations.",
    )


class MovementConfig(BaseModel):
    """Controls multi-agent kinematic movement and collision avoidance."""

    collision_avoidance_radius: float = Field(default=5.0, ge=0.0)
    collision_avoidance_strength: float = Field(default=0.8, ge=0.0)
    boundary_margin: float = Field(default=2.0, ge=0.0)
    random_walk_turn_std: float = Field(default=0.45, ge=0.0)
    waypoint_arrival_radius: float = Field(default=2.5, gt=0.0)


class SimulationConfig(BaseModel):
    """Top-level configuration for a Module A simulation run."""

    simulation_id: str = "sim_001"
    seed: int = 42
    grid_width: float = Field(default=100.0, gt=0.0)
    grid_height: float = Field(default=100.0, gt=0.0)
    num_agents: int = Field(default=10, ge=5, le=25)
    num_steps: int = Field(default=200, ge=1)
    num_targets: int = Field(default=5, ge=1)
    num_hazards: int = Field(default=3, ge=0)
    dt: float = Field(default=1.0, gt=0.0)
    agent_type_counts: Dict[AgentSensorType, int] = Field(
        default_factory=lambda: {"optical": 4, "thermal": 3, "radar": 3}
    )
    heterogeneity_jitter: float = Field(
        default=0.14,
        ge=0.0,
        le=0.5,
        description="Fractional per-agent variation so agents never share identical profiles.",
    )
    agent_overrides: Optional[List[AgentOverridesConfig]] = None
    sensor_profiles: Dict[AgentSensorType, SensorProfileConfig] = Field(
        default_factory=default_sensor_profiles
    )
    dynamic_environment: DynamicEnvironmentConfig = Field(default_factory=DynamicEnvironmentConfig)
    sensor_failures: SensorFailureConfig = Field(default_factory=SensorFailureConfig)
    fusion: FusionConfig = Field(default_factory=FusionConfig)
    movement: MovementConfig = Field(default_factory=MovementConfig)
    stationary_target_count: int = Field(default=1, ge=0)
    moving_hazard_count: int = Field(default=1, ge=0)
    enable_occlusion_hazards: bool = True
    output_dir: str = "outputs"
    communication_range_reference: float = Field(
        default=40.0,
        gt=0.0,
        description=(
            "Reference distance used ONLY by optional visualization/NetworkX helper "
            "or passed to Module C; does not enforce global communication."
        ),
    )

    @field_validator("agent_type_counts")
    @classmethod
    def validate_counts_non_negative(cls, counts: Dict[AgentSensorType, int]) -> Dict[AgentSensorType, int]:
        for sensor_type, count in counts.items():
            if count < 0:
                raise ValueError(f"Agent count for {sensor_type!r} must be >= 0, got {count}.")
        return counts

    @model_validator(mode="after")
    def validate_totals(self) -> "SimulationConfig":
        if self.agent_overrides is not None:
            if not (5 <= len(self.agent_overrides) <= 25):
                raise ValueError(
                    f"agent_overrides length must be between 5 and 25, got {len(self.agent_overrides)}."
                )
            self.num_agents = len(self.agent_overrides)
        else:
            count_sum = sum(self.agent_type_counts.values())
            if count_sum != self.num_agents:
                # Rebalance proportionally when caller overrides num_agents without agent_type_counts
                if count_sum == 0:
                    raise ValueError("agent_type_counts must contain at least one agent type with count > 0.")
                ordered_types = [t for t in ("optical", "thermal", "radar") if self.agent_type_counts.get(t, 0) > 0]
                if not ordered_types:
                    ordered_types = list(self.agent_type_counts.keys())
                new_counts: Dict[AgentSensorType, int] = {t: 0 for t in self.agent_type_counts}
                for idx in range(self.num_agents):
                    t = ordered_types[idx % len(ordered_types)]
                    new_counts[t] = new_counts.get(t, 0) + 1
                self.agent_type_counts = new_counts

        if self.stationary_target_count > self.num_targets:
            self.stationary_target_count = self.num_targets
        if self.moving_hazard_count > self.num_hazards:
            self.moving_hazard_count = self.num_hazards
        return self

    def save_json(self, path: str | Path) -> Path:
        """Persist configuration to a JSON file."""
        target_path = Path(path)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        return target_path

    @classmethod
    def load_json(cls, path: str | Path) -> "SimulationConfig":
        """Load and validate configuration from a JSON file."""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.model_validate(data)
