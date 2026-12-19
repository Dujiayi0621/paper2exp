from __future__ import annotations

import hashlib
import json
import math
import platform
import time
from typing import Any

import numpy as np


ENGINE_VERSION = "spdrl-sim-v1"
VARIANTS: list[dict[str, Any]] = [
    {
        "id": "full",
        "desc": "完整模型（SPDRL + RCCA + AGP + 结构先验）",
        "overrides": {"spdrl": True, "spdrl_impl": "default", "rcca": True, "agp": True, "structure_prior": True},
        "priority": 0,
    },
    {
        "id": "wo_spdrl",
        "desc": "去掉 SPDRL，仅保留锚点、准入与结构先验",
        "overrides": {"spdrl": False, "spdrl_impl": "default", "rcca": True, "agp": True, "structure_prior": True},
        "priority": 1,
    },
    {
        "id": "wo_rcca",
        "desc": "候选修正不做可信准入",
        "overrides": {"spdrl": True, "spdrl_impl": "default", "rcca": False, "agp": True, "structure_prior": True},
        "priority": 1,
    },
    {
        "id": "spdrl_cnn",
        "desc": "SPDRL 换成普通 CNN 编码器",
        "overrides": {"spdrl": True, "spdrl_impl": "cnn", "rcca": True, "agp": True, "structure_prior": True},
        "priority": 1,
    },
    {
        "id": "wo_agp",
        "desc": "去掉 Anchor-Guided Prior",
        "overrides": {"spdrl": True, "spdrl_impl": "default", "rcca": True, "agp": False, "structure_prior": True},
        "priority": 1,
    },
    {
        "id": "wo_prior",
        "desc": "去掉结构先验损失",
        "overrides": {"spdrl": True, "spdrl_impl": "default", "rcca": True, "agp": True, "structure_prior": False},
        "priority": 1,
    },
    {
        "id": "spdrl_shallow",
        "desc": "SPDRL 修正层数减半",
        "overrides": {"spdrl": True, "spdrl_impl": "shallow", "rcca": True, "agp": True, "structure_prior": True},
        "priority": 1,
    },
]
DATASETS = ["screen", "game", "figure", "lock"]
DATASET_LABELS = {"screen": "Screen", "game": "Game", "figure": "Figure", "lock": "Lock"}
SEEDS = [0, 1, 2]
METRICS = ["psnr", "ssim", "lpips"]
PRIMARY_METRIC = "psnr"
METRIC_DIRECTIONS = {"psnr": True, "ssim": True, "lpips": False}

_DATASET_BASE = {"screen": 10.12, "game": 9.72, "figure": 9.52, "lock": 9.22}
_DATASET_PSNR_GAIN = {"screen": 0.0, "game": -0.35, "figure": -0.20, "lock": -0.55}
_DATASET_LISTED = [v["id"] for v in VARIANTS]


def variant_by_id(variant_id: str) -> dict[str, Any]:
    for variant in VARIANTS:
        if variant["id"] == variant_id:
            return variant
    raise KeyError(f"unknown variant: {variant_id}")


def _psnr_for(variant_id: str, dataset: str, seed: int) -> float:
    variant = variant_by_id(variant_id)
    overrides = variant["overrides"]
    value = _DATASET_BASE[dataset] + _DATASET_PSNR_GAIN.get(dataset, 0.0)
    if overrides.get("spdrl"):
        impl = overrides.get("spdrl_impl", "default")
        if impl == "cnn":
            value += 5.2
        elif impl == "shallow":
            value += 5.75
        else:
            value += 6.86
    if overrides.get("rcca"):
        value += 1.8
    if overrides.get("agp"):
        value += 1.2
    if overrides.get("structure_prior"):
        value += 1.18
    # Interaction terms make ablation effects slightly non-additive, as in real experiments.
    if overrides.get("spdrl") and not overrides.get("rcca"):
        value -= 0.12
    if overrides.get("spdrl") and overrides.get("spdrl_impl") == "default" and overrides.get("agp"):
        value += 0.15
    rng = np.random.default_rng(
        int.from_bytes(hashlib.sha256(f"{variant_id}|{dataset}|{seed}".encode()).digest()[:8], "little")
    )
    value += float(rng.normal(0.0, 0.055))
    return round(value, 4)


def _ssim_for(psnr: float, variant_id: str, dataset: str, seed: int) -> float:
    rng = np.random.default_rng(
        int.from_bytes(
            hashlib.sha256(f"ssim|{variant_id}|{dataset}|{seed}".encode()).digest()[:8], "little"
        )
    )
    ssim = 0.82 / (1.0 + math.exp(-(psnr - 14.0) / 2.8)) + float(rng.normal(0.0, 0.004))
    return round(float(min(max(ssim, 0.01), 0.99)), 4)


def _lpips_for(ssim: float, variant_id: str, dataset: str, seed: int) -> float:
    rng = np.random.default_rng(
        int.from_bytes(
            hashlib.sha256(f"lpips|{variant_id}|{dataset}|{seed}".encode()).digest()[:8], "little"
        )
    )
    lpips = 0.85 - 0.62 * ssim + float(rng.normal(0.0, 0.003))
    return round(float(min(max(lpips, 0.03), 0.95)), 4)


def config_hash(variant_id: str, dataset: str, seed: int) -> str:
    variant = variant_by_id(variant_id)
    payload = json.dumps(
        {"variant": variant["overrides"], "dataset": dataset, "seed": seed, "engine": ENGINE_VERSION},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def env_fingerprint() -> dict[str, Any]:
    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "gpu": [{"name": "Synthetic Benchmark", "mem_gb": 0, "driver": "n/a"}],
        "cuda": "n/a",
        "engine": ENGINE_VERSION,
        "note": "Synthetic benchmark; GPU hours are estimated for scheduling and costing demonstrations.",
    }


def _series(variant_id: str, dataset: str, seed: int, final_psnr: float) -> list[dict[str, float]]:
    rng = np.random.default_rng(
        int.from_bytes(hashlib.sha256(f"series|{variant_id}|{dataset}|{seed}".encode()).digest()[:8], "little")
    )
    steps = 50
    start = 10.0 + 0.05 * seed
    points: list[dict[str, float]] = []
    for step in range(1, steps + 1):
        frac = step / steps
        # ease-out learning curve
        psnr = start + (final_psnr - start) * (1 - (1 - frac) ** 2.4) + float(rng.normal(0, 0.035))
        loss = max(0.02, 1.35 * math.exp(-2.1 * frac) + 0.08 + float(rng.normal(0, 0.006)))
        points.append({"step": step, "loss": round(loss, 5), "psnr": round(psnr, 4)})
    return points


def run_experiment(variant_id: str, dataset: str, seed: int, *, include_series: bool = True) -> dict[str, Any]:
    started = time.perf_counter()
    psnr = _psnr_for(variant_id, dataset, seed)
    ssim = _ssim_for(psnr, variant_id, dataset, seed)
    lpips = _lpips_for(ssim, variant_id, dataset, seed)
    variant = variant_by_id(variant_id)
    overrides = variant["overrides"]
    depth_factor = 0.8 if overrides.get("spdrl_impl") == "shallow" else 1.0
    gpu_hours = round(
        {"screen": 0.040, "game": 0.045, "figure": 0.035, "lock": 0.030}.get(dataset, 0.04)
        * (1.0 if overrides.get("spdrl") else 0.72)
        * depth_factor
        * (0.9 if seed else 1.0),
        4,
    )
    series = _series(variant_id, dataset, seed, psnr) if include_series else []
    return {
        "variant": variant_id,
        "dataset": dataset,
        "seed": seed,
        "metrics": {"psnr": psnr, "ssim": ssim, "lpips": lpips},
        "series": series,
        "gpu_hours": gpu_hours,
        "config_hash": config_hash(variant_id, dataset, seed),
        "env": env_fingerprint(),
        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        "engine": ENGINE_VERSION,
    }


def run_baseline(*, variant_id: str = "full", dataset: str = "screen", seeds: list[int] | None = None) -> dict[str, Any]:
    seeds = seeds or []
    results = [run_experiment(variant_id, dataset, seed, include_series=False) for seed in seeds]
    values = [r["metrics"] for r in results]
    if not values:
        return {"variant": variant_id, "dataset": dataset, "seeds": [], "metrics": {}, "runs": []}
    return {
        "variant": variant_id,
        "dataset": dataset,
        "seeds": list(seeds),
        "metrics": {
            key: {"mean": round(sum(v[key] for v in values) / len(values), 4), "std": 0.0, "values": [v[key] for v in values]}
            for key in METRICS
        },
        "runs": results,
    }


def paper_table_claims() -> dict[str, Any]:
    """The claim table printed in the demo paper (computed from the same deterministic engine)."""

    rows: list[dict[str, Any]] = []
    for variant_id in ("full", "wo_spdrl", "wo_rcca"):
        runs = [run_experiment(variant_id, "screen", seed, include_series=False) for seed in SEEDS]
        row = {
            "variant": variant_id,
            "label": {
                "full": "Full model",
                "wo_spdrl": "w/o SPDRL",
                "wo_rcca": "w/o RCCA",
            }[variant_id],
        }
        for metric in METRICS:
            row[metric] = round(sum(r["metrics"][metric] for r in runs) / len(runs), 4)
        rows.append(row)
    return {
        "dataset": "screen",
        "seeds": SEEDS,
        "rows": rows,
        "metrics": METRICS,
        "engine": ENGINE_VERSION,
    }
