from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.orm import Session

from .models import (
    Approval,
    Artifact,
    Experiment,
    Innovation,
    Paper,
    Project,
    RepairRecord,
    Repo,
    Run,
    Stage,
)
from .schemas import (
    ApprovalOut,
    ArtifactOut,
    BudgetOut,
    InnovationOut,
    PaperOut,
    ProjectOut,
    RepairOut,
    RepoOut,
    RunBrief,
    RunOut,
    SpentOut,
    StageOut,
)
from .security import create_artifact_token
from .workflow_spec import STAGE_KEYS, STAGE_NAME


def file_url(artifact_id: str) -> str:
    return f"/api/v1/artifacts/{artifact_id}/download?token={create_artifact_token(artifact_id)}"


def serialize_artifact(artifact: Artifact, *, with_url: bool = True) -> ArtifactOut:
    data = ArtifactOut.model_validate(artifact)
    if with_url:
        data.download_url = file_url(artifact.id)
    return data


def serialize_paper(paper: Paper) -> PaperOut:
    out = PaperOut.model_validate(paper)
    out.pdf_available = bool(paper.pdf_uri)
    out.pdf_url = f"/api/v1/projects/{paper.project_id}/paper/file" if paper.pdf_uri else None
    return out


def latest_stages(db: Session, run_id: str) -> list[Stage]:
    rows = (
        db.query(Stage)
        .filter(Stage.run_id == run_id)
        .order_by(Stage.key, Stage.attempt.asc())
        .all()
    )
    latest: dict[str, Stage] = {}
    counts: dict[str, int] = {}
    for stage in rows:
        latest[stage.key] = stage
        counts[stage.key] = counts.get(stage.key, 0) + 1
    ordered: list[Stage] = []
    for key in STAGE_KEYS:
        if key in latest:
            stage = latest[key]
            ordered.append((stage, counts.get(key, 1)))  # type: ignore[arg-type]
    return ordered  # type: ignore[return-value]


def _progress(run: Run, stages: list[Stage]) -> tuple[float, int]:
    total = len(STAGE_KEYS)
    by_key = {s.key: s for s in stages}
    completed = sum(
        1 for k in STAGE_KEYS if k in by_key and by_key[k].status in {"succeeded", "skipped"}
    )
    running = sum(1 for k in STAGE_KEYS if k in by_key and by_key[k].status == "running")
    if run.status in {"succeeded", "failed", "canceled"}:
        return (1.0 if run.status == "succeeded" else completed / total), completed
    return min(1.0, (completed + 0.35 * running) / total), completed


def serialize_run_brief(db: Session, run: Run) -> RunBrief:
    stages_with_counts = latest_stages(db, run.id)
    stages = [s for s, _ in stages_with_counts]  # type: ignore[misc]
    progress, completed = _progress(run, stages)
    return RunBrief(
        id=run.id,
        status=run.status,
        current_stage=run.current_stage,
        grade=run.grade,
        spent_usd=round(run.spent_usd, 6),
        budget_usd=run.budget_usd,
        spent_gpu_hours=round(run.spent_gpu_hours, 6),
        budget_gpu_hours=run.budget_gpu_hours,
        progress=round(progress, 4),
        completed_stages=completed,
        total_stages=len(STAGE_KEYS),
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
        error=run.error,
    )


def serialize_stage(stage: Stage, attempts_count: int = 1) -> StageOut:
    return StageOut(
        id=stage.id,
        key=stage.key,
        name=stage.name or STAGE_NAME.get(stage.key, stage.key),
        status=stage.status,
        attempt=stage.attempt,
        attempts_count=attempts_count,
        started_at=stage.started_at,
        ended_at=stage.ended_at,
        error=stage.error,
        error_category=stage.error_category,
        progress=stage.progress,
        output=stage.output or {},
    )


def serialize_run(db: Session, run: Run, *, include_artifacts: bool = True) -> RunOut:
    stages_with_counts = latest_stages(db, run.id)
    stages = [serialize_stage(s, c) for s, c in stages_with_counts]  # type: ignore[misc]
    approvals = (
        db.query(Approval)
        .filter(Approval.run_id == run.id)
        .order_by(Approval.requested_at.asc())
        .all()
    )
    artifacts: list[Artifact] = []
    if include_artifacts:
        artifacts = (
            db.query(Artifact)
            .filter(Artifact.run_id == run.id)
            .order_by(Artifact.created_at.asc())
            .all()
        )
    repairs = (
        db.query(RepairRecord)
        .filter(RepairRecord.run_id == run.id)
        .order_by(RepairRecord.created_at.asc())
        .all()
    )
    pending = next((a for a in approvals if a.status == "pending"), None)
    return RunOut(
        id=run.id,
        project_id=run.project_id,
        status=run.status,
        current_stage=run.current_stage,
        grade=run.grade,
        execution_mode=run.execution_mode,
        auto_approve=run.auto_approve,
        budget=BudgetOut(usd=run.budget_usd, gpu_hours=run.budget_gpu_hours, max_tokens=run.budget_max_tokens),
        spent=SpentOut(
            usd=round(run.spent_usd, 6),
            gpu_hours=round(run.spent_gpu_hours, 6),
            tokens=run.spent_tokens,
        ),
        started_at=run.started_at,
        finished_at=run.finished_at,
        created_at=run.created_at,
        updated_at=run.updated_at,
        error=run.error,
        stages=stages,
        approvals=[ApprovalOut.model_validate(a) for a in approvals],
        artifacts=[serialize_artifact(a) for a in artifacts],
        repairs=[RepairOut.model_validate(r) for r in repairs],
        pending_approval=ApprovalOut.model_validate(pending) if pending else None,
    )


def serialize_project(db: Session, project: Project, *, with_runs: bool = True) -> ProjectOut:
    paper = db.query(Paper).filter(Paper.project_id == project.id).first()
    run = None
    if project.latest_run_id:
        run = db.get(Run, project.latest_run_id)
    elif with_runs:
        run = (
            db.query(Run)
            .filter(Run.project_id == project.id)
            .order_by(Run.created_at.desc())
            .first()
        )
    repo_rows = (
        db.query(Repo).filter(Repo.project_id == project.id).order_by(Repo.created_at.asc()).all()
    )
    if paper is not None:
        paper_out = serialize_paper(paper)
    else:
        paper_out = None
    return ProjectOut(
        id=project.id,
        title=project.title,
        description=project.description,
        scenario=project.scenario,
        status=project.status,
        paper_url=project.paper_url,
        target_repo_url=project.target_repo_url,
        target_dirs=project.target_dirs or [],
        execution_mode=project.execution_mode,
        auto_approve=project.auto_approve,
        experiment_config=project.experiment_config or {},
        budget=BudgetOut(
            usd=project.budget_usd,
            gpu_hours=project.budget_gpu_hours,
            max_tokens=project.budget_max_tokens,
        ),
        created_at=project.created_at,
        updated_at=project.updated_at,
        paper=paper_out,
        latest_run=serialize_run_brief(db, run) if run else None,
        innovation_count=db.query(func.count(Innovation.id))
        .filter(Innovation.project_id == project.id)
        .scalar()
        or 0,
        repos=[RepoOut.model_validate(r) for r in repo_rows],
    )


def serialize_innovation(row: Innovation) -> InnovationOut:
    return InnovationOut.model_validate(row)
