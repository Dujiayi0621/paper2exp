from __future__ import annotations

from sqlalchemy.orm import Session

from ..config import settings
from ..errors import StageError
from ..events import emit_event
from ..models import CostLedger, Run


def record_usage(
    db: Session,
    run: Run,
    *,
    kind: str,
    qty: float,
    usd: float,
    unit: str,
    note: str,
    stage_id: str | None = None,
    commit: bool = True,
) -> CostLedger:
    entry = CostLedger(
        run_id=run.id,
        stage_id=stage_id,
        kind=kind,
        qty=qty,
        usd=round(usd, 6),
        unit=unit,
        note=note,
    )
    db.add(entry)
    if kind == "gpu":
        run.spent_gpu_hours = round(run.spent_gpu_hours + qty, 6)
    if kind == "token":
        run.spent_tokens += int(qty)
    run.spent_usd = round(run.spent_usd + usd, 6)
    if commit:
        db.commit()
        if run.budget_usd > 0:
            ratio = run.spent_usd / run.budget_usd
            emit_event(
                db,
                run.id,
                "cost.updated",
                {
                    "spent_usd": run.spent_usd,
                    "budget_usd": run.budget_usd,
                    "spent_gpu_hours": run.spent_gpu_hours,
                    "budget_gpu_hours": run.budget_gpu_hours,
                    "spent_tokens": run.spent_tokens,
                    "budget_max_tokens": run.budget_max_tokens,
                    "utilization": round(ratio, 4),
                    "warning": ratio >= 0.8,
                },
            )
    return entry


def record_tokens(
    db: Session,
    run: Run,
    *,
    tokens: int,
    note: str,
    stage_id: str | None = None,
    commit: bool = True,
) -> CostLedger | None:
    if tokens <= 0:
        return None
    usd = tokens / 1000.0 * settings.token_cost_per_1k
    return record_usage(
        db,
        run,
        kind="token",
        qty=tokens,
        usd=usd,
        unit="token",
        note=note,
        stage_id=stage_id,
        commit=commit,
    )


def ensure_budget_for_new_work(run: Run) -> None:
    if run.budget_usd > 0 and run.spent_usd >= run.budget_usd:
        raise StageError(
            "Token/费用预算已耗尽，新的智能体或实验任务被阻断",
            "budget",
            retryable=False,
            hint="调整预算或等待用户追加预算",
        )
    if run.budget_max_tokens > 0 and run.spent_tokens >= run.budget_max_tokens:
        raise StageError(
            "Token 预算已耗尽，新的智能体会话被阻断",
            "budget",
            retryable=False,
            hint="调整预算或切到本地模型",
        )


def ensure_gpu_budget(run: Run, hours: float) -> None:
    if run.budget_gpu_hours > 0 and run.spent_gpu_hours + hours > run.budget_gpu_hours + 1e-9:
        raise StageError(
            "GPU 时间预算不足，无法提交新的实验任务",
            "budget",
            retryable=False,
            hint="减少种子/数据集或提高 GPU 预算",
        )
