from __future__ import annotations

import hashlib
import math
import random
from collections import defaultdict
from statistics import mean, stdev
from typing import Any

from ..models import Experiment


def metric_values(experiments: list[Experiment]) -> dict[str, dict[str, list[float]]]:
    grouped: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for exp in experiments:
        if exp.status != "succeeded":
            continue
        for metric, value in (exp.metrics or {}).items():
            if isinstance(value, (int, float)):
                grouped[metric][exp.variant].append(float(value))
    return grouped


def compute_aggregates(
    experiments: list[Experiment],
    metrics: list[str],
) -> list[dict[str, Any]]:
    cells: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    for exp in experiments:
        if exp.status != "succeeded":
            continue
        for metric in metrics:
            value = (exp.metrics or {}).get(metric)
            if isinstance(value, (int, float)):
                cells[(exp.variant, exp.dataset, metric)].append(float(value))
    rows: list[dict[str, Any]] = []
    for (variant, dataset, metric), values in sorted(cells.items()):
        rows.append(
            {
                "variant": variant,
                "dataset": dataset,
                "metric": metric,
                "mean": round(mean(values), 6),
                "std": round(stdev(values), 6) if len(values) > 1 else 0.0,
                "count": len(values),
                "values": [round(v, 6) for v in values],
            }
        )
    return rows


def _percentile(sorted_values: list[float], p: float) -> float:
    if not sorted_values:
        return 0.0
    k = (len(sorted_values) - 1) * p
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_values[int(k)]
    return sorted_values[f] * (c - k) + sorted_values[c] * (k - f)


def paired_bootstrap(
    base_values: dict[int, float],
    candidate_values: dict[int, float],
    *,
    iterations: int = 1000,
    seed: int = 20261213,
) -> dict[str, Any] | None:
    common = sorted(set(base_values) & set(candidate_values))
    if not common:
        return None
    base = [base_values[s] for s in common]
    candidate = [candidate_values[s] for s in common]
    diffs = [c - b for c, b in zip(candidate, base)]
    n = len(diffs)
    rng = random.Random(seed)
    boot_means: list[float] = []
    for _ in range(iterations):
        sample = [diffs[rng.randrange(n)] for _ in range(n)]
        boot_means.append(sum(sample) / n)
    boot_means.sort()
    ci_low = _percentile(boot_means, 0.025)
    ci_high = _percentile(boot_means, 0.975)
    below = sum(1 for x in boot_means if x <= 0)
    above = sum(1 for x in boot_means if x >= 0)
    p_value = min(1.0, 2.0 * min(below, above) / iterations)
    return {
        "n": n,
        "abs_diff": round(sum(diffs) / n, 6),
        "ci_low": round(ci_low, 6),
        "ci_high": round(ci_high, 6),
        "p_value": round(p_value, 4),
        "significant": bool(n >= 2 and (ci_low > 0 or ci_high < 0)),
        "seeds": common,
    }


def compute_significance(
    experiments: list[Experiment],
    *,
    metric: str,
    base_variant: str = "full",
    iterations: int = 1000,
) -> list[dict[str, Any]]:
    succeeded = [e for e in experiments if e.status == "succeeded" and metric in (e.metrics or {})]
    variants = sorted({e.variant for e in succeeded})
    datasets = sorted({e.dataset for e in succeeded})
    if base_variant not in variants and variants:
        base_variant = variants[0]
    by_cell: dict[tuple[str, str, str], dict[int, float]] = defaultdict(dict)
    for exp in succeeded:
        by_cell[(exp.variant, exp.dataset, metric)][exp.seed] = float(exp.metrics[metric])
    rows: list[dict[str, Any]] = []
    for dataset in datasets:
        base = by_cell.get((base_variant, dataset, metric), {})
        if not base:
            continue
        for variant in variants:
            if variant == base_variant:
                continue
            candidate = by_cell.get((variant, dataset, metric), {})
            stats = paired_bootstrap(base, candidate, iterations=iterations)
            if not stats:
                continue
            base_mean = sum(base.values()) / len(base)
            cand_mean = sum(candidate.values()) / len(candidate)
            rows.append(
                {
                    "variant": variant,
                    "dataset": dataset,
                    "metric": metric,
                    "base_variant": base_variant,
                    "base_mean": round(base_mean, 6),
                    "candidate_mean": round(cand_mean, 6),
                    "abs_diff": stats["abs_diff"],
                    "rel_diff_pct": round((stats["abs_diff"] / base_mean * 100.0) if base_mean else 0.0, 3),
                    "ci_low": stats["ci_low"],
                    "ci_high": stats["ci_high"],
                    "p_value": stats["p_value"],
                    "n": stats["n"],
                    "significant": stats["significant"],
                }
            )
    return rows


def aggregate_mean_std(
    aggregates: list[dict[str, Any]],
    *,
    variant: str,
    dataset: str,
    metric: str,
) -> dict[str, Any] | None:
    for row in aggregates:
        if row["variant"] == variant and row["dataset"] == dataset and row["metric"] == metric:
            return row
    return None


def overall_metric_means(experiments: list[Experiment], metric: str) -> dict[str, float]:
    grouped: dict[str, list[float]] = defaultdict(list)
    for exp in experiments:
        if exp.status == "succeeded" and isinstance((exp.metrics or {}).get(metric), (int, float)):
            grouped[exp.variant].append(float(exp.metrics[metric]))
    return {variant: round(sum(values) / len(values), 5) for variant, values in grouped.items() if values}


def config_fingerprint(experiments: list[Experiment]) -> str:
    payload = "|".join(
        sorted(f"{e.variant}:{e.dataset}:{e.seed}:{e.config_hash}" for e in experiments)
    )
    return hashlib.sha256(payload.encode()).hexdigest()
