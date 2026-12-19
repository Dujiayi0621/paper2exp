from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Auth and users
# ---------------------------------------------------------------------------
class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=200)


class UserOut(ORMModel):
    id: str
    email: str
    name: str
    role: str
    settings: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class AuthOut(BaseModel):
    user: UserOut
    csrf_token: str


class Preferences(BaseModel):
    default_budget_usd: float = 8.0
    default_gpu_hours: float = 8.0
    default_max_tokens: int = 6_000_000
    default_auto_approve: bool = True
    default_execution_mode: Literal["builtin", "runner"] = "builtin"


class SettingsOut(BaseModel):
    preferences: Preferences
    platform: dict[str, Any]


class SettingsPatch(BaseModel):
    preferences: Preferences


# ---------------------------------------------------------------------------
# Projects and papers
# ---------------------------------------------------------------------------
class Budget(BaseModel):
    usd: float = Field(default=8.0, ge=0.0, le=100000.0)
    gpu_hours: float = Field(default=8.0, ge=0.0, le=100000.0)
    max_tokens: int = Field(default=6_000_000, ge=0, le=1_000_000_000)


class BudgetOut(BaseModel):
    usd: float
    gpu_hours: float
    max_tokens: int


class SpentOut(BaseModel):
    usd: float
    gpu_hours: float
    tokens: int


class ProjectCreate(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(default="", max_length=4000)
    scenario: Literal["demo", "repository"] = "demo"
    paper_url: str = Field(default="", max_length=1024)
    target_repo_url: str = Field(default="", max_length=1024)
    target_dirs: list[str] = Field(default_factory=lambda: ["models"])
    execution_mode: Literal["builtin", "runner"] = "builtin"
    budget: Budget = Field(default_factory=Budget)
    auto_approve: bool = False
    experiment_config: dict[str, Any] = Field(default_factory=dict)
    fault_injection: dict[str, Any] = Field(default_factory=dict)

    @field_validator("target_dirs")
    @classmethod
    def _clean_dirs(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            item = item.strip().replace("\\", "/").strip("/")
            if not item:
                continue
            if ".." in item.split("/"):
                raise ValueError("target_dirs 不允许包含 ..")
            cleaned.append(item)
        return cleaned or ["models"]


class ProjectUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=240)
    description: str | None = Field(default=None, max_length=4000)
    target_dirs: list[str] | None = None
    auto_approve: bool | None = None
    execution_mode: Literal["builtin", "runner"] | None = None
    experiment_config: dict[str, Any] | None = None
    budget: Budget | None = None


class PaperOut(ORMModel):
    id: str
    project_id: str
    url: str
    sha256: str
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    page_count: int
    abstract: str
    code_url: str
    status: str
    pdf_available: bool = False
    pdf_url: str | None = None
    ingested_at: datetime | None = None


class InnovationOut(ORMModel):
    id: str
    paper_id: str
    project_id: str
    title: str
    claim: str
    equation: str
    module_hint: str
    hyper: dict[str, Any] = Field(default_factory=dict)
    evidence: dict[str, Any] = Field(default_factory=dict)
    level: str
    confidence: float
    selected: bool
    created_at: datetime
    updated_at: datetime


class InnovationPatch(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    claim: str | None = None
    equation: str | None = None
    module_hint: str | None = Field(default=None, max_length=200)
    hyper: dict[str, Any] | None = None
    level: Literal["A", "B", "C"] | None = None
    selected: bool | None = None


class RepoOut(ORMModel):
    id: str
    role: str
    url: str
    name: str
    description: str
    commit_sha: str
    branch: str = ""
    match_score: float
    license: str
    verified: bool
    source: str
    languages: dict[str, int] = Field(default_factory=dict)
    indexed: bool
    created_at: datetime


class RunBrief(BaseModel):
    id: str
    status: str
    current_stage: str = ""
    grade: str = ""
    spent_usd: float = 0.0
    budget_usd: float = 0.0
    spent_gpu_hours: float = 0.0
    budget_gpu_hours: float = 0.0
    progress: float = 0.0
    completed_stages: int = 0
    total_stages: int = 12
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str = ""


class ProjectOut(ORMModel):
    id: str
    title: str
    description: str
    scenario: str
    status: str
    paper_url: str
    target_repo_url: str
    target_dirs: list[str] = Field(default_factory=list)
    execution_mode: str
    auto_approve: bool
    experiment_config: dict[str, Any] = Field(default_factory=dict)
    budget: BudgetOut
    created_at: datetime
    updated_at: datetime
    paper: PaperOut | None = None
    latest_run: RunBrief | None = None
    innovation_count: int = 0
    repos: list[RepoOut] = Field(default_factory=list)


class ProjectPage(BaseModel):
    items: list[ProjectOut]
    total: int
    limit: int
    offset: int


# ---------------------------------------------------------------------------
# Runs, stages, approvals, artifacts
# ---------------------------------------------------------------------------
class RunCreate(BaseModel):
    project_id: str
    budget: Budget | None = None
    auto_approve: bool | None = None
    idempotency_key: str | None = Field(default=None, max_length=120)


class RunCreated(BaseModel):
    run_id: str
    status: str
    stages: list[str]
    events_url: str


class StageOut(BaseModel):
    id: str
    key: str
    name: str
    status: str
    attempt: int
    attempts_count: int = 1
    started_at: datetime | None = None
    ended_at: datetime | None = None
    error: str = ""
    error_category: str = ""
    progress: float = 0.0
    output: dict[str, Any] = Field(default_factory=dict)


class ApprovalOut(ORMModel):
    id: str
    run_id: str
    stage_id: str | None = None
    gate: str
    status: str
    payload_ref: str
    payload: dict[str, Any] = Field(default_factory=dict)
    decision: str
    note: str
    hunk_decisions: dict[str, Any] = Field(default_factory=dict)
    requested_at: datetime | None = None
    decided_at: datetime | None = None


class ApprovalIn(BaseModel):
    decision: Literal["accept", "edit", "reject"]
    note: str = Field(default="", max_length=4000)
    hunk_decisions: dict[str, Any] = Field(default_factory=dict)


class ArtifactOut(ORMModel):
    id: str
    run_id: str
    stage_id: str | None = None
    kind: str
    name: str
    sha256: str
    size: int
    content_type: str
    meta: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    download_url: str | None = None


class RepairOut(ORMModel):
    id: str
    stage_key: str
    attempt: int
    category: str
    signal: str
    diagnosis: str
    plan: dict[str, Any] = Field(default_factory=dict)
    level: str
    outcome: str
    created_at: datetime


class RunOut(ORMModel):
    id: str
    project_id: str
    status: str
    current_stage: str
    grade: str
    execution_mode: str
    auto_approve: bool
    budget: BudgetOut
    spent: SpentOut
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    error: str
    stages: list[StageOut] = Field(default_factory=list)
    approvals: list[ApprovalOut] = Field(default_factory=list)
    artifacts: list[ArtifactOut] = Field(default_factory=list)
    repairs: list[RepairOut] = Field(default_factory=list)
    pending_approval: ApprovalOut | None = None


class RunPage(BaseModel):
    items: list[RunBrief]
    total: int


class RunDiffIn(BaseModel):
    pass


class DiffLine(BaseModel):
    kind: Literal["add", "del", "context"]
    content: str
    old_lineno: int | None = None
    new_lineno: int | None = None


class DiffHunk(BaseModel):
    id: str
    index: int
    header: str
    old_start: int
    new_start: int
    lines: list[DiffLine] = Field(default_factory=list)


class DiffFile(BaseModel):
    path: str
    old_path: str | None = None
    new_path: str
    status: str
    added: int
    deleted: int
    old_content: str = ""
    new_content: str = ""
    hunks: list[DiffHunk] = Field(default_factory=list)
    is_binary: bool = False


class RunDiffOut(BaseModel):
    run_id: str
    available: bool
    patch_artifact_id: str | None = None
    files: list[DiffFile] = Field(default_factory=list)
    additions: int = 0
    deletions: int = 0
    message: str = ""
    tests: list[dict[str, Any]] = Field(default_factory=list)
    changeset: dict[str, Any] = Field(default_factory=dict)


class RunLogsOut(BaseModel):
    run_id: str
    events: list[dict[str, Any]]


# ---------------------------------------------------------------------------
# Experiments
# ---------------------------------------------------------------------------
class VariantOut(BaseModel):
    id: str
    desc: str = ""
    overrides: dict[str, Any] = Field(default_factory=dict)
    priority: int = 5


class ExperimentOut(ORMModel):
    id: str
    run_id: str
    variant: str
    dataset: str
    seed: int
    status: str
    metrics: dict[str, Any] = Field(default_factory=dict)
    gpu_hours: float
    error: str
    started_at: datetime | None = None
    finished_at: datetime | None = None


class ExperimentPage(BaseModel):
    items: list[ExperimentOut]
    total: int


class ExperimentAggregate(BaseModel):
    variant: str
    dataset: str
    metric: str
    mean: float
    std: float
    count: int
    values: list[float] = Field(default_factory=list)


class SignificanceOut(BaseModel):
    variant: str
    dataset: str
    metric: str
    base_variant: str
    base_mean: float
    candidate_mean: float
    abs_diff: float
    rel_diff_pct: float
    ci_low: float
    ci_high: float
    p_value: float
    n: int
    significant: bool


class ExperimentSummary(BaseModel):
    run_id: str
    variants: list[VariantOut] = Field(default_factory=list)
    datasets: list[str] = Field(default_factory=list)
    seeds: list[int] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    primary_metric: str = "psnr"
    higher_is_better: bool = True
    total: int = 0
    completed: int = 0
    failed: int = 0
    queued: int = 0
    aggregates: list[ExperimentAggregate] = Field(default_factory=list)
    significance: list[SignificanceOut] = Field(default_factory=list)
    missing: list[dict[str, Any]] = Field(default_factory=list)
    env: dict[str, Any] = Field(default_factory=dict)
    experiments: list[ExperimentOut] = Field(default_factory=list)


class MetricOut(ORMModel):
    name: str
    value: float
    step: int
    created_at: datetime


class ExperimentMetricsOut(BaseModel):
    experiment: ExperimentOut
    points: list[MetricOut] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------
class ReportOut(ORMModel):
    id: str
    run_id: str
    project_id: str
    format: str
    title: str
    artifact_id: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ReportBundle(BaseModel):
    run_id: str
    title: str
    markdown: str
    latex: str
    csv: str
    reproducibility: dict[str, Any] = Field(default_factory=dict)
    meta: dict[str, Any] = Field(default_factory=dict)
    reports: list[ReportOut] = Field(default_factory=list)
    artifact_ids: dict[str, str] = Field(default_factory=dict)


class ReportCreateIn(BaseModel):
    run_id: str
    format: Literal["md", "tex", "csv", "pdf"] = "md"


# ---------------------------------------------------------------------------
# Devices and Runner
# ---------------------------------------------------------------------------
class DeviceOut(ORMModel):
    id: str
    name: str
    status: str
    capabilities: dict[str, Any] = Field(default_factory=dict)
    last_seen_at: datetime | None = None
    paired_at: datetime
    revoked_at: datetime | None = None
    online: bool = False
    gpu_summary: str = ""


class PairingCodeOut(BaseModel):
    code: str
    expires_at: datetime
    ttl_seconds: int
    instruction: str


class RunnerPairIn(BaseModel):
    code: str = Field(min_length=4, max_length=16)
    name: str = Field(default="Local Runner", max_length=160)
    capabilities: dict[str, Any] = Field(default_factory=dict)


class RunnerPairOut(BaseModel):
    device_id: str
    device_token: str
    heartbeat_interval_seconds: int
    poll_timeout_seconds: int
    server_version: str


class RunnerHeartbeatIn(BaseModel):
    capabilities: dict[str, Any] = Field(default_factory=dict)
    status: str = "online"


class RunnerJobOut(ORMModel):
    id: str
    run_id: str | None = None
    project_id: str | None = None
    kind: str
    payload: dict[str, Any] = Field(default_factory=dict)
    status: str
    priority: int
    attempts: int
    claimed_at: datetime | None = None


class RunnerJobClaimOut(BaseModel):
    job: RunnerJobOut | None = None


class RunnerEventIn(BaseModel):
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)


class RunnerEventsIn(BaseModel):
    events: list[RunnerEventIn] = Field(default_factory=list)


class RunnerCompleteIn(BaseModel):
    status: Literal["succeeded", "failed", "canceled"] = "succeeded"
    result: dict[str, Any] = Field(default_factory=dict)
    error: str = ""


# ---------------------------------------------------------------------------
# MCP
# ---------------------------------------------------------------------------
class MCPToolInfo(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]


class MCPServerInfo(BaseModel):
    id: str
    title: str
    version: str
    description: str
    read_only: bool
    allowed_stages: list[str]
    tools: list[MCPToolInfo]


class MCPTokenIn(BaseModel):
    stage: str


class MCPTokenOut(BaseModel):
    token: str
    expires_in: int
    run_id: str
    stage: str
    allowed: dict[str, list[str]]


class MCPJsonRpcIn(BaseModel):
    jsonrpc: str = "2.0"
    id: Any = None
    method: str
    params: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Meta / demo
# ---------------------------------------------------------------------------
class StageInfo(BaseModel):
    key: str
    name: str
    kind: Literal["stage", "gate"]
    description: str


class MetaOut(BaseModel):
    app_name: str
    version: str
    environment: str
    stages: list[StageInfo]
    budget_defaults: Budget
    agent_mode: str
    llm_configured: bool
    demo_auto_approve: bool
    demo_available: bool
    demo_description: str
    runner_hint: str
