from __future__ import annotations

import json
import os
import shlex
import subprocess
import time
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from ..config import settings
from ..errors import StageError
from ..events import emit_event
from ..models import AgentSession, Innovation, Project, Repo, Run, Stage
from .repos import changed_files, git_diff


FORBIDDEN_PATTERNS = (
    "poetry.lock",
    "uv.lock",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "Pipfile.lock",
)
INNOVATION_TEST = "tests/test_innovation.py"


def validate_change_scope(files: list[str], target_dirs: list[str]) -> None:
    """Enforce the whitelist and the red line: self-repair/agent never edits evaluation tests."""

    allowed_dirs = [d.strip("/") for d in (target_dirs or ["models"]) if d.strip("/")]
    violations: list[str] = []
    for raw in files:
        path = raw.replace("\\", "/").lstrip("./")
        parts = path.split("/")
        if not path or ".." in parts or raw.startswith(("/", "\\")) or (len(raw) > 1 and raw[1] == ":"):
            violations.append(f"{raw}: path traversal or absolute path")
            continue
        if any(part == ".git" for part in parts):
            violations.append(f"{path}: git metadata")
            continue
        if path in FORBIDDEN_PATTERNS or path.endswith(".lock") or "lock" in path.lower() and path.lower().endswith(".json"):
            violations.append(f"{path}: dependency lock file")
            continue
        if path.startswith(".github/") or path.startswith(".gitlab/") or path in {".gitlab-ci.yml", ".github"}:
            violations.append(f"{path}: CI configuration")
            continue
        if "vendor/" in path or path.startswith("vendor/"):
            violations.append(f"{path}: vendored dependency")
            continue
        is_test_path = any(p in {"tests", "test"} for p in parts) or Path(path).name.startswith("test_")
        if is_test_path and path != INNOVATION_TEST:
            # The only test file the porting skill may touch is the dedicated innovation test.
            violations.append(f"{path}: self-heal/agent red line forbids modifying tests")
            continue
        if path == INNOVATION_TEST:
            continue
        if not any(path == d or path.startswith(d + "/") for d in allowed_dirs):
            violations.append(f"{path}: outside allowed directories ({', '.join(allowed_dirs)})")
    if violations:
        raise StageError(
            "补丁触碰白名单/红线： " + "; ".join(violations[:8]),
            "security",
            retryable=False,
            hint="只修改 AGENTS.md 声明的目录；测试断言、锁文件与 CI 配置禁止改动",
            details={"violations": violations, "allowed": allowed_dirs},
        )


def agents_md_for(
    project: Project,
    repo: Repo,
    innovation: Innovation | None,
    *,
    task: str,
    acceptance: list[str],
) -> str:
    target = innovation.title if innovation else "论文创新点"
    equation = innovation.equation if innovation else ""
    claim = innovation.claim if innovation else ""
    allowed = "\n".join([f"- {d}/**" for d in (project.target_dirs or ["models"])] + [f"- {INNOVATION_TEST}"])
    return f"""# TASK: {task}

## 目标
在目标代码库 `{repo.name}` 中以插件方式实现「{target}」，保持原有训练/验证入口可运行。

## 论文创新点
- 模块提示：{innovation.module_hint if innovation else '-'}
- 主张：{claim}
- 公式：{equation}

## 允许修改
{allowed}

## 禁止
- 修改依赖锁定文件、.github/.gitlab CI 配置、vendor/**
- 修改 `tests/test_baseline.py` 或任何既有评测断言
- 引入未在 requirements 中声明的新依赖
- 修改白名单之外的路径

## 验收命令
{chr(10).join(f'- {a}' for a in acceptance) or '- 见阶段验收'}

## 输出
把结构化改动说明写入 `/workspace/.paper2exp/CHANGESET.json`：
{{"files": ["..."], "why": "...", "tests": [{{"command": "...", "status": "passed"}}], "risks": "..."}}
"""


def _append_git_exclude(workspace: Path, patterns: list[str]) -> None:
    exclude = workspace / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    existing = exclude.read_text(encoding="utf-8", errors="ignore") if exclude.exists() else ""
    lines = existing.splitlines()
    changed = False
    for pattern in patterns:
        if pattern not in lines:
            lines.append(pattern)
            changed = True
    if changed:
        exclude.write_text("\n".join(lines) + "\n", encoding="utf-8")


def prepare_agents_files(workspace: Path, content: str, *, task: str) -> Path:
    _append_git_exclude(workspace, [".paper2exp/"])
    target = workspace / ".paper2exp" / "AGENTS.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    (workspace / ".paper2exp" / "TASK.txt").write_text(task, encoding="utf-8")
    return target


def _map_codex_event(event: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    """Map Codex JSONL events to the platform's agent.event contract."""

    etype = str(event.get("type") or event.get("event") or "")
    if not etype:
        return None
    if etype in {"turn.started", "turn_started", "session.started", "thread.started"}:
        return "agent.event", {"kind": "turn", "raw_type": etype}
    if etype in {"item.started", "item.completed", "item.updated"}:
        item = event.get("item") if isinstance(event.get("item"), dict) else {}
        item_type = str(item.get("type") or "")
        if item_type in {"command_execution", "mcp_tool_call", "tool_call"}:
            return "agent.event", {
                "kind": "tool_call",
                "tool": item_type,
                "command": item.get("command") or item.get("tool"),
                "status": item.get("status"),
            }
        if item_type in {"file_change", "patch_apply"}:
            return "agent.event", {"kind": "file_change", "changes": item.get("changes") or []}
        if item_type in {"agent_message", "assistant_message"}:
            text = item.get("text") or item.get("content") or ""
            return "agent.event", {"kind": "message", "text": str(text)[:4000]}
        if item_type in {"token_count", "usage"}:
            usage = item.get("usage") or item
            return "agent.event", {"kind": "token_usage", "usage": usage}
    if "token" in etype and "usage" in event:
        return "agent.event", {"kind": "token_usage", "usage": event.get("usage")}
    return None


def run_codex_stage(
    db: Session,
    *,
    run: Run,
    stage: Stage | None,
    project: Project,
    repo: Repo,
    innovation: Innovation | None,
    task: str = "T6-2",
) -> dict[str, Any]:
    if not (settings.coding_agent == "codex"):
        raise StageError(
            "当前项目为自定义仓库场景，但编码智能体未配置。请设置 PAPER2EXP_CODING_AGENT=codex 并安装 Codex CLI，或使用内置演示项目。",
            "model",
            retryable=False,
            hint="配置 Codex 或改用演示场景；也可在项目中选择演示工作流。",
        )
    workspace = Path(repo.local_path)
    if not workspace.is_dir():
        raise StageError("目标仓库工作区不存在", "data", retryable=False)
    acceptance = [
        "pytest -q tests/test_innovation.py",
        "python -c \"import models\"",
    ]
    content = agents_md_for(project, repo, innovation, task=task, acceptance=acceptance)
    agents_path = prepare_agents_files(workspace, content, task=task)
    # Write an accessible copy of the contract for the review page.
    session = AgentSession(
        run_id=run.id,
        stage_id=stage.id if stage else None,
        driver="codex",
        model=settings.codex_model,
        status="running",
        started_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
    )
    db.add(session)
    db.flush()
    prompt = (
        f"读取 {agents_path}，完成 TASK={task}。只修改允许目录，保持测试断言可信，"
        "完成后写入 /workspace/.paper2exp/CHANGESET.json。"
    )
    argv = [
        *shlex.split(settings.codex_command, posix=(os.name != "nt")),
        "exec",
        "--json",
        "--cd",
        str(workspace),
        "--model",
        settings.codex_model,
        "--sandbox",
        "danger-full-access",
        "--ask-for-approval",
        "never",
        prompt,
    ]
    transcript: list[str] = []
    tokens = 0
    started = time.time()
    proc: subprocess.Popen[str] | None = None
    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(workspace),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.rstrip("\n")
            transcript.append(line)
            if time.time() - started > 1800:
                proc.kill()
                raise StageError("Codex 会话超过 30 分钟硬超时", "model", hint="缩小任务范围后重试")
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                if line.strip():
                    emit_event(db, run.id, "agent.event", {"kind": "message", "text": line[:1000]}, commit=True)
                continue
            usage = event.get("usage") if isinstance(event, dict) else None
            if isinstance(usage, dict):
                tokens += int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
                tokens += int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
            mapped = _map_codex_event(event)
            if mapped:
                emit_event(db, run.id, mapped[0], mapped[1], commit=True)
        returncode = proc.wait()
        if returncode != 0:
            raise StageError(
                f"Codex 退出码 {returncode}，这是模型/代码生成阶段失败",
                "model",
                hint="检查会话 transcript，模型重试仍失败时转人工审阅",
            )
    except FileNotFoundError as exc:
        raise StageError(
            f"未找到 Codex 可执行文件: {settings.codex_command}",
            "environment",
            retryable=False,
            hint="安装 Codex CLI 或配置 PAPER2EXP_CODING_AGENT=demo 的演示项目",
        ) from exc
    finally:
        if proc and proc.poll() is None:
            proc.kill()
        session.tokens = tokens
        session.status = "succeeded" if tokens >= 0 and "returncode" in locals() and returncode == 0 else "failed"
        session.ended_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
        session.turns = max(1, len(transcript))
        # transcript is persisted by S6 as an artifact; keep DB lightweight here.
        db.commit()
    changeset_path = workspace / ".paper2exp" / "CHANGESET.json"
    if not changeset_path.exists():
        raise StageError("编码智能体未产出 CHANGESET.json，结果视为未完成", "code", hint="在 AGENTS.md 中强化输出契约")
    try:
        changeset = json.loads(changeset_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise StageError("CHANGESET.json 不是合法 JSON", "code") from exc
    files = changed_files(workspace)
    validate_change_scope(files, project.target_dirs or ["models"])
    return {
        "session_id": session.id,
        "changeset": changeset,
        "changed_files": files,
        "diff": git_diff(workspace),
        "transcript": "\n".join(transcript),
        "tokens": tokens,
        "session": session,
    }
