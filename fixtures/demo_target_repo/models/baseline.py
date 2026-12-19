from __future__ import annotations

import numpy as np


def restore_baseline(x: np.ndarray, anchor: np.ndarray) -> np.ndarray:
    """Blend the degraded input with the anchor branch."""

    x = np.asarray(x, dtype=np.float32)
    anchor = np.asarray(anchor, dtype=np.float32)
    return np.clip(0.6 * x + 0.4 * anchor, -1.0, 1.0).astype(np.float32)

