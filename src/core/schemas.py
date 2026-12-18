from enum import Enum
from typing import Optional, Tuple
from pydantic import BaseModel


class SensorType(str, Enum):
    OPTICAL = "optical"
    THERMAL = "thermal"
    RADAR = "radar"


class AttackType(str, Enum):
    NONE = "none"
    SPOOFING = "spoofing"
    BYZANTINE = "byzantine"
    JAMMING = "jamming"


class Observation(BaseModel):
    agent_id: str
    tick: int
    target_id: str
    estimated_pos: Tuple[float, float]
    uncertainty_sigma: float
    sensor_type: SensorType


class NetworkMessage(BaseModel):
    sender_id: str
    receiver_id: str
    sent_tick: int
    deliver_tick: int
    observation: Observation
    consensus_estimate: Optional[Tuple[float, float]] = None


class AgentState(BaseModel):
    agent_id: str
    position: Tuple[float, float]
    velocity: Tuple[float, float]
    sensor_type: SensorType
    sensor_range: float
    comm_range: float
    attack_type: AttackType = AttackType.NONE
    collective_estimate: Optional[Tuple[float, float]] = None
    trust_score: float = 1.0