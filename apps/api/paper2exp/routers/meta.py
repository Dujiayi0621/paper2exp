from __future__ import annotations

from fastapi import APIRouter

from ..config import settings
from ..deps import CurrentUser, CurrentWriteUser, DbDep
from ..models import AuditLog, Skill, User
from ..schemas import Budget, MetaOut, Preferences, SettingsOut, SettingsPatch, StageInfo
from ..workflow_spec import STAGE_SPECS
from ..services import demo_adapter
from ..mcp.registry import server_infos


router = APIRouter(tags=["meta"])


def _preferences(user: User) -> Preferences:
    stored = user.settings or {}
    return Preferences(
        default_budget_usd=float(stored.get("default_budget_usd", settings.default_budget_usd)),
        default_gpu_hours=float(stored.get("default_gpu_hours", settings.default_gpu_hours)),
        default_max_tokens=int(stored.get("default_max_tokens", settings.default_max_tokens)),
        default_auto_approve=bool(stored.get("default_auto_approve", settings.demo_auto_approve)),
        default_execution_mode=stored.get("default_execution_mode", "builtin")
        if stored.get("default_execution_mode") in {"builtin", "runner"}
        else "builtin",
    )


def _settings_out(user: User, db: DbDep) -> SettingsOut:
    return SettingsOut(
        preferences=_preferences(user),
        platform={
            "version": settings.version,
            "environment": settings.environment,
            "agent_mode": settings.coding_agent,
            "llm_configured": bool(settings.llm_base_url and settings.llm_model),
            "llm_model": settings.llm_model if settings.llm_base_url else "",
            "allow_network": settings.allow_network,
            "storage_driver": settings.storage_driver,
            "gpu_cost_per_hour": settings.gpu_cost_per_hour,
            "token_cost_per_1k": settings.token_cost_per_1k,
            "runner_heartbeat_seconds": settings.runner_heartbeat_seconds if hasattr(settings, "runner_heartbeat_seconds") else 15,
            "mcp_servers": [s["id"] for s in server_infos()],
            "skills": [
                {"name": s.name, "version": s.version, "description": s.description, "enabled": s.enabled}
                for s in db.query(Skill).order_by(Skill.name).all()
            ],
            "security_notes": [
                "写接口同时校验登录 Cookie 与 X-CSRF-Token 双提交令牌。",
                "Runner 只通过出站请求领取任务；移除设备后其令牌立即失效。",
                "MCP 工具按阶段白名单签发 15 分钟短期令牌并落 tool_calls 审计。",
            ],
        },
    )


@router.get("/meta", response_model=MetaOut)
def meta(user: CurrentUser) -> MetaOut:
    return MetaOut(
        app_name=settings.app_name,
        version=settings.version,
        environment=settings.environment,
        stages=[
            StageInfo(key=s["key"], name=s["name"], kind=s["kind"], description=s["description"])  # type: ignore[arg-type]
            for s in STAGE_SPECS
        ],
        budget_defaults=Budget(
            usd=settings.default_budget_usd,
            gpu_hours=settings.default_gpu_hours,
            max_tokens=settings.default_max_tokens,
        ),
        agent_mode=settings.coding_agent,
        llm_configured=bool(settings.llm_base_url and settings.llm_model),
        demo_auto_approve=settings.demo_auto_approve,
        demo_available=demo_adapter.available() and (settings.fixture_path / "demo_paper.pdf").exists(),
        demo_description="SPDRL 屏幕内容修复：内置论文 PDF、目标仓库、七变体合成基准与三类断言证据，可一键跑通九阶段闭环。",
        runner_hint="pip install -e services/runner && paper2exp-runner pair --code <8位配对码> --name \"我的 4090\"",
    )


@router.get("/settings", response_model=SettingsOut)
def get_settings(user: CurrentUser, db: DbDep) -> SettingsOut:
    return _settings_out(user, db)


@router.patch("/settings", response_model=SettingsOut)
def patch_settings(payload: SettingsPatch, user: CurrentWriteUser, db: DbDep) -> SettingsOut:
    prefs = payload.preferences
    merged = dict(user.settings or {})
    merged.update(prefs.model_dump())
    user.settings = merged
    db.add(AuditLog(actor_type="user", actor_id=user.id, action="settings.update", detail=prefs.model_dump()))
    db.commit()
    db.refresh(user)
    return _settings_out(user, db)


@router.get("/skills")
def list_skills(user: CurrentUser, db: DbDep) -> dict:
    rows = db.query(Skill).order_by(Skill.name, Skill.version).all()
    return {
        "items": [
            {
                "id": r.id,
                "name": r.name,
                "version": r.version,
                "description": r.description,
                "spec": r.spec,
                "enabled": r.enabled,
            }
            for r in rows
        ]
    }
