from __future__ import annotations

from typing import Any

from ..errors import StageError

try:
    import paper2exp_demo  # type: ignore
    from paper2exp_demo import benchmark, restoration
except Exception:  # pragma: no cover - only used when demo package is not installed
    paper2exp_demo = None  # type: ignore
    benchmark = None  # type: ignore
    restoration = None  # type: ignore


def available() -> bool:
    return benchmark is not None


def engine_version() -> str:
    return getattr(benchmark, "ENGINE_VERSION", "") if benchmark else ""


def variants() -> list[dict[str, Any]]:
    if not benchmark:
        raise StageError("演示基准包 paper2exp_demo 未安装", "environment", retryable=False)
    return [dict(v) for v in benchmark.VARIANTS]


def datasets() -> list[str]:
    if not benchmark:
        return []
    return list(benchmark.DATASETS)


def seeds() -> list[int]:
    if not benchmark:
        return []
    return list(benchmark.SEEDS)


def metrics() -> list[str]:
    if not benchmark:
        return []
    return list(benchmark.METRICS)


def run_experiment(variant: str, dataset: str, seed: int) -> dict[str, Any]:
    if not benchmark:
        raise StageError("演示基准包 paper2exp_demo 未安装", "environment", retryable=False)
    return benchmark.run_experiment(variant, dataset, seed)


def run_baseline(variant: str, dataset: str, seeds_: list[int]) -> dict[str, Any]:
    if not benchmark:
        raise StageError("演示基准包 paper2exp_demo 未安装", "environment", retryable=False)
    return benchmark.run_baseline(variant_id=variant, dataset=dataset, seeds=seeds_)


def paper_table_claims() -> dict[str, Any]:
    if not benchmark:
        return {}
    return benchmark.paper_table_claims()


def env_fingerprint() -> dict[str, Any]:
    if not benchmark:
        return {}
    return benchmark.env_fingerprint()


def evaluate_ported_module(module: Any, seed: int = 2024) -> dict[str, Any]:
    if not restoration:
        raise StageError("演示基准包 paper2exp_demo 未安装", "environment", retryable=False)
    return restoration.evaluate_ported_module(module, seed=seed)


def build_test_tensor(seed: int = 2024) -> tuple[Any, Any]:
    if not restoration:
        raise StageError("演示基准包 paper2exp_demo 未安装", "environment", retryable=False)
    return restoration.build_test_tensor(seed)
