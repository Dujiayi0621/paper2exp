from __future__ import annotations

import re

from fastapi import APIRouter
from fastapi.responses import FileResponse

from ..deps import CurrentUser, DbDep, ensure_project_access
from ..errors import AppError
from ..models import Artifact
from ..schemas import ArtifactOut
from ..security import decode_token
from ..serializers import serialize_artifact
from ..storage import storage


router = APIRouter(prefix="/artifacts", tags=["artifacts"])


@router.get("/{artifact_id}", response_model=ArtifactOut)
def artifact_meta(artifact_id: str, user: CurrentUser, db: DbDep) -> ArtifactOut:
    artifact = db.get(Artifact, artifact_id)
    if not artifact:
        raise AppError("E_NOT_FOUND", "产物不存在", 404)
    ensure_project_access(db, artifact.project_id, user)
    return serialize_artifact(artifact)


@router.get("/{artifact_id}/download")
def artifact_download(artifact_id: str, token: str, db: DbDep):
    claims = decode_token(token, "artifact")
    if claims.get("artifact_id") != artifact_id:
        raise AppError("E_PERM", "下载令牌与产物不匹配", 403)
    artifact = db.get(Artifact, artifact_id)
    if not artifact:
        raise AppError("E_NOT_FOUND", "产物不存在", 404)
    try:
        path = storage._path(artifact.uri)  # noqa: SLF001
    except AppError:
        raise
    if not path.exists():
        raise AppError("E_NOT_FOUND", "产物对象文件缺失", 404)
    filename = re.sub(r"[^A-Za-z0-9._\-]+", "_", artifact.name or artifact.id)[:180] or artifact.id
    return FileResponse(
        path,
        media_type=artifact.content_type or "application/octet-stream",
        filename=filename,
    )
