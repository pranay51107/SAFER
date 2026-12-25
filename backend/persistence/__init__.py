"""Optional MongoDB persistence for SAFER."""

from .config import PersistenceConfig
from .manager import PersistenceManager

__all__ = ["PersistenceConfig", "PersistenceManager"]
