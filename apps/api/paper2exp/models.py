from __future__ import annotations

import secrets
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, UTCDateTime, utcnow


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_urlsafe(9).replace('-', '').replace('_', '')[:12]}"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("u"))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="研究员")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(30), nullable=False, default="owner")
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Project(TimestampMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        Index("ix_projects_owner_status", "owner_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("p"))
    owner_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    scenario: Mapped[str] = mapped_column(String(30), default="demo", nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="draft", nullable=False)
    paper_url: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    target_repo_url: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    target_repo_zip: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    target_dirs: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["models"], nullable=False)
    execution_mode: Mapped[str] = mapped_column(String(20), default="builtin", nullable=False)
    budget_usd: Mapped[float] = mapped_column(Float, default=8.0, nullable=False)
    budget_gpu_hours: Mapped[float] = mapped_column(Float, default=8.0, nullable=False)
    budget_max_tokens: Mapped[int] = mapped_column(Integer, default=6_000_000, nullable=False)
    auto_approve: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    experiment_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    fault_injection: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    paper_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    latest_run_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow)


class Paper(TimestampMixin, Base):
    __tablename__ = "papers"
    __table_args__ = (Index("ix_papers_sha", "sha256"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("pp"))
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    url: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    title: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    authors: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    page_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    abstract: Mapped[str] = mapped_column(Text, default="", nullable=False)
    code_url: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    pdf_uri: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="uploaded", nullable=False)
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict, nullable=False)
    ingested_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)


class PaperChunk(TimestampMixin, Base):
    __tablename__ = "paper_chunks"
    __table_args__ = (Index("ix_paper_chunks_paper_kind", "paper_id", "kind"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("ck"))
    paper_id: Mapped[str] = mapped_column(
        ForeignKey("papers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(20), default="text", nullable=False)
    section: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    page: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    bbox: Mapped[list[float]] = mapped_column(JSON, default=list, nullable=False)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    latex: Mapped[str] = mapped_column(Text, default="", nullable=False)
    embedding: Mapped[list[float]] = mapped_column(JSON, default=list, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict, nullable=False)


class Innovation(TimestampMixin, Base):
    __tablename__ = "innovations"
    __table_args__ = (Index("ix_innovations_project", "project_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("inn"))
    paper_id: Mapped[str] = mapped_column(
        ForeignKey("papers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    claim: Mapped[str] = mapped_column(Text, nullable=False)
    equation: Mapped[str] = mapped_column(Text, default="", nullable=False)
    module_hint: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    hyper: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    level: Mapped[str] = mapped_column(String(2), default="B", nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.6, nullable=False)
    selected: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow)


class Repo(TimestampMixin, Base):
    __tablename__ = "repos"
    __table_args__ = (Index("ix_repos_project_role", "project_id", "role"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("rp"))
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    paper_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("papers.id", ondelete="SET NULL"), nullable=True
    )
    role: Mapped[str] = mapped_column(String(20), default="target", nullable=False)
    url: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    branch: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    local_path: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    match_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    license: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source: Mapped[str] = mapped_column(String(60), default="provided", nullable=False)
    languages: Mapped[dict[str, int]] = mapped_column(JSON, default=dict, nullable=False)
    indexed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict, nullable=False)


class CodeSymbol(TimestampMixin, Base):
    __tablename__ = "code_symbols"
    __table_args__ = (Index("ix_code_symbols_repo_name", "repo_id", "name"),)

    id: Mapped[str] = mapped_column(String(48), primary_key=True, default=lambda: new_id("sym"))
    repo_id: Mapped[str] = mapped_column(
        ForeignKey("repos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    path: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    kind: Mapped[str] = mapped_column(String(30), default="function", nullable=False)
    name: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    qualified_name: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    signature: Mapped[str] = mapped_column(Text, default="", nullable=False)
    start_line: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    docstring: Mapped[str] = mapped_column(Text, default="", nullable=False)
    calls: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    imports: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    language: Mapped[str] = mapped_column(String(30), default="python", nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)


class Alignment(TimestampMixin, Base):
    __tablename__ = "alignments"
    __table_args__ = (Index("ix_alignments_innovation", "innovation_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("al"))
    innovation_id: Mapped[str] = mapped_column(
        ForeignKey("innovations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    symbol_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("code_symbols.id", ondelete="SET NULL"), nullable=True
    )
    repo_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("repos.id", ondelete="CASCADE"), nullable=True
    )
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    source: Mapped[str] = mapped_column(String(30), default="auto", nullable=False)
    hyper_map: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)


class Environment(TimestampMixin, Base):
    __tablename__ = "environments"
    __table_args__ = (Index("ix_environments_project", "project_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("env"))
    repo_id: Mapped[str] = mapped_column(
        ForeignKey("repos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    image_digest: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    python_version: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    torch_version: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    cuda_version: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    os_info: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    gpu_snapshot: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    lockfile_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    dockerfile: Mapped[str] = mapped_column(Text, default="", nullable=False)
    smoke_ok: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    smoke_log: Mapped[str] = mapped_column(Text, default="", nullable=False)
    fingerprint: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="created", nullable=False)


class Run(TimestampMixin, Base):
    __tablename__ = "runs"
    __table_args__ = (
        Index("ix_runs_project_status", "project_id", "status"),
        Index("ix_runs_idem", "project_id", "idempotency_key"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("r"))
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False)
    budget_usd: Mapped[float] = mapped_column(Float, default=8.0, nullable=False)
    budget_gpu_hours: Mapped[float] = mapped_column(Float, default=8.0, nullable=False)
    budget_max_tokens: Mapped[int] = mapped_column(Integer, default=6_000_000, nullable=False)
    spent_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    spent_gpu_hours: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    spent_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)
    current_stage: Mapped[str] = mapped_column(String(10), default="", nullable=False)
    grade: Mapped[str] = mapped_column(String(2), default="", nullable=False)
    auto_approve: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    execution_mode: Mapped[str] = mapped_column(String(20), default="builtin", nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    context: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow)


class Stage(TimestampMixin, Base):
    __tablename__ = "stages"
    __table_args__ = (
        UniqueConstraint("run_id", "key", "attempt", name="uq_stage_attempt"),
        Index("ix_stages_run_key", "run_id", "key"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("st"))
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(10), nullable=False)
    name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)
    ended_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)
    error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    error_category: Mapped[str] = mapped_column(String(30), default="", nullable=False)
    output: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    progress: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class Artifact(TimestampMixin, Base):
    __tablename__ = "artifacts"
    __table_args__ = (Index("ix_artifacts_run", "run_id"), Index("ix_artifacts_sha", "sha256"))

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("ar"))
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    stage_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("stages.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(50), default="file", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    uri: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), default="application/octet-stream", nullable=False)
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict, nullable=False)


class AgentSession(TimestampMixin, Base):
    __tablename__ = "agent_sessions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("as"))
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    stage_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("stages.id", ondelete="SET NULL"), nullable=True
    )
    driver: Mapped[str] = mapped_column(String(40), default="demo", nullable=False)
    model: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    transcript_uri: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="running", nullable=False)
    turns: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict, nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), default=utcnow)
    ended_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)


class ToolCall(TimestampMixin, Base):
    __tablename__ = "tool_calls"
    __table_args__ = (Index("ix_tool_calls_session_server", "session_id", "server"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("tc"))
    session_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("agent_sessions.id", ondelete="SET NULL"), nullable=True
    )
    run_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=True, index=True
    )
    server: Mapped[str] = mapped_column(String(50), nullable=False)
    tool: Mapped[str] = mapped_column(String(80), nullable=False)
    args_digest: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    args_summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="ok", nullable=False)
    ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    result_digest: Mapped[str] = mapped_column(String(64), default="", nullable=False)


class Approval(TimestampMixin, Base):
    __tablename__ = "approvals"
    __table_args__ = (Index("ix_approvals_run_gate", "run_id", "gate"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("ap"))
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    stage_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("stages.id", ondelete="SET NULL"), nullable=True
    )
    gate: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    payload_ref: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    decision: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    hunk_decisions: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    requested_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), default=utcnow)
    decided_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)
    decided_by: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)


class Experiment(TimestampMixin, Base):
    __tablename__ = "experiments"
    __table_args__ = (
        UniqueConstraint("run_id", "variant", "dataset", "seed", name="uq_experiment"),
        Index("ix_experiments_run_status", "run_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("ex"))
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    variant: Mapped[str] = mapped_column(String(120), nullable=False)
    dataset: Mapped[str] = mapped_column(String(120), nullable=False)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="queued", nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    env_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    gpu_hours: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    job_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    config_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)


class Metric(TimestampMixin, Base):
    __tablename__ = "metrics"
    __table_args__ = (Index("ix_metrics_experiment_name", "experiment_id", "name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    experiment_id: Mapped[str] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    step: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Report(TimestampMixin, Base):
    __tablename__ = "reports"
    __table_args__ = (Index("ix_reports_run", "run_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("rep"))
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    format: Mapped[str] = mapped_column(String(20), default="md", nullable=False)
    uri: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    title: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    artifact_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict, nullable=False)


class Skill(TimestampMixin, Base):
    __tablename__ = "skills"
    __table_args__ = (UniqueConstraint("name", "version", name="uq_skill_version"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("sk"))
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    spec: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class CostLedger(TimestampMixin, Base):
    __tablename__ = "cost_ledger"
    __table_args__ = (Index("ix_cost_run", "run_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("cl"))
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    stage_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("stages.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # token | gpu | other
    qty: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    unit: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    note: Mapped[str] = mapped_column(String(240), default="", nullable=False)


class AuditLog(TimestampMixin, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_project", "project_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("au"))
    actor_type: Mapped[str] = mapped_column(String(20), default="user", nullable=False)
    actor_id: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    project_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    resource: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class SSEEvent(Base):
    __tablename__ = "sse_events"
    __table_args__ = (Index("ix_events_run_id", "run_id", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[str] = mapped_column(String(60), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)


class Device(TimestampMixin, Base):
    __tablename__ = "devices"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("dev"))
    owner_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False, default="Local Runner")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="offline", nullable=False)
    capabilities: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)
    paired_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)


class PairingCode(TimestampMixin, Base):
    __tablename__ = "pairing_codes"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("pc"))
    code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    owner_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)


class RunnerJob(TimestampMixin, Base):
    __tablename__ = "runner_jobs"
    __table_args__ = (Index("ix_jobs_status_priority", "status", "priority"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("job"))
    run_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=True
    )
    project_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    stage_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    experiment_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    device_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("devices.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(50), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    claimed_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)


class RepairRecord(TimestampMixin, Base):
    __tablename__ = "repair_records"
    __table_args__ = (Index("ix_repair_run", "run_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("rr"))
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    stage_key: Mapped[str] = mapped_column(String(10), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    signal: Mapped[str] = mapped_column(Text, default="", nullable=False)
    diagnosis: Mapped[str] = mapped_column(Text, default="", nullable=False)
    plan: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    level: Mapped[str] = mapped_column(String(10), default="L1", nullable=False)
    outcome: Mapped[str] = mapped_column(String(30), default="pending", nullable=False)
