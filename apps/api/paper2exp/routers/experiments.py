from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Query

from ..deps import CurrentUser, DbDep, ensure_run_access
from ..errors import AppError
from ..models import Experiment, Metric, Project, Run
from ..schemas import (
    ExperimentAggregate,
    ExperimentMetricsOut,
    ExperimentOut,
    ExperimentPage,
    ExperimentSummary,
    MetricOut,
    SignificanceOut,
    VariantOut,
)
from ..services import demo_adapter, stats


router = APIRouter(tags=["experiments"])


def _summary_matrix(run: Run, project: Project) -> dict:
    matrix = (run.context or {}).get("matrix") or {}
    if matrix:
        return matrix
    config = project.experiment_config or {}
    if project.scenario == "demo" and demo_adapter.available():
        return {
            "variants": demo_adapter.variants(),
            "datasets": config.get("datasets") or demo_adapter.datasets(),
            "seeds": config.get("seeds") or demo_adapter.seeds(),
            "metrics": config.get("metrics") or demo_adapter.metrics(),
            "primary_metric": config.get("primary_metric") or "psnr",
            "higher_is_better": config.get("higher_is_better", True),
            "planned": [],
        }
    return {
        "variants": config.get("variants") or [],
        "datasets": config.get("datasets") or [],
        "seeds": config.get("seeds") or [],
        "metrics": config.get("metrics") or [],
        "primary_metric": config.get("primary_metric") or "",
        "higher_is_better": config.get("higher_is_better", True),
        "planned": [],
    }


@router.get("/experiments", response_model=ExperimentPage)
def list_experiments(
    user: CurrentUser,
    db: DbDep,
    run_id: Optional[str] = None,
    variant: Optional[str] = None,
    dataset: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> ExperimentPage:
    query = (
        db.query(Experiment)
        .join(Project, Experiment.project_id == Project.id)
        .filter(Project.owner_id == user.id)
    )
    if user.role == "admin":
        query = db.query(Experiment).join(Project, Experiment.project_id == Project.id)
    if run_id:
        ensure_run_access(db, run_id, user)
        query = query.filter(Experiment.run_id == run_id)
    if variant:
        query = query.filter(Experiment.variant == variant)
    if dataset:
        query = query.filter(Experiment.dataset == dataset)
    if status:
        query = query.filter(Experiment.status == status)
    total = query.count()
    rows = (
        query.order_by(Experiment.created_at.asc(), Experiment.variant, Experiment.dataset, Experiment.seed)
        .offset(offset)
        .limit(limit)
        .all()
    )
    return ExperimentPage(items=[ExperimentOut.model_validate(r) for r in rows], total=total)


@router.get("/experiments/{experiment_id}/metrics", response_model=ExperimentMetricsOut)
def experiment_metrics(experiment_id: str, user: CurrentUser, db: DbDep) -> ExperimentMetricsOut:
    experiment = db.get(Experiment, experiment_id)
    if not experiment:
        raise AppError("E_NOT_FOUND", "实验不存在", 404)
    run = db.get(Run, experiment.run_id)
    if not run:
        raise AppError("E_NOT_FOUND", "实验所属 Run 不存在", 404)
    ensure_run_access(db, run.id, user)
    points = (
        db.query(Metric)
        .filter(Metric.experiment_id == experiment.id)
        .order_by(Metric.step.asc(), Metric.name.asc())
        .all()
    )
    return ExperimentMetricsOut(
        experiment=ExperimentOut.model_validate(experiment),
        points=[MetricOut.model_validate(p) for p in points],
    )


@router.get("/runs/{run_id}/experiments/summary", response_model=ExperimentSummary)
def experiment_summary(run_id: str, user: CurrentUser, db: DbDep) -> ExperimentSummary:
    run = ensure_run_access(db, run_id, user)
    project = db.get(Project, run.project_id)
    if not project:
        raise AppError("E_NOT_FOUND", "项目不存在", 404)
    matrix = _summary_matrix(run, project)
    experiments = db.query(Experiment).filter(Experiment.run_id == run.id).all()
    variants_meta = matrix.get("variants") or []
    metrics = [m for m in (matrix.get("metrics") or []) if isinstance(m, str)]
    metrics = list(dict.fromkeys(metrics))
    for exp in experiments:
        for m in (exp.metrics or {}):
            if m not in metrics:
                metrics.append(m)
    primary = matrix.get("primary_metric") or (metrics[0] if metrics else "psnr")
    if primary not in metrics:
        metrics.append(primary)
    dataset_order = {d: i for i, d in enumerate(matrix.get("datasets") or [])}
    seed_order = {s: i for i, s in enumerate(matrix.get("seeds") or [])}
    variant_order = {v["id"]: i for i, v in enumerate(variants_meta) if isinstance(v, dict) and v.get("id")}
    experiments.sort(
        key=lambda e: (
            variant_order.get(e.variant, 10**6),
            dataset_order.get(e.dataset, 10**6),
            seed_order.get(e.seed, 10**6),
            e.variant,
            e.dataset,
            e.seed,
        )
    )
    aggregates = stats.compute_aggregates(experiments, metrics)
    significance_rows = []
    if experiments and any(e.status == "succeeded" for e in experiments):
        base_variant = matrix.get("base_variant") or ("full" if any(e.variant == "full" for e in experiments) else None)
        if not base_variant:
            base_variant = sorted({e.variant for e in experiments})[0]
        significance_rows = stats.compute_significance(
            experiments, metric=primary, base_variant=str(base_variant)
        )
    planned = matrix.get("planned") or []
    done = {(e.variant, e.dataset, e.seed) for e in experiments if e.status == "succeeded"}
    if planned:
        missing = [
            {"variant": p.get("variant"), "dataset": p.get("dataset"), "seed": p.get("seed")}
            for p in planned
            if (p.get("variant"), p.get("dataset"), p.get("seed")) not in done
        ]
    else:
        missing = [
            {"variant": e.variant, "dataset": e.dataset, "seed": e.seed}
            for e in experiments
            if e.status != "succeeded"
        ]
    env = None
    from ..models import Environment

    env = (
        db.query(Environment)
        .filter(Environment.project_id == project.id)
        .order_by(Environment.created_at.desc())
        .first()
    )
    success = sum(1 for e in experiments if e.status == "succeeded")
    failed = sum(1 for e in experiments if e.status == "failed")
    queued = sum(1 for e in experiments if e.status in {"queued", "dispatched", "running"})
    return ExperimentSummary(
        run_id=run.id,
        variants=[VariantOut.model_validate(v) for v in variants_meta if isinstance(v, dict) and v.get("id")],
        datasets=matrix.get("datasets") or sorted({e.dataset for e in experiments}),
        seeds=matrix.get("seeds") or sorted({e.seed for e in experiments}),
        metrics=metrics,
        primary_metric=primary,
        higher_is_better=bool(matrix.get("higher_is_better", primary != "lpips")),
        total=len(experiments),
        completed=success,
        failed=failed,
        queued=queued,
        aggregates=[ExperimentAggregate.model_validate(a) for a in aggregates],
        significance=[SignificanceOut.model_validate(s) for s in significance_rows],
        missing=missing,
        env=(env.fingerprint or {}) if env else {},
        experiments=[ExperimentOut.model_validate(e) for e in experiments],
    )
