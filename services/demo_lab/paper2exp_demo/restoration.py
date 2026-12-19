from __future__ import annotations

import hashlib
from typing import Any

import numpy as np


DEFAULT_HYPER = {"rho": 0.91, "window": 5, "lambda": 0.2}
INPUT_SHAPE = (2, 3, 16, 16)


def box_filter(x: np.ndarray, window: int) -> np.ndarray:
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


def reference_restore(
    x: np.ndarray,
    anchor: np.ndarray,
    *,
    rho: float = DEFAULT_HYPER["rho"],
    window: int = DEFAULT_HYPER["window"],
) -> np.ndarray:
    """Reference SPDRL-style residual restoration for numeric alignment."""

    x = np.asarray(x, dtype=np.float32)
    anchor = np.asarray(anchor, dtype=np.float32)
    detail = anchor - box_filter(anchor, window)
    return (x + rho * detail).astype(np.float32)


def build_test_tensor(seed: int = 2024) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    x = rng.standard_normal(INPUT_SHAPE).astype(np.float32)
    anchor = (x + 0.35 * rng.standard_normal(INPUT_SHAPE)).astype(np.float32)
    return x, anchor


def tensor_digest(*arrays: np.ndarray) -> str:
    digest = hashlib.sha256()
    for array in arrays:
        arr = np.ascontiguousarray(array)
        digest.update(str(arr.shape).encode())
        digest.update(str(arr.dtype).encode())
        digest.update(arr.tobytes())
    return digest.hexdigest()


def evaluate_ported_module(module: Any, *, seed: int = 2024) -> dict[str, Any]:
    """Run the three mandatory assertions against a ported Python module.

    The module must expose ``restore(x, anchor, rho=None, window=None)`` and ``DEFAULTS``.
    """

    x, anchor = build_test_tensor(seed)
    input_hash = tensor_digest(x, anchor)
    evidence: dict[str, Any] = {
        "seed": seed,
        "input_shape": list(x.shape),
        "input_tensor_hash": input_hash,
        "dtype": str(x.dtype),
        "assertions": {},
        "started_at": None,
    }
    # shape
    try:
        out = module.restore(x, anchor)
        shape_ok = tuple(out.shape) == tuple(x.shape) and str(out.dtype) == "float32"
        evidence["assertions"]["assert_shape"] = {
            "passed": bool(shape_ok),
            "input_shape": list(x.shape),
            "output_shape": list(out.shape),
            "dtype": str(out.dtype),
            "device": "cpu",
        }
    except Exception as exc:
        out = None
        evidence["assertions"]["assert_shape"] = {
            "passed": False,
            "error": f"{type(exc).__name__}: {exc}",
        }
    # hyperparameters
    try:
        actual = getattr(module, "DEFAULTS", {})
        checks = {
            "rho": {"expected": 0.91, "actual": actual.get("rho"), "passed": abs(float(actual.get("rho", -1)) - 0.91) < 1e-9},
            "window": {"expected": 5, "actual": actual.get("window"), "passed": int(actual.get("window", -1)) == 5},
            "lambda": {"expected": 0.2, "actual": actual.get("lambda"), "passed": abs(float(actual.get("lambda", -1)) - 0.2) < 1e-9},
        }
        evidence["assertions"]["assert_hyper"] = {
            "passed": all(v["passed"] for v in checks.values()),
            "checks": checks,
        }
    except Exception as exc:
        evidence["assertions"]["assert_hyper"] = {"passed": False, "error": f"{type(exc).__name__}: {exc}"}
    # numeric alignment
    try:
        reference = reference_restore(x, anchor)
        candidate = module.restore(x, anchor) if out is None else out
        reference = np.asarray(reference, dtype=np.float32)
        candidate = np.asarray(candidate, dtype=np.float32)
        if candidate.shape != reference.shape:
            raise ValueError(f"shape mismatch {candidate.shape} != {reference.shape}")
        delta = np.abs(candidate - reference)
        max_abs = float(delta.max()) if delta.size else 0.0
        denom = float(np.maximum(np.abs(reference), 1e-8).max())
        rel = max_abs / denom if denom else 0.0
        evidence["assertions"]["assert_numeric"] = {
            "passed": bool(max_abs <= 1e-3),
            "max_abs_delta": max_abs,
            "relative_error": rel,
            "atol": 1e-3,
            "reference_tensor_hash": tensor_digest(reference),
        }
    except Exception as exc:
        evidence["assertions"]["assert_numeric"] = {"passed": False, "error": f"{type(exc).__name__}: {exc}"}
    evidence["passed"] = all(item.get("passed") for item in evidence["assertions"].values())
    # Flatten convenience fields for UI cards.
    evidence["shape"] = evidence["assertions"].get("assert_shape", {})
    evidence["hyper"] = evidence["assertions"].get("assert_hyper", {})
    evidence["numeric"] = evidence["assertions"].get("assert_numeric", {})
    return evidence
