from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from ..db import SessionLocal, utcnow
from ..deps import CurrentUser, CurrentWriteUser, DbDep, ensure_project_access, ensure_run_access
from ..errors import AppError
from ..events import emit_event
from ..models import (
    Approval,
    Artifact,
    AuditLog,
    Project,
    Run,
    SSEEvent,
    Stage,
)
from ..schemas import (
    ApprovalIn,
    ApprovalOut,
    DiffFile,
    DiffHunk,
    DiffLine,
    RunBrief,
    RunCreate,
    RunCreated,
    RunDiffOut,
    RunOut,
    RunPage,
)
from ..serializers import serialize_run, serialize_run_brief
from ..services import run_service
from ..services.artifacts import artifact_json
from ..services.diffutil import parse_unified_diff
from ..services.orchestrator import coordinator
from ..storage import storage
from ..workflow_spec import STAGE_KEYS


router = APIRouter(tags=["runs"])
TERMINAL_STATUSES = {"succeeded", "failed", "canceled"}


def _run_created(run: Run) -> RunCreated:
    return RunCreated(
        run_id=run.id,
        status=run.status,
        stages=list(STAGE_KEYS),
        events_url=f"/api/v1/runs/{run.id}/events",
    )


@router.post("/runs", response_model=RunCreated)
async def start_run(payload: RunCreate, user: CurrentWriteUser, db: DbDep) -> RunCreated:
    project = ensure_project_access(db, payload.project_id, user)
    run = run_service.create_run(
        db,
        project,
        budget=payload.budget,
        auto_approve=payload.auto_approve,
        idempotency_key=payload.idempotency_key,
    )
    if run.status not in TERMINAL_STATUSES:
        coordinator.start(run.id)
    db.add(
        AuditLog(
            actor_type="user",
            actor_id=user.id,
            project_id=project.id,
            action="run.create",
            resource=run.id,
            detail={"idempotency_key": payload.idempotency_key or "", "budget": payload.budget.model_dump() if payload.budget else None},
        )
    )
    db.commit()
    return _run_created(run)


@router.get("/runs", response_model=RunPage)
def list_runs(
    user: CurrentUser,
    db: DbDep,
    project_id: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> RunPage:
    query = db.query(Run).join(Project, Run.project_id == Project.id)
    if user.role != "admin":
        query = query.filter(Project.owner_id == user.id)
    if project_id:
        ensure_project_access(db, project_id, user)
        query = query.filter(Run.project_id == project_id)
    if status:
        query = query.filter(Run.status == status)
    total = query.count()
    rows = (
        query.order_by(Run.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return RunPage(items=[serialize_run_brief(db, r) for r in rows], total=total)


@router.get("/runs/{run_id}", response_model=RunOut)
def get_run(run_id: str, user: CurrentUser, db: DbDep) -> RunOut:
    run = ensure_run_access(db, run_id, user)
    return serialize_run(db, run)


@router.get("/runs/{run_id}/events")
async def run_events(
    run_id: str,
    request: Request,
    user: CurrentUser,
    db: DbDep,
    last_event_id: Optional[int] = Query(default=None, ge=0),
):
    run = ensure_run_access(db, run_id, user)
    header_last = request.headers.get("last-event-id")
    try:
        last_id = int(header_last) if header_last is not None else (last_event_id or 0)
    except ValueError:
        last_id = last_event_id or 0
    last_id = max(0, last_id)

    async def event_stream():
        nonlocal last_id
        terminal_empty_polls = 0
        last_ping = time.monotonic()
        while True:
            if await request.is_disconnected():
                break
            events: list[dict] = []
            terminal = False
            missing = False
            session = SessionLocal()
            try:
                rows = (
                    session.query(SSEEvent)
                    .filter(SSEEvent.run_id == run_id, SSEEvent.id > last_id)
                    .order_by(SSEEvent.id.asc())
                    .limit(400)
                    .all()
                )
                current = session.get(Run, run_id)
                if not current:
                    missing = True
                else:
                    terminal = current.status in TERMINAL_STATUSES
                events = [
                    {"id": row.id, "type": row.type, "payload": row.payload}
                    for row in rows
                ]
            finally:
                session.close()
            if missing:
                break
            for event in events:
                last_id = max(last_id, int(event["id"]))
                yield (
                    f"id: {event['id']}\n"
                    f"event: {event['type']}\n"
                    f"data: {json.dumps(event['payload'], ensure_ascii=False)}\n\n"
                )
            if terminal:
                if not events:
                    terminal_empty_polls += 1
                    if terminal_empty_polls >= 2:
                        break
                else:
                    terminal_empty_polls = 0
                await asyncio.sleep(0.25)
                continue
            terminal_empty_polls = 0
            if not events:
                if time.monotonic() - last_ping >= 12.0:
                    last_ping = time.monotonic()
                    yield ": ping\n\n"
                await asyncio.sleep(0.3)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/runs/{run_id}/cancel", response_model=RunOut)
def cancel_run(run_id: str, user: CurrentWriteUser, db: DbDep) -> RunOut:
    run = ensure_run_access(db, run_id, user)
    if run.status in {"succeeded", "failed"}:
        raise AppError("E_STATE", f"Run 已处于终态 {run.status}，不能取消", 409)
    if run.status == "canceled":
        return serialize_run(db, run)
    now = utcnow()
    run.status = "canceled"
    run.finished_at = now
    run.error = "用户取消"
    project = db.get(Project, run.project_id)
    if project:
        project.status = "canceled"
    stages = db.query(Stage).filter(Stage.run_id == run.id).all()
    for stage in stages:
        if stage.status in {"pending", "running", "waiting_human"}:
            stage.status = "canceled"
            stage.ended_at = now
            stage.error = "run canceled"
    approvals = db.query(Approval).filter(Approval.run_id == run.id, Approval.status == "pending").all()
    for approval in approvals:
        approval.status = "canceled"
        approval.decided_at = now
        approval.decided_by = user.id
        approval.note = "Run 已取消"
    db.add(AuditLog(actor_type="user", actor_id=user.id, project_id=run.project_id, action="run.cancel", resource=run.id))
    db.commit()
    emit_event(
        db,
        run.id,
        "run.finished",
        {
            "status": "canceled",
            "current_stage": run.current_stage,
            "grade": run.grade,
            "error": "用户取消",
            "spent_usd": round(run.spent_usd, 6),
            "budget_usd": run.budget_usd,
        },
    )
    coordinator.cancel_task(run.id)
    db.refresh(run)
    return serialize_run(db, run)


@router.post("/runs/{run_id}/resume", response_model=RunCreated)
async def resume_run(run_id: str, user: CurrentWriteUser, db: DbDep) -> RunCreated:
    run = ensure_run_access(db, run_id, user)
    if run.status != "failed":
        raise AppError("E_STATE", f"只有失败的 Run 可以续跑；当前状态 {run.status}", 409)
    other = run_service.active_run(db, run.project_id)
    if other:
        raise AppError("E_STATE", f"项目已有进行中的运行 {other.id}", 409)
    run.status = "pending"
    run.error = ""
    run.finished_at = None
    project = db.get(Project, run.project_id)
    if project:
        project.status = "queued"
    db.add(AuditLog(actor_type="user", actor_id=user.id, project_id=run.project_id, action="run.resume", resource=run.id))
    db.commit()
    coordinator.start(run.id)
    return _run_created(run)


@router.get("/runs/{run_id}/diff", response_model=RunDiffOut)
def run_diff(run_id: str, user: CurrentUser, db: DbDep) -> RunDiffOut:
    run = ensure_run_access(db, run_id, user)
    patch_artifact = (
        db.query(Artifact)
        .filter(Artifact.run_id == run.id, Artifact.kind == "patch")
        .order_by(Artifact.created_at.desc())
        .first()
    )
    if not patch_artifact:
        return RunDiffOut(
            run_id=run.id,
            available=False,
            message="尚未产出补丁；S6 完成后可在此逐 hunk 审阅。",
        )
    try:
        diff_text = storage.read_bytes(patch_artifact.uri).decode("utf-8", errors="replace")
    except Exception:
        raise AppError("E_INTERNAL", "补丁产物读取失败", 500)
    workspace_path = None
    target_id = (run.context or {}).get("target_repo_id")
    from ..models import Repo

    repo = db.get(Repo, target_id) if target_id else None
    if not repo:
        repo = (
            db.query(Repo)
            .filter(Repo.project_id == run.project_id, Repo.role == "target")
            .order_by(Repo.created_at.desc())
            .first()
        )
    if repo and repo.local_path:
        workspace_path = Path(repo.local_path)
    files = parse_unified_diff(diff_text, workspace_path if workspace_path and workspace_path.is_dir() else None)
    test_evidence: dict = {}
    evidence_art = (
        db.query(Artifact)
        .filter(Artifact.run_id == run.id, Artifact.kind == "test_evidence")
        .order_by(Artifact.created_at.desc())
        .first()
    )
    if evidence_art:
        try:
            test_evidence = artifact_json(evidence_art)
        except Exception:
            test_evidence = {}
    changeset_art = (
        db.query(Artifact)
        .filter(Artifact.run_id == run.id, Artifact.kind == "changeset")
        .order_by(Artifact.created_at.desc())
        .first()
    )
    changeset: dict = {}
    if changeset_art:
        try:
            changeset = artifact_json(changeset_art)
        except Exception:
            changeset = {}
    tests: list[dict] = []
    for name, data in (test_evidence.get("assertions") or {}).items():
        if isinstance(data, dict):
            tests.append(
                {
                    "name": name if name.startswith("assert_") else f"assert_{name}",
                    "passed": bool(data.get("passed")),
                    "detail": data,
                }
            )
    if test_evidence.get("pytest"):
        pytest = test_evidence["pytest"]
        tests.append(
            {
                "name": "pytest",
                "passed": bool(pytest.get("passed")),
                "command": pytest.get("command"),
                "duration_ms": pytest.get("duration_ms"),
                "output": (pytest.get("output") or "")[-1500:],
            }
        )
    diff_files = [DiffFile.model_validate(f) for f in files]
    return RunDiffOut(
        run_id=run.id,
        available=True,
        patch_artifact_id=patch_artifact.id,
        files=diff_files,
        additions=sum(f["added"] for f in files),
        deletions=sum(f["deleted"] for f in files),
        message="",
        tests=tests,
        changeset=changeset,
    )


@router.get("/runs/{run_id}/approvals", response_model=list[ApprovalOut])
def list_approvals(run_id: str, user: CurrentUser, db: DbDep) -> list[ApprovalOut]:
    ensure_run_access(db, run_id, user)
    rows = (
        db.query(Approval)
        .filter(Approval.run_id == run_id)
        .order_by(Approval.requested_at.asc())
        .all()
    )
    return [ApprovalOut.model_validate(r) for r in rows]


@router.post("/runs/{run_id}/approvals", response_model=ApprovalOut)
def decide_approval(run_id: str, payload: ApprovalIn, user: CurrentWriteUser, db: DbDep) -> ApprovalOut:
    run = ensure_run_access(db, run_id, user)
    approval = (
        db.query(Approval)
        .filter(Approval.run_id == run.id, Approval.status == "pending")
        .order_by(Approval.requested_at.desc())
        .first()
    )
    if not approval:
        raise AppError("E_STATE", "当前没有待处理的人工审批", 409)
    if payload.decision == "reject" and not payload.note.strip():
        raise AppError("E_INVALID_ARGS", "驳回必须填写具体理由，理由会回流给下一次智能体会话", 400)
    status = {"accept": "accepted", "edit": "edited", "reject": "rejected"}[payload.decision]
    approval.status = status
    approval.decision = payload.decision
    approval.note = payload.note.strip()
    approval.hunk_decisions = payload.hunk_decisions or {}
    approval.decided_at = utcnow()
    approval.decided_by = user.id
    db.add(
        AuditLog(
            actor_type="user",
            actor_id=user.id,
            project_id=run.project_id,
            action=f"approval.{payload.decision}",
            resource=approval.id,
            detail={"gate": approval.gate, "note": payload.note[:1000], "hunk_decisions": payload.hunk_decisions or {}},
        )
    )
    db.commit()
    db.refresh(approval)
    return ApprovalOut.model_validate(approval)
