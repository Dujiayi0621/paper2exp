import type { StageInfo, StageStatus, Tone } from "./types";

export const STAGES: StageInfo[] = [
  { key: "S0", name: "论文摄入", kind: "stage", description: "抓取或接收 PDF，校验页数并抽取标题、作者与代码链接。" },
  { key: "S1", name: "结构化解析", kind: "stage", description: "解析章节、公式、表格、图注与带页码坐标的检索块。" },
  { key: "S2", name: "创新点抽取", kind: "stage", description: "生成带页码、公式、超参的创新点卡片，并给出 A/B/C 可复现性分级。" },
  { key: "G1", name: "人工确认", kind: "gate", description: "确认创新点范围、复现等级与预算。" },
  { key: "S3", name: "仓库发现", kind: "stage", description: "定位官方仓库，克隆目标代码库，建立 AST 符号索引与一致性对齐。" },
  { key: "S4", name: "环境重建", kind: "stage", description: "解析依赖、生成 Dockerfile 与环境指纹，并执行导入/冒烟测试。" },
  { key: "S5", name: "基线复现", kind: "stage", description: "运行基线并对比论文报告值，输出偏差说明。" },
  { key: "S6", name: "创新点移植", kind: "stage", description: "由编码智能体产出补丁，通过范围、规模、三类断言与 CHANGESET 校验。" },
  { key: "G2", name: "代码审阅", kind: "gate", description: "逐 hunk 审阅补丁并批准、驳回或要求重做。" },
  { key: "S7", name: "消融矩阵", kind: "stage", description: "展开变体 × 数据集 × 种子矩阵，并按预算优先级裁剪。" },
  { key: "S8", name: "实验执行", kind: "stage", description: "统一调度实验，采集指标、日志与成本，支持隔离重试。" },
  { key: "S9", name: "聚合报告", kind: "stage", description: "聚合均值与显著性，生成 CSV、LaTeX、图表与可复现清单。" },
];

export const STAGE_KEYS = STAGES.map((stage) => stage.key);

export const STATUS_LABEL: Record<string, string> = {
  draft: "草稿",
  queued: "排队中",
  pending: "等待中",
  running: "运行中",
  waiting_human: "待审批",
  succeeded: "已完成",
  failed: "失败",
  canceled: "已取消",
  skipped: "已跳过",
  exhausted: "重试耗尽",
  accepted: "已通过",
  rejected: "已驳回",
  edited: "已修改",
  online: "在线",
  offline: "离线",
};

export const STATUS_TONE: Record<string, Tone> = {
  draft: "neutral",
  queued: "info",
  pending: "neutral",
  running: "active",
  waiting_human: "warn",
  succeeded: "success",
  failed: "danger",
  canceled: "neutral",
  skipped: "neutral",
  exhausted: "danger",
  accepted: "success",
  rejected: "danger",
  edited: "info",
  online: "success",
  offline: "neutral",
};

export const STAGE_STATUS_TONE: Record<StageStatus, Tone> = {
  pending: "neutral",
  running: "active",
  waiting_human: "warn",
  succeeded: "success",
  failed: "danger",
  skipped: "neutral",
  exhausted: "danger",
  canceled: "neutral",
};

export const TERMINAL_RUN_STATUSES = new Set(["succeeded", "failed", "canceled"]);
export const ACTIVE_RUN_STATUSES = new Set(["pending", "running", "waiting_human"]);

export const METRIC_LABELS: Record<string, string> = {
  psnr: "PSNR (dB)",
  ssim: "SSIM",
  lpips: "LPIPS",
};

export const METRIC_SHORT: Record<string, string> = {
  psnr: "PSNR",
  ssim: "SSIM",
  lpips: "LPIPS",
};

export const LEVEL_TONE: Record<string, Tone> = {
  A: "success",
  B: "warn",
  C: "danger",
};

export const EVENT_TYPES = [
  "run.started",
  "run.status",
  "run.finished",
  "stage.started",
  "stage.completed",
  "stage.failed",
  "stage.skipped",
  "stage.log",
  "stage.progress",
  "approval.requested",
  "approval.decided",
  "artifact.created",
  "experiment.metric",
  "experiment.status",
  "cost.updated",
  "agent.event",
  "repair.recorded",
] as const;

export const STATUS_DOT_CLASS: Record<string, string> = {
  pending: "bg-slate-300",
  running: "bg-sky-500",
  waiting_human: "bg-amber-500",
  succeeded: "bg-teal-600",
  failed: "bg-rose-500",
  skipped: "bg-slate-300",
  exhausted: "bg-rose-500",
  canceled: "bg-slate-400",
};
