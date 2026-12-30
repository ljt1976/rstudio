"""数据源适配层。"""

from .base import BaseSource, LiveFetchError, SourceError
from .factory import create_source, create_sources
from .simulated import SimulatedSource

__all__ = [
    "BaseSource",
    "SimulatedSource",
    "SourceError",
    "LiveFetchError",
    "create_source",
    "create_sources",
]
