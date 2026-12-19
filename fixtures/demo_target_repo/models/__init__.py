"""Baseline screen-content restoration package."""

from .baseline import restore_baseline
from .restorer import AnchorRestorer

__all__ = ["AnchorRestorer", "restore_baseline"]
__version__ = "0.1.0"

