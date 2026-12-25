"""High-accuracy optical sensor agent implementation."""

from __future__ import annotations

from typing import Optional, Sequence

from shared.config.simulation import SensorProfileConfig
from .base_agent import BaseAgent
from .movement import MovementController


class OpticalAgent(BaseAgent):
    """Optical sensor agent: high accuracy, low noise, moderate range, visibility-sensitive."""

    def __init__(
        self,
        agent_id: str,
        position: Sequence[float],
        sensor_profile: SensorProfileConfig,
        movement_controller: MovementController,
        **kwargs: Optional[float],
    ) -> None:
        super().__init__(
            agent_id=agent_id,
            agent_type="optical",
            position=position,
            sensor_profile=sensor_profile,
            movement_controller=movement_controller,
            **kwargs,  # type: ignore[arg-type]
        )
