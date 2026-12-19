from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from typing import Any

from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal, utcnow
from ..errors import StageError
from ..events import emit_event, stage_log
from ..models import (
    Approval,
    Artifact,
    Project,
    RepairRecord,
    Run,
    Stage,
)
from ..workflow_spec import (
    CATEGORY_RETRY,
    GATE_KEYS,
    MAX_ATTEMPTS,
    STAGE_INDEX,
    STAGE_KEYS,
    STAGE_NAME,
    STAGE_TIMEOUT_SECONDS,
)
from .artifacts import artifact_json
from . import demo_adapter
from .stages import StageExecutor

logger = logging.getLogger("paper2exp.orchestrator")


REPAIR_PLAN = {
    "transient": ("L1", "backoff_retry_or_switch_endpoint"),
    "tool": ("L1", "correct_tool_arguments_and_retry"),
    "model": ("L1", "trim_context_or_switch_model_and_retry"),
    "environment": ("L2", "switch_compatible_dependency_or_image_and_retry"),
    "resource": ("L2", "reduce_batch_or_gpu_pressure_and_retry"),
    "code": ("L2", "regenerate_patch_with_failure_log_and_retry"),
    "data": ("L4", "escalate_missing_data_to_human"),
    "security": ("L4", "block_and_escalate_security_violation"),
    "budget": ("L4", "block_new_work_and_escalate_budget"),
    "too_large": ("L4", "escalate_oversized_input"),
    "internal": ("L4", "escalate_internal_error_with_diagnostics"),
}


def latest_stage_map(db: Session, run_id: str) -> dict[str, Stage]:
    rows = db.query(Stage).filter(Stage.run_id == run_id).order_by(Stage.key, Stage.attempt.asc()).all()
    latest: dict[str, Stage] = {}
    for row in rows:
        latest[row.key] = row
    return latest


def _new_stage(db: Session, run_id: str, key: str, attempt: int, status: str = "pending") -> Stage:
    stage = Stage(
        run_id=run_id,
        key=key,
        name=STAGE_NAME.get(key, key),
        status=status,
        attempt=attempt,
    )
    db.add(stage)
    db.flush()
    return stage


def _provider_for(run: Run, project: Project) -> dict[str, Any]:
    return {
        "execution_mode": run.execution_mode,
        "coding_agent": settings.coding_agent,
        "llm_configured": bool(settings.llm_base_url and settings.llm_model),
        "scenario": project.scenario,
    }


class RunCoordinator:
    """Deterministic, DB-backed stage loop for the single-machine deployment.

    The stage contract is intentionally transport-agnostic: a Temporal worker can call the same
    StageExecutor activities and replace the wake-up/lock loop without changing stage semantics.
    """

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self.executor = StageExecutor()

    # -------------------------------------------------------------- lifecycle
    def start(self, run_id: str) -> None:
        existing = self._tasks.get(run_id)
        if existing and not existing.done():
            return
        loop = asyncio.get_running_loop()
        task = loop.create_task(self._run_wrapper(run_id), name=f"paper2exp-run-{run_id}")
        self._tasks[run_id] = task

        def _cleanup(_task: asyncio.Task[None]) -> None:
            if self._tasks.get(run_id) is _task:
                self._tasks.pop(run_id, None)

        task.add_done_callback(_cleanup)

    def cancel_task(self, run_id: str) -> None:
        task = self._tasks.get(run_id)
        if task and not task.done():
            task.cancel()

    def is_active(self, run_id: str) -> bool:
        task = self._tasks.get(run_id)
        return bool(task and not task.done())

    async def _run_wrapper(self, run_id: str) -> None:
        try:
            await self._drive(run_id)
        except asyncio.CancelledError:
            logger.info("run %s coordinator task cancelled", run_id)
            return
        except Exception as exc:  # last-resort safety net: never leave a run silently running
            logger.exception("run %s coordinator crashed", run_id)
            self._finalize_failed(run_id, f"编排器异常: {type(exc).__name__}: {str(exc)[:600]}")

    # -------------------------------------------------------------- main loop
    async def _drive(self, run_id: str) -> None:
        while True:
            db = SessionLocal()
            try:
                run = db.get(Run, run_id)
                if not run:
                    return
                if run.status in {"canceled", "failed", "succeeded"}:
                    return
                if run.status in {"pending", "running"}:
                    if not run.started_at:
                        run.started_at = utcnow()
                    if run.status == "pending":
                        run.status = "running"
                    project = db.get(Project, run.project_id)
                    if project and project.status in {"draft", "failed", "waiting_human", "pending"}:
                        project.status = "running"
                    db.commit()
                    payload = {
                        "status": "running",
                        "current_stage": run.current_stage,
                        "budget": {
                            "usd": run.budget_usd,
                            "gpu_hours": run.budget_gpu_hours,
                            "max_tokens": run.budget_max_tokens,
                        },
                        "provider": _provider_for(run, project) if project else {},
                        "stages": [
                            {
                                "key": s.key,
                                "name": s.name,
                                "status": s.status,
                                "attempt": s.attempt,
                            }
                            for s in latest_stage_map(db, run_id).values()
                        ],
                    }
                    emit_event(db, run_id, "run.started", payload, commit=True)
                stages = latest_stage_map(db, run_id)
                next_key: str | None = None
                for key in STAGE_KEYS:
                    stage = stages.get(key)
                    if stage is None:
                        _new_stage(db, run_id, key, 1, "pending")
                        db.commit()
                        next_key = key
                        break
                    if stage.status in {"succeeded", "skipped"}:
                        continue
                    next_key = key
                    break
                if next_key is None:
                    self._finalize_success(run_id)
                    return
            finally:
                db.close()
            if next_key in GATE_KEYS:
                keep_going = await self._handle_gate(run_id, next_key)
            else:
                keep_going = await self._execute_with_retries(run_id, next_key)
            if not keep_going:
                return

    # -------------------------------------------------------------- stage retries
    async def _execute_with_retries(self, run_id: str, key: str) -> bool:
        attempts_this_invocation = 0
        while True:
            db = SessionLocal()
            try:
                run = db.get(Run, run_id)
                if not run or run.status in {"canceled", "failed", "succeeded"}:
                    return False
                project = db.get(Project, run.project_id)
                stages = latest_stage_map(db, run_id)
                latest = stages.get(key)
                now = utcnow()
                if latest is not None and latest.status == "pending" and latest.started_at is None:
                    stage = latest
                    stage.status = "running"
                    stage.started_at = now
                    stage.error = ""
                    stage.error_category = ""
                else:
                    if latest is not None and latest.status == "running":
                        latest.status = "failed"
                        latest.error = "worker interrupted; recovered by coordinator"
                        latest.ended_at = now
                    attempt_number = (latest.attempt + 1) if latest else 1
                    stage = _new_stage(db, run_id, key, attempt_number, "running")
                    stage.started_at = now
                if run.status == "pending":
                    run.status = "running"
                if not run.started_at:
                    run.started_at = now
                run.current_stage = key
                if project:
                    project.status = "running"
                fingerprint = hashlib.sha256(
                    json.dumps(
                        {"run": run_id, "stage": key, "context": run.context or {}, "previous": {k: (s.output or {}) for k, s in stages.items() if k != key}},
                        sort_keys=True,
                        default=str,
                    ).encode()
                ).hexdigest()
                stage.input_hash = fingerprint
                stage.idempotency_key = hashlib.sha256(f"{run_id}:{key}:{fingerprint}".encode()).hexdigest()
                db.commit()
                emit_event(
                    db,
                    run_id,
                    "stage.started",
                    {
                        "stage": key,
                        "name": STAGE_NAME.get(key, key),
                        "attempt": stage.attempt,
                        "stage_id": stage.id,
                        "started_at": now.isoformat(),
                        "estimated_timeout_seconds": STAGE_TIMEOUT_SECONDS.get(key, 300),
                    },
                )
                stage_id = stage.id
                attempt = stage.attempt
            finally:
                db.close()
            attempts_this_invocation += 1
            try:
                timeout = STAGE_TIMEOUT_SECONDS.get(key, 300)
                result = await asyncio.wait_for(
                    asyncio.to_thread(self.executor.execute, run_id, key, attempt, stage_id),
                    timeout=timeout,
                )
            except asyncio.TimeoutError:
                error = StageError(
                    f"阶段执行超时（{STAGE_TIMEOUT_SECONDS.get(key, 300)}s）",
                    "resource",
                    retryable=False,
                    hint="检查运行日志与外部依赖；可提高超时或缩小任务后重试",
                )
                return await self._handle_stage_failure(run_id, key, stage_id, attempt, error, attempts_this_invocation)
            except Exception as exc:  # classified below
                if isinstance(exc, StageError):
                    error = exc
                else:
                    error = StageError(
                        f"{type(exc).__name__}: {str(exc)[:1500]}",
                        "internal",
                        retryable=True,
                        hint="查看阶段日志与 trace_id",
                    )
                keep = await self._handle_stage_failure(run_id, key, stage_id, attempt, error, attempts_this_invocation)
                if not keep:
                    return False
                continue
            db = SessionLocal()
            try:
                run = db.get(Run, run_id)
                if not run or run.status == "canceled":
                    return False
                stage = db.get(Stage, stage_id)
                if stage:
                    stage.status = "succeeded"
                    stage.ended_at = utcnow()
                    stage.progress = 1.0
                    stage.output = result or {}
                    stage.error = ""
                    stage.error_category = ""
                run.current_stage = key
                pending_repair = (
                    db.query(RepairRecord)
                    .filter(
                        RepairRecord.run_id == run_id,
                        RepairRecord.stage_key == key,
                        RepairRecord.outcome == "retrying",
                    )
                    .order_by(RepairRecord.created_at.desc())
                    .first()
                )
                if pending_repair:
                    pending_repair.outcome = "recovered"
                db.commit()
                emit_event(
                    db,
                    run_id,
                    "stage.completed",
                    {
                        "stage": key,
                        "name": STAGE_NAME.get(key, key),
                        "attempt": attempt,
                        "stage_id": stage_id,
                        "status": "succeeded",
                    },
                )
            finally:
                db.close()
            return True

    async def _handle_stage_failure(
        self,
        run_id: str,
        key: str,
        stage_id: str,
        attempt: int,
        error: StageError,
        attempts_this_invocation: int,
    ) -> bool:
        category = error.category
        if category not in CATEGORY_RETRY and category not in {"budget", "too_large"}:
            category = "internal"
        retry_conf = CATEGORY_RETRY.get(category, {"attempts": 0, "backoff": []})
        stage_limit = MAX_ATTEMPTS.get(key, 3)
        limit = min(stage_limit, int(retry_conf.get("attempts", 0))) if error.retryable else 0
        will_retry = bool(error.retryable and attempts_this_invocation < limit)
        level, action = REPAIR_PLAN.get(category, ("L4", "escalate"))
        delay = 0.0
        if will_retry:
            backoff = retry_conf.get("backoff") or [0.25]
            delay = float(backoff[min(attempts_this_invocation - 1, len(backoff) - 1)]) * settings.run_retry_base_seconds * 4.0
        db = SessionLocal()
        try:
            run = db.get(Run, run_id)
            if not run or run.status == "canceled":
                return False
            stage = db.get(Stage, stage_id)
            now = utcnow()
            if stage:
                stage.status = "failed"
                stage.ended_at = now
                stage.error = error.message[:4000]
                stage.error_category = category
                stage.output = {
                    "error": error.message[:1000],
                    "hint": error.hint,
                    "retrying": will_retry,
                    "diagnostic": (error.details if isinstance(error.details, dict) else {}),
                }
            project = db.get(Project, run.project_id)
            plan = {
                "action": action,
                "retry": will_retry,
                "retry_limit": limit,
                "attempt": attempt,
                "delay_seconds": round(delay, 3),
                "hint": error.hint,
                "instance": run.execution_mode,
                "provider": settings.coding_agent,
            }
            repair = RepairRecord(
                run_id=run_id,
                stage_key=key,
                attempt=attempt,
                category=category,
                signal=f"{category}: {error.message[:500]}",
                diagnosis=error.message[:4000],
                plan=plan,
                level=level,
                outcome="retrying" if will_retry else "escalated",
            )
            db.add(repair)
            if not will_retry:
                run.status = "failed"
                run.finished_at = now
                run.current_stage = key
                run.error = (error.message + (f" 建议: {error.hint}" if error.hint else ""))[:4000]
                if project:
                    project.status = "failed"
            db.commit()
            emit_event(
                db,
                run_id,
                "stage.failed",
                {
                    "stage": key,
                    "name": STAGE_NAME.get(key, key),
                    "attempt": attempt,
                    "stage_id": stage_id,
                    "error": error.message[:2000],
                    "error_category": category,
                    "hint": error.hint,
                    "level": level,
                    "action": action,
                    "will_retry": will_retry,
                },
            )
            emit_event(
                db,
                run_id,
                "repair.recorded",
                {
                    "repair_id": repair.id,
                    "stage": key,
                    "attempt": attempt,
                    "category": category,
                    "level": level,
                    "action": action,
                    "outcome": repair.outcome,
                    "diagnosis": error.message[:1000],
                    "plan": plan,
                },
            )
            if not will_retry:
                emit_event(db, run_id, "run.finished", self._run_finished_payload(run, key, run.error))
                return False
            stage_log(
                db,
                run_id,
                key,
                f"第 {attempt} 次执行失败（{category}）；{action}，{delay:.2f}s 后重试。",
                level="warn",
            )
        finally:
            db.close()
        await asyncio.sleep(max(delay, 0.05))
        return True

    # -------------------------------------------------------------- human gates
    async def _handle_gate(self, run_id: str, gate_key: str) -> bool:
        db = SessionLocal()
        try:
            run = db.get(Run, run_id)
            if not run or run.status in {"canceled", "failed", "succeeded"}:
                return False
            project = db.get(Project, run.project_id)
            stages = latest_stage_map(db, run_id)
            latest = stages.get(gate_key)
            if latest is None or latest.status in {"failed", "exhausted"}:
                attempt = (latest.attempt + 1) if latest else 1
                stage = _new_stage(db, run_id, gate_key, attempt, "waiting_human")
                stage.started_at = utcnow()
            else:
                stage = latest
                if stage.status in {"pending", "running"}:
                    stage.status = "waiting_human"
                    stage.started_at = utcnow()
            run.status = "waiting_human"
            run.current_stage = gate_key
            if project:
                project.status = "waiting_human"
            db.commit()
            approval = (
                db.query(Approval)
                .filter(Approval.run_id == run_id, Approval.gate == gate_key)
                .order_by(Approval.requested_at.desc())
                .first()
            )
            if approval is None or approval.status != "pending":
                payload, payload_ref = self._build_gate_payload(db, run, project, gate_key)
                approval = Approval(
                    run_id=run_id,
                    stage_id=stage.id,
                    gate=gate_key,
                    status="pending",
                    payload_ref=payload_ref,
                    payload=payload,
                    requested_at=utcnow(),
                )
                db.add(approval)
                db.commit()
                db.refresh(approval)
                emit_event(
                    db,
                    run_id,
                    "approval.requested",
                    {
                        "approval_id": approval.id,
                        "gate": gate_key,
                        "stage_id": stage.id,
                        "payload_ref": payload_ref,
                        "payload": payload,
                        "requested_at": approval.requested_at.isoformat() if approval.requested_at else None,
                    },
                )
                emit_event(db, run_id, "run.status", {"status": "waiting_human", "current_stage": gate_key})
            approval_id = approval.id
            stage_id = stage.id
            if run.auto_approve and approval.status == "pending":
                approval.status = "accepted"
                approval.decision = "accept"
                approval.note = "自动通过（演示/无人值守模式）"
                approval.decided_at = utcnow()
                approval.decided_by = "system"
                db.commit()
        finally:
            db.close()
        while True:
            await asyncio.sleep(0.25)
            db = SessionLocal()
            try:
                run = db.get(Run, run_id)
                approval = db.get(Approval, approval_id)
                if not run or not approval:
                    return False
                if run.status == "canceled":
                    return False
                if approval.status != "pending":
                    break
            finally:
                db.close()
        db = SessionLocal()
        try:
            run = db.get(Run, run_id)
            project = db.get(Project, run.project_id) if run else None
            approval = db.get(Approval, approval_id)
            stage = db.get(Stage, stage_id)
            if not run or not approval or not stage:
                return False
            decision = approval.decision or ("reject" if approval.status == "rejected" else "accept")
            note = approval.note or ""
            if approval.decided_at is None:
                approval.decided_at = utcnow()
            if decision in {"accept", "edit"}:
                if approval.status not in {"accepted", "edited"}:
                    approval.status = "accepted"
                stage.status = "succeeded"
                stage.ended_at = utcnow()
                stage.progress = 1.0
                stage.output = {"decision": decision, "note": note, "approval_id": approval.id}
                run.status = "running"
                run.error = ""
                if project:
                    project.status = "running"
                db.commit()
                emit_event(
                    db,
                    run_id,
                    "approval.decided",
                    {
                        "approval_id": approval.id,
                        "gate": gate_key,
                        "decision": decision,
                        "note": note,
                        "decided_at": approval.decided_at.isoformat() if approval.decided_at else None,
                    },
                )
                emit_event(
                    db,
                    run_id,
                    "stage.completed",
                    {
                        "stage": gate_key,
                        "name": STAGE_NAME.get(gate_key, gate_key),
                        "attempt": stage.attempt,
                        "stage_id": stage.id,
                        "status": "succeeded",
                    },
                )
                emit_event(db, run_id, "run.status", {"status": "running", "current_stage": gate_key, "decision": decision})
                if gate_key == "G1" and run.grade == "C":
                    self._skip_after_c(db, run, project)
                return True
            if approval.status != "rejected":
                approval.status = "rejected"
            approval.decision = "reject"
            stage.status = "failed"
            stage.error = "人工驳回"
            stage.error_category = "human_rejected"
            stage.ended_at = utcnow()
            stage.output = {"decision": "reject", "note": note, "approval_id": approval.id}
            if gate_key == "G2":
                ctx = dict(run.context or {})
                rejections = int(ctx.get("g2_rejections") or 0) + 1
                ctx["g2_rejections"] = rejections
                run.context = ctx
                if rejections <= 1:
                    stage_map = latest_stage_map(db, run_id)
                    next_s6 = (stage_map["S6"].attempt + 1) if "S6" in stage_map else 1
                    _new_stage(db, run_id, "S6", next_s6, "pending")
                    _new_stage(db, run_id, "G2", stage.attempt + 1, "pending")
                    run.status = "running"
                    run.current_stage = "S6"
                    if project:
                        project.status = "running"
                    db.commit()
                    emit_event(
                        db,
                        run_id,
                        "approval.decided",
                        {"approval_id": approval.id, "gate": gate_key, "decision": "reject", "note": note, "rework": True},
                    )
                    emit_event(
                        db,
                        run_id,
                        "stage.failed",
                        {
                            "stage": gate_key,
                            "stage_id": stage.id,
                            "error": "人工驳回，回到 S6",
                            "error_category": "human_rejected",
                            "hint": note,
                            "will_retry": True,
                        },
                    )
                    emit_event(db, run_id, "run.status", {"status": "running", "current_stage": "S6", "decision": "reject"})
                    stage_log(
                        db,
                        run_id,
                        "G2",
                        f"G2 被驳回，带意见回到 S6 重新生成补丁：{note or '无附加意见'}",
                        level="warn",
                    )
                    return True
            run.status = "failed"
            run.error = f"{gate_key} 被人工驳回" + (f": {note}" if note else "")
            run.finished_at = utcnow()
            if project:
                project.status = "failed"
            db.commit()
            emit_event(
                db,
                run_id,
                "approval.decided",
                {"approval_id": approval.id, "gate": gate_key, "decision": "reject", "note": note},
            )
            emit_event(
                db,
                run_id,
                "stage.failed",
                {
                    "stage": gate_key,
                    "name": STAGE_NAME.get(gate_key, gate_key),
                    "stage_id": stage.id,
                    "error": "人工驳回",
                    "error_category": "human_rejected",
                    "will_retry": False,
                },
            )
            emit_event(db, run_id, "run.finished", self._run_finished_payload(run, gate_key, run.error))
            return False
        finally:
            db.close()

    def _skip_after_c(self, db: Session, run: Run, project: Project | None) -> None:
        stages = latest_stage_map(db, run.id)
        skipped: list[str] = []
        skipped_stage_ids: list[str] = []
        for key in STAGE_KEYS:
            if STAGE_INDEX[key] <= STAGE_INDEX["G1"] or key == "S9":
                continue
            stage = stages.get(key)
            if stage is None:
                stage = _new_stage(db, run.id, key, 1, "skipped")
            stage.status = "skipped"
            stage.ended_at = utcnow()
            stage.progress = 1.0
            stage.output = {"reason": "grade C plan-only path"}
            skipped.append(key)
            skipped_stage_ids.append(stage.id)
        run.current_stage = "S9"
        if project:
            project.status = "running"
        db.commit()
        for key in skipped:
            stage = stages.get(key)
            if stage:
                emit_event(
                    db,
                    run.id,
                    "stage.skipped",
                    {
                        "stage": key,
                        "name": STAGE_NAME.get(key, key),
                        "stage_id": stage.id,
                        "status": "skipped",
                        "reason": "grade C plan-only path",
                    },
                )
        emit_event(
            db,
            run.id,
            "run.status",
            {"status": "running", "current_stage": "S9", "skipped_stages": skipped, "reason": "grade C plan-only path"},
        )

    def _build_gate_payload(
        self, db: Session, run: Run, project: Project | None, gate_key: str
    ) -> tuple[dict[str, Any], str]:
        from ..models import Innovation

        if gate_key == "G1":
            innovations = (
                db.query(Innovation)
                .filter(Innovation.project_id == run.project_id)
                .order_by(Innovation.created_at.asc())
                .all()
            )
            art = (
                db.query(Artifact)
                .filter(Artifact.run_id == run.id, Artifact.kind == "innovations")
                .order_by(Artifact.created_at.desc())
                .first()
            )
            matrix_cfg = (project.experiment_config or {}) if project else {}
            if project and project.scenario == "demo":
                # Mirror S7: user-supplied demo config overrides the default 7x4x3 matrix.
                variants = matrix_cfg.get("variants") or demo_adapter.variants()
                datasets = matrix_cfg.get("datasets") or demo_adapter.datasets()
                seeds = matrix_cfg.get("seeds") or demo_adapter.seeds()
                total = len(variants) * len(datasets) * len(seeds)
                est_gpu = total * float(matrix_cfg.get("gpu_hours_per_experiment", 0.05))
            else:
                variants = matrix_cfg.get("variants") or [{"id": "full"}, {"id": "baseline"}]
                datasets = matrix_cfg.get("datasets") or ["default"]
                seeds = matrix_cfg.get("seeds") or [0]
                total = len(variants) * len(datasets) * len(seeds)
                est_gpu = total * float(matrix_cfg.get("gpu_hours_per_experiment", 0.1))
            payload = {
                "gate": "G1",
                "grade": run.grade,
                "innovation_ids": [i.id for i in innovations],
                "innovations": [
                    {
                        "id": i.id,
                        "title": i.title,
                        "module_hint": i.module_hint,
                        "level": i.level,
                        "confidence": i.confidence,
                        "equation": i.equation,
                        "page": (i.evidence or {}).get("page"),
                    }
                    for i in innovations
                ],
                "budget": {
                    "usd": run.budget_usd,
                    "gpu_hours": run.budget_gpu_hours,
                    "max_tokens": run.budget_max_tokens,
                },
                "estimate": {
                    "matrix_tasks": total,
                    "estimated_gpu_hours": round(est_gpu, 3),
                    "estimated_usd_gpu": round(est_gpu * settings.gpu_cost_per_hour, 3),
                },
                "message": (
                    "请确认创新点范围与预算。确认后开始仓库发现、环境重建与移植。"
                    if run.grade != "C"
                    else "该论文为 C 级：确认后将只生成方法卡片与复现方案，不安排算力实验。"
                ),
            }
            return payload, art.id if art else ""
        ctx = run.context or {}
        s6 = ctx.get("s6") or {}
        evidence_summary: dict[str, Any] = {}
        changeset: dict[str, Any] = {}
        if s6.get("test_evidence_artifact_id"):
            art = db.get(Artifact, s6["test_evidence_artifact_id"])
            if art:
                try:
                    ev = artifact_json(art)
                    evidence_summary = {
                        "passed": ev.get("passed"),
                        "summary": ev.get("summary"),
                        "numeric": ev.get("numeric"),
                        "assertions": list((ev.get("assertions") or {}).keys()),
                    }
                except Exception:
                    evidence_summary = {}
        if s6.get("changeset_artifact_id"):
            art = db.get(Artifact, s6["changeset_artifact_id"])
            if art:
                try:
                    changeset = artifact_json(art)
                except Exception:
                    pass
        payload = {
            "gate": "G2",
            "message": "请逐 hunk 审阅补丁与测试证据。批准后才能进入消融矩阵。",
            "patch_artifact_id": s6.get("patch_artifact_id"),
            "test_evidence_artifact_id": s6.get("test_evidence_artifact_id"),
            "changeset_artifact_id": s6.get("changeset_artifact_id"),
            "files": s6.get("files") or [],
            "session_id": s6.get("session_id"),
            "test_summary": evidence_summary,
            "changeset": changeset,
        }
        return payload, s6.get("patch_artifact_id") or ""

    # -------------------------------------------------------------- finalization
    def _run_finished_payload(self, run: Run, stage_key: str, error: str = "") -> dict[str, Any]:
        return {
            "status": run.status,
            "current_stage": stage_key,
            "grade": run.grade,
            "error": error,
            "spent_usd": round(run.spent_usd, 6),
            "budget_usd": run.budget_usd,
            "spent_gpu_hours": round(run.spent_gpu_hours, 6),
            "budget_gpu_hours": run.budget_gpu_hours,
            "spent_tokens": run.spent_tokens,
            "budget_max_tokens": run.budget_max_tokens,
        }

    def _finalize_success(self, run_id: str) -> None:
        db = SessionLocal()
        try:
            run = db.get(Run, run_id)
            if not run or run.status in {"canceled", "failed", "succeeded"}:
                return
            run.status = "succeeded"
            run.finished_at = utcnow()
            run.error = ""
            run.current_stage = "S9"
            run.context = {**(run.context or {}), "workflow_steps": list(latest_stage_map(db, run_id).keys())}
            project = db.get(Project, run.project_id)
            if project:
                project.status = "succeeded"
            db.commit()
            emit_event(db, run_id, "run.finished", self._run_finished_payload(run, "S9"))
        finally:
            db.close()

    def _finalize_failed(self, run_id: str, error: str) -> None:
        db = SessionLocal()
        try:
            run = db.get(Run, run_id)
            if not run or run.status in {"canceled", "succeeded"}:
                return
            run.status = "failed"
            run.error = error[:4000]
            run.finished_at = utcnow()
            project = db.get(Project, run.project_id)
            if project:
                project.status = "failed"
            db.commit()
            emit_event(db, run_id, "run.finished", self._run_finished_payload(run, run.current_stage, error))
        finally:
            db.close()

    # -------------------------------------------------------------- recovery
    def recover_active_runs(self) -> list[str]:
        db = SessionLocal()
        try:
            rows = db.query(Run).filter(Run.status.in_(["pending", "running", "waiting_human"])).all()
            return [r.id for r in rows]
        finally:
            db.close()


coordinator = RunCoordinator()
