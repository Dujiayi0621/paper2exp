from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import httpx
import numpy as np
from sqlalchemy.orm import Session

from ..config import settings
from ..deps import ensure_project_access
from ..errors import AppError, StageError
from ..models import CodeSymbol, Experiment, Paper, PaperChunk, Project, Repo, Run, User
from ..storage import storage
from ..workflow_spec import STAGE_KEYS
from ..services import coding_agent, envs, paper_parser, queue, rag, repos, reporting, stats, system_info
from ..services.artifacts import artifact_json
from ..services.stages import _run_pytest


SERVERS: list[dict[str, Any]] = [
    {
        "id": "mcp-paper",
        "title": "论文解析服务",
        "version": "1.0.0",
        "description": "结构化解析结果、章节/公式/表格读取与混合检索。",
        "read_only": True,
        "allowed_stages": ["S1", "S2"],
    },
    {
        "id": "mcp-code",
        "title": "代码索引服务",
        "version": "1.0.0",
        "description": "AST 索引、符号检索、调用图与仓库内 grep。",
        "read_only": True,
        "allowed_stages": ["S3", "S4", "S6"],
    },
    {
        "id": "mcp-repo",
        "title": "仓库发现服务",
        "version": "1.0.0",
        "description": "GitHub 候选检索、受控克隆、匹配分数与许可证检查。",
        "read_only": True,
        "allowed_stages": ["S3", "S4"],
    },
    {
        "id": "mcp-env",
        "title": "环境重建服务",
        "version": "1.0.0",
        "description": "环境探测、依赖解析、镜像构建计划与冒烟测试。",
        "read_only": True,
        "allowed_stages": ["S4"],
    },
    {
        "id": "mcp-runner",
        "title": "Runner 调度服务",
        "version": "1.0.0",
        "description": "提交/查询/取消 GPU 任务，读取任务日志流。",
        "read_only": False,
        "allowed_stages": ["S5", "S8"],
    },
    {
        "id": "mcp-test",
        "title": "测试证据服务",
        "version": "1.0.0",
        "description": "pytest 与形状/超参/数值三类断言，产出可审计证据。",
        "read_only": False,
        "allowed_stages": ["S4", "S6"],
    },
    {
        "id": "mcp-eval",
        "title": "指标评估服务",
        "version": "1.0.0",
        "description": "指标聚合、运行对比与配对 bootstrap 显著性。",
        "read_only": True,
        "allowed_stages": ["S5", "S8", "S9"],
    },
    {
        "id": "mcp-report",
        "title": "报告导出服务",
        "version": "1.0.0",
        "description": "表格渲染、LaTeX 导出与主指标图数据。",
        "read_only": True,
        "allowed_stages": ["S1", "S2", "S9"],
    },
    {
        "id": "mcp-fs",
        "title": "白名单文件系统服务",
        "version": "1.0.0",
        "description": "移植技能使用的受限读写能力；只允许 workspace 白名单目录与 tests/test_innovation.py。",
        "read_only": False,
        "allowed_stages": ["S6"],
    },
]

SERVER_IDS = {s["id"] for s in SERVERS}


STAGE_TOOLS: dict[str, dict[str, list[str]]] = {
    "S1": {
        "mcp-paper": ["parse_pdf", "get_section", "get_equation", "get_table", "search"],
        "mcp-report": ["render_table"],
    },
    "S2": {
        "mcp-paper": ["parse_pdf", "get_section", "get_equation", "get_table", "search"],
        "mcp-report": ["render_table", "export_latex", "export_figure"],
    },
    "S3": {
        "mcp-code": ["index_repo", "search_symbol", "get_symbol", "call_graph", "grep"],
        "mcp-repo": ["search_github", "clone", "verify_match", "license_check"],
    },
    "S4": {
        "mcp-env": ["probe", "resolve_deps", "build_image", "smoke_test"],
        "mcp-runner": ["submit_job", "job_status", "stream_logs", "cancel"],
        "mcp-test": ["run_pytest", "assert_shape", "assert_hyper", "assert_numeric"],
    },
    "S5": {
        "mcp-runner": ["submit_job", "job_status", "stream_logs", "cancel"],
        "mcp-eval": ["compute_metrics", "compare_runs", "significance"],
    },
    "S6": {
        "mcp-code": ["index_repo", "search_symbol", "get_symbol", "call_graph", "grep"],
        "mcp-test": ["run_pytest", "assert_shape", "assert_hyper", "assert_numeric"],
        "mcp-fs": ["read_file", "write_file"],
    },
    "S8": {
        "mcp-runner": ["submit_job", "job_status", "stream_logs", "cancel"],
        "mcp-eval": ["compute_metrics", "compare_runs", "significance"],
    },
    "S9": {
        "mcp-eval": ["compute_metrics", "compare_runs", "significance"],
        "mcp-report": ["render_table", "export_latex", "export_figure"],
    },
}


def allowed_for_stage(stage: str) -> dict[str, list[str]]:
    if stage not in STAGE_KEYS:
        raise AppError("E_INVALID_ARGS", f"未知阶段：{stage}", 400)
    return STAGE_TOOLS.get(stage, {})


@dataclass
class ToolContext:
    db: Session
    user: User | None = None
    token: dict[str, Any] | None = None
    run_id: str | None = None
    stage: str | None = None

    @property
    def is_agent(self) -> bool:
        return self.token is not None


@dataclass
class ToolSpec:
    server: str
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[ToolContext, dict[str, Any]], Any]


REGISTRY: dict[tuple[str, str], ToolSpec] = {}


def object_schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


def tool(
    server: str,
    name: str,
    description: str,
    schema: dict[str, Any],
) -> Callable[[Callable[[ToolContext, dict[str, Any]], Any]], Callable[[ToolContext, dict[str, Any]], Any]]:
    def decorator(func: Callable[[ToolContext, dict[str, Any]], Any]):
        if server not in SERVER_IDS:
            raise RuntimeError(f"unknown MCP server in registry: {server}")
        REGISTRY[(server, name)] = ToolSpec(server, name, description, schema, func)
        return func

    return decorator


def server_infos() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for server in SERVERS:
        tools = [
            {
                "name": spec.name,
                "description": spec.description,
                "input_schema": spec.input_schema,
            }
            for (sid, _), spec in REGISTRY.items()
            if sid == server["id"]
        ]
        out.append({**server, "tools": tools})
    return out


def _run_for(ctx: ToolContext, args: dict[str, Any]) -> Run:
    arg_run_id = args.get("run_id")
    if ctx.token:
        if arg_run_id and arg_run_id != ctx.run_id:
            raise AppError("E_PERM", "MCP 令牌不能访问其他 Run", 403)
        run = ctx.db.get(Run, ctx.run_id) if ctx.run_id else None
        if not run:
            raise AppError("E_NOT_FOUND", "Run 不存在", 404)
        return run
    if not arg_run_id:
        raise AppError("E_INVALID_ARGS", "缺少 run_id", 400)
    run = ctx.db.get(Run, arg_run_id)
    if not run:
        raise AppError("E_NOT_FOUND", "Run 不存在", 404)
    if not ctx.user:
        raise AppError("E_AUTH", "无法确认调用者身份", 401)
    ensure_project_access(ctx.db, run.project_id, ctx.user)
    return run


def _project_for(ctx: ToolContext, project_id: str) -> Project:
    project = ctx.db.get(Project, project_id)
    if not project:
        raise AppError("E_NOT_FOUND", "项目不存在", 404)
    if ctx.token:
        run = ctx.db.get(Run, ctx.run_id) if ctx.run_id else None
        if not run or run.project_id != project_id:
            raise AppError("E_PERM", "MCP 令牌只能访问当前 Run 所属项目", 403)
        return project
    if not ctx.user:
        raise AppError("E_AUTH", "无法确认调用者身份", 401)
    ensure_project_access(ctx.db, project_id, ctx.user)
    return project


def _paper_for(ctx: ToolContext, args: dict[str, Any]) -> Paper:
    paper_id = args.get("paper_id")
    if not paper_id:
        run = _run_for(ctx, args)
        paper = ctx.db.query(Paper).filter(Paper.project_id == run.project_id).first()
        if not paper:
            raise AppError("E_NOT_FOUND", "该 Run 尚无论文记录", 404)
        return paper
    paper = ctx.db.get(Paper, paper_id)
    if not paper:
        raise AppError("E_NOT_FOUND", "论文不存在", 404)
    _project_for(ctx, paper.project_id)
    return paper


def _repo_for(ctx: ToolContext, args: dict[str, Any]) -> Repo:
    repo_id = args.get("repo_id")
    if repo_id:
        repo = ctx.db.get(Repo, repo_id)
        if not repo:
            raise AppError("E_NOT_FOUND", "仓库不存在", 404)
        _project_for(ctx, repo.project_id)
        return repo
    run = _run_for(ctx, args)
    repo = (
        ctx.db.query(Repo)
        .filter(Repo.project_id == run.project_id, Repo.role == "target")
        .order_by(Repo.created_at.desc())
        .first()
    )
    if not repo:
        raise AppError("E_NOT_FOUND", "该 Run 尚无目标仓库", 404)
    return repo


def _require_numeric_list(value: Any, name: str) -> np.ndarray:
    try:
        arr = np.asarray(value)
    except Exception as exc:
        raise AppError("E_INVALID_ARGS", f"{name} 无法转换为张量", 400) from exc
    if arr.dtype.kind not in {"f", "i", "u"}:
        raise AppError("E_INVALID_ARGS", f"{name} 必须为数值张量", 400)
    if arr.size > 2_000_000:
        raise AppError("E_TOO_LARGE", f"{name} 超过 2M 元素上限", 413)
    return arr.astype(np.float64)


def _deep_compare(actual: Any, expected: Any, atol: float, path: str, mismatches: list[dict[str, Any]]) -> None:
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            mismatches.append({"path": path, "expected": expected, "actual": actual})
            return
        for key, value in expected.items():
            if key not in actual:
                mismatches.append({"path": f"{path}.{key}", "missing": True})
            else:
                _deep_compare(actual[key], value, atol, f"{path}.{key}", mismatches)
        return
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            mismatches.append({"path": path, "expected": expected, "actual": actual})
            return
        for idx, (a, e) in enumerate(zip(actual, expected)):
            _deep_compare(a, e, atol, f"{path}[{idx}]", mismatches)
        return
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        try:
            if not math.isclose(float(actual), float(expected), rel_tol=0.0, abs_tol=atol):
                mismatches.append({"path": path, "expected": expected, "actual": actual})
        except Exception:
            mismatches.append({"path": path, "expected": expected, "actual": actual})
        return
    if actual != expected:
        mismatches.append({"path": path, "expected": expected, "actual": actual})


# ---------------------------------------------------------------------------
# mcp-paper
# ---------------------------------------------------------------------------
@tool(
    "mcp-paper",
    "parse_pdf",
    "返回论文解析统计与章节摘要（只读；解析由工作流 S1/S2 完成）。",
    object_schema({"paper_id": {"type": "string"}, "run_id": {"type": "string"}}),
)
def paper_parse_pdf(ctx: ToolContext, args: dict[str, Any]) -> Any:
    paper = _paper_for(ctx, args)
    chunks = ctx.db.query(PaperChunk).filter(PaperChunk.paper_id == paper.id).all()
    return {
        "paper_id": paper.id,
        "title": paper.title,
        "page_count": paper.page_count,
        "chunk_count": len(chunks),
        "chunks_by_kind": {
            kind: sum(1 for c in chunks if c.kind == kind)
            for kind in ("text", "formula", "table", "figure", "caption")
        },
        "sections": sorted({c.section for c in chunks if c.section})[:80],
        "status": paper.status,
    }


@tool(
    "mcp-paper",
    "get_section",
    "按章节名检索文本/公式/表格块，返回 chunk 引用、页码与 bbox。",
    object_schema(
        {
            "paper_id": {"type": "string"},
            "run_id": {"type": "string"},
            "section": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50},
        },
        ["section"],
    ),
)
def paper_get_section(ctx: ToolContext, args: dict[str, Any]) -> Any:
    paper = _paper_for(ctx, args)
    section = str(args.get("section") or "").lower()
    limit = min(int(args.get("limit") or 20), 50)
    rows = (
        ctx.db.query(PaperChunk)
        .filter(PaperChunk.paper_id == paper.id)
        .order_by(PaperChunk.chunk_index.asc())
        .all()
    )
    selected = [c for c in rows if section in (c.section or "").lower()][:limit]
    return {
        "paper_id": paper.id,
        "section_query": args["section"],
        "items": [
            {
                "chunk_id": c.id,
                "kind": c.kind,
                "section": c.section,
                "page": c.page,
                "bbox": c.bbox,
                "text": c.latex or c.text,
            }
            for c in selected
        ],
    }


@tool(
    "mcp-paper",
    "get_equation",
    "按编号或全量返回论文公式块。",
    object_schema(
        {
            "paper_id": {"type": "string"},
            "run_id": {"type": "string"},
            "number": {"type": "integer"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50},
        }
    ),
)
def paper_get_equation(ctx: ToolContext, args: dict[str, Any]) -> Any:
    paper = _paper_for(ctx, args)
    rows = (
        ctx.db.query(PaperChunk)
        .filter(PaperChunk.paper_id == paper.id, PaperChunk.kind == "formula")
        .order_by(PaperChunk.chunk_index.asc())
        .all()
    )
    number = args.get("number")
    if number is not None:
        rows = [r for r in rows if int((r.meta or {}).get("equation_number") or -1) == int(number)]
    rows = rows[: int(args.get("limit") or 50)]
    return {
        "paper_id": paper.id,
        "items": [
            {
                "chunk_id": r.id,
                "section": r.section,
                "page": r.page,
                "bbox": r.bbox,
                "latex": r.latex,
                "equation_number": (r.meta or {}).get("equation_number"),
            }
            for r in rows
        ],
    }


@tool(
    "mcp-paper",
    "get_table",
    "返回论文中的表格块（Markdown 结构）。",
    object_schema({"paper_id": {"type": "string"}, "run_id": {"type": "string"}}),
)
def paper_get_table(ctx: ToolContext, args: dict[str, Any]) -> Any:
    paper = _paper_for(ctx, args)
    rows = (
        ctx.db.query(PaperChunk)
        .filter(PaperChunk.paper_id == paper.id, PaperChunk.kind == "table")
        .order_by(PaperChunk.chunk_index.asc())
        .all()
    )
    return {
        "paper_id": paper.id,
        "items": [
            {"chunk_id": r.id, "section": r.section, "page": r.page, "markdown": r.text}
            for r in rows
        ],
    }


@tool(
    "mcp-paper",
    "search",
    "BM25 + 稠密向量混合检索（RRF 融合），返回带页码/坐标的 top-k 证据。",
    object_schema(
        {
            "paper_id": {"type": "string"},
            "run_id": {"type": "string"},
            "query": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 20},
        },
        ["query"],
    ),
)
def paper_search(ctx: ToolContext, args: dict[str, Any]) -> Any:
    paper = _paper_for(ctx, args)
    return {
        "paper_id": paper.id,
        "query": args["query"],
        "results": rag.hybrid_search(ctx.db, paper.id, str(args["query"]), limit=min(int(args.get("limit") or 5), 20)),
    }


# ---------------------------------------------------------------------------
# mcp-code
# ---------------------------------------------------------------------------
@tool(
    "mcp-code",
    "index_repo",
    "对仓库执行 AST 索引并返回符号数量/语言分布。",
    object_schema({"repo_id": {"type": "string"}, "run_id": {"type": "string"}}),
)
def code_index_repo(ctx: ToolContext, args: dict[str, Any]) -> Any:
    repo = _repo_for(ctx, args)
    if not Path(repo.local_path).is_dir():
        raise AppError("E_STATE", "仓库工作区不存在", 409)
    return repos.index_repo(ctx.db, repo)


@tool(
    "mcp-code",
    "search_symbol",
    "在符号表中按 BM25/标识符匹配检索函数、类与方法。",
    object_schema(
        {
            "repo_id": {"type": "string"},
            "run_id": {"type": "string"},
            "query": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50},
        },
        ["query"],
    ),
)
def code_search_symbol(ctx: ToolContext, args: dict[str, Any]) -> Any:
    repo = _repo_for(ctx, args)
    return {
        "repo_id": repo.id,
        "query": args["query"],
        "items": rag.symbol_search(ctx.db, repo.id, str(args["query"]), limit=min(int(args.get("limit") or 10), 50)),
    }


@tool(
    "mcp-code",
    "get_symbol",
    "读取符号元数据、签名与源码片段。",
    object_schema({"symbol_id": {"type": "string"}, "run_id": {"type": "string"}}, ["symbol_id"]),
)
def code_get_symbol(ctx: ToolContext, args: dict[str, Any]) -> Any:
    symbol = ctx.db.get(CodeSymbol, args["symbol_id"])
    if not symbol:
        raise AppError("E_NOT_FOUND", "符号不存在", 404)
    repo = ctx.db.get(Repo, symbol.repo_id)
    if not repo:
        raise AppError("E_NOT_FOUND", "符号所属仓库不存在", 404)
    _project_for(ctx, repo.project_id)
    source = ""
    path = Path(repo.local_path) / symbol.path
    if repo.local_path and path.is_file():
        try:
            lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
            source = "\n".join(lines[max(0, symbol.start_line - 1) : symbol.end_line])[:12000]
        except OSError:
            source = ""
    return {
        "symbol_id": symbol.id,
        "repo_id": repo.id,
        "name": symbol.name,
        "qualified_name": symbol.qualified_name,
        "kind": symbol.kind,
        "path": symbol.path,
        "signature": symbol.signature,
        "start_line": symbol.start_line,
        "end_line": symbol.end_line,
        "docstring": symbol.docstring,
        "calls": symbol.calls,
        "source": source,
    }


@tool(
    "mcp-code",
    "call_graph",
    "返回以某符号为起点的轻量调用图（限定在同一仓库）。",
    object_schema(
        {
            "symbol_id": {"type": "string"},
            "run_id": {"type": "string"},
            "depth": {"type": "integer", "minimum": 1, "maximum": 3},
        },
        ["symbol_id"],
    ),
)
def code_call_graph(ctx: ToolContext, args: dict[str, Any]) -> Any:
    symbol = ctx.db.get(CodeSymbol, args["symbol_id"])
    if not symbol:
        raise AppError("E_NOT_FOUND", "符号不存在", 404)
    repo = ctx.db.get(Repo, symbol.repo_id)
    if not repo:
        raise AppError("E_NOT_FOUND", "仓库不存在", 404)
    _project_for(ctx, repo.project_id)
    depth = min(int(args.get("depth") or 1), 3)
    all_symbols = ctx.db.query(CodeSymbol).filter(CodeSymbol.repo_id == repo.id).all()
    by_name: dict[str, CodeSymbol] = {}
    for item in all_symbols:
        by_name.setdefault(item.name, item)
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, str]] = []

    def walk(current: CodeSymbol, level: int) -> None:
        nodes[current.id] = {"id": current.id, "name": current.name, "kind": current.kind}
        if level >= depth:
            return
        for call in current.calls or []:
            target = by_name.get(call)
            if not target:
                continue
            edges.append({"from": current.id, "to": target.id, "call": call})
            if target.id not in nodes:
                walk(target, level + 1)

    walk(symbol, 0)
    return {"root": symbol.id, "nodes": list(nodes.values()), "edges": edges}


@tool(
    "mcp-code",
    "grep",
    "在仓库中执行受长度限制的正则搜索。",
    object_schema(
        {
            "repo_id": {"type": "string"},
            "run_id": {"type": "string"},
            "pattern": {"type": "string"},
            "max_results": {"type": "integer", "minimum": 1, "maximum": 200},
        },
        ["pattern"],
    ),
)
def code_grep(ctx: ToolContext, args: dict[str, Any]) -> Any:
    repo = _repo_for(ctx, args)
    try:
        results = repos.grep_repo(repo, str(args["pattern"]), max_results=min(int(args.get("max_results") or 50), 200))
    except AppError:
        raise
    except Exception as exc:
        raise AppError("E_INTERNAL", f"grep 失败：{exc}", 500) from exc
    return {"repo_id": repo.id, "pattern": args["pattern"], "items": results}


# ---------------------------------------------------------------------------
# mcp-repo
# ---------------------------------------------------------------------------
@tool(
    "mcp-repo",
    "search_github",
    "通过 GitHub Search API 按论文关键词检索候选仓库（只读）。",
    object_schema(
        {"query": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 10}},
        ["query"],
    ),
)
def repo_search_github(ctx: ToolContext, args: dict[str, Any]) -> Any:
    if not settings.allow_network:
        raise AppError("E_PERM", "当前部署禁止外网访问", 403)
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Paper2Exp/0.3"}
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    try:
        with httpx.Client(timeout=20.0) as client:
            response = client.get(
                "https://api.github.com/search/repositories",
                params={"q": args["query"], "per_page": min(int(args.get("limit") or 5), 10), "sort": "stars"},
                headers=headers,
            )
        if response.status_code == 403:
            raise AppError("E_PERM", "GitHub 搜索被限流或令牌权限不足", 403)
        if response.status_code >= 400:
            raise AppError("E_INTERNAL", f"GitHub 搜索失败：HTTP {response.status_code}", 502)
        items = response.json().get("items") or []
    except AppError:
        raise
    except httpx.HTTPError as exc:
        raise AppError("E_TIMEOUT", f"GitHub 网络错误：{exc}", 504) from exc
    return {
        "query": args["query"],
        "items": [
            {
                "full_name": item.get("full_name"),
                "url": item.get("html_url"),
                "description": item.get("description"),
                "stars": item.get("stargazers_count"),
                "license": (item.get("license") or {}).get("spdx_id"),
                "default_branch": item.get("default_branch"),
                "matched_query": args["query"],
            }
            for item in items
        ],
    }


@tool(
    "mcp-repo",
    "clone",
    "克隆受信任的 http(s) 仓库到服务端临时工作区并返回 commit/license 指纹。",
    object_schema({"url": {"type": "string"}, "run_id": {"type": "string"}}, ["url"]),
)
def repo_clone(ctx: ToolContext, args: dict[str, Any]) -> Any:
    url = str(args["url"])
    repos.validate_repo_url(url)
    if not settings.allow_network:
        raise AppError("E_PERM", "当前部署禁止外网访问", 403)
    digest = hashlib.sha256(url.encode()).hexdigest()[:16]
    base = settings.workspaces_path / "mcp-clones" / digest
    if not base.exists():
        try:
            repos.clone_github(url, base, timeout=120)
        except StageError as exc:
            raise AppError("E_NOT_FOUND" if exc.category == "data" else "E_INTERNAL", exc.message, 404 if exc.category == "data" else 502) from exc
    try:
        commit, branch = repos._ensure_git(base)  # noqa: SLF001
    except Exception:
        commit, branch = "", ""
    return {
        "url": url,
        "local_path": str(base),
        "commit": commit,
        "branch": branch,
        "license": repos.detect_license(base),
        "languages": repos._scan_languages(base),  # noqa: SLF001
        "note": "克隆到服务端只读检索区，不写入项目仓库记录。",
    }


@tool(
    "mcp-repo",
    "verify_match",
    "报告仓库↔论文匹配分、验证状态与许可证；分数 < 0.7 时 accepted=false。",
    object_schema({"repo_id": {"type": "string"}, "run_id": {"type": "string"}}),
)
def repo_verify_match(ctx: ToolContext, args: dict[str, Any]) -> Any:
    repo = _repo_for(ctx, args)
    return {
        "repo_id": repo.id,
        "url": repo.url,
        "name": repo.name,
        "match_score": repo.match_score,
        "threshold": 0.7,
        "accepted": bool(repo.match_score >= 0.7 or repo.verified),
        "verified": repo.verified,
        "license": repo.license,
        "source": repo.source,
    }


@tool(
    "mcp-repo",
    "license_check",
    "检查仓库许可证并给出 GPL/AGPL 传染性许可提示。",
    object_schema({"repo_id": {"type": "string"}, "run_id": {"type": "string"}}),
)
def repo_license_check(ctx: ToolContext, args: dict[str, Any]) -> Any:
    repo = _repo_for(ctx, args)
    license_name = repos.detect_license(Path(repo.local_path), fallback=repo.license) if Path(repo.local_path).is_dir() else repo.license
    copyleft = license_name.upper().startswith(("GPL", "AGPL", "LGPL"))
    return {
        "repo_id": repo.id,
        "license": license_name,
        "copyleft": copyleft,
        "warning": (
            "检测到传染性许可证；将代码合入闭源工程前必须人工确认合规性。" if copyleft else ""
        ),
        "source": "local LICENSE scan" if repo.local_path else "recorded license",
    }


# ---------------------------------------------------------------------------
# mcp-env
# ---------------------------------------------------------------------------
@tool(
    "mcp-env",
    "probe",
    "探测服务端/本地 Python、GPU 与仓库目录可用性。",
    object_schema({"repo_id": {"type": "string"}, "run_id": {"type": "string"}}),
)
def env_probe(ctx: ToolContext, args: dict[str, Any]) -> Any:
    repo = _repo_for(ctx, args)
    root = Path(repo.local_path)
    return {
        "repo_id": repo.id,
        "platform": system_info.local_fingerprint(),
        "repo_dir_exists": root.is_dir(),
        "requirements": envs.collect_dependencies(root) if root.is_dir() else {"requirements": [], "sources": []},
    }


@tool(
    "mcp-env",
    "resolve_deps",
    "解析 requirements/pyproject/environment.yml，生成建议的 Dockerfile 与锁哈希。",
    object_schema({"repo_id": {"type": "string"}, "run_id": {"type": "string"}}),
)
def env_resolve_deps(ctx: ToolContext, args: dict[str, Any]) -> Any:
    repo = _repo_for(ctx, args)
    root = Path(repo.local_path)
    if not root.is_dir():
        raise AppError("E_NOT_FOUND", "仓库目录不存在", 404)
    deps = envs.collect_dependencies(root)
    dockerfile = envs.build_dockerfile(repo, deps)
    return {
        "repo_id": repo.id,
        "dependencies": deps,
        "dockerfile": dockerfile,
        "lockfile_hash": hashlib.sha256(("\n".join(deps.get("requirements") or []) or dockerfile).encode()).hexdigest(),
    }


@tool(
    "mcp-env",
    "build_image",
    "返回已有环境指纹/镜像摘要，或构建计划（没有 Docker 守护进程时不虚报已构建）。",
    object_schema({"repo_id": {"type": "string"}, "run_id": {"type": "string"}}),
)
def env_build_image(ctx: ToolContext, args: dict[str, Any]) -> Any:
    repo = _repo_for(ctx, args)
    project_id = repo.project_id
    from ..models import Environment

    env = (
        ctx.db.query(Environment)
        .filter(Environment.repo_id == repo.id)
        .order_by(Environment.created_at.desc())
        .first()
    )
    if env:
        return {
            "repo_id": repo.id,
            "status": env.status,
            "built": env.smoke_ok,
            "image_digest": env.image_digest,
            "fingerprint": env.fingerprint,
            "note": "单机内置模式使用本地 Python 环境；镜像摘要由 Dockerfile + 锁文件哈希生成，供审计与复现。",
        }
    return {
        "repo_id": repo.id,
        "status": "planned",
        "built": False,
        "image_digest": "",
        "note": "尚未执行 S4；请通过工作流触发环境重建。",
    }


@tool(
    "mcp-env",
    "smoke_test",
    "执行模块导入冒烟测试并返回日志摘要。",
    object_schema({"repo_id": {"type": "string"}, "run_id": {"type": "string"}}),
)
def env_smoke_test(ctx: ToolContext, args: dict[str, Any]) -> Any:
    repo = _repo_for(ctx, args)
    root = Path(repo.local_path)
    if not root.is_dir():
        raise AppError("E_NOT_FOUND", "仓库目录不存在", 404)
    return envs.run_smoke(root, timeout=60)


# ---------------------------------------------------------------------------
# mcp-runner
# ---------------------------------------------------------------------------
@tool(
    "mcp-runner",
    "submit_job",
    "向已配对 Runner 队列提交任务（需提供 kind/payload）。",
    object_schema(
        {
            "run_id": {"type": "string"},
            "kind": {"type": "string"},
            "payload": {"type": "object"},
            "priority": {"type": "integer", "minimum": 0, "maximum": 9},
            "experiment_id": {"type": "string"},
        },
        ["kind", "payload"],
    ),
)
def runner_submit(ctx: ToolContext, args: dict[str, Any]) -> Any:
    run = _run_for(ctx, args)
    job = queue.enqueue_job(
        ctx.db,
        run_id=run.id,
        project_id=run.project_id,
        kind=str(args["kind"]),
        payload=args.get("payload") or {},
        priority=int(args.get("priority") or 5),
        experiment_id=args.get("experiment_id"),
    )
    ctx.db.commit()
    return {"job_id": job.id, "status": job.status, "kind": job.kind}


@tool(
    "mcp-runner",
    "job_status",
    "查询 Runner 任务状态与结果。",
    object_schema({"job_id": {"type": "string"}, "run_id": {"type": "string"}}, ["job_id"]),
)
def runner_status(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from ..models import RunnerJob

    job = ctx.db.get(RunnerJob, args["job_id"])
    if not job:
        raise AppError("E_NOT_FOUND", "任务不存在", 404)
    if ctx.token and job.run_id != ctx.run_id:
        raise AppError("E_PERM", "任务不属于当前 Run", 403)
    if not ctx.token and job.run_id:
        _run_for(ctx, {"run_id": job.run_id})
    return {
        "job_id": job.id,
        "run_id": job.run_id,
        "kind": job.kind,
        "status": job.status,
        "attempts": job.attempts,
        "result": job.result,
        "error": job.error,
        "claimed_at": job.claimed_at.isoformat() if job.claimed_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


@tool(
    "mcp-runner",
    "stream_logs",
    "读取指定任务所属 Run 的最近日志事件（以 SSE 事件表为持久化日志）。",
    object_schema(
        {"job_id": {"type": "string"}, "run_id": {"type": "string"}, "after_id": {"type": "integer"}, "limit": {"type": "integer"}},
        ["job_id"],
    ),
)
def runner_stream_logs(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from ..models import RunnerJob, SSEEvent

    job = ctx.db.get(RunnerJob, args["job_id"])
    if not job:
        raise AppError("E_NOT_FOUND", "任务不存在", 404)
    if ctx.token and job.run_id != ctx.run_id:
        raise AppError("E_PERM", "任务不属于当前 Run", 403)
    if not job.run_id:
        return {"job_id": job.id, "events": []}
    if not ctx.token:
        _run_for(ctx, {"run_id": job.run_id})
    rows = (
        ctx.db.query(SSEEvent)
        .filter(SSEEvent.run_id == job.run_id, SSEEvent.id > int(args.get("after_id") or 0))
        .order_by(SSEEvent.id.asc())
        .limit(min(int(args.get("limit") or 100), 300))
        .all()
    )
    return {
        "job_id": job.id,
        "events": [{"id": e.id, "type": e.type, "payload": e.payload} for e in rows if e.type in {"stage.log", "experiment.status", "experiment.metric"}],
    }


@tool(
    "mcp-runner",
    "cancel",
    "取消尚未被领取的 Runner 任务；已开始的任务由工作流补偿路径回收。",
    object_schema({"job_id": {"type": "string"}, "run_id": {"type": "string"}}, ["job_id"]),
)
def runner_cancel(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from ..models import RunnerJob

    job = ctx.db.get(RunnerJob, args["job_id"])
    if not job:
        raise AppError("E_NOT_FOUND", "任务不存在", 404)
    if ctx.token and job.run_id != ctx.run_id:
        raise AppError("E_PERM", "任务不属于当前 Run", 403)
    if not ctx.token and job.run_id:
        _run_for(ctx, {"run_id": job.run_id})
    if job.status in {"succeeded", "failed", "canceled"}:
        return {"job_id": job.id, "status": job.status, "changed": False}
    job.status = "canceled"
    job.error = "canceled by MCP tool"
    ctx.db.commit()
    return {"job_id": job.id, "status": job.status, "changed": True}


# ---------------------------------------------------------------------------
# mcp-test
# ---------------------------------------------------------------------------
@tool(
    "mcp-test",
    "run_pytest",
    "在目标仓库 workspace 中运行指定测试文件（仅限该 workspace）。",
    object_schema(
        {
            "run_id": {"type": "string"},
            "build_id": {"type": "string"},
            "test_path": {"type": "string"},
            "timeout_seconds": {"type": "integer", "minimum": 5, "maximum": 600},
        }
    ),
)
def test_run_pytest(ctx: ToolContext, args: dict[str, Any]) -> Any:
    run = _run_for(ctx, args)
    repo = (
        ctx.db.query(Repo)
        .filter(Repo.project_id == run.project_id, Repo.role == "target")
        .order_by(Repo.created_at.desc())
        .first()
    )
    if not repo or not Path(repo.local_path).is_dir():
        raise AppError("E_STATE", "目标仓库工作区不存在", 409)
    test_path = str(args.get("test_path") or "tests/test_innovation.py").replace("\\", "/")
    if test_path.startswith("/") or ".." in test_path.split("/"):
        raise AppError("E_PERM", "测试路径必须位于 workspace 内", 403)
    return _run_pytest(Path(repo.local_path), test_path, timeout=min(int(args.get("timeout_seconds") or 120), 600))


@tool(
    "mcp-test",
    "assert_shape",
    "断言输出张量形状/dtype/设备符合预期。",
    object_schema(
        {
            "actual_shape": {"type": "array", "items": {"type": "integer"}},
            "expected_shape": {"type": "array", "items": {"type": "integer"}},
            "dtype": {"type": "string"},
            "expected_dtype": {"type": "string"},
            "device": {"type": "string"},
        },
        ["actual_shape", "expected_shape"],
    ),
)
def test_assert_shape(ctx: ToolContext, args: dict[str, Any]) -> Any:
    try:
        actual = [int(x) for x in args["actual_shape"]]
        expected = [int(x) for x in args["expected_shape"]]
    except Exception as exc:
        raise AppError("E_INVALID_ARGS", "shape 必须为整数数组", 400) from exc
    dtype_ok = True
    if args.get("expected_dtype") and args.get("dtype"):
        dtype_ok = str(args["dtype"]) == str(args["expected_dtype"])
    return {
        "assertion": "assert_shape",
        "passed": actual == expected and dtype_ok,
        "actual_shape": actual,
        "expected_shape": expected,
        "dtype": args.get("dtype"),
        "expected_dtype": args.get("expected_dtype"),
        "device": args.get("device") or "unknown",
    }


@tool(
    "mcp-test",
    "assert_hyper",
    "递归比较实际超参与论文期望超参（支持数值容忍度）。",
    object_schema(
        {
            "actual": {"type": "object"},
            "expected": {"type": "object"},
            "atol": {"type": "number", "minimum": 0},
        },
        ["actual", "expected"],
    ),
)
def test_assert_hyper(ctx: ToolContext, args: dict[str, Any]) -> Any:
    if not isinstance(args.get("actual"), dict) or not isinstance(args.get("expected"), dict):
        raise AppError("E_INVALID_ARGS", "actual/expected 必须为对象", 400)
    atol = float(args.get("atol") or 1e-9)
    mismatches: list[dict[str, Any]] = []
    _deep_compare(args["actual"], args["expected"], atol, "$", mismatches)
    return {
        "assertion": "assert_hyper",
        "passed": not mismatches,
        "atol": atol,
        "mismatches": mismatches[:50],
    }


@tool(
    "mcp-test",
    "assert_numeric",
    "与参考实现逐元素对齐：返回 max|Δ|、相对误差、输入张量哈希与通过判定。",
    object_schema(
        {
            "reference": {"type": "array"},
            "candidate": {"type": "array"},
            "atol": {"type": "number", "minimum": 0},
            "seed": {"type": "integer"},
        },
        ["reference", "candidate"],
    ),
)
def test_assert_numeric(ctx: ToolContext, args: dict[str, Any]) -> Any:
    reference = _require_numeric_list(args["reference"], "reference")
    candidate = _require_numeric_list(args["candidate"], "candidate")
    if reference.shape != candidate.shape:
        raise AppError("E_INVALID_ARGS", f"shape 不一致：{list(reference.shape)} != {list(candidate.shape)}", 400)
    atol = float(args.get("atol") or 1e-3)
    delta = np.abs(candidate - reference)
    max_abs = float(delta.max()) if delta.size else 0.0
    denom = float(np.maximum(np.abs(reference), 1e-8).max()) if reference.size else 0.0
    rel = max_abs / denom if denom else 0.0
    tensor_hash = hashlib.sha256(reference.astype(np.float64).tobytes()).hexdigest()
    return {
        "assertion": "assert_numeric",
        "passed": bool(max_abs <= atol),
        "max_abs_delta": max_abs,
        "relative_error": rel,
        "atol": atol,
        "seed": args.get("seed"),
        "input_tensor_hash": tensor_hash,
        "shape": list(reference.shape),
    }


# ---------------------------------------------------------------------------
# mcp-eval
# ---------------------------------------------------------------------------
def _experiments_for_run(ctx: ToolContext, run: Run) -> list[Experiment]:
    return ctx.db.query(Experiment).filter(Experiment.run_id == run.id).all()


@tool(
    "mcp-eval",
    "compute_metrics",
    "聚合 Run 内实验的均值/标准差（按变体、数据集、指标）。",
    object_schema({"run_id": {"type": "string"}}),
)
def eval_compute_metrics(ctx: ToolContext, args: dict[str, Any]) -> Any:
    run = _run_for(ctx, args)
    experiments = _experiments_for_run(ctx, run)
    metrics = sorted({m for e in experiments for m in (e.metrics or {})})
    aggregates = stats.compute_aggregates(experiments, metrics)
    return {
        "run_id": run.id,
        "metrics": metrics,
        "aggregates": aggregates,
        "completed": sum(1 for e in experiments if e.status == "succeeded"),
        "total": len(experiments),
    }


@tool(
    "mcp-eval",
    "compare_runs",
    "比较两次 Run 各变体的主指标均值差。",
    object_schema(
        {
            "run_id_a": {"type": "string"},
            "run_id_b": {"type": "string"},
            "run_id": {"type": "string"},
            "metric": {"type": "string"},
        },
        ["run_id_a", "run_id_b"],
    ),
)
def eval_compare_runs(ctx: ToolContext, args: dict[str, Any]) -> Any:
    run_a = _run_for(ctx, {"run_id": args["run_id_a"]})
    run_b = _run_for(ctx, {"run_id": args["run_id_b"]})
    metric = str(args.get("metric") or "psnr")
    a = stats.overall_metric_means(_experiments_for_run(ctx, run_a), metric)
    b = stats.overall_metric_means(_experiments_for_run(ctx, run_b), metric)
    variants = sorted(set(a) & set(b))
    return {
        "metric": metric,
        "run_id_a": run_a.id,
        "run_id_b": run_b.id,
        "comparisons": [
            {
                "variant": v,
                "mean_a": a[v],
                "mean_b": b[v],
                "delta_b_minus_a": round(b[v] - a[v], 6),
            }
            for v in variants
        ],
    }


@tool(
    "mcp-eval",
    "significance",
    "同数据集同种子配对 bootstrap（1000 次）比较基准变体与各消融变体。",
    object_schema(
        {
            "run_id": {"type": "string"},
            "metric": {"type": "string"},
            "base_variant": {"type": "string"},
            "iterations": {"type": "integer", "minimum": 100, "maximum": 5000},
        }
    ),
)
def eval_significance(ctx: ToolContext, args: dict[str, Any]) -> Any:
    run = _run_for(ctx, args)
    return {
        "run_id": run.id,
        "metric": str(args.get("metric") or "psnr"),
        "base_variant": str(args.get("base_variant") or "full"),
        "items": stats.compute_significance(
            _experiments_for_run(ctx, run),
            metric=str(args.get("metric") or "psnr"),
            base_variant=str(args.get("base_variant") or "full"),
            iterations=min(int(args.get("iterations") or 1000), 5000),
        ),
    }


# ---------------------------------------------------------------------------
# mcp-report
# ---------------------------------------------------------------------------
@tool(
    "mcp-report",
    "render_table",
    "基于实验库渲染 Markdown 报告（不写对象存储）。",
    object_schema({"run_id": {"type": "string"}}),
)
def report_render_table(ctx: ToolContext, args: dict[str, Any]) -> Any:
    run = _run_for(ctx, args)
    project = ctx.db.get(Project, run.project_id)
    if not project:
        raise AppError("E_NOT_FOUND", "项目不存在", 404)
    bundle = reporting.build_report_bundle(ctx.db, run=run, project=project, write_reports=False)
    return {
        "run_id": run.id,
        "title": bundle["title"],
        "markdown": bundle["markdown"][:25000],
        "truncated": len(bundle["markdown"]) > 25000,
    }


@tool(
    "mcp-report",
    "export_latex",
    "导出实验库生成的 booktabs LaTeX 表格片段。",
    object_schema({"run_id": {"type": "string"}}),
)
def report_export_latex(ctx: ToolContext, args: dict[str, Any]) -> Any:
    run = _run_for(ctx, args)
    project = ctx.db.get(Project, run.project_id)
    if not project:
        raise AppError("E_NOT_FOUND", "项目不存在", 404)
    bundle = reporting.build_report_bundle(ctx.db, run=run, project=project, write_reports=False)
    return {"run_id": run.id, "latex": bundle["latex"]}


@tool(
    "mcp-report",
    "export_figure",
    "导出主指标按变体均值的 SVG 图。",
    object_schema({"run_id": {"type": "string"}, "metric": {"type": "string"}}),
)
def report_export_figure(ctx: ToolContext, args: dict[str, Any]) -> Any:
    run = _run_for(ctx, args)
    metric = str(args.get("metric") or "psnr")
    experiments = _experiments_for_run(ctx, run)
    values = stats.overall_metric_means(experiments, metric)
    svg = reporting._svg_bar_chart(  # noqa: SLF001
        metric, values, f"Mean {reporting.METRIC_LABELS.get(metric, metric)} by variant"
    )
    return {"run_id": run.id, "metric": metric, "values": values, "svg": svg}


# ---------------------------------------------------------------------------
# mcp-fs
# ---------------------------------------------------------------------------
def _workspace_and_dirs(ctx: ToolContext, args: dict[str, Any]) -> tuple[Path, list[str], Project]:
    run = _run_for(ctx, args)
    project = ctx.db.get(Project, run.project_id)
    if not project:
        raise AppError("E_NOT_FOUND", "项目不存在", 404)
    repo = (
        ctx.db.query(Repo)
        .filter(Repo.project_id == run.project_id, Repo.role == "target")
        .order_by(Repo.created_at.desc())
        .first()
    )
    if not repo or not Path(repo.local_path).is_dir():
        raise AppError("E_STATE", "目标仓库工作区不存在", 409)
    return Path(repo.local_path).resolve(), list(project.target_dirs or ["models"]), project


@tool(
    "mcp-fs",
    "read_file",
    "读取目标 workspace 内白名单目录或 tests/test_innovation.py 的文件。",
    object_schema({"run_id": {"type": "string"}, "path": {"type": "string"}}, ["path"]),
)
def fs_read_file(ctx: ToolContext, args: dict[str, Any]) -> Any:
    workspace, allowed, project = _workspace_and_dirs(ctx, args)
    rel = str(args["path"]).replace("\\", "/").lstrip("./")
    if ".git" in rel.split("/"):
        raise AppError("E_PERM", "禁止读取 git 元数据", 403)
    coding_agent.validate_change_scope([rel], allowed)
    target = (workspace / rel).resolve()
    if not str(target).startswith(str(workspace)):
        raise AppError("E_PERM", "路径越界", 403)
    if not target.is_file():
        raise AppError("E_NOT_FOUND", "文件不存在", 404)
    data = target.read_bytes()
    if len(data) > 256 * 1024:
        raise AppError("E_TOO_LARGE", "文件超过 256KB，请使用代码检索工具", 413)
    return {"path": rel, "size": len(data), "content": data.decode("utf-8", errors="replace")}


@tool(
    "mcp-fs",
    "write_file",
    "写入目标 workspace 白名单路径；测试文件仅允许 tests/test_innovation.py。",
    object_schema(
        {"run_id": {"type": "string"}, "path": {"type": "string"}, "content": {"type": "string"}},
        ["path", "content"],
    ),
)
def fs_write_file(ctx: ToolContext, args: dict[str, Any]) -> Any:
    workspace, allowed, project = _workspace_and_dirs(ctx, args)
    rel = str(args["path"]).replace("\\", "/").lstrip("./")
    try:
        coding_agent.validate_change_scope([rel], allowed)
    except StageError as exc:
        raise AppError("E_PERM", exc.message, 403) from exc
    target = (workspace / rel).resolve()
    if not str(target).startswith(str(workspace)):
        raise AppError("E_PERM", "路径越界", 403)
    content = str(args["content"])
    if len(content.encode("utf-8")) > 512 * 1024:
        raise AppError("E_TOO_LARGE", "单文件写入超过 512KB 上限", 413)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    digest = hashlib.sha256(content.encode()).hexdigest()
    return {"path": rel, "size": len(content.encode()), "sha256": digest, "written": True}


def validate_args(spec: ToolSpec, args: dict[str, Any]) -> None:
    schema = spec.input_schema
    required = schema.get("required") or []
    for key in required:
        if key not in args:
            raise AppError("E_INVALID_ARGS", f"缺少必填参数：{key}", 400)
    properties = schema.get("properties") or {}
    if schema.get("additionalProperties") is False:
        for key in args:
            if key not in properties:
                raise AppError("E_INVALID_ARGS", f"未知参数：{key}", 400)
    type_map = {
        "string": str,
        "integer": int,
        "number": (int, float),
        "boolean": bool,
        "array": list,
        "object": dict,
    }
    for key, value in args.items():
        prop = properties.get(key)
        if not prop:
            continue
        expected = prop.get("type")
        if expected in type_map and not isinstance(value, type_map[expected]):
            raise AppError("E_INVALID_ARGS", f"参数 {key} 类型错误，应为 {expected}", 400)


def invoke_tool(
    db: Session,
    *,
    server: str,
    tool_name: str,
    arguments: dict[str, Any],
    user: User | None,
    token_claims: dict[str, Any] | None,
    run_id: str | None,
    stage: str | None,
) -> dict[str, Any]:
    spec = REGISTRY.get((server, tool_name))
    if not spec:
        raise AppError("E_NOT_FOUND", f"工具不存在：{server}/{tool_name}", 404)
    if token_claims:
        allowed = STAGE_TOOLS.get(stage or "", {})
        if server not in allowed or tool_name not in allowed.get(server, []):
            raise AppError("E_PERM", f"阶段 {stage} 无权调用 {server}/{tool_name}", 403)
    validate_args(spec, arguments)
    started = time.perf_counter()
    args_digest = hashlib.sha256(
        json.dumps(arguments, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()
    safe_summary = {
        key: (value if not isinstance(value, (str, bytes)) or len(str(value)) < 160 else str(value)[:157] + "...")
        for key, value in arguments.items()
        if not any(s in key.lower() for s in ("token", "password", "secret", "key"))
    }
    ctx = ToolContext(db=db, user=user, token=token_claims, run_id=run_id, stage=stage)
    status = "ok"
    result: Any = None
    error_text = ""
    try:
        result = spec.handler(ctx, arguments)
        return {"ok": True, "result": result}
    except AppError as exc:
        status = "error"
        error_text = f"{exc.code}: {exc.message}"
        return {"ok": False, "error": {"code": exc.code, "message": exc.message, "details": exc.details}}
    except StageError as exc:
        status = "error"
        error_text = f"{exc.category}: {exc.message}"
        code = {
            "budget": "E_BUDGET",
            "data": "E_NOT_FOUND",
            "security": "E_PERM",
            "environment": "E_INTERNAL",
        }.get(exc.category, "E_INTERNAL")
        return {"ok": False, "error": {"code": code, "message": exc.message, "hint": exc.hint}}
    except Exception as exc:  # keep tool bus from crashing the API process
        status = "error"
        error_text = f"{type(exc).__name__}: {exc}"
        return {"ok": False, "error": {"code": "E_INTERNAL", "message": f"工具执行失败：{type(exc).__name__}: {str(exc)[:500]}"}}
    finally:
        ms = int((time.perf_counter() - started) * 1000)
        try:
            from ..models import ToolCall

            call = ToolCall(
                run_id=run_id,
                server=server,
                tool=tool_name,
                args_digest=args_digest,
                args_summary=safe_summary,
                status=status,
                ms=ms,
                error=error_text[:1000],
                result_digest=hashlib.sha256(
                    json.dumps(result if status == "ok" else None, default=str, sort_keys=True).encode()
                ).hexdigest(),
            )
            db.add(call)
            db.commit()
        except Exception:
            db.rollback()
        if run_id and token_claims:
            try:
                from ..events import emit_event

                emit_event(
                    db,
                    run_id,
                    "agent.event",
                    {
                        "kind": "tool_call",
                        "server": server,
                        "tool": tool_name,
                        "status": status,
                        "ms": ms,
                        "error": error_text[:300],
                    },
                )
            except Exception:
                pass
