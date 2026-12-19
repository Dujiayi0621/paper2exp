export type RunStatus =
  | "pending"
  | "running"
  | "waiting_human"
  | "succeeded"
  | "failed"
  | "canceled";

export type StageStatus =
  | "pending"
  | "running"
  | "waiting_human"
  | "succeeded"
  | "failed"
  | "skipped"
  | "exhausted"
  | "canceled";

export type Tone = "neutral" | "info" | "active" | "warn" | "success" | "danger";

export interface User {
  id: string;
  email: string;
  name: string;
  role: string;
  settings: Record<string, unknown>;
  created_at: string;
}

export interface AuthOut {
  user: User;
  csrf_token: string;
}

export interface Preferences {
  default_budget_usd: number;
  default_gpu_hours: number;
  default_max_tokens: number;
  default_auto_approve: boolean;
  default_execution_mode: "builtin" | "runner";
}

export interface Skill {
  id: string;
  name: string;
  version: string;
  description: string;
  spec: Record<string, unknown>;
  enabled: boolean;
}

export interface PlatformInfo {
  version: string;
  environment: string;
  agent_mode: string;
  llm_configured: boolean;
  llm_model?: string;
  allow_network?: boolean;
  storage_driver?: string;
  gpu_cost_per_hour?: number;
  token_cost_per_1k?: number;
  mcp_servers?: string[];
  skills?: Skill[];
  security_notes?: string[];
}

export interface SettingsOut {
  preferences: Preferences;
  platform: PlatformInfo;
}

export interface SkillList {
  items: Skill[];
}

export interface Budget {
  usd: number;
  gpu_hours: number;
  max_tokens: number;
}

export interface Spent {
  usd: number;
  gpu_hours: number;
  tokens: number;
}

export interface Paper {
  id: string;
  project_id: string;
  url: string;
  sha256: string;
  title: string;
  authors: string[];
  year: number | null;
  page_count: number;
  abstract: string;
  code_url: string;
  status: string;
  pdf_available: boolean;
  pdf_url: string | null;
  ingested_at: string | null;
}

export interface Repo {
  id: string;
  role: string;
  url: string;
  name: string;
  description: string;
  commit_sha: string;
  branch: string;
  match_score: number;
  license: string;
  verified: boolean;
  source: string;
  languages: Record<string, number>;
  indexed: boolean;
  created_at: string;
}

export interface RunBrief {
  id: string;
  status: RunStatus;
  current_stage: string;
  grade: string;
  spent_usd: number;
  budget_usd: number;
  spent_gpu_hours: number;
  budget_gpu_hours: number;
  progress: number;
  completed_stages: number;
  total_stages: number;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  error: string;
}

export interface Project {
  id: string;
  title: string;
  description: string;
  scenario: "demo" | "repository" | string;
  status: string;
  paper_url: string;
  target_repo_url: string;
  target_dirs: string[];
  execution_mode: "builtin" | "runner" | string;
  auto_approve: boolean;
  experiment_config: Record<string, unknown>;
  budget: Budget;
  created_at: string;
  updated_at: string;
  paper: Paper | null;
  latest_run: RunBrief | null;
  innovation_count: number;
  repos: Repo[];
}

export interface ProjectPage {
  items: Project[];
  total: number;
  limit: number;
  offset: number;
}

export interface Innovation {
  id: string;
  paper_id: string;
  project_id: string;
  title: string;
  claim: string;
  equation: string;
  module_hint: string;
  hyper: Record<string, unknown>;
  evidence: {
    page?: number;
    section?: string;
    quote?: string;
    bbox?: number[];
    source?: string;
    chunk_id?: string;
    equation_number?: number | null;
    [key: string]: unknown;
  };
  level: "A" | "B" | "C" | string;
  confidence: number;
  selected: boolean;
  created_at: string;
  updated_at: string;
}

export interface Artifact {
  id: string;
  run_id: string;
  stage_id: string | null;
  kind: string;
  name: string;
  sha256: string;
  size: number;
  content_type: string;
  meta: Record<string, unknown>;
  created_at: string;
  download_url: string | null;
}

export interface Stage {
  id: string;
  key: string;
  name: string;
  status: StageStatus;
  attempt: number;
  attempts_count: number;
  started_at: string | null;
  ended_at: string | null;
  error: string;
  error_category: string;
  progress: number;
  output: Record<string, unknown>;
}

export interface GateInnovation {
  id: string;
  title: string;
  module_hint?: string;
  level?: string;
  confidence?: number;
  equation?: string;
  page?: number | null;
}

export interface ApprovalPayload {
  gate?: string;
  grade?: string;
  innovation_ids?: string[];
  innovations?: GateInnovation[];
  budget?: Budget;
  estimate?: {
    matrix_tasks?: number;
    estimated_gpu_hours?: number;
    estimated_usd_gpu?: number;
  };
  message?: string;
  patch_artifact_id?: string | null;
  test_evidence_artifact_id?: string | null;
  changeset_artifact_id?: string | null;
  files?: string[];
  session_id?: string | null;
  test_summary?: {
    passed?: boolean;
    summary?: Record<string, boolean>;
    numeric?: Record<string, unknown>;
    assertions?: string[];
  };
  changeset?: {
    files?: string[];
    why?: string;
    tests?: unknown[];
    risks?: string;
  };
  [key: string]: unknown;
}

export interface Approval {
  id: string;
  run_id: string;
  stage_id: string | null;
  gate: string;
  status: string;
  payload_ref: string;
  payload: ApprovalPayload;
  decision: string;
  note: string;
  hunk_decisions: Record<string, string>;
  requested_at: string | null;
  decided_at: string | null;
}

export interface Repair {
  id: string;
  stage_key: string;
  attempt: number;
  category: string;
  signal: string;
  diagnosis: string;
  plan: Record<string, unknown>;
  level: string;
  outcome: string;
  created_at: string;
}

export interface Run {
  id: string;
  project_id: string;
  status: RunStatus;
  current_stage: string;
  grade: string;
  execution_mode: string;
  auto_approve: boolean;
  budget: Budget;
  spent: Spent;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  updated_at: string;
  error: string;
  stages: Stage[];
  approvals: Approval[];
  artifacts: Artifact[];
  repairs: Repair[];
  pending_approval: Approval | null;
}

export interface RunPage {
  items: RunBrief[];
  total: number;
}

export interface RunCreated {
  run_id: string;
  status: string;
  stages: string[];
  events_url: string;
}

export interface DiffLine {
  kind: "add" | "del" | "context";
  content: string;
  old_lineno: number | null;
  new_lineno: number | null;
}

export interface DiffHunk {
  id: string;
  index: number;
  header: string;
  old_start: number;
  new_start: number;
  lines: DiffLine[];
}

export interface DiffFile {
  path: string;
  old_path: string | null;
  new_path: string;
  status: string;
  added: number;
  deleted: number;
  old_content: string;
  new_content: string;
  hunks: DiffHunk[];
  is_binary: boolean;
}

export interface DiffTest {
  name: string;
  passed: boolean;
  detail?: Record<string, unknown>;
  command?: string;
  duration_ms?: number;
  output?: string;
  [key: string]: unknown;
}

export interface RunDiff {
  run_id: string;
  available: boolean;
  patch_artifact_id: string | null;
  files: DiffFile[];
  additions: number;
  deletions: number;
  message: string;
  tests: DiffTest[];
  changeset: {
    files?: string[];
    why?: string;
    risks?: string;
    tests?: unknown[];
    [key: string]: unknown;
  };
}

export interface Experiment {
  id: string;
  run_id: string;
  variant: string;
  dataset: string;
  seed: number;
  status: string;
  metrics: Record<string, number>;
  gpu_hours: number;
  error: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface Variant {
  id: string;
  desc: string;
  overrides: Record<string, unknown>;
  priority: number;
}

export interface ExperimentAggregate {
  variant: string;
  dataset: string;
  metric: string;
  mean: number;
  std: number;
  count: number;
  values: number[];
}

export interface Significance {
  variant: string;
  dataset: string;
  metric: string;
  base_variant: string;
  base_mean: number;
  candidate_mean: number;
  abs_diff: number;
  rel_diff_pct: number;
  ci_low: number;
  ci_high: number;
  p_value: number;
  n: number;
  significant: boolean;
}

export interface MissingTask {
  variant: string;
  dataset: string;
  seed: number;
}

export interface ExperimentSummary {
  run_id: string;
  variants: Variant[];
  datasets: string[];
  seeds: number[];
  metrics: string[];
  primary_metric: string;
  higher_is_better: boolean;
  total: number;
  completed: number;
  failed: number;
  queued: number;
  aggregates: ExperimentAggregate[];
  significance: Significance[];
  missing: MissingTask[];
  env: Record<string, unknown>;
  experiments: Experiment[];
}

export interface MetricPoint {
  name: string;
  value: number;
  step: number;
  created_at: string;
}

export interface ExperimentMetrics {
  experiment: Experiment;
  points: MetricPoint[];
}

export interface ReportRow {
  id: string;
  run_id: string;
  project_id: string;
  format: string;
  title: string;
  artifact_id: string | null;
  meta: Record<string, unknown>;
  created_at: string;
}

export interface ReportBundle {
  run_id: string;
  title: string;
  markdown: string;
  latex: string;
  csv: string;
  reproducibility: Record<string, unknown>;
  meta: Record<string, unknown>;
  reports: ReportRow[];
  artifact_ids: Record<string, string>;
}

export interface Device {
  id: string;
  name: string;
  status: string;
  capabilities: {
    gpus?: { name?: string; mem_gb?: number | string; driver?: string }[];
    python?: string;
    torch?: string;
    cuda?: string;
    docker?: boolean;
    os?: string;
    [key: string]: unknown;
  };
  last_seen_at: string | null;
  paired_at: string;
  revoked_at: string | null;
  online: boolean;
  gpu_summary: string;
}

export interface PairingCode {
  code: string;
  expires_at: string;
  ttl_seconds: number;
  instruction: string;
}

export interface StageInfo {
  key: string;
  name: string;
  kind: "stage" | "gate";
  description: string;
}

export interface MetaOut {
  app_name: string;
  version: string;
  environment: string;
  stages: StageInfo[];
  budget_defaults: Budget;
  agent_mode: string;
  llm_configured: boolean;
  demo_auto_approve: boolean;
  demo_available: boolean;
  demo_description: string;
  runner_hint: string;
}
