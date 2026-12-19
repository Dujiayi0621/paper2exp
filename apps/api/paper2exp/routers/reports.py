from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter

from ..deps import CurrentUser, CurrentWriteUser, DbDep, ensure_run_access
from ..errors import AppError
from ..models import Artifact, Report, Run, Stage
from ..schemas import ReportBundle, ReportCreateIn, ReportOut
from ..services import reporting
from ..storage import storage


router = APIRouter(tags=["reports"])


@router.get("/runs/{run_id}/report", response_model=ReportBundle)
def get_run_report(run_id: str, user: CurrentUser, db: DbDep) -> ReportBundle:
    run = ensure_run_access(db, run_id, user)
    artifact = (
        db.query(Artifact)
        .filter(Artifact.run_id == run.id, Artifact.kind == "report_bundle")
        .order_by(Artifact.created_at.desc())
        .first()
    )
    if not artifact:
        raise AppError("E_NOT_FOUND", "报告尚未生成；请等待 S9 完成", 404)
    try:
        bundle = json.loads(storage.read_bytes(artifact.uri).decode("utf-8"))
    except Exception as exc:
        raise AppError("E_INTERNAL", "报告产物损坏", 500) from exc
    reports = db.query(Report).filter(Report.run_id == run.id).order_by(Report.created_at.asc()).all()
    bundle["reports"] = [ReportOut.model_validate(r).model_dump() for r in reports]
    bundle.setdefault("artifact_ids", {})["bundle"] = artifact.id
    return ReportBundle.model_validate(bundle)


@router.post("/reports", response_model=list[ReportOut])
def generate_report(payload: ReportCreateIn, user: CurrentWriteUser, db: DbDep) -> list[ReportOut]:
    run = db.get(Run, payload.run_id)
    if not run:
        raise AppError("E_NOT_FOUND", "Run 不存在", 404)
    from ..deps import ensure_project_access
    from ..models import Project

    project = db.get(Project, run.project_id)
    if not project:
        raise AppError("E_NOT_FOUND", "项目不存在", 404)
    ensure_project_access(db, project.id, user)
    stage = (
        db.query(Stage)
        .filter(Stage.run_id == run.id, Stage.key == "S9")
        .order_by(Stage.attempt.desc())
        .first()
    )
    reporting.build_report_bundle(db, run=run, project=project, stage=stage, write_reports=True)
    rows = db.query(Report).filter(Report.run_id == run.id).order_by(Report.created_at.asc()).all()
    return [ReportOut.model_validate(r) for r in rows]


@router.get("/reports/{report_id}", response_model=ReportOut)
def get_report(report_id: str, user: CurrentUser, db: DbDep) -> ReportOut:
    report = db.get(Report, report_id)
    if not report:
        raise AppError("E_NOT_FOUND", "报告不存在", 404)
    run = db.get(Run, report.run_id)
    if not run:
        raise AppError("E_NOT_FOUND", "报告所属 Run 不存在", 404)
    ensure_run_access(db, run.id, user)
    return ReportOut.model_validate(report)
