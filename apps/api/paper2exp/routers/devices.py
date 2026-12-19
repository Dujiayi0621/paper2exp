from __future__ import annotations

import secrets
from datetime import timedelta

from fastapi import APIRouter

from ..config import settings
from ..db import utcnow
from ..deps import CurrentUser, CurrentWriteUser, DbDep
from ..errors import AppError
from ..models import AuditLog, Device, PairingCode, RunnerJob
from ..schemas import DeviceOut, PairingCodeOut


router = APIRouter(prefix="/devices", tags=["devices"])

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _online(device: Device) -> bool:
    if device.status != "online" or device.revoked_at is not None:
        return False
    if not device.last_seen_at:
        return False
    return (utcnow() - device.last_seen_at).total_seconds() <= settings.runner_heartbeat_timeout_seconds


def _gpu_summary(capabilities: dict) -> str:
    gpus = capabilities.get("gpus") or []
    if not gpus:
        return "CPU only"
    parts = []
    for gpu in gpus[:4]:
        name = gpu.get("name") or "GPU"
        mem = gpu.get("mem_gb")
        parts.append(f"{name} · {mem} GB" if mem else str(name))
    return " | ".join(parts)


def serialize_device(device: Device) -> DeviceOut:
    data = DeviceOut.model_validate(device)
    data.online = _online(device)
    data.gpu_summary = _gpu_summary(device.capabilities or {})
    return data


@router.post("/pairing-codes", response_model=PairingCodeOut)
def create_pairing_code(user: CurrentWriteUser, db: DbDep) -> PairingCodeOut:
    code = ""
    for _ in range(20):
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
        if not db.query(PairingCode).filter(PairingCode.code == code).first():
            break
    expires_at = utcnow() + timedelta(minutes=10)
    db.add(PairingCode(code=code, owner_id=user.id, expires_at=expires_at))
    db.add(AuditLog(actor_type="user", actor_id=user.id, action="device.pairing_code", resource=code))
    db.commit()
    return PairingCodeOut(
        code=code,
        expires_at=expires_at,
        ttl_seconds=600,
        instruction=f'paper2exp-runner pair --api <API地址> --code {code} --name "我的 GPU"',
    )


@router.get("", response_model=list[DeviceOut])
def list_devices(user: CurrentUser, db: DbDep) -> list[DeviceOut]:
    rows = (
        db.query(Device)
        .filter(Device.owner_id == user.id, Device.revoked_at.is_(None))
        .order_by(Device.paired_at.desc())
        .all()
    )
    changed = False
    for device in rows:
        if device.status == "online" and not _online(device):
            device.status = "offline"
            changed = True
    if changed:
        db.commit()
    return [serialize_device(d) for d in rows]


@router.delete("/{device_id}")
def remove_device(device_id: str, user: CurrentWriteUser, db: DbDep) -> dict[str, object]:
    device = db.get(Device, device_id)
    if not device:
        raise AppError("E_NOT_FOUND", "设备不存在", 404)
    if device.owner_id != user.id and user.role != "admin":
        raise AppError("E_PERM", "无权移除该设备", 403)
    device.revoked_at = utcnow()
    device.status = "offline"
    requeued = (
        db.query(RunnerJob)
        .filter(
            RunnerJob.device_id == device_id,
            RunnerJob.status.in_(["queued", "dispatched"]),
        )
        .update({"device_id": None, "status": "queued", "claimed_at": None, "started_at": None}, synchronize_session=False)
    )
    db.add(AuditLog(actor_type="user", actor_id=user.id, action="device.remove", resource=device_id))
    db.commit()
    return {"ok": True, "device_id": device_id, "requeued_jobs": int(requeued or 0)}
