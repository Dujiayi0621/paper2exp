from __future__ import annotations

from sqlalchemy.orm import Session

from ..errors import AppError
from ..models import Paper, Project, Run, Stage
from ..schemas import Budget
from ..workflow_spec import STAGE_KEYS, STAGE_NAME


ACTIVE_RUN_STATUSES = {"pending", "running", "waiting_human"}
TERMINAL_RUN_STATUSES = {"succeeded", "failed", "canceled"}


def active_run(db: Session, project_id: str) -> Run | None:
    return (
        db.query(Run)
        .filter(Run.project_id == project_id, Run.status.in_(list(ACTIVE_RUN_STATUSES)))
        .order_by(Run.created_at.desc())
        .first()
    )


def _validate_sources(db: Session, project: Project) -> None:
    if project.scenario == "demo":
        return
    paper = db.query(Paper).filter(Paper.project_id == project.id).first()
    has_paper = bool(project.paper_url or (paper and paper.pdf_uri))
    if not has_paper:
        raise AppError("E_INVALID_ARGS", "缺少论文输入：请填写论文链接或上传 PDF", 400)
    has_repo = bool(project.target_repo_url or project.target_repo_zip)
    if not has_repo:
        raise AppError("E_INVALID_ARGS", "缺少目标代码库：请填写 Git URL 或上传 zip", 400)


def create_run(
    db: Session,
    project: Project,
    *,
    budget: Budget | None = None,
    auto_approve: bool | None = None,
    idempotency_key: str | None = None,
) -> Run:
    key = (idempotency_key or "").strip()
    if key:
        existing = (
            db.query(Run)
            .filter(Run.project_id == project.id, Run.idempotency_key == key)
            .order_by(Run.created_at.desc())
            .first()
        )
        if existing:
            return existing
    current = active_run(db, project.id)
    if current:
        raise AppError(
            "E_STATE",
            f"项目已有进行中的运行 {current.id}（{current.status}），同一项目同时只允许 1 个 run",
            409,
            details={"active_run_id": current.id, "status": current.status},
        )
    _validate_sources(db, project)
    b = budget or Budget(
        usd=project.budget_usd,
        gpu_hours=project.budget_gpu_hours,
        max_tokens=project.budget_max_tokens,
    )
    run = Run(
        project_id=project.id,
        status="pending",
        budget_usd=b.usd,
        budget_gpu_hours=b.gpu_hours,
        budget_max_tokens=b.max_tokens,
        auto_approve=project.auto_approve if auto_approve is None else bool(auto_approve),
        execution_mode=project.execution_mode,
        idempotency_key=key,
        context={},
    )
    db.add(run)
    db.flush()
    for key_name in STAGE_KEYS:
        db.add(
            Stage(
                run_id=run.id,
                key=key_name,
                name=STAGE_NAME[key_name],
                status="pending",
                attempt=1,
            )
        )
    project.latest_run_id = run.id
    project.status = "queued"
    db.commit()
    db.refresh(run)
    return run
