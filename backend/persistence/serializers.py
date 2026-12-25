from __future__ import annotations

import math
from datetime import datetime, timezone
from enum import Enum
from typing import Any

import numpy as np
from pydantic import BaseModel


def to_mongo(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return to_mongo(value.model_dump(mode="json"))
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, np.ndarray):
        return to_mongo(value.tolist())
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, set):
        return sorted(to_mongo(item) for item in value)
    if isinstance(value, tuple):
        return [to_mongo(item) for item in value]
    if isinstance(value, dict):
        return {str(key): to_mongo(item) for key, item in value.items()}
    if isinstance(value, (list,)):
        return [to_mongo(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    return value
