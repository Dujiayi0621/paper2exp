from __future__ import annotations

from sqlalchemy.orm import Session

from .config import settings
from .db import SessionLocal
from .models import Skill, User
from .security import hash_password


DEFAULT_SKILLS = [
    {
        "name": "paper-parse",
        "version": "1.0.0",
        "description": "把论文 PDF 解析为带页码/坐标的章节、公式、表格与检索块。",
        "spec": {
            "tools": ["mcp-paper"],
            "model": "heuristic+llm",
            "acceptance": ["章节识别率 >= 80%", "公式块可引用"],
            "outputs": ["paper_chunks", "paper_structure"],
        },
    },
    {
        "name": "port-innovation",
        "version": "1.4.0",
        "description": "把论文创新点以插件形式移植进目标代码库，并通过三类断言。",
        "spec": {
            "tools": ["mcp-code", "mcp-test", "mcp-fs"],
            "model": "codex",
            "acceptance": [
                "run: pytest -q tests/test_innovation.py",
                "assert: mcp-test/assert_shape",
                "assert: mcp-test/assert_hyper",
                "assert: mcp-test/assert_numeric",
            ],
            "outputs": ["patch", "test_report", "changeset"],
            "max_turns": 40,
        },
    },
    {
        "name": "ablation-matrix",
        "version": "1.0.0",
        "description": "从变体注册表展开消融矩阵，按预算裁剪并统一调度。",
        "spec": {
            "tools": ["mcp-runner", "mcp-eval", "mcp-report"],
            "acceptance": ["矩阵大小 = 变体 × 数据集 × 种子", "结果缺失显式标注"],
            "outputs": ["matrix_plan", "experiments", "report"],
        },
    },
]


def seed_default_user(db: Session) -> User:
    email = settings.demo_email
    user = db.query(User).filter(User.email == email).first()
    if user:
        return user
    user = User(
        email=email,
        name="演示研究员",
        password_hash=hash_password(settings.demo_password),
        role="owner",
        settings={
            "default_budget_usd": settings.default_budget_usd,
            "default_gpu_hours": settings.default_gpu_hours,
            "default_max_tokens": settings.default_max_tokens,
            "default_auto_approve": settings.demo_auto_approve,
            "default_execution_mode": "builtin",
        },
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def seed_skills(db: Session) -> None:
    for row in DEFAULT_SKILLS:
        existing = (
            db.query(Skill)
            .filter(Skill.name == row["name"], Skill.version == row["version"])
            .first()
        )
        if existing:
            continue
        db.add(
            Skill(
                name=row["name"],
                version=row["version"],
                description=row["description"],
                spec=row["spec"],
                enabled=True,
            )
        )
    db.commit()


def seed_all() -> User:
    db = SessionLocal()
    try:
        user = seed_default_user(db)
        seed_skills(db)
        return user
    finally:
        db.close()


if __name__ == "__main__":
    from .db import init_db

    init_db()
    seed_all()
    print("seeded paper2exp database")
