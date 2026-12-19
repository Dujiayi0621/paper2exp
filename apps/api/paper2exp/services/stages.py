from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal, utcnow
from ..errors import StageError
from ..events import emit_event, stage_log
from ..models import (
    AgentSession,
    Alignment,
    Approval,
    Artifact,
    CodeSymbol,
    Experiment,
    Innovation,
    Metric,
    Paper,
    PaperChunk,
    Project,
    Repo,
    RunnerJob,
    Run,
    Stage,
)
from ..serializers import file_url
from ..storage import storage
from ..workflow_spec import STAGE_NAME
from . import budget, coding_agent, demo_adapter, envs, innovations, paper_parser, queue, rag, repos, reporting
from .artifacts import artifact_json, create_artifact
from .repos import validate_repo_url


MAX_PATCH_LINES = 400


def _log(db: Session, run: Run, stage_key: str, text: str, *, level: str = "info") -> None:
    stage_log(db, run.id, stage_key, text, level=level)


def _emit_artifact_event(db: Session, run_id: str, stage_key: str, artifact: Artifact) -> None:
    emit_event(
        db,
        run_id,
        "artifact.created",
        {
            "artifact_id": artifact.id,
            "kind": artifact.kind,
            "name": artifact.name,
            "size": artifact.size,
            "sha256": artifact.sha256,
            "stage": stage_key,
            "download_url": file_url(artifact.id),
        },
    )


def _artifact_for_run(
    db: Session,
    run: Run,
    stage: Stage,
    *,
    kind: str,
    name: str,
    data: bytes | str | dict[str, Any] | list[Any],
    content_type: str,
    meta: dict[str, Any] | None = None,
    emit: bool = True,
) -> Artifact:
    artifact = create_artifact(
        db,
        run_id=run.id,
        project_id=run.project_id,
        stage_id=stage.id,
        kind=kind,
        name=name,
        data=data,
        content_type=content_type,
        meta=meta or {},
    )
    db.flush()
    if emit:
        _emit_artifact_event(db, run.id, stage.key, artifact)
    return artifact


def _normalize_paper_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return url
    if re.fullmatch(r"\d{4}\.\d{4,5}(v\d+)?", url):
        url = f"https://arxiv.org/abs/{url}"
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return url
    host = (parsed.hostname or "").lower()
    if host.endswith("arxiv.org") and parsed.path.startswith("/abs/"):
        arxiv_id = parsed.path[len("/abs/") :].strip("/")
        return f"https://arxiv.org/pdf/{arxiv_id}.pdf"
    if host.endswith("openreview.net") and parsed.path == "/forum":
        from urllib.parse import parse_qs

        paper_id = parse_qs(parsed.query).get("id", [""])[0]
        if paper_id:
            return f"https://openreview.net/pdf?id={paper_id}"
    return url


def _download_pdf(url: str) -> tuple[bytes, str]:
    if not settings.allow_network:
        raise StageError("当前部署禁止访问外网，无法抓取论文 PDF", "security", retryable=False, hint="手动上传 PDF")
    try:
        validate_repo_url(url)
    except StageError as exc:
        raise StageError("论文 URL 未通过安全检查: " + str(exc), "security", retryable=False) from exc
    headers = {"User-Agent": "Paper2Exp/0.3 (research reproduction platform)"}
    try:
        with httpx.Client(timeout=httpx.Timeout(90.0, connect=20.0), follow_redirects=True) as client:
            with client.stream("GET", url, headers=headers) as response:
                if response.status_code in {429} or response.status_code >= 500:
                    raise StageError(f"论文站点暂时不可用（HTTP {response.status_code}）", "transient", hint="稍后重试")
                if response.status_code >= 400:
                    raise StageError(
                        f"抓取论文失败（HTTP {response.status_code}）",
                        "data",
                        retryable=False,
                        hint="检查链接，或改为手动上传 PDF",
                    )
                content_type = response.headers.get("content-type", "")
                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > 80 * 1024 * 1024:
                        raise StageError("论文 PDF 超过 80 MB 限制", "data", retryable=False, hint="手动上传精简版本")
                    chunks.append(chunk)
                data = b"".join(chunks)
                if not data.startswith(b"%PDF"):
                    raise StageError(
                        f"目标链接返回的不是 PDF（content-type={content_type or 'unknown'}）",
                        "data",
                        retryable=False,
                        hint="使用 arXiv PDF 直链、OpenReview PDF 链接，或手动上传 PDF",
                    )
                return data, str(response.url)
    except httpx.TimeoutException as exc:
        raise StageError("抓取论文超时", "transient", hint="稍后重试") from exc
    except httpx.HTTPError as exc:
        raise StageError(f"抓取论文网络错误: {exc}", "transient") from exc


def _parsed_artifact(db: Session, run_id: str) -> Artifact | None:
    return (
        db.query(Artifact)
        .filter(Artifact.run_id == run_id, Artifact.kind == "parsed_paper")
        .order_by(Artifact.created_at.desc())
        .first()
    )


def _paper_chunks(db: Session, paper_id: str) -> list[PaperChunk]:
    return (
        db.query(PaperChunk)
        .filter(PaperChunk.paper_id == paper_id)
        .order_by(PaperChunk.chunk_index.asc())
        .all()
    )


def _parsed_from_db(db: Session, paper: Paper) -> dict[str, Any]:
    chunks = _paper_chunks(db, paper.id)
    return {
        "title": paper.title,
        "authors": paper.authors or [],
        "year": paper.year,
        "abstract": paper.abstract,
        "code_url": paper.code_url,
        "page_count": paper.page_count,
        "chunks": [
            {
                "kind": c.kind,
                "section": c.section,
                "page": c.page,
                "bbox": c.bbox,
                "text": c.text,
                "latex": c.latex,
                "embedding": c.embedding,
                "token_count": c.token_count,
                "chunk_index": c.chunk_index,
                "meta": c.meta,
            }
            for c in chunks
        ],
        "stats": {
            "text_chunks": sum(1 for c in chunks if c.kind == "text"),
            "formulas": sum(1 for c in chunks if c.kind == "formula"),
            "tables": sum(1 for c in chunks if c.kind == "table"),
            "figures": sum(1 for c in chunks if c.kind == "figure"),
            "sections": len({c.section for c in chunks if c.section}),
            "degraded": not bool({c.section for c in chunks if c.section}),
        },
        "meta": paper.meta or {},
    }


def _write_chunks_from_parsed(db: Session, paper: Paper, parsed: dict[str, Any]) -> int:
    db.query(PaperChunk).filter(PaperChunk.paper_id == paper.id).delete(synchronize_session=False)
    db.flush()
    count = 0
    for idx, chunk in enumerate(parsed.get("chunks") or []):
        db.add(
            PaperChunk(
                paper_id=paper.id,
                kind=chunk.get("kind") or "text",
                section=chunk.get("section") or "Article",
                page=int(chunk.get("page") or 1),
                bbox=chunk.get("bbox") or [],
                text=chunk.get("text") or "",
                latex=chunk.get("latex") or "",
                embedding=chunk.get("embedding") or rag.embed_text(chunk.get("text") or chunk.get("latex") or ""),
                token_count=int(chunk.get("token_count") or rag.estimate_tokens(chunk.get("text") or chunk.get("latex") or "")),
                chunk_index=int(chunk.get("chunk_index") if chunk.get("chunk_index") is not None else idx),
                meta=chunk.get("meta") or {},
            )
        )
        count += 1
    db.flush()
    return count


def _innovations_for_project(db: Session, project_id: str, *, selected_only: bool = True) -> list[Innovation]:
    query = db.query(Innovation).filter(Innovation.project_id == project_id)
    if selected_only:
        query = query.filter(Innovation.selected.is_(True))
    return query.order_by(Innovation.created_at.asc()).all()


def _target_repo(db: Session, project_id: str) -> Repo | None:
    return (
        db.query(Repo)
        .filter(Repo.project_id == project_id, Repo.role == "target")
        .order_by(Repo.created_at.desc())
        .first()
    )


def _official_repo(db: Session, project_id: str) -> Repo | None:
    return (
        db.query(Repo)
        .filter(Repo.project_id == project_id, Repo.role == "official")
        .order_by(Repo.created_at.desc())
        .first()
    )


def _online_runner(db: Session) -> bool:
    from ..models import Device

    cutoff = utcnow().timestamp() - settings.runner_heartbeat_timeout_seconds
    devices = db.query(Device).filter(Device.status == "online", Device.revoked_at.is_(None)).all()
    for device in devices:
        if device.last_seen_at and device.last_seen_at.timestamp() >= cutoff:
            return True
    return False


def _load_python_module(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if not spec or not spec.loader:
        raise StageError(f"无法加载模块 {path}", "code")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _run_pytest(workspace: Path, test_path: str = "tests/test_innovation.py", timeout: int = 120) -> dict[str, Any]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(workspace) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    started = time.time()
    command = [sys.executable, "-m", "pytest", "-q", test_path]
    try:
        result = subprocess.run(command, cwd=str(workspace), capture_output=True, text=True, timeout=timeout, env=env)
        return {
            "command": "python -m pytest -q " + test_path,
            "returncode": result.returncode,
            "passed": result.returncode == 0,
            "duration_ms": int((time.time() - started) * 1000),
            "output": ((result.stdout or "") + ("\n" + result.stderr if result.stderr else ""))[-6000:],
        }
    except subprocess.TimeoutExpired:
        return {
            "command": "python -m pytest -q " + test_path,
            "returncode": -1,
            "passed": False,
            "duration_ms": timeout * 1000,
            "output": f"pytest 超时（{timeout}s）",
        }
    except Exception as exc:
        return {
            "command": "python -m pytest -q " + test_path,
            "returncode": -1,
            "passed": False,
            "duration_ms": 0,
            "output": f"{type(exc).__name__}: {exc}",
        }


def _inject_fault(db: Session, run: Run, project: Project, stage_key: str) -> None:
    spec = (project.fault_injection or {}).get(stage_key)
    if not spec:
        return
    ctx = dict(run.context or {})
    injected = dict(ctx.get("injected_faults") or {})
    if injected.get(stage_key):
        return
    injected[stage_key] = str(spec)
    ctx["injected_faults"] = injected
    run.context = ctx
    db.commit()
    category = str(spec).split(":")[0]
    if category not in {"transient", "tool", "model", "environment", "resource", "code", "data"}:
        category = "transient"
    raise StageError(
        f"注入故障演练：{stage_key} / {spec}",
        category,
        retryable=category != "data",
        hint="这是项目显式配置的故障注入",
        details={"fault_injection": True, "stage": stage_key},
    )


class StageExecutor:
    """Executes one stage attempt. Always runs in a worker thread with its own DB session."""

    def execute(self, run_id: str, stage_key: str, attempt: int, stage_id: str | None = None) -> dict[str, Any]:
        db = SessionLocal()
        try:
            run = db.get(Run, run_id)
            if not run:
                raise StageError("Run 不存在", "internal", retryable=False)
            project = db.get(Project, run.project_id)
            if not project:
                raise StageError("项目不存在", "internal", retryable=False)
            stage = db.get(Stage, stage_id) if stage_id else None
            if not stage:
                raise StageError("Stage 记录不存在", "internal", retryable=False)
            stage.status = "running"
            stage.started_at = utcnow()
            db.commit()
            _inject_fault(db, run, project, stage_key)
            handler = getattr(self, f"_stage_{stage_key.lower()}")
            result = handler(db, run, project, stage, attempt)
            db.commit()
            return result
        finally:
            db.close()

    # ------------------------------------------------------------------ S0
    def _stage_s0(self, db: Session, run: Run, project: Project, stage: Stage, attempt: int) -> dict[str, Any]:
        _log(db, run, "S0", "开始论文摄入：准备 PDF 并抽取基础元数据。")
        paper = db.query(Paper).filter(Paper.project_id == project.id).first()
        if paper is not None and paper.pdf_uri and _paper_chunks(db, paper.id):
            _log(db, run, "S0", f"复用已解析论文《{paper.title}》，{paper.page_count} 页，无需重复抓取。")
            try:
                pdf_bytes = storage.read_bytes(paper.pdf_uri)
            except Exception:
                pdf_bytes = b""
            pdf_art = _artifact_for_run(
                db,
                run,
                stage,
                kind="pdf",
                name="paper.pdf",
                data=pdf_bytes,
                content_type="application/pdf",
            )
            return {
                "paper_id": paper.id,
                "title": paper.title,
                "page_count": paper.page_count,
                "reused": True,
                "pdf_artifact_id": pdf_art.id,
            }
        parsed: dict[str, Any] | None = None
        if paper is None:
            url = (project.paper_url or "").strip()
            if not url:
                raise StageError(
                    "项目缺少论文 URL，也没有已上传的 PDF",
                    "data",
                    retryable=False,
                    hint="在项目详情页上传 PDF，或编辑项目填写论文链接",
                )
            if url.startswith("builtin://") or project.scenario == "demo":
                fixture = settings.fixture_path / "demo_paper.pdf"
                if not fixture.exists():
                    raise StageError(
                        "缺少内置演示论文 fixtures/demo_paper.pdf，请先运行 scripts/generate_demo_fixtures.py",
                        "data",
                        retryable=False,
                    )
                pdf_bytes = fixture.read_bytes()
                normalized_url = url or "builtin://demo-paper"
                source = "demo-fixture"
            else:
                normalized_url = _normalize_paper_url(url)
                pdf_bytes, normalized_url = _download_pdf(normalized_url)
                source = "url"
            sha, _, key = storage.put_bytes(pdf_bytes, suffix=".pdf")
            parsed = paper_parser.parse_pdf_bytes(pdf_bytes, url=normalized_url, filename=Path(urlparse(normalized_url).path).name or "paper.pdf")
            paper = Paper(
                project_id=project.id,
                url=normalized_url,
                sha256=sha,
                pdf_uri=key,
                title=parsed["title"],
                authors=parsed["authors"],
                year=parsed.get("year"),
                page_count=parsed["page_count"],
                abstract=parsed.get("abstract") or "",
                code_url=parsed.get("code_url") or "",
                status="ingested",
                meta={"source": source, "parse_stats": parsed.get("stats") or {}},
                ingested_at=utcnow(),
            )
            db.add(paper)
            db.flush()
            project.paper_id = paper.id
            db.flush()
        elif paper.pdf_uri:
            if paper.page_count and paper.page_count < 3:
                raise StageError("论文少于 3 页，不符合产品输入的页数约束", "data", retryable=False, hint="请上传完整论文 PDF")
            try:
                pdf_bytes = storage.read_bytes(paper.pdf_uri)
            except Exception as exc:
                raise StageError("已上传的 PDF 对象丢失，请重新上传", "data", retryable=False) from exc
            parsed = paper_parser.parse_pdf_bytes(pdf_bytes, url=paper.url, filename="paper.pdf")
            paper.title = parsed["title"] or paper.title
            paper.authors = parsed["authors"] or paper.authors
            paper.year = parsed.get("year") or paper.year
            paper.page_count = parsed["page_count"]
            paper.abstract = parsed.get("abstract") or paper.abstract
            paper.code_url = parsed.get("code_url") or paper.code_url
            paper.status = "ingested"
            paper.meta = {**(paper.meta or {}), "parse_stats": parsed.get("stats") or {}}
            paper.ingested_at = utcnow()
            db.flush()
        else:
            raise StageError("论文记录缺少 PDF，请重新上传", "data", retryable=False)
        if parsed and parsed.get("page_count", 0) < 3:
            raise StageError(
                f"论文仅 {parsed.get('page_count', 0)} 页，少于 3 页的输入约束",
                "data",
                retryable=False,
                hint="请上传完整论文 PDF",
            )
        pdf_art = _artifact_for_run(
            db,
            run,
            stage,
            kind="pdf",
            name="paper.pdf",
            data=pdf_bytes,
            content_type="application/pdf",
        )
        parsed_art = None
        if parsed:
            parsed_art = _artifact_for_run(
                db,
                run,
                stage,
                kind="parsed_paper",
                name="parsed_paper.json",
                data=parsed,
                content_type="application/json",
            )
            _log(
                db,
                run,
                "S0",
                f"摄入完成：《{paper.title}》，{paper.page_count} 页，{len(parsed['chunks'])} 个结构块。",
            )
            try:
                artifact_json(parsed_art)
            except Exception:
                pass
        result = {
            "paper_id": paper.id,
            "title": paper.title,
            "page_count": paper.page_count,
            "code_url": paper.code_url,
            "reused": False,
            "pdf_artifact_id": pdf_art.id,
            "parsed_artifact_id": parsed_art.id if parsed_art else None,
        }
        return result

    # ------------------------------------------------------------------ S1
    def _stage_s1(self, db: Session, run: Run, project: Project, stage: Stage, attempt: int) -> dict[str, Any]:
        paper = db.query(Paper).filter(Paper.project_id == project.id).first()
        if not paper:
            raise StageError("S0 尚未产出论文记录", "data", retryable=False)
        _log(db, run, "S1", "开始结构化解析：章节 / 公式 / 表格 / 图注与检索块。")
        parsed_art = _parsed_artifact(db, run.id)
        parsed: dict[str, Any] | None = None
        if parsed_art:
            try:
                parsed = artifact_json(parsed_art)
            except Exception as exc:
                raise StageError("解析产物损坏，无法读取", "data", retryable=False) from exc
        if parsed:
            chunk_count = _write_chunks_from_parsed(db, paper, parsed)
            stats = parsed.get("stats") or {}
            sections = parsed.get("sections") or []
            headings = parsed.get("headings") or []
        else:
            existing = _paper_chunks(db, paper.id)
            if not existing:
                if not paper.pdf_uri:
                    raise StageError("论文没有 PDF，无法解析", "data", retryable=False)
                raw = storage.read_bytes(paper.pdf_uri)
                parsed = paper_parser.parse_pdf_bytes(raw, url=paper.url, filename="paper.pdf")
                chunk_count = _write_chunks_from_parsed(db, paper, parsed)
                stats = parsed.get("stats") or {}
                sections = parsed.get("sections") or []
                headings = parsed.get("headings") or []
            else:
                chunk_count = len(existing)
                stats = _parsed_from_db(db, paper).get("stats") or {}
                sections = sorted({c.section for c in existing if c.section})
                headings = []
        paper.status = "parsed"
        if not paper.ingested_at:
            paper.ingested_at = utcnow()
        search_probe = rag.hybrid_search(db, paper.id, "learning rate structure prior", limit=3)
        structure = {
            "paper_id": paper.id,
            "title": paper.title,
            "sections": sections,
            "headings": headings[:80],
            "stats": stats,
            "chunk_count": chunk_count,
            "retrieval_probe": [
                {"page": r["page"], "section": r["section"], "score": r["score"], "kind": r["kind"]}
                for r in search_probe
            ],
        }
        struct_art = _artifact_for_run(
            db,
            run,
            stage,
            kind="paper_structure",
            name="paper_structure.json",
            data=structure,
            content_type="application/json",
        )
        _log(
            db,
            run,
            "S1",
            f"解析完成：{chunk_count} 块；公式 {stats.get('formulas', 0)}，表格 {stats.get('tables', 0)}，"
            f"章节 {stats.get('sections', len(sections))}。",
        )
        if stats.get("degraded"):
            _log(db, run, "S1", "未识别到规范章节标题，已降级为纯文本切块并标注。", level="warn")
        return {
            "paper_id": paper.id,
            "chunks": chunk_count,
            "stats": stats,
            "structure_artifact_id": struct_art.id,
            "sections": sections[:30],
        }

    # ------------------------------------------------------------------ S2
    def _stage_s2(self, db: Session, run: Run, project: Project, stage: Stage, attempt: int) -> dict[str, Any]:
        paper = db.query(Paper).filter(Paper.project_id == project.id).first()
        if not paper:
            raise StageError("论文记录缺失", "data", retryable=False)
        chunks = _paper_chunks(db, paper.id)
        if not chunks:
            raise StageError("没有可检索的论文分块，请检查 S1", "data", retryable=False)
        _log(db, run, "S2", f"基于 {len(chunks)} 个论文块抽取创新点卡片并分级。")
        parsed = _parsed_from_db(db, paper)
        extracted = innovations.extract_innovations(parsed, scenario=project.scenario)
        existing = db.query(Innovation).filter(Innovation.project_id == project.id).all()
        if existing:
            ids = [i.id for i in existing]
            db.query(Alignment).filter(Alignment.innovation_id.in_(ids)).delete(synchronize_session=False)
            db.query(Innovation).filter(Innovation.id.in_(ids)).delete(synchronize_session=False)
            db.flush()
        cards: list[dict[str, Any]] = extracted.get("innovations") or []
        if not cards:
            raise StageError("未能抽取到任何创新点，请检查 PDF 文本层或人工补录", "data", retryable=False)
        created: list[Innovation] = []
        for card in cards:
            row = Innovation(
                paper_id=paper.id,
                project_id=project.id,
                title=card["title"],
                claim=card["claim"],
                equation=card.get("equation") or "",
                module_hint=card.get("module_hint") or "",
                hyper=card.get("hyper") or {},
                evidence=card.get("evidence") or {},
                level=card.get("level") or extracted.get("level") or "B",
                confidence=float(card.get("confidence") or 0.6),
                selected=True,
            )
            db.add(row)
            created.append(row)
        db.flush()
        run.grade = extracted.get("level") or "B"
        tokens = int(extracted.get("tokens") or 0)
        if tokens:
            budget.record_tokens(
                db,
                run,
                tokens=tokens,
                note=f"S2 创新点抽取（{extracted.get('model', 'llm')}）",
                stage_id=stage.id,
                commit=False,
            )
        artifact = _artifact_for_run(
            db,
            run,
            stage,
            kind="innovations",
            name="innovations.json",
            data={
                "level": extracted.get("level"),
                "rationale": extracted.get("rationale"),
                "source": extracted.get("source"),
                "innovations": [Innovation.model_validate(row) if False else {
                    "id": row.id,
                    "title": row.title,
                    "claim": row.claim,
                    "equation": row.equation,
                    "module_hint": row.module_hint,
                    "hyper": row.hyper,
                    "evidence": row.evidence,
                    "level": row.level,
                    "confidence": row.confidence,
                } for row in created],
            },
            content_type="application/json",
        )
        _log(
            db,
            run,
            "S2",
            f"抽取到 {len(created)} 个创新点，可复现性等级 {extracted.get('level')}；"
            f"来源 {extracted.get('source')}。",
        )
        if extracted.get("level") == "C":
            _log(db, run, "S2", "C 级论文将在 G1 确认后仅生成方案报告，不安排算力实验。", level="warn")
        return {
            "innovation_ids": [row.id for row in created],
            "count": len(created),
            "level": extracted.get("level"),
            "rationale": extracted.get("rationale"),
            "source": extracted.get("source"),
            "tokens": tokens,
            "artifact_id": artifact.id,
        }

    # ------------------------------------------------------------------ S3
    def _stage_s3(self, db: Session, run: Run, project: Project, stage: Stage, attempt: int) -> dict[str, Any]:
        paper = db.query(Paper).filter(Paper.project_id == project.id).first()
        if not paper:
            raise StageError("论文记录缺失", "data", retryable=False)
        _log(db, run, "S3", "仓库发现：准备目标代码库并检索论文官方代码链接。")
        target, _ = repos.prepare_target(db, run, project, paper.id)
        _log(
            db,
            run,
            "S3",
            f"目标仓库就绪：{target.name} @ {target.commit_sha[:12]}（{target.source}，许可证 {target.license}）。",
        )
        official = repos.discover_official(db, run, project, paper, target)
        index_stats = repos.index_repo(db, target)
        _log(
            db,
            run,
            "S3",
            f"AST 索引完成：{index_stats['symbols']} 个符号，扫描 {index_stats['files_scanned']} 个文件。",
        )
        if official and official.id != target.id and official.local_path != target.local_path and not official.indexed:
            repos.index_repo(db, official)
        elif official and official.id == target.id:
            # The user-supplied target repository is itself the paper's official code.
            official = target
        innovations_rows = _innovations_for_project(db, project.id)
        alignments = repos.align_innovations(db, project, target, innovations_rows)
        official_found = bool(official and official.verified)
        if not official_found and project.scenario != "demo" and run.grade == "A":
            for row in innovations_rows:
                row.level = "B"
            run.grade = "B"
            _log(
                db,
                run,
                "S3",
                "未找到可验证的官方仓库，按方案降级为 B 级：继续基于目标代码库做结构复现，报告将注明。",
                level="warn",
            )
        code_map = repos.code_map_text(db, target)
        artifact_code_map = _artifact_for_run(
            db, run, stage, kind="code_map", name="code_map.txt", data=code_map, content_type="text/plain"
        )
        manifest = {
            "target": {
                "id": target.id,
                "name": target.name,
                "url": target.url,
                "commit": target.commit_sha,
                "license": target.license,
                "verified": target.verified,
                "match_score": target.match_score,
                "languages": target.languages,
            },
            "official": (
                {
                    "id": official.id,
                    "name": official.name,
                    "url": official.url,
                    "commit": official.commit_sha,
                    "license": official.license,
                    "verified": official.verified,
                    "match_score": official.match_score,
                }
                if official
                else None
            ),
            "official_found": official_found,
            "index": index_stats,
            "alignments": len(alignments),
            "grade": run.grade,
        }
        artifact_manifest = _artifact_for_run(
            db, run, stage, kind="repo_manifest", name="repo_manifest.json", data=manifest, content_type="application/json"
        )
        artifact_alignments = _artifact_for_run(
            db,
            run,
            stage,
            kind="alignments",
            name="alignments.json",
            data=[
                {
                    "innovation_id": a.innovation_id,
                    "symbol_id": a.symbol_id,
                    "confidence": a.confidence,
                    "source": a.source,
                    "note": a.note,
                }
                for a in alignments
            ],
            content_type="application/json",
        )
        ctx = dict(run.context or {})
        ctx.update(
            {
                "target_repo_id": target.id,
                "official_repo_id": official.id if official else None,
                "official_found": official_found,
                "target_workspace": target.local_path,
            }
        )
        run.context = ctx
        _log(
            db,
            run,
            "S3",
            f"仓库发现完成：官方仓库{'已命中' if official_found else '未命中'}；建立 {len(alignments)} 条三对齐候选。",
        )
        return {
            "target_repo_id": target.id,
            "official_repo_id": official.id if official else None,
            "official_found": official_found,
            "commit": target.commit_sha,
            "license": target.license,
            "symbols": index_stats["symbols"],
            "alignments": len(alignments),
            "code_map_artifact_id": artifact_code_map.id,
            "manifest_artifact_id": artifact_manifest.id,
            "alignment_artifact_id": artifact_alignments.id,
        }

    # ------------------------------------------------------------------ S4
    def _stage_s4(self, db: Session, run: Run, project: Project, stage: Stage, attempt: int) -> dict[str, Any]:
        repo = _target_repo(db, project.id)
        if not repo:
            raise StageError("S3 尚未准备目标仓库", "data", retryable=False)
        _log(db, run, "S4", "环境重建：解析依赖、生成 Dockerfile 与环境指纹，并执行冒烟测试。")
        smoke_result: dict[str, Any] | None = None
        if run.execution_mode == "runner":
            if not _online_runner(db):
                raise StageError(
                    "执行模式为 Runner，但当前没有在线设备",
                    "resource",
                    retryable=False,
                    hint="前往「设备」页面生成配对码，并启动 Local Runner 后重试；或改用内置模式",
                )
            if project.scenario != "demo":
                raise StageError(
                    "Runner 沙箱当前仅支持演示场景的冒烟任务；自定义仓库请使用内置模式或在 Runner 中配置环境",
                    "environment",
                    retryable=False,
                    hint="切换 execution_mode=builtin，或等待 Runner 执行器扩展",
                )
            job = queue.enqueue_job(
                db,
                run_id=run.id,
                project_id=project.id,
                kind="smoke_test",
                payload={"scenario": "demo", "repo_name": repo.name},
                priority=1,
                stage_id=stage.id,
            )
            db.commit()
            _log(db, run, "S4", f"已向 Runner 提交冒烟任务 {job.id}，等待执行结果。")
            waited = queue.wait_for_job(job.id)
            if waited["status"] != "succeeded":
                raise StageError(
                    f"Runner 冒烟测试失败: {waited.get('error') or waited['status']}",
                    "environment",
                    hint="检查 Runner 日志与依赖环境",
                )
            smoke_result = waited["result"].get("smoke") or {
                "ok": True,
                "log": waited["result"].get("log") or "runner smoke test succeeded",
            }
        else:
            smoke_result = envs.run_smoke(Path(repo.local_path))
        if not smoke_result.get("ok"):
            log_art = _artifact_for_run(
                db,
                run,
                stage,
                kind="smoke_log",
                name="smoke_failed.log",
                data=smoke_result.get("log", ""),
                content_type="text/plain",
            )
            raise StageError(
                "导入冒烟测试失败：" + (smoke_result.get("log") or "")[-600:],
                "environment",
                hint="安装仓库依赖（或修正入口模块）后重试；演示场景应可在内置环境中通过",
            )
        env = envs.build_environment(db, run, repo, smoke_result=smoke_result, scenario=project.scenario)
        dockerfile_art = _artifact_for_run(
            db,
            run,
            stage,
            kind="dockerfile",
            name="Dockerfile.generated",
            data=env.dockerfile,
            content_type="text/x-dockerfile",
        )
        env_art = _artifact_for_run(
            db,
            run,
            stage,
            kind="environment",
            name="environment.json",
            data={
                "environment_id": env.id,
                "image_digest": env.image_digest,
                "python": env.python_version,
                "torch": env.torch_version,
                "cuda": env.cuda_version,
                "os": env.os_info,
                "fingerprint": env.fingerprint,
                "dockerfile": env.dockerfile,
                "smoke_ok": env.smoke_ok,
            },
            content_type="application/json",
        )
        smoke_art = _artifact_for_run(
            db,
            run,
            stage,
            kind="smoke_log",
            name="smoke.log",
            data=smoke_result.get("log", ""),
            content_type="text/plain",
        )
        ctx = dict(run.context or {})
        ctx.update({"environment_id": env.id, "smoke_ok": env.smoke_ok})
        run.context = ctx
        _log(
            db,
            run,
            "S4",
            f"环境重建完成：镜像摘要 {env.image_digest[:23]}…，导入冒烟测试通过。",
        )
        return {
            "environment_id": env.id,
            "image_digest": env.image_digest,
            "python": env.python_version,
            "smoke_ok": True,
            "dockerfile_artifact_id": dockerfile_art.id,
            "environment_artifact_id": env_art.id,
            "smoke_artifact_id": smoke_art.id,
            "executor": "runner" if run.execution_mode == "runner" else "builtin",
        }

    # ------------------------------------------------------------------ S5
    def _stage_s5(self, db: Session, run: Run, project: Project, stage: Stage, attempt: int) -> dict[str, Any]:
        _log(db, run, "S5", "基线复现：运行基线并与论文表格值比较偏差。")
        if project.scenario != "demo":
            payload = {
                "status": "not_configured",
                "message": (
                    "当前部署未为自定义仓库配置可执行的基线命令；为避免伪造指标，S5 记录为未运行。"
                    "可在项目配置 baseline_command/benchmark 适配器后重跑。"
                ),
                "generated_at": utcnow().isoformat(),
            }
            artifact = _artifact_for_run(
                db, run, stage, kind="baseline", name="baseline.json", data=payload, content_type="application/json"
            )
            if run.grade == "A":
                run.grade = "B"
            _log(db, run, "S5", "未配置基线命令，标记为未运行并将报告口径降为 B 级。", level="warn")
            return {"status": "not_configured", "artifact_id": artifact.id, "baseline_deviation": None}
        baseline = demo_adapter.run_baseline("full", "screen", demo_adapter.seeds())
        claims = demo_adapter.paper_table_claims()
        claim_full = next((r for r in claims.get("rows", []) if r.get("variant") == "full"), None)
        deviations: dict[str, Any] = {}
        if claim_full:
            for metric in demo_adapter.metrics():
                our = baseline["metrics"].get(metric, {}).get("mean")
                theirs = claim_full.get(metric)
                if our is not None and theirs is not None:
                    deviations[metric] = {
                        "ours": round(float(our), 4),
                        "paper": round(float(theirs), 4),
                        "abs_delta": round(float(our) - float(theirs), 4),
                    }
        psnr_delta = abs((deviations.get("psnr") or {}).get("abs_delta", 0.0))
        threshold = 0.3
        reproduced = psnr_delta <= threshold
        status = "reproduced" if reproduced else "deviation_exceeds_threshold"
        gpu_hours = sum(
            float(r.get("gpu_hours") or 0.0) for r in (baseline.get("runs") or [])
        )
        usd = gpu_hours * settings.gpu_cost_per_hour
        if gpu_hours > 0:
            budget.record_usage(
                db,
                run,
                kind="gpu",
                qty=gpu_hours,
                usd=usd,
                unit="GPU·h",
                note="S5 基线复现（Screen × 3 seeds）",
                stage_id=stage.id,
                commit=False,
            )
        payload = {
            "status": status,
            "variant": "full",
            "dataset": "screen",
            "seeds": demo_adapter.seeds(),
            "baseline": baseline["metrics"],
            "paper_claims": claims,
            "deviations": deviations,
            "psnr_threshold_db": threshold,
            "psnr_abs_delta": round(psnr_delta, 4),
            "gpu_hours": round(gpu_hours, 4),
            "cost_usd": round(usd, 4),
            "generated_at": utcnow().isoformat(),
            "note": "内置 Demo 由同一确定性合成基准给出基线与论文声称值，用于验证偏差报告链路。",
        }
        artifact = _artifact_for_run(
            db, run, stage, kind="baseline", name="baseline.json", data=payload, content_type="application/json"
        )
        _log(
            db,
            run,
            "S5",
            f"基线完成：PSNR 偏差 {psnr_delta:.4f} dB（阈值 {threshold} dB），状态 {status}。",
        )
        if not reproduced:
            if run.grade == "A":
                run.grade = "B"
            _log(db, run, "S5", "基线偏差超过阈值，标记为不可完整复现并降级 B。", level="warn")
        return {
            "status": status,
            "psnr_abs_delta": round(psnr_delta, 4),
            "artifact_id": artifact.id,
            "baseline_deviation": deviations,
            "gpu_hours": round(gpu_hours, 4),
        }

    # ------------------------------------------------------------------ S6
    def _prepare_agent_contract(
        self, db: Session, run: Run, project: Project, repo: Repo, stage: Stage
    ) -> tuple[str, AgentSession, str]:
        innovation = _innovations_for_project(db, project.id)
        primary = innovation[0] if innovation else None
        acceptance = ["pytest -q tests/test_innovation.py", "python -c \"import models\""]
        content = coding_agent.agents_md_for(project, repo, primary, task="T6-2 移植论文创新点", acceptance=acceptance)
        coding_agent.prepare_agents_files(Path(repo.local_path), content, task="T6-2 移植论文创新点")
        session = AgentSession(
            run_id=run.id,
            stage_id=stage.id,
            driver="demo" if project.scenario == "demo" else settings.coding_agent,
            model="paper2exp-demo-agent" if project.scenario == "demo" else settings.codex_model,
            status="running",
            started_at=utcnow(),
        )
        db.add(session)
        db.flush()
        return content, session, "T6-2 移植论文创新点"

    def _stage_s6(self, db: Session, run: Run, project: Project, stage: Stage, attempt: int) -> dict[str, Any]:
        budget.ensure_budget_for_new_work(run)
        repo = _target_repo(db, project.id)
        if not repo or not Path(repo.local_path).is_dir():
            raise StageError("目标仓库工作区缺失，请重新运行 S3", "data", retryable=False)
        workspace = Path(repo.local_path)
        _log(db, run, "S6", "创新点移植：启动编码智能体会话，完成后执行范围、规模与三类断言校验。")
        content, session, task = self._prepare_agent_contract(db, run, project, repo, stage)
        innovation_rows = _innovations_for_project(db, project.id)
        primary = innovation_rows[0] if innovation_rows else None
        if project.scenario == "demo":
            fixture_patch = settings.fixture_path / "demo_patch"
            if not fixture_patch.is_dir():
                raise StageError("缺少内置补丁 fixtures/demo_patch", "data", retryable=False)
            patch_files = [
                str(p.relative_to(fixture_patch)).replace("\\", "/")
                for p in fixture_patch.rglob("*")
                if p.is_file()
            ]
            coding_agent.validate_change_scope(patch_files, project.target_dirs or ["models"])
            shutil.copytree(fixture_patch, workspace, dirs_exist_ok=True)
            _log(db, run, "S6", f"演示编码智能体写入 {len(patch_files)} 个文件：{', '.join(patch_files)}。")
            pytest_result = _run_pytest(workspace)
            evidence: dict[str, Any] = {}
            module = None
            try:
                module = _load_python_module(workspace / "models" / "innovation.py", f"paper2exp_ported_{run.id[-6:]}_{attempt}")
                evidence = demo_adapter.evaluate_ported_module(module)
            except Exception as exc:
                evidence = {
                    "passed": False,
                    "assertions": {"import": {"passed": False, "error": f"{type(exc).__name__}: {exc}"}},
                    "shape": {},
                    "hyper": {},
                    "numeric": {},
                }
            evidence["pytest"] = pytest_result
            evidence["passed"] = bool(evidence.get("passed") and pytest_result["passed"])
            evidence["summary"] = {
                "shape": bool((evidence.get("shape") or {}).get("passed")),
                "hyper": bool((evidence.get("hyper") or {}).get("passed")),
                "numeric": bool((evidence.get("numeric") or {}).get("passed")),
                "pytest": bool(pytest_result.get("passed")),
            }
            evidence_art = _artifact_for_run(
                db,
                run,
                stage,
                kind="test_evidence",
                name="test_evidence.json",
                data=evidence,
                content_type="application/json",
            )
            for sub in ("shape", "hyper", "numeric"):
                # Per-assertion evidence artifacts make report links clickable.
                sub_evidence = {
                    "assertion": f"assert_{sub}",
                    **({"result": evidence.get(sub) or {}}),
                    "passed": bool((evidence.get(sub) or {}).get("passed")),
                    "input_tensor_hash": evidence.get("input_tensor_hash"),
                    "seed": evidence.get("seed"),
                }
                _artifact_for_run(
                    db,
                    run,
                    stage,
                    kind="assertion_evidence",
                    name=f"assert_{sub}.json",
                    data=sub_evidence,
                    content_type="application/json",
                    emit=False,
                )
            _log(
                db,
                run,
                "S6",
                "三类断言结果：" + ", ".join(f"{k}={'通过' if v else '失败'}" for k, v in evidence["summary"].items()),
            )
            transcript_text = json.dumps(
                {
                    "driver": "demo",
                    "task": task,
                    "actions": [
                        {"type": "read_contract", "path": ".paper2exp/AGENTS.md"},
                        {"type": "apply_patch", "files": patch_files},
                        {"type": "run_tests", "command": pytest_result["command"], "returncode": pytest_result["returncode"]},
                        {"type": "test_evidence", "summary": evidence["summary"]},
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
            if not evidence["passed"]:
                transcript_art = _artifact_for_run(
                    db,
                    run,
                    stage,
                    kind="agent_transcript",
                    name="agent_transcript.json",
                    data=transcript_text,
                    content_type="application/json",
                    emit=False,
                )
                session.transcript_uri = transcript_art.uri
                session.status = "failed"
                session.ended_at = utcnow()
                db.commit()
                raise StageError(
                    "S6 三类断言未全部通过：" + json.dumps(evidence["summary"], ensure_ascii=False),
                    "code",
                    hint="查看 test_evidence.json 与 pytest 输出；修复实现后重试",
                )
        else:
            agent_result = coding_agent.run_codex_stage(
                db,
                run=run,
                stage=stage,
                project=project,
                repo=repo,
                innovation=primary,
                task=task,
            )
            session = db.get(AgentSession, agent_result["session_id"]) or session
            pytest_result = _run_pytest(workspace)
            evidence = {
                "passed": bool(pytest_result.get("passed")),
                "summary": {"pytest": bool(pytest_result.get("passed"))},
                "pytest": pytest_result,
                "note": "Codex 路径的真实三类断言需由 mcp-test 工具在沙箱中产出证据；这里记录测试执行结果。",
                "assertions": {"pytest": pytest_result},
            }
            evidence_art = _artifact_for_run(
                db,
                run,
                stage,
                kind="test_evidence",
                name="test_evidence.json",
                data=evidence,
                content_type="application/json",
            )
            if not pytest_result.get("passed"):
                raise StageError(
                    "移植后的验收测试失败，需重新生成补丁",
                    "code",
                    hint="查看 pytest 输出并修正实现",
                )
        # Build the machine-verifiable CHANGESET after re-checking the whitelist.
        changed = repos.changed_files(workspace)
        coding_agent.validate_change_scope(changed, project.target_dirs or ["models"])
        if not changed:
            raise StageError("智能体没有产生任何可见改动", "code", hint="检查任务契约与输出 CHANGESET.json")
        diff_text = repos.git_diff(workspace)
        diff_lines = sum(
            1 for line in diff_text.splitlines() if (line.startswith("+") or line.startswith("-")) and not line.startswith(("+++", "---"))
        )
        if diff_lines > MAX_PATCH_LINES:
            raise StageError(
                f"单次改动 {diff_lines} 行，超过 {MAX_PATCH_LINES} 行的规模上限",
                "code",
                hint="把任务拆分为更小的补丁后重试",
            )
        if project.scenario != "demo":
            agent_result = locals().get("agent_result") or {}
        changeset = {
            "task": task,
            "files": sorted(changed),
            "why": (
                f"将论文创新点「{primary.title if primary else '创新点'}」以插件方式移植进目标仓库；"
                "新增 SPDRL/RCCA/AGP 数值实现与验收测试。"
                if project.scenario == "demo"
                else "由编码智能体按 AGENTS.md 契约完成移植。"
            ),
            "tests": [
                {
                    "command": pytest_result["command"],
                    "status": "passed" if pytest_result.get("passed") else "failed",
                    "returncode": pytest_result.get("returncode"),
                    "duration_ms": pytest_result.get("duration_ms"),
                }
            ],
            "risks": (
                "内置演示使用合成基准与合成数据，用于验证工程闭环，不代表真实论文指标的独立复现。"
                if project.scenario == "demo"
                else "模型生成补丁需人工在 G2 逐 hunk 审阅；三类断言与数值对齐证据以 test_evidence 为准。"
            ),
            "diff_lines": diff_lines,
            "generated_at": utcnow().isoformat(),
        }
        ws_changeset = workspace / ".paper2exp" / "CHANGESET.json"
        ws_changeset.parent.mkdir(parents=True, exist_ok=True)
        ws_changeset.write_text(json.dumps(changeset, ensure_ascii=False, indent=2), encoding="utf-8")
        patch_art = _artifact_for_run(
            db,
            run,
            stage,
            kind="patch",
            name="changes.patch",
            data=diff_text,
            content_type="text/x-diff",
            meta={"files": changed, "additions": sum(1 for l in diff_text.splitlines() if l.startswith("+") and not l.startswith("+++")), "deletions": sum(1 for l in diff_text.splitlines() if l.startswith("-") and not l.startswith("---"))},
        )
        changeset_art = _artifact_for_run(
            db,
            run,
            stage,
            kind="changeset",
            name="CHANGESET.json",
            data=changeset,
            content_type="application/json",
        )
        transcript_text = locals().get("transcript_text") or agent_result.get("transcript") or json.dumps(
            {"driver": "codex", "actions": "see session transcript"}, ensure_ascii=False
        )
        transcript_art = _artifact_for_run(
            db,
            run,
            stage,
            kind="agent_transcript",
            name="agent_transcript.txt",
            data=transcript_text,
            content_type="text/plain",
            emit=False,
        )
        session.transcript_uri = transcript_art.uri
        session.status = "succeeded"
        session.ended_at = utcnow()
        # Reindex the patched repo so alignment evidence includes the ported symbols.
        try:
            repos.index_repo(db, repo)
            repos.align_innovations(db, project, repo, innovation_rows)
        except Exception:
            pass
        ctx = dict(run.context or {})
        ctx["s6"] = {
            "patch_artifact_id": patch_art.id,
            "test_evidence_artifact_id": evidence_art.id,
            "changeset_artifact_id": changeset_art.id,
            "files": changed,
        }
        run.context = ctx
        emit_event(
            db,
            run.id,
            "agent.event",
            {
                "kind": "file_change",
                "files": changed,
                "additions": changeset["diff_lines"],
                "session_id": session.id,
                "session_status": "succeeded",
                "driver": session.driver,
            },
        )
        _log(
            db,
            run,
            "S6",
            f"移植完成：{len(changed)} 个文件、{diff_lines} 行改动；pytest {'通过' if pytest_result.get('passed') else '失败'}。等待 G2 审阅。",
        )
        return {
            "patch_artifact_id": patch_art.id,
            "test_evidence_artifact_id": evidence_art.id,
            "changeset_artifact_id": changeset_art.id,
            "session_id": session.id,
            "files": changed,
            "additions": sum(1 for l in diff_text.splitlines() if l.startswith("+") and not l.startswith("+++")),
            "deletions": sum(1 for l in diff_text.splitlines() if l.startswith("-") and not l.startswith("---")),
            "diff_lines": diff_lines,
            "tests": changeset["tests"],
        }

    # ------------------------------------------------------------------ S7
    def _stage_s7(self, db: Session, run: Run, project: Project, stage: Stage, attempt: int) -> dict[str, Any]:
        _log(db, run, "S7", "消融矩阵：展开变体 × 数据集 × 种子，并按预算优先级裁剪。")
        config = project.experiment_config or {}
        if project.scenario == "demo":
            variants = config.get("variants") or demo_adapter.variants()
            datasets = config.get("datasets") or demo_adapter.datasets()
            seeds = config.get("seeds") or demo_adapter.seeds()
            metrics = config.get("metrics") or demo_adapter.metrics()
            primary_metric = config.get("primary_metric") or "psnr"
            higher_is_better = config.get("higher_is_better", primary_metric != "lpips")
            by_id = {v["id"]: v for v in demo_adapter.variants()}
            for v in variants:
                if v.get("id") not in by_id:
                    raise StageError(f"未知演示变体：{v.get('id')}", "data", retryable=False)
        else:
            variants = config.get("variants") or [
                {"id": "full", "desc": "完整方法（移植后）", "overrides": {}, "priority": 0},
                {"id": "baseline", "desc": "基线/未移植", "overrides": {}, "priority": 1},
            ]
            datasets = config.get("datasets") or ["default"]
            seeds = config.get("seeds") or [0]
            metrics = config.get("metrics") or ["metric"]
            primary_metric = config.get("primary_metric") or metrics[0]
            higher_is_better = config.get("higher_is_better", True)
        if not variants or not datasets or not seeds or not metrics:
            raise StageError("实验配置不完整（variants/datasets/seeds/metrics 不能为空）", "data", retryable=False)
        clean_variants = []
        seen_ids: set[str] = set()
        for idx, v in enumerate(variants):
            if not isinstance(v, dict) or not v.get("id"):
                raise StageError("变体必须包含 id", "data", retryable=False)
            vid = str(v["id"])[:120]
            if vid in seen_ids:
                raise StageError(f"变体 id 重复：{vid}", "data", retryable=False)
            seen_ids.add(vid)
            clean_variants.append(
                {
                    "id": vid,
                    "desc": str(v.get("desc") or ""),
                    "overrides": v.get("overrides") or {},
                    "priority": int(v.get("priority", idx)),
                }
            )
        datasets = [str(d) for d in datasets]
        seeds = [int(s) for s in seeds]
        metrics = [str(m) for m in metrics]
        primary_metric = str(primary_metric)
        if primary_metric not in metrics:
            metrics.append(primary_metric)
        base_variant = "full" if "full" in seen_ids else clean_variants[0]["id"]
        est_hours = float(config.get("gpu_hours_per_experiment", 0.05 if project.scenario == "demo" else 0.1))
        est_cost = est_hours * settings.gpu_cost_per_hour
        total = len(clean_variants) * len(datasets) * len(seeds)
        remaining_gpu = run.budget_gpu_hours - run.spent_gpu_hours
        remaining_usd = run.budget_usd - run.spent_usd
        limits = [total]
        if run.budget_gpu_hours > 0:
            limits.append(max(0, int(math.floor(remaining_gpu / est_hours))) if est_hours > 0 else total)
        if run.budget_usd > 0 and est_cost > 0:
            limits.append(max(0, int(math.floor(remaining_usd / est_cost))))
        max_tasks = min(limits)
        if max_tasks <= 0:
            raise StageError(
                "预算不足以运行矩阵中的任何一个实验",
                "budget",
                retryable=False,
                hint="提高预算/GPU 小时，或减少变体、数据集、种子数量",
            )
        seed_rank = {s: i for i, s in enumerate(seeds)}
        tasks: list[dict[str, Any]] = []
        for variant_order, v in enumerate(clean_variants):
            for d_idx, d in enumerate(datasets):
                for s in seeds:
                    is_main = v["id"] == base_variant
                    if is_main and seed_rank[s] == 0:
                        tier = 0
                    elif (not is_main) and seed_rank[s] == 0:
                        tier = 1
                    elif is_main:
                        tier = 2
                    else:
                        tier = 3
                    tasks.append(
                        {
                            "variant": v["id"],
                            "dataset": d,
                            "seed": s,
                            "tier": tier,
                            "variant_order": variant_order,
                            "dataset_order": d_idx,
                            "seed_order": seed_rank[s],
                        }
                    )
        tasks.sort(key=lambda t: (t["tier"], t["variant_order"], t["dataset_order"], t["seed_order"]))
        selected = tasks[:max_tasks]
        trimmed = tasks[max_tasks:]
        db.query(Experiment).filter(Experiment.run_id == run.id).delete(synchronize_session=False)
        db.flush()
        for task in selected:
            variant_meta = next(v for v in clean_variants if v["id"] == task["variant"])
            config_hash = hashlib.sha256(
                json.dumps(
                    {
                        "variant": task["variant"],
                        "overrides": variant_meta.get("overrides") or {},
                        "dataset": task["dataset"],
                        "seed": task["seed"],
                        "engine": demo_adapter.engine_version() if project.scenario == "demo" else "custom",
                    },
                    sort_keys=True,
                ).encode()
            ).hexdigest()
            db.add(
                Experiment(
                    run_id=run.id,
                    project_id=project.id,
                    variant=task["variant"],
                    dataset=task["dataset"],
                    seed=task["seed"],
                    status="queued",
                    config_hash=config_hash,
                )
            )
        db.flush()
        planned = [{k: t[k] for k in ("variant", "dataset", "seed")} for t in selected]
        trimmed_out = [
            {
                "variant": t["variant"],
                "dataset": t["dataset"],
                "seed": t["seed"],
                "reason": "gpu_hours" if run.budget_gpu_hours > 0 and remaining_gpu / est_hours < total else "usd_budget",
            }
            for t in trimmed
        ]
        matrix = {
            "variants": clean_variants,
            "datasets": datasets,
            "seeds": seeds,
            "metrics": metrics,
            "primary_metric": primary_metric,
            "higher_is_better": higher_is_better,
            "base_variant": base_variant,
            "gpu_hours_per_experiment": est_hours,
            "usd_per_experiment": est_cost,
            "original_total": total,
            "selected_total": len(selected),
            "planned": planned,
            "trimmed": trimmed_out,
            "planned_order": planned,
        }
        ctx = dict(run.context or {})
        ctx["matrix"] = matrix
        run.context = ctx
        artifact = _artifact_for_run(
            db,
            run,
            stage,
            kind="matrix_plan",
            name="matrix_plan.json",
            data=matrix,
            content_type="application/json",
        )
        message = f"展开矩阵 {total} 项（{len(clean_variants)} 变体 × {len(datasets)} 数据集 × {len(seeds)} 种子），预算内保留 {len(selected)} 项。"
        if trimmed:
            message += f" 裁剪 {len(trimmed)} 项（主表优先、消融次之、种子最后）。"
            _log(db, run, "S7", message, level="warn")
        else:
            _log(db, run, "S7", message)
        return {
            "total": total,
            "selected": len(selected),
            "trimmed": len(trimmed),
            "trimmed_items": trimmed_out,
            "artifact_id": artifact.id,
            "base_variant": base_variant,
        }

    # ------------------------------------------------------------------ S8
    def _demo_experiment_cost(self, result: dict[str, Any]) -> tuple[float, float]:
        hours = float(result.get("gpu_hours") or 0.0)
        return hours, hours * settings.gpu_cost_per_hour

    def _stage_s8(self, db: Session, run: Run, project: Project, stage: Stage, attempt: int) -> dict[str, Any]:
        _log(db, run, "S8", "实验执行：按矩阵优先级调度任务并采集指标、日志与成本。")
        ctx = run.context or {}
        planned = (ctx.get("matrix") or {}).get("planned") or []
        order = {(p["variant"], p["dataset"], p["seed"]): i for i, p in enumerate(planned)}
        experiments = db.query(Experiment).filter(Experiment.run_id == run.id).all()
        experiments.sort(
            key=lambda e: (order.get((e.variant, e.dataset, e.seed), 10**9), e.variant, e.dataset, e.seed)
        )
        if not experiments:
            _log(db, run, "S8", "矩阵中没有待执行实验（可能被预算全部裁剪或 C 级方案路径）。", level="warn")
            return {"completed": 0, "failed": 0, "canceled": 0, "total": 0}
        if run.execution_mode == "runner" and not _online_runner(db):
            raise StageError(
                "执行模式为 Runner，但当前没有在线设备",
                "resource",
                retryable=False,
                hint="启动 Local Runner 并等待设备上线后重试，或切回内置模式",
            )
        completed = failed = canceled = 0
        total = len(experiments)
        for exp in experiments:
            if exp.status == "succeeded":
                completed += 1
                continue
            if exp.status == "failed":
                failed += 1
                continue
            if exp.status == "canceled":
                canceled += 1
                continue
            fresh_run = db.get(Run, run.id)
            db.refresh(fresh_run)
            if fresh_run.status == "canceled":
                exp.status = "canceled"
                exp.error = "run canceled"
                exp.finished_at = utcnow()
                db.commit()
                canceled += 1
                _log(db, run, "S8", f"检测到取消，剩余实验停止调度（当前 {exp.variant}/{exp.dataset}/seed {exp.seed}）。", level="warn")
                break
            # Budget check before dispatching a new task.
            est_result = None
            if project.scenario == "demo":
                est = (ctx.get("matrix") or {}).get("gpu_hours_per_experiment", 0.05)
                if run.budget_gpu_hours > 0 and run.spent_gpu_hours + float(est) > run.budget_gpu_hours + 1e-9:
                    exp.status = "canceled"
                    exp.error = "GPU budget exhausted before dispatch"
                    exp.finished_at = utcnow()
                    db.commit()
                    canceled += 1
                    emit_event(
                        db,
                        run.id,
                        "experiment.status",
                        {"experiment_id": exp.id, "variant": exp.variant, "dataset": exp.dataset, "seed": exp.seed, "status": "canceled", "error": exp.error},
                    )
                    continue
                if run.budget_usd > 0 and run.spent_usd + float(est) * settings.gpu_cost_per_hour > run.budget_usd + 1e-9:
                    exp.status = "canceled"
                    exp.error = "USD budget exhausted before dispatch"
                    exp.finished_at = utcnow()
                    db.commit()
                    canceled += 1
                    emit_event(
                        db,
                        run.id,
                        "experiment.status",
                        {"experiment_id": exp.id, "variant": exp.variant, "dataset": exp.dataset, "seed": exp.seed, "status": "canceled", "error": exp.error},
                    )
                    continue
            if project.scenario != "demo":
                exp.status = "failed"
                exp.error = "当前部署未配置可执行的实验执行器；未伪造任何指标"
                exp.finished_at = utcnow()
                db.commit()
                failed += 1
                emit_event(
                    db,
                    run.id,
                    "experiment.status",
                    {"experiment_id": exp.id, "variant": exp.variant, "dataset": exp.dataset, "seed": exp.seed, "status": "failed", "error": exp.error},
                )
                continue
            exp.status = "running"
            exp.started_at = utcnow()
            db.commit()
            emit_event(
                db,
                run.id,
                "experiment.status",
                {"experiment_id": exp.id, "variant": exp.variant, "dataset": exp.dataset, "seed": exp.seed, "status": "running"},
            )
            if run.execution_mode == "runner":
                job = queue.enqueue_job(
                    db,
                    run_id=run.id,
                    project_id=project.id,
                    kind="experiment",
                    payload={
                        "scenario": "demo",
                        "variant": exp.variant,
                        "dataset": exp.dataset,
                        "seed": exp.seed,
                        "experiment_id": exp.id,
                    },
                    priority=3,
                    stage_id=stage.id,
                    experiment_id=exp.id,
                )
                exp.job_id = job.id
                db.commit()
                try:
                    waited = queue.wait_for_job(job.id)
                except StageError:
                    exp.status = "failed"
                    exp.error = "runner wait failed"
                    exp.finished_at = utcnow()
                    db.commit()
                    failed += 1
                    continue
                db.refresh(exp)
                if waited["status"] == "succeeded":
                    completed += 1
                    hours = float((waited.get("result") or {}).get("gpu_hours") or exp.gpu_hours or 0.0)
                    budget.record_usage(
                        db,
                        run,
                        kind="gpu",
                        qty=hours,
                        usd=hours * settings.gpu_cost_per_hour,
                        unit="GPU·h",
                        note=f"实验 {exp.variant}/{exp.dataset}/seed {exp.seed}",
                        stage_id=stage.id,
                        commit=True,
                    )
                else:
                    failed += 1
                continue
            # builtin demo path
            try:
                result = demo_adapter.run_experiment(exp.variant, exp.dataset, exp.seed)
            except Exception as exc:
                exp.status = "failed"
                exp.error = f"{type(exc).__name__}: {exc}"
                exp.finished_at = utcnow()
                db.commit()
                failed += 1
                emit_event(
                    db,
                    run.id,
                    "experiment.status",
                    {"experiment_id": exp.id, "variant": exp.variant, "dataset": exp.dataset, "seed": exp.seed, "status": "failed", "error": exp.error},
                )
                continue
            hours, usd = self._demo_experiment_cost(result)
            exp.metrics = result["metrics"]
            exp.gpu_hours = hours
            exp.env_snapshot = result.get("env") or {}
            exp.status = "succeeded"
            exp.finished_at = utcnow()
            _write_metric_series(db, exp, result.get("series") or [])
            budget.record_usage(
                db,
                run,
                kind="gpu",
                qty=hours,
                usd=usd,
                unit="GPU·h",
                note=f"实验 {exp.variant}/{exp.dataset}/seed {exp.seed}",
                stage_id=stage.id,
                commit=False,
            )
            db.commit()
            emit_event(
                db,
                run.id,
                "cost.updated",
                {
                    "spent_usd": round(run.spent_usd, 6),
                    "budget_usd": run.budget_usd,
                    "spent_gpu_hours": round(run.spent_gpu_hours, 6),
                    "budget_gpu_hours": run.budget_gpu_hours,
                    "spent_tokens": run.spent_tokens,
                    "budget_max_tokens": run.budget_max_tokens,
                    "utilization": round(run.spent_usd / run.budget_usd, 4) if run.budget_usd else 0,
                    "warning": bool(run.budget_usd and run.spent_usd / run.budget_usd >= 0.8),
                },
            )
            completed += 1
            emit_event(
                db,
                run.id,
                "experiment.metric",
                {
                    "experiment_id": exp.id,
                    "variant": exp.variant,
                    "dataset": exp.dataset,
                    "seed": exp.seed,
                    "status": "succeeded",
                    "metrics": exp.metrics,
                    "gpu_hours": hours,
                },
            )
            if total >= 8:
                time.sleep(0.035)
        # remove cancelled jobs that never got dispatched? job queue handles itself; no-op here.
        summary = {
            "completed": completed,
            "failed": failed,
            "canceled": canceled,
            "total": total,
            "matrix": ctx.get("matrix") or {},
        }
        artifact = _artifact_for_run(
            db,
            run,
            stage,
            kind="experiment_results",
            name="experiment_results.json",
            data=summary,
            content_type="application/json",
        )
        _log(
            db,
            run,
            "S8",
            f"实验执行完成：成功 {completed}，失败 {failed}，取消/未调度 {canceled}（共 {total}）。",
        )
        return {"completed": completed, "failed": failed, "canceled": canceled, "total": total, "artifact_id": artifact.id}

    # ------------------------------------------------------------------ S9
    def _stage_s9(self, db: Session, run: Run, project: Project, stage: Stage, attempt: int) -> dict[str, Any]:
        _log(db, run, "S9", "聚合报告：计算均值/标准差、配对 bootstrap 置信区间，并导出 CSV 与 LaTeX。")
        bundle = reporting.build_report_bundle(db, run=run, project=project, stage=stage, write_reports=True)
        artifact_ids = bundle.get("artifact_ids") or {}
        for name, art_id in artifact_ids.items():
            artifact = db.get(Artifact, art_id)
            if artifact:
                _emit_artifact_event(db, run.id, "S9", artifact)
        reproducibility = bundle.get("reproducibility") or {}
        completed = reproducibility.get("completed_experiments", 0)
        total = reproducibility.get("experiment_count", 0)
        _log(
            db,
            run,
            "S9",
            f"报告已生成：{total} 个实验记录，{completed} 个成功；已导出 Markdown、LaTeX、CSV 与可复现清单。",
        )
        return {
            "artifact_ids": artifact_ids,
            "completed": completed,
            "total": total,
            "primary_metric": bundle.get("meta", {}).get("primary_metric"),
        }


def _write_metric_series(db: Session, exp: Experiment, series: list[dict[str, Any]]) -> None:
    db.query(Metric).filter(Metric.experiment_id == exp.id).delete(synchronize_session=False)
    for point in series:
        step = int(point.get("step") or 0)
        for name, value in point.items():
            if name == "step" or not isinstance(value, (int, float)):
                continue
            db.add(Metric(experiment_id=exp.id, name=str(name), value=float(value), step=step))
