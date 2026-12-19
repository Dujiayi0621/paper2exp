from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from ..models import Artifact
from ..storage import storage


def create_artifact(
    db: Session,
    *,
    run_id: str,
    project_id: str,
    stage_id: str | None,
    kind: str,
    name: str,
    data: bytes | str | dict[str, Any] | list[Any],
    content_type: str = "application/octet-stream",
    meta: dict[str, Any] | None = None,
    commit: bool = False,
) -> Artifact:
    if isinstance(data, str):
        payload = data.encode("utf-8")
    elif isinstance(data, (dict, list)):
        payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        content_type = content_type if content_type != "application/octet-stream" else "application/json"
    else:
        payload = data
    suffix = ""
    if kind in {"json", "stage_result", "metrics", "evidence"} and content_type == "application/json":
        suffix = ".json"
    sha, size, key = storage.put_bytes(payload, suffix=suffix)
    # Within one run/stage/name, never create duplicate content entries.
    existing = (
        db.query(Artifact)
        .filter(
            Artifact.run_id == run_id,
            Artifact.stage_id == stage_id,
            Artifact.name == name,
            Artifact.sha256 == sha,
        )
        .first()
    )
    if existing:
        return existing
    artifact = Artifact(
        run_id=run_id,
        project_id=project_id,
        stage_id=stage_id,
        kind=kind,
        name=name,
        sha256=sha,
        size=size,
        uri=key,
        content_type=content_type,
        meta=meta or {},
    )
    db.add(artifact)
    if commit:
        db.commit()
        db.refresh(artifact)
    else:
        db.flush()
    return artifact


def artifact_text(artifact: Artifact) -> str:
    return storage.read_bytes(artifact.uri).decode("utf-8", errors="replace")


def artifact_json(artifact: Artifact) -> Any:
    return json.loads(storage.read_bytes(artifact.uri).decode("utf-8"))
