"""SPDRL / RCCA / AGP plugin ported by the S6 coding agent.

Paper mapping:
  * SPDRL  -- structure-aware residual restoration (Eq. 2)
  * RCCA   -- reliability-calibrated candidate admission (Eq. 3)
  * AGP    -- anchor-guided prior (Eq. 1)

The numeric core mirrors the reference implementation delivered for verification.
"""

from __future__ import annotations

import numpy as np


DEFAULTS = {"rho": 0.91, "window": 5, "lambda": 0.2}


def _box_filter(x: np.ndarray, window: int) -> np.ndarray:
    if window <= 1:
        return x.astype(np.float32)
    pad = window // 2
    padded = np.pad(x, ((0, 0), (0, 0), (pad, pad), (pad, pad)), mode="edge")
    cs = np.cumsum(np.cumsum(padded, axis=2), axis=3)
    zeros = np.zeros((x.shape[0], x.shape[1], 1, padded.shape[3]), dtype=cs.dtype)
    cs = np.concatenate([zeros, cs], axis=2)
    zeros_w = np.zeros((x.shape[0], x.shape[1], cs.shape[2], 1), dtype=cs.dtype)
    cs = np.concatenate([zeros_w, cs], axis=3)
    h, w = x.shape[2], x.shape[3]
    total = (
        cs[:, :, window : window + h, window : window + w]
        - cs[:, :, :h, window : window + w]
        - cs[:, :, window : window + h, :w]
        + cs[:, :, :h, :w]
    )
    return total / float(window * window)


def restore(
    x: np.ndarray,
    anchor: np.ndarray,
    rho: float | None = None,
    window: int | None = None,
) -> np.ndarray:
    """Apply the structure-prior residual to the degraded input."""

    rho = DEFAULTS["rho"] if rho is None else float(rho)
    window = DEFAULTS["window"] if window is None else int(window)
    x = np.asarray(x, dtype=np.float32)
    anchor = np.asarray(anchor, dtype=np.float32)
    detail = anchor - _box_filter(anchor, window)
    return (x + rho * detail).astype(np.float32)


def rcca_admit(scores: np.ndarray, threshold: float = 0.5) -> np.ndarray:
    """Admission gate used by the demo: candidates above threshold are kept."""

    return (np.asarray(scores, dtype=np.float32) >= threshold).astype(np.float32)


__all__ = ["DEFAULTS", "restore", "rcca_admit"]

