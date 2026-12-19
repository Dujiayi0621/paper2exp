from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, Query

from ..config import settings
from ..db import SessionLocal, utcnow
from ..deps import CurrentDevice
from ..errors import AppError
from ..events import emit_event
from ..models import Device, PairingCode, RunnerJob, SSEEvent, Stage
from ..schemas import (
    RunnerCompleteIn,
    RunnerEventIn,
    RunnerEventsIn,
    RunnerHeartbeatIn,
    RunnerJobClaimOut,
    RunnerJobOut,
    RunnerPairIn,
    RunnerPairOut,
)
from ..security import hash_token, new_device_token
from ..services import queue


router = APIRouter(prefix="/runner", tags=["runner"])


@router.post("/pair", response_model=RunnerPairOut)
def pair_runner(payload: RunnerPairIn):
    # Use a short-lived session because pairing is an unauthenticated exceptional flow.
    from ..db import SessionLocal

    session = SessionLocal()
    try:
        code_value = payload.code.strip().upper()
        code = (
            session.query(PairingCode)
            .filter(PairingCode.code == code_value)
            .order_by(PairingCode.created_at.desc())
            .first()
        )
        if not code:
            raise AppError("E_AUTH", "配对码无效", 401)
        if code.used_at is not None:
            raise AppError("E_AUTH", "配对码已被使用，请重新生成", 401)
        if code.expires_at <= utcnow():
            raise AppError("E_AUTH", "配对码已过期，请在网页上重新生成", 401)
        code.used_at = utcnow()
        raw_token = new_device_token()
        device = Device(
            owner_id=code.owner_id,
            name=payload.name.strip() or "Local Runner",
            token_hash=hash_token(raw_token),
            status="online",
            capabilities=payload.capabilities or {},
            last_seen_at=utcnow(),
        )
        session.add(device)
        session.commit()
        session.refresh(device)
        return RunnerPairOut(
            device_id=device.id,
            device_token=raw_token,
            heartbeat_interval_seconds=15,
            poll_timeout_seconds=25,
            server_version=settings.version,
        )
    finally:
        session.close()


@router.post("/heartbeat")
def heartbeat(payload: RunnerHeartbeatIn, device: CurrentDevice) -> dict[str, Any]:
    from ..db import SessionLocal

    session = SessionLocal()
    try:
        row = session.get(Device, device.id)
        if not row or row.revoked_at is not None:
            raise AppError("E_AUTH", "设备已被移除", 401)
        row.last_seen_at = utcnow()
        row.status = "online" if payload.status not in {"offline", "busy"} else payload.status
        if payload.capabilities:
            row.capabilities = payload.capabilities
        session.commit()
        return {
            "ok": True,
            "status": row.status,
            "server_version": settings.version,
            "next_heartbeat_seconds": 15,
        }
    finally:
        session.close()


@router.get("/jobs", response_model=RunnerJobClaimOut)
async def claim_job(
    device: CurrentDevice,
    wait: int = Query(default=0, ge=0, le=30),
) -> RunnerJobClaimOut:
    deadline = time.monotonic() + wait
    device_id = device.id
    while True:
        db = SessionLocal()
        try:
            job = queue.claim_next_job(db, device_id)
            if job:
                row = db.get(Device, device_id)
                if row:
                    row.last_seen_at = utcnow()
                    row.status = "online"
                    db.commit()
                return RunnerJobClaimOut(job=RunnerJobOut.model_validate(job))
            db.rollback()
        finally:
            db.close()
        if time.monotonic() >= deadline:
            return RunnerJobClaimOut(job=None)
        await asyncio.sleep(0.4)


@router.post("/jobs/{job_id}/events")
def job_events(job_id: str, payload: RunnerEventsIn, device: CurrentDevice) -> dict[str, Any]:
    db = SessionLocal()
    try:
        job = db.get(RunnerJob, job_id)
        if not job:
            raise AppError("E_NOT_FOUND", "任务不存在", 404)
        if job.device_id != device.id:
            raise AppError("E_PERM", "任务未派发给该设备", 403)
        if job.status in {"succeeded", "failed", "canceled"}:
            raise AppError("E_STATE", "任务已结束，不能继续回传事件", 409)
        stage_key = ""
        if job.stage_id:
            stage = db.get(Stage, job.stage_id)
            if stage:
                stage_key = stage.key
        if job.status == "dispatched":
            job.status = "running"
        row = db.get(Device, device.id)
        if row:
            row.last_seen_at = utcnow()
        accepted = 0
        for event in payload.events[:500]:
            etype = (event.type or "").lower()
            data = event.payload or {}
            if etype == "log":
                if job.run_id:
                    emit_event(
                        db,
                        job.run_id,
                        "stage.log",
                        {
                            "stage": stage_key,
                            "level": str(data.get("level") or "info"),
                            "text": str(data.get("text") or data.get("message") or "")[:20000],
                            "job_id": job.id,
                        },
                    )
                accepted += 1
            elif etype == "progress":
                if job.stage_id:
                    stage = db.get(Stage, job.stage_id)
                    if stage:
                        try:
                            stage.progress = max(0.0, min(1.0, float(data.get("progress") or 0.0)))
                        except Exception:
                            pass
                if job.run_id:
                    emit_event(
                        db,
                        job.run_id,
                        "stage.progress",
                        {"stage": stage_key, "job_id": job.id, "progress": data.get("progress")},
                    )
                accepted += 1
            elif etype == "metric":
                if job.run_id:
                    emit_event(
                        db,
                        job.run_id,
                        "experiment.metric",
                        {
                            "experiment_id": job.experiment_id,
                            "job_id": job.id,
                            "variant": data.get("variant"),
                            "dataset": data.get("dataset"),
                            "seed": data.get("seed"),
                            "metrics": data.get("metrics") or {},
                            "partial": True,
                        },
                    )
                accepted += 1
            elif etype in {"stage.log", "agent.event", "cost.updated", "artifact.created"} and job.run_id:
                emit_event(db, job.run_id, etype, {"job_id": job.id, **data})
                accepted += 1
            else:
                # Unknown runner event types are acknowledged but not persisted verbatim.
                accepted += 1
        db.commit()
        return {"accepted": accepted, "job_status": job.status}
    finally:
        db.close()


@router.post("/jobs/{job_id}/complete")
def complete_job(job_id: str, payload: RunnerCompleteIn, device: CurrentDevice) -> dict[str, Any]:
    db = SessionLocal()
    try:
        job = db.get(RunnerJob, job_id)
        if not job:
            raise AppError("E_NOT_FOUND", "任务不存在", 404)
        if job.device_id != device.id:
            raise AppError("E_PERM", "任务未派发给该设备", 403)
        if job.status in {"succeeded", "failed", "canceled"}:
            return {"ok": True, "job_id": job.id, "status": job.status, "idempotent": True}
        result = queue.complete_job(
            db,
            job,
            status=payload.status,
            result=payload.result or {},
            error=payload.error or "",
        )
        row = db.get(Device, device.id)
        if row:
            row.last_seen_at = utcnow()
            db.commit()
        return {"ok": True, "job_id": result.id, "status": result.status}
    finally:
        db.close()
