from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal, utcnow
from ..errors import StageError
from ..events import emit_event
from ..models import (
    Experiment,
    Metric,
    Run,
    RunnerJob,
    Stage,
)


def enqueue_job(
    db: Session,
    *,
    run_id: str | None,
    project_id: str | None,
    kind: str,
    payload: dict[str, Any],
    priority: int = 5,
    stage_id: str | None = None,
    experiment_id: str | None = None,
) -> RunnerJob:
    job = RunnerJob(
        run_id=run_id,
        project_id=project_id,
        stage_id=stage_id,
        experiment_id=experiment_id,
        kind=kind,
        payload=payload,
        priority=priority,
    )
    db.add(job)
    db.flush()
    return job


def claim_next_job(db: Session, device_id: str) -> RunnerJob | None:
    query = (
        db.query(RunnerJob)
        .filter(RunnerJob.status == "queued")
        .order_by(RunnerJob.priority.asc(), RunnerJob.created_at.asc())
    )
    try:
        job = query.with_for_update(skip_locked=True).first()
    except Exception:
        job = query.first()
    if not job:
        return None
    job.status = "dispatched"
    job.device_id = device_id
    job.claimed_at = utcnow()
    job.started_at = utcnow()
    job.attempts += 1
    db.commit()
    db.refresh(job)
    return job


def complete_job(db: Session, job: RunnerJob, *, status: str, result: dict[str, Any], error: str) -> RunnerJob:
    job.status = status
    job.result = result or {}
    job.error = error or ""
    job.finished_at = utcnow()
    if job.experiment_id:
        experiment = db.get(Experiment, job.experiment_id)
        if experiment:
            if status == "succeeded":
                metrics = result.get("metrics") or {}
                experiment.status = "succeeded"
                experiment.metrics = metrics
                experiment.gpu_hours = float(result.get("gpu_hours") or 0.0)
                experiment.env_snapshot = result.get("env") or result.get("env_snapshot") or {}
                experiment.error = ""
                experiment.finished_at = utcnow()
                _write_series(db, experiment, result.get("series") or metrics)
            else:
                experiment.status = "failed"
                experiment.error = error or f"runner job {status}"
                experiment.finished_at = utcnow()
                if job.run_id:
                    emit_event(
                        db,
                        job.run_id,
                        "experiment.status",
                        {
                            "experiment_id": experiment.id,
                            "variant": experiment.variant,
                            "dataset": experiment.dataset,
                            "seed": experiment.seed,
                            "status": experiment.status,
                            "error": experiment.error,
                        },
                        commit=False,
                    )
    db.commit()
    db.refresh(job)
    if job.run_id:
        if job.experiment_id:
            experiment = db.get(Experiment, job.experiment_id)
            if experiment and status == "succeeded":
                emit_event(
                    db,
                    job.run_id,
                    "experiment.metric",
                    {
                        "experiment_id": experiment.id,
                        "variant": experiment.variant,
                        "dataset": experiment.dataset,
                        "seed": experiment.seed,
                        "status": "succeeded",
                        "metrics": experiment.metrics,
                    },
                )
        if job.stage_id:
            stage = db.get(Stage, job.stage_id)
            if stage:
                emit_event(
                    db,
                    job.run_id,
                    "stage.log",
                    {
                        "stage": stage.key,
                        "level": "info" if status == "succeeded" else "error",
                        "text": f"runner job {job.id} {status}" + (f": {error}" if error else ""),
                    },
                )
    return job


def _write_series(db: Session, experiment: Experiment, series: Any) -> None:
    if isinstance(series, dict):
        for name, value in series.items():
            if isinstance(value, (int, float)):
                db.add(Metric(experiment_id=experiment.id, name=str(name), value=float(value), step=0))
        return
    if not isinstance(series, list):
        return
    # Avoid duplicate points when a completion is re-reported.
    db.query(Metric).filter(Metric.experiment_id == experiment.id).delete(synchronize_session=False)
    for point in series[:200]:
        if not isinstance(point, dict):
            continue
        step = int(point.get("step") or 0)
        for name, value in point.items():
            if name == "step" or not isinstance(value, (int, float)):
                continue
            db.add(Metric(experiment_id=experiment.id, name=str(name), value=float(value), step=step))


def wait_for_job(
    job_id: str,
    *,
    timeout_seconds: int | None = None,
    poll_seconds: float = 0.35,
) -> dict[str, Any]:
    """Blocking wait used from stage worker threads; returns the runner result."""

    timeout = timeout_seconds or settings.runner_job_timeout_seconds
    deadline = time.time() + timeout
    while time.time() < deadline:
        db = SessionLocal()
        try:
            job = db.get(RunnerJob, job_id)
            if not job:
                raise StageError("Runner 任务记录丢失", "internal")
            if job.status in {"succeeded", "failed", "canceled"}:
                return {
                    "status": job.status,
                    "result": job.result or {},
                    "error": job.error or "",
                }
            if job.run_id:
                run_row = db.get(Run, job.run_id)
                if run_row and run_row.status == "canceled":
                    job.status = "canceled"
                    job.finished_at = utcnow()
                    db.commit()
                    return {"status": "canceled", "result": {}, "error": "run canceled"}
        finally:
            db.close()
        time.sleep(poll_seconds)
    db = SessionLocal()
    try:
        job = db.get(RunnerJob, job_id)
        if job and job.status not in {"succeeded", "failed", "canceled"}:
            job.status = "failed"
            job.error = "runner job timeout"
            job.finished_at = utcnow()
            db.commit()
    finally:
        db.close()
    raise StageError(f"等待 Runner 任务超时（{timeout}s）", "resource", hint="检查 Runner 是否在线或提高超时")
