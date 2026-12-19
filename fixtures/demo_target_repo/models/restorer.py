from __future__ import annotations

import numpy as np


class AnchorRestorer:
    """Anchor-only baseline kept from the original target repository."""

    def __init__(self, rho: float = 0.91, window: int = 5) -> None:
        self.rho = rho
        self.window = window

    def restore(self, x: np.ndarray, anchor: np.ndarray) -> np.ndarray:
        x = np.asarray(x, dtype=np.float32)
        anchor = np.asarray(anchor, dtype=np.float32)
        return (0.5 * x + 0.5 * anchor).astype(np.float32)

