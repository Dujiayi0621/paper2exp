from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from .db import utcnow
from .models import SSEEvent


def emit_event(
    db: Session,
    run_id: str,
    event_type: str,
    payload: dict[str, Any] | None = None,
    *,
    commit: bool = True,
) -> SSEEvent:
    """Append a durable SSE event. The SSE endpoint tails the table by autoincrement id."""
    event = SSEEvent(
        run_id=run_id,
        type=event_type,
        payload={"run_id": run_id, **(payload or {}), "_ts": utcnow().isoformat()},
    )
    db.add(event)
    if commit:
        db.commit()
        db.refresh(event)
    return event


def stage_log(
    db: Session,
    run_id: str,
    stage_key: str,
    message: str,
    *,
    level: str = "info",
    **extra: Any,
) -> SSEEvent:
    return emit_event(
        db,
        run_id,
        "stage.log",
        {"stage": stage_key, "level": level, "text": message, **extra},
    )
