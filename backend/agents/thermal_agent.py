"""Thermal sensor agent implementation."""

from __future__ import annotations

from typing import Optional, Sequence

from shared.config.simulation import SensorProfileConfig
from .base_agent import BaseAgent
from .movement import MovementController


class ThermalAgent(BaseAgent):
    """Thermal sensor agent: moderate accuracy, medium noise, thermal-interference sensitive."""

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
            agent_type="thermal",
            position=position,
            sensor_profile=sensor_profile,
            movement_controller=movement_controller,
            **kwargs,  # type: ignore[arg-type]
        )
