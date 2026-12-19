from __future__ import annotations

import io
import json
import shutil
import zipfile
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func

from ..config import settings
from ..deps import CurrentUser, CurrentWriteUser, DbDep, ensure_project_access
from ..errors import AppError
from ..models import (
    AuditLog,
    Innovation,
    Paper,
    PaperChunk,
    Project,
    Repo,
    Run,
)
from ..schemas import (
    InnovationOut,
    InnovationPatch,
    ProjectCreate,
    ProjectOut,
    ProjectPage,
    ProjectUpdate,
)
from ..serializers import serialize_innovation, serialize_project
from ..services import demo_adapter, run_service
from ..services.orchestrator import coordinator
from ..storage import storage


router = APIRouter(tags=["projects"])

MAX_PDF_BYTES = 80 * 1024 * 1024
MAX_ZIP_BYTES = 300 * 1024 * 1024


def _audit(db: DbDep, user, action: str, *, project_id: str | None = None, resource: str = "", detail: dict | None = None) -> None:
    db.add(
        AuditLog(
            actor_type="user",
            actor_id=user.id,
            project_id=project_id,
            action=action,
            resource=resource,
            detail=detail or {},
        )
    )


def _ensure_no_active_run(db, project: Project) -> None:
    current = run_service.active_run(db, project.id)
    if current:
        raise AppError(
            "E_STATE",
            f"项目有进行中的运行 {current.id}（{current.status}），请先等待结束或取消",
            409,
            details={"active_run_id": current.id},
        )


def _clean_target_dirs(value: list[str]) -> list[str]:
    cleaned: list[str] = []
    for item in value:
        item = item.strip().replace("\\", "/").strip("/")
        if not item:
            continue
        if ".." in item.split("/"):
            raise AppError("E_INVALID_ARGS", "target_dirs 不允许包含 ..", 400)
        cleaned.append(item)
    return cleaned or ["models"]


@router.post("/projects", response_model=ProjectOut)
def create_project(payload: ProjectCreate, user: CurrentWriteUser, db: DbDep) -> ProjectOut:
    scenario = payload.scenario
    paper_url = payload.paper_url.strip()
    repo_url = payload.target_repo_url.strip()
    if scenario == "demo":
        paper_url = paper_url or "builtin://demo-paper"
        repo_url = repo_url or "builtin://demo-target-repo"
    project = Project(
        owner_id=user.id,
        title=payload.title.strip(),
        description=payload.description.strip(),
        scenario=scenario,
        status="draft",
        paper_url=paper_url,
        target_repo_url=repo_url,
        target_dirs=_clean_target_dirs(payload.target_dirs),
        execution_mode=payload.execution_mode,
        budget_usd=payload.budget.usd,
        budget_gpu_hours=payload.budget.gpu_hours,
        budget_max_tokens=payload.budget.max_tokens,
        auto_approve=payload.auto_approve,
        experiment_config=payload.experiment_config or {},
        fault_injection=payload.fault_injection or {},
    )
    db.add(project)
    db.flush()
    _audit(db, user, "project.create", project_id=project.id, detail={"scenario": scenario, "title": project.title})
    db.commit()
    db.refresh(project)
    return serialize_project(db, project)


@router.get("/projects", response_model=ProjectPage)
def list_projects(
    user: CurrentUser,
    db: DbDep,
    status: Optional[str] = None,
    q: Optional[str] = None,
    limit: int = Query(default=30, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ProjectPage:
    query = db.query(Project)
    if user.role != "admin":
        query = query.filter(Project.owner_id == user.id)
    if status:
        query = query.filter(Project.status == status)
    if q:
        query = query.filter(func.lower(Project.title).like(f"%{q.strip().lower()}%"))
    total = query.count()
    rows = (
        query.order_by(Project.updated_at.desc(), Project.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return ProjectPage(
        items=[serialize_project(db, p) for p in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, user: CurrentUser, db: DbDep) -> ProjectOut:
    project = ensure_project_access(db, project_id, user)
    return serialize_project(db, project)


@router.patch("/projects/{project_id}", response_model=ProjectOut)
def update_project(project_id: str, payload: ProjectUpdate, user: CurrentWriteUser, db: DbDep) -> ProjectOut:
    project = ensure_project_access(db, project_id, user)
    data = payload.model_dump(exclude_unset=True)
    if "title" in data and data["title"] is not None:
        project.title = data["title"].strip()
    if "description" in data and data["description"] is not None:
        project.description = data["description"]
    if "target_dirs" in data and data["target_dirs"] is not None:
        project.target_dirs = _clean_target_dirs(data["target_dirs"])
    if "auto_approve" in data and data["auto_approve"] is not None:
        project.auto_approve = bool(data["auto_approve"])
    if "execution_mode" in data and data["execution_mode"] is not None:
        project.execution_mode = data["execution_mode"]
    if "experiment_config" in data and data["experiment_config"] is not None:
        project.experiment_config = data["experiment_config"]
    if "budget" in data and data["budget"] is not None:
        b = data["budget"]
        project.budget_usd = b["usd"]
        project.budget_gpu_hours = b["gpu_hours"]
        project.budget_max_tokens = b["max_tokens"]
    _audit(db, user, "project.update", project_id=project.id, detail={k: v for k, v in data.items() if k not in {"experiment_config", "fault_injection"}})
    db.commit()
    db.refresh(project)
    return serialize_project(db, project)


@router.delete("/projects/{project_id}")
def delete_project(project_id: str, user: CurrentWriteUser, db: DbDep) -> dict[str, bool]:
    project = ensure_project_access(db, project_id, user)
    _ensure_no_active_run(db, project)
    workspace = settings.workspaces_path / project.id
    _audit(db, user, "project.delete", project_id=project.id, resource=project.title)
    db.delete(project)
    db.commit()
    if workspace.exists():
        shutil.rmtree(workspace, ignore_errors=True)
    return {"ok": True}


async def _read_upload(file: UploadFile, limit: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise AppError("E_TOO_LARGE", f"上传文件超过 {limit // (1024 * 1024)} MB 限制", 413)
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/projects/{project_id}/paper", response_model=ProjectOut)
async def upload_paper(project_id: str, user: CurrentWriteUser, db: DbDep, file: UploadFile = File(...)) -> ProjectOut:
    project = ensure_project_access(db, project_id, user)
    _ensure_no_active_run(db, project)
    if project.scenario == "demo":
        raise AppError("E_STATE", "内置演示项目使用随包论文，不支持替换 PDF；请新建自定义项目", 409)
    data = await _read_upload(file, MAX_PDF_BYTES)
    if not data.startswith(b"%PDF"):
        raise AppError("E_INVALID_ARGS", "文件不是合法 PDF（缺少 %PDF 文件头）", 400)
    filename = (file.filename or "paper.pdf")[:180]
    sha, _, key = storage.put_bytes(data, suffix=".pdf")
    old = db.query(Paper).filter(Paper.project_id == project.id).first()
    if old:
        db.delete(old)
        db.flush()
    paper = Paper(
        project_id=project.id,
        url=f"upload://{filename}",
        sha256=sha,
        pdf_uri=key,
        title="",
        authors=[],
        page_count=0,
        status="uploaded",
        meta={"source": "upload", "filename": filename},
    )
    db.add(paper)
    db.flush()
    project.paper_id = paper.id
    _audit(db, user, "project.paper.upload", project_id=project.id, detail={"filename": filename, "size": len(data), "sha256": sha})
    db.commit()
    db.refresh(project)
    return serialize_project(db, project)


@router.post("/projects/{project_id}/repo", response_model=ProjectOut)
async def upload_repo_zip(project_id: str, user: CurrentWriteUser, db: DbDep, file: UploadFile = File(...)) -> ProjectOut:
    project = ensure_project_access(db, project_id, user)
    _ensure_no_active_run(db, project)
    if project.scenario == "demo":
        raise AppError("E_STATE", "内置演示项目不支持替换代码库；请新建自定义项目并上传 zip", 409)
    data = await _read_upload(file, MAX_ZIP_BYTES)
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise AppError("E_INVALID_ARGS", "文件不是合法 zip 压缩包", 400)
    filename = (file.filename or "repo.zip")[:180]
    _, _, key = storage.put_bytes(data, suffix=".zip")
    project.target_repo_zip = key
    if not project.target_repo_url:
        project.scenario = "repository"
    old_repos = db.query(Repo).filter(Repo.project_id == project.id).all()
    for repo in old_repos:
        db.delete(repo)
    _audit(db, user, "project.repo.upload", project_id=project.id, detail={"filename": filename, "size": len(data)})
    db.commit()
    workspace = settings.workspaces_path / project.id
    if workspace.exists():
        shutil.rmtree(workspace, ignore_errors=True)
    db.refresh(project)
    return serialize_project(db, project)


@router.get("/projects/{project_id}/paper/file")
def project_paper_file(project_id: str, user: CurrentUser, db: DbDep):
    project = ensure_project_access(db, project_id, user)
    paper = db.query(Paper).filter(Paper.project_id == project.id).first()
    if not paper or not paper.pdf_uri:
        raise AppError("E_NOT_FOUND", "项目尚未上传论文 PDF", 404)
    try:
        path = storage._path(paper.pdf_uri)  # noqa: SLF001
    except AppError:
        raise
    if not path.exists():
        raise AppError("E_NOT_FOUND", "论文文件不存在", 404)
    return FileResponse(path, media_type="application/pdf", filename=f"{project.id}-paper.pdf")


@router.get("/projects/{project_id}/innovations", response_model=list[InnovationOut])
def project_innovations(project_id: str, user: CurrentUser, db: DbDep) -> list[InnovationOut]:
    project = ensure_project_access(db, project_id, user)
    rows = (
        db.query(Innovation)
        .filter(Innovation.project_id == project.id)
        .order_by(Innovation.created_at.asc())
        .all()
    )
    return [serialize_innovation(row) for row in rows]


@router.patch("/innovations/{innovation_id}", response_model=InnovationOut)
def patch_innovation(innovation_id: str, payload: InnovationPatch, user: CurrentWriteUser, db: DbDep) -> InnovationOut:
    row = db.get(Innovation, innovation_id)
    if not row:
        raise AppError("E_NOT_FOUND", "创新点卡片不存在", 404)
    ensure_project_access(db, row.project_id, user)
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        if value is not None:
            setattr(row, key, value)
    db.add(
        AuditLog(
            actor_type="user",
            actor_id=user.id,
            project_id=row.project_id,
            action="innovation.update",
            resource=row.id,
            detail={k: v for k, v in data.items() if v is not None},
        )
    )
    db.commit()
    db.refresh(row)
    return serialize_innovation(row)


@router.post("/demo/projects", response_model=ProjectOut)
async def create_demo_project(user: CurrentWriteUser, db: DbDep) -> ProjectOut:
    if not demo_adapter.available() or not (settings.fixture_path / "demo_paper.pdf").exists() or not (settings.fixture_path / "demo_target_repo").is_dir():
        raise AppError(
            "E_STATE",
            "内置演示资产缺失，请先运行 scripts/generate_demo_fixtures.py",
            409,
        )
    prefs = user.settings or {}
    auto = bool(prefs.get("default_auto_approve", settings.demo_auto_approve))
    project = Project(
        owner_id=user.id,
        title="SPDRL 屏幕内容修复 · 示例复现",
        description="内置合成论文、目标仓库与七变体消融基准，用于一键验证“论文→仓库→环境→移植→消融→报告”闭环。",
        scenario="demo",
        status="draft",
        paper_url="builtin://demo-paper",
        target_repo_url="builtin://demo-target-repo",
        target_dirs=["models"],
        execution_mode="builtin",
        budget_usd=float(prefs.get("default_budget_usd", settings.default_budget_usd)),
        budget_gpu_hours=float(prefs.get("default_gpu_hours", settings.default_gpu_hours)),
        budget_max_tokens=int(prefs.get("default_max_tokens", settings.default_max_tokens)),
        auto_approve=auto,
        experiment_config={},
    )
    db.add(project)
    db.flush()
    _audit(db, user, "demo.project.create", project_id=project.id, detail={"auto_approve": auto})
    db.commit()
    db.refresh(project)
    try:
        run = run_service.create_run(db, project)
    except AppError as exc:
        # Project creation succeeded but run start was rejected; surface the actionable error.
        raise exc
    coordinator.start(run.id)
    db.refresh(project)
    return serialize_project(db, project)
