"use client";

import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  BarChart3,
  CheckCircle2,
  ChevronLeft,
  Clock3,
  Coins,
  FileCode2,
  FileText,
  GitCompareArrows,
  Info,
  ListFilter,
  Loader2,
  Pencil,
  Play,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Square,
  Terminal,
  XCircle,
} from "lucide-react";

import { RunDag } from "@/components/run-dag";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  Checkbox,
  CopyButton,
  Dialog,
  EmptyState,
  InfoRow,
  Input,
  Progress,
  Select,
  Skeleton,
  Textarea,
  cn,
  useToast,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import {
  ACTIVE_RUN_STATUSES,
  LEVEL_TONE,
  STAGES,
  STATUS_LABEL,
  STATUS_TONE,
  TERMINAL_RUN_STATUSES,
} from "@/lib/constants";
import {
  formatDateTime,
  formatDuration,
  formatFileSize,
  formatFullDateTime,
  formatNumber,
  formatRelative,
  formatTime,
  formatUsd,
  percent,
  shortHash,
  truncate,
} from "@/lib/format";
import { useRunEvents, type RunEvent, type StreamState } from "@/lib/use-run-events";
import type { Innovation, Project, Run, Stage } from "@/lib/types";

type LogLevel = "info" | "warn" | "error" | "tool";

interface LogEntry {
  key: string;
  ts: string;
  level: LogLevel;
  stage: string;
  text: string;
}

const LOG_LEVELS: { value: LogLevel | "all"; label: string }[] = [
  { value: "all", label: "全部" },
  { value: "info", label: "info" },
  { value: "warn", label: "warn" },
  { value: "error", label: "error" },
  { value: "tool", label: "tool" },
];

const LOG_LEVEL_STYLE: Record<LogLevel, string> = {
  info: "text-sky-700",
  warn: "text-amber-700",
  error: "text-rose-700",
  tool: "text-violet-700",
};

const LOG_LEVEL_BG: Record<LogLevel, string> = {
  info: "bg-sky-50",
  warn: "bg-amber-50",
  error: "bg-rose-50",
  tool: "bg-violet-50",
};

const SSE_STATE_LABEL: Record<StreamState, string> = {
  idle: "未连接",
  connecting: "连接中",
  open: "实时",
  closed: "已结束",
  error: "重连中",
};

function toLogLevel(value: unknown): LogLevel {
  const level = String(value || "info").toLowerCase();
  if (level === "warning" || level === "warn") return "warn";
  if (level === "error" || level === "critical" || level === "fatal") return "error";
  if (level === "tool") return "tool";
  return "info";
}

function displayValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "是" : "否";
  if (Array.isArray(value)) {
    if (!value.length) return "—";
    if (value.every((item) => typeof item === "string" || typeof item === "number")) {
      return value.join("、");
    }
    return `${value.length} 项`;
  }
  if (typeof value === "object") {
    return truncate(JSON.stringify(value), 160);
  }
  if (typeof value === "number") {
    return Number.isInteger(value) ? String(value) : String(Number(value.toFixed(4)));
  }
  return String(value);
}

function stageSummary(stage: Stage | null): { label: string; value: string; mono?: boolean }[] {
  if (!stage) return [];
  const out = stage.output || {};
  const rows: { label: string; value: string; mono?: boolean }[] = [];
  const add = (label: string, key: string, mono = false) => {
    if (out[key] === undefined || out[key] === null) return;
    rows.push({ label, value: displayValue(out[key]), mono });
  };
  switch (stage.key) {
    case "S0":
      add("论文", "title");
      add("页数", "page_count");
      add("复用缓存", "reused");
      add("代码链接", "code_url");
      break;
    case "S1":
      add("检索块", "chunks");
      add("公式", "stats");
      add("结构产物", "structure_artifact_id", true);
      break;
    case "S2":
      add("创新点", "count");
      add("可复现性等级", "level");
      add("来源", "source");
      add("说明", "rationale");
      add("Tokens", "tokens");
      break;
    case "S3":
      add("目标仓库", "target_repo_id", true);
      add("官方仓库", "official_repo_id", true);
      add("官方命中", "official_found");
      add("Commit", "commit", true);
      add("许可证", "license");
      add("索引符号", "symbols");
      add("三对齐", "alignments");
      break;
    case "S4":
      add("镜像摘要", "image_digest", true);
      add("Python", "python", true);
      add("冒烟测试", "smoke_ok");
      add("执行器", "executor");
      break;
    case "S5":
      add("状态", "status");
      add("PSNR 偏差 (dB)", "psnr_abs_delta");
      add("GPU 小时", "gpu_hours");
      add("基线", "baseline_deviation");
      break;
    case "S6":
      add("改动文件", "files");
      add("新增行", "additions");
      add("删除行", "deletions");
      add("总改动行", "diff_lines");
      add("测试", "tests");
      add("改动 ID", "patch_artifact_id", true);
      break;
    case "S7":
      add("矩阵总数", "total");
      add("预算内保留", "selected");
      add("裁剪", "trimmed");
      add("基准变体", "base_variant", true);
      add("裁剪项", "trimmed_items");
      break;
    case "S8":
      add("成功", "completed");
      add("失败", "failed");
      add("取消/未调度", "canceled");
      add("总任务", "total");
      break;
    case "S9":
      add("成功实验", "completed");
      add("实验总数", "total");
      add("主指标", "primary_metric", true);
      add("产物", "artifact_ids");
      break;
    default:
      for (const [key, value] of Object.entries(out).slice(0, 8)) {
        rows.push({ label: key, value: displayValue(value) });
      }
  }
  if (!rows.length) {
    const entries = Object.entries(out).slice(0, 6);
    for (const [key, value] of entries) rows.push({ label: key, value: displayValue(value) });
  }
  return rows;
}

function InnovationCard({
  innovation,
  onEdit,
}: {
  innovation: Innovation;
  onEdit: (innovation: Innovation) => void;
}) {
  const hyperEntries = Object.entries(innovation.hyper || {});
  return (
    <Card className="flex h-full flex-col p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={LEVEL_TONE[innovation.level] || "neutral"}>等级 {innovation.level}</Badge>
          {innovation.module_hint ? (
            <code className="rounded-md bg-teal-50 px-2 py-0.5 text-[10px] font-semibold text-teal-800">
              {innovation.module_hint}
            </code>
          ) : null}
          <span className="text-[11px] text-slate-400">置信度 {Math.round(innovation.confidence * 100)}%</span>
        </div>
        <button
          type="button"
          onClick={() => onEdit(innovation)}
          className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-teal-700"
          title="编辑创新点卡片"
        >
          <Pencil className="h-3.5 w-3.5" />
        </button>
      </div>
      <h3 className="mt-3 text-sm font-semibold leading-6 text-slate-900">{innovation.title}</h3>
      <p className="mt-2 text-xs leading-6 text-slate-600">{innovation.claim}</p>

      {innovation.equation ? (
        <pre className="mt-3 overflow-x-auto rounded-xl border border-slate-200 bg-slate-950 px-3.5 py-2.5 font-mono text-[11px] leading-5 text-teal-100">
          {innovation.equation}
        </pre>
      ) : null}

      {hyperEntries.length ? (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {hyperEntries.slice(0, 8).map(([key, value]) => (
            <span key={key} className="inline-flex max-w-full items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[10px] text-slate-600">
              <span className="text-slate-400">{key}</span>
              <span className="truncate">{displayValue(value)}</span>
            </span>
          ))}
          {hyperEntries.length > 8 ? <span className="text-[10px] text-slate-400">+{hyperEntries.length - 8}</span> : null}
        </div>
      ) : null}

      <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-slate-100 pt-3 text-[11px] text-slate-400">
        <span>第 {innovation.evidence?.page ?? "?"} 页</span>
        <span className="text-slate-200">·</span>
        <span className="truncate">{innovation.evidence?.section || "未识别章节"}</span>
        <span className="text-slate-200">·</span>
        <span>{innovation.evidence?.source === "llm" ? "LLM 抽取" : "规则抽取"}</span>
      </div>
    </Card>
  );
}

export default function RunPage() {
  const params = useParams<{ id: string }>();
  const projectId = params.id;
  const router = useRouter();
  const queryClient = useQueryClient();
  const toast = useToast();

  const [selectedKey, setSelectedKey] = React.useState<string | null>(null);
  const [logs, setLogs] = React.useState<LogEntry[]>([]);
  const [levelFilter, setLevelFilter] = React.useState<LogLevel | "all">("all");
  const [stageOnly, setStageOnly] = React.useState(false);
  const [autoScroll, setAutoScroll] = React.useState(true);
  const [cancelOpen, setCancelOpen] = React.useState(false);
  const [rejectOpen, setRejectOpen] = React.useState(false);
  const [approvalNote, setApprovalNote] = React.useState("");
  const [rejectNote, setRejectNote] = React.useState("");
  const [editTarget, setEditTarget] = React.useState<Innovation | null>(null);
  const [editTitle, setEditTitle] = React.useState("");
  const [editClaim, setEditClaim] = React.useState("");
  const [editEquation, setEditEquation] = React.useState("");
  const [editHint, setEditHint] = React.useState("");
  const [editHyper, setEditHyper] = React.useState("{}");
  const [editLevel, setEditLevel] = React.useState("A");
  const [editError, setEditError] = React.useState("");
  const [editOpen, setEditOpen] = React.useState(false);

  const logBoxRef = React.useRef<HTMLDivElement | null>(null);
  const sseLogDedupe = React.useRef<Set<string>>(new Set());
  const invalidateTimer = React.useRef<number | null>(null);
  const currentStageRef = React.useRef<string>("");
  const logCounter = React.useRef(0);

  const projectQuery = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => api.get<Project>(`/api/v1/projects/${projectId}`),
  });
  const project = projectQuery.data;
  const runId = project?.latest_run?.id ?? null;
  const runQuery = useQuery({
    queryKey: ["run", runId],
    queryFn: () => api.get<Run>(`/api/v1/runs/${runId}`),
    enabled: Boolean(runId),
    refetchInterval: (query) => {
      const current = query.state.data as Run | undefined;
      return current && ACTIVE_RUN_STATUSES.has(current.status) ? 3000 : false;
    },
  });
  const run = runQuery.data;
  const innovationsQuery = useQuery({
    queryKey: ["innovations", projectId],
    queryFn: () => api.get<Innovation[]>(`/api/v1/projects/${projectId}/innovations`),
  });
  const innovations = innovationsQuery.data || [];

  React.useEffect(() => {
    currentStageRef.current = run?.current_stage || "";
  }, [run?.current_stage]);

  React.useEffect(() => {
    setLogs([]);
    setSelectedKey(null);
    sseLogDedupe.current.clear();
    setLevelFilter("all");
    setStageOnly(false);
    setCancelOpen(false);
    setRejectOpen(false);
    setApprovalNote("");
    setRejectNote("");
  }, [runId]);

  React.useEffect(() => {
    if (!run || selectedKey) return;
    const preferred =
      run.stages.find((stage) => ["running", "waiting_human", "failed", "exhausted"].includes(stage.status))?.key ||
      run.current_stage ||
      run.stages[0]?.key ||
      null;
    if (preferred) setSelectedKey(preferred);
  }, [run, selectedKey]);

  React.useEffect(() => {
    return () => {
      if (invalidateTimer.current) window.clearTimeout(invalidateTimer.current);
    };
  }, []);

  const scheduleInvalidate = React.useCallback(() => {
    if (!runId || invalidateTimer.current) return;
    invalidateTimer.current = window.setTimeout(() => {
      invalidateTimer.current = null;
      queryClient.invalidateQueries({ queryKey: ["run", runId] });
      queryClient.invalidateQueries({ queryKey: ["project", projectId] });
      queryClient.invalidateQueries({ queryKey: ["projects"] });
    }, 380);
  }, [projectId, queryClient, runId]);

  const handleRunEvent = React.useCallback(
    (event: RunEvent) => {
      const { type, payload, id } = event;
      const ts = String(payload._ts || new Date().toISOString());
      const sseId = id || `${type}:${ts}`;
      const addLog = (entry: Omit<LogEntry, "key" | "ts">) => {
        if (sseLogDedupe.current.has(sseId)) return;
        sseLogDedupe.current.add(sseId);
        if (sseLogDedupe.current.size > 7000) {
          sseLogDedupe.current = new Set(Array.from(sseLogDedupe.current).slice(-3000));
        }
        logCounter.current += 1;
        const row: LogEntry = { key: `${sseId}:${logCounter.current}`, ts, ...entry };
        setLogs((current) => {
          const next = [...current, row];
          return next.length > 5000 ? next.slice(next.length - 5000) : next;
        });
      };
      const stage = String(payload.stage || "");
      switch (type) {
        case "stage.log":
          addLog({ level: toLogLevel(payload.level), stage, text: String(payload.text || "") });
          break;
        case "agent.event": {
          if (payload.kind === "tool_call") {
            const callStage = String(payload.stage || currentStageRef.current || "");
            const err = payload.error ? ` · ${String(payload.error)}` : "";
            addLog({
              level: "tool",
              stage: callStage,
              text: `[tool] ${String(payload.server || "")}/${String(payload.tool || "")} · ${String(payload.status || "")} · ${String(payload.ms ?? 0)}ms${err}`,
            });
          } else if (payload.kind === "message" && payload.text) {
            addLog({ level: "info", stage: String(currentStageRef.current || ""), text: String(payload.text) });
          } else if (payload.kind === "file_change") {
            addLog({
              level: "info",
              stage: String(currentStageRef.current || ""),
              text: `文件变更：${Array.isArray(payload.files) ? payload.files.join(", ") : "见产物"}（+${String(payload.additions ?? 0)} 行）`,
            });
          }
          break;
        }
        case "stage.started":
          addLog({
            level: "info",
            stage,
            text: `▶ 开始 ${stage}${payload.name ? ` · ${String(payload.name)}` : ""}（第 ${String(payload.attempt ?? 1)} 次尝试）`,
          });
          break;
        case "stage.completed":
          addLog({ level: "info", stage, text: `✓ 完成 ${stage}${payload.name ? ` · ${String(payload.name)}` : ""}` });
          break;
        case "stage.failed":
          addLog({
            level: "error",
            stage,
            text: `✗ 失败 ${stage}：${String(payload.error || "未知错误")}${payload.hint ? ` · 建议：${String(payload.hint)}` : ""}`,
          });
          break;
        case "stage.skipped":
          addLog({ level: "warn", stage, text: `跳过 ${stage}：${String(payload.reason || "无说明")}` });
          break;
        case "stage.progress":
          addLog({ level: "info", stage, text: `进度 ${stage} · ${String(payload.progress ?? "")}` });
          break;
        case "approval.requested":
          addLog({ level: "warn", stage: String(payload.gate || ""), text: `等待人工审批 ${String(payload.gate || "")}：请查看右侧审批卡` });
          break;
        case "approval.decided":
          addLog({ level: "info", stage: String(payload.gate || ""), text: `审批 ${String(payload.gate || "")} → ${String(payload.decision || "")}${payload.note ? ` · ${String(payload.note)}` : ""}` });
          break;
        case "repair.recorded":
          addLog({
            level: "warn",
            stage: String(payload.stage || ""),
            text: `自愈 ${String(payload.level || "")} · ${String(payload.category || "")}：${String(payload.action || "")}（${String(payload.outcome || "")}）`,
          });
          break;
        case "run.started":
          addLog({ level: "info", stage: "", text: `Run ${runId || ""} 开始运行` });
          break;
        case "run.finished":
          addLog({
            level: payload.status === "succeeded" ? "info" : "error",
            stage: "",
            text: `Run 结束：${String(payload.status || "")}${payload.error ? ` · ${String(payload.error)}` : ""}`,
          });
          break;
        case "experiment.status": {
          if (payload.status === "failed" || payload.status === "canceled") {
            addLog({
              level: "error",
              stage: "S8",
              text: `实验 ${String(payload.variant || "")}/${String(payload.dataset || "")}/seed ${String(payload.seed ?? "")} ${String(payload.status)}：${String(payload.error || "")}`,
            });
          }
          break;
        }
        default:
          break;
      }
      if (type !== "stage.log") scheduleInvalidate();
    },
    [runId, scheduleInvalidate],
  );

  const streamState = useRunEvents(runId, handleRunEvent);

  const startRunMutation = useMutation({
    mutationFn: () => api.post<{ run_id: string }>("/api/v1/runs", { project_id: projectId }),
    onSuccess: (data) => {
      toast.push("流水线已启动", "success");
      queryClient.invalidateQueries({ queryKey: ["project", projectId] });
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      queryClient.invalidateQueries({ queryKey: ["run", data.run_id] });
    },
    onError: (error) => toast.push(errorMessage(error), "error"),
  });

  const cancelMutation = useMutation({
    mutationFn: () => api.post<Run>(`/api/v1/runs/${runId}/cancel`),
    onSuccess: () => {
      setCancelOpen(false);
      toast.push("运行已取消", "success");
      queryClient.invalidateQueries({ queryKey: ["run", runId] });
      queryClient.invalidateQueries({ queryKey: ["project", projectId] });
    },
    onError: (error) => toast.push(errorMessage(error), "error"),
  });

  const resumeMutation = useMutation({
    mutationFn: () => api.post<{ run_id: string }>(`/api/v1/runs/${runId}/resume`),
    onSuccess: () => {
      toast.push("已从失败阶段续跑", "success");
      queryClient.invalidateQueries({ queryKey: ["run", runId] });
      queryClient.invalidateQueries({ queryKey: ["project", projectId] });
    },
    onError: (error) => toast.push(errorMessage(error), "error"),
  });

  const approvalMutation = useMutation({
    mutationFn: ({ decision, note, hunkDecisions }: { decision: "accept" | "reject"; note: string; hunkDecisions?: Record<string, string> }) =>
      api.post(`/api/v1/runs/${runId}/approvals`, {
        decision,
        note,
        hunk_decisions: hunkDecisions || {},
      }),
    onSuccess: (_data, variables) => {
      if (variables.decision === "reject") {
        setRejectOpen(false);
        setRejectNote("");
      } else {
        setApprovalNote("");
      }
      toast.push(variables.decision === "accept" ? "审批已提交，流水线继续" : "已驳回并回流意见", "success");
      queryClient.invalidateQueries({ queryKey: ["run", runId] });
      queryClient.invalidateQueries({ queryKey: ["project", projectId] });
    },
    onError: (error) => toast.push(errorMessage(error), "error"),
  });

  const editMutation = useMutation({
    mutationFn: (payload: { id: string; body: Record<string, unknown> }) =>
      api.patch<Innovation>(`/api/v1/innovations/${payload.id}`, payload.body),
    onSuccess: () => {
      setEditOpen(false);
      setEditTarget(null);
      toast.push("创新点卡片已更新", "success");
      queryClient.invalidateQueries({ queryKey: ["innovations", projectId] });
      queryClient.invalidateQueries({ queryKey: ["run", runId] });
    },
    onError: (error) => setEditError(errorMessage(error)),
  });

  const filteredLogs = React.useMemo(
    () =>
      logs.filter(
        (entry) =>
          (levelFilter === "all" || entry.level === levelFilter) &&
          (!stageOnly || (selectedKey && entry.stage === selectedKey)),
      ),
    [levelFilter, logs, selectedKey, stageOnly],
  );

  React.useEffect(() => {
    if (autoScroll && logBoxRef.current) {
      logBoxRef.current.scrollTop = logBoxRef.current.scrollHeight;
    }
  }, [autoScroll, filteredLogs.length]);

  const openEdit = (innovation: Innovation) => {
    setEditTarget(innovation);
    setEditTitle(innovation.title);
    setEditClaim(innovation.claim);
    setEditEquation(innovation.equation);
    setEditHint(innovation.module_hint);
    setEditHyper(JSON.stringify(innovation.hyper || {}, null, 2));
    setEditLevel(innovation.level || "A");
    setEditError("");
    setEditOpen(true);
  };

  const saveEdit = () => {
    if (!editTarget) return;
    let hyper: unknown;
    try {
      hyper = JSON.parse(editHyper || "{}");
    } catch {
      setEditError("超参必须是合法 JSON 对象");
      return;
    }
    if (!hyper || typeof hyper !== "object" || Array.isArray(hyper)) {
      setEditError("超参必须是 JSON 对象");
      return;
    }
    if (!editTitle.trim() || !editClaim.trim()) {
      setEditError("标题与主张不能为空");
      return;
    }
    setEditError("");
    editMutation.mutate({
      id: editTarget.id,
      body: {
        title: editTitle.trim(),
        claim: editClaim.trim(),
        equation: editEquation,
        module_hint: editHint.trim(),
        hyper,
        level: editLevel,
      },
    });
  };

  if (projectQuery.isLoading) {
    return (
      <div className="space-y-5">
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-9 w-2/5" />
        <div className="grid gap-5 xl:grid-cols-12">
          <Skeleton className="h-[480px] xl:col-span-8" />
          <Skeleton className="h-[480px] xl:col-span-4" />
        </div>
      </div>
    );
  }

  if (projectQuery.isError || !project) {
    return (
      <EmptyState
        icon={<AlertTriangle className="h-5 w-5" />}
        title="项目加载失败"
        description={projectQuery.isError ? errorMessage(projectQuery.error) : "项目不存在或已被删除。"}
        action={
          <div className="flex gap-2">
            <Button variant="secondary" onClick={() => router.push("/")}>
              返回项目空间
            </Button>
            <Button variant="primary" onClick={() => projectQuery.refetch()}>
              重新加载
            </Button>
          </div>
        }
      />
    );
  }

  const active = run ? ACTIVE_RUN_STATUSES.has(run.status) : false;
  const terminal = run ? TERMINAL_RUN_STATUSES.has(run.status) : false;
  const hasPatch = Boolean(run?.artifacts.some((artifact) => artifact.kind === "patch"));
  const hasReport = Boolean(run?.artifacts.some((artifact) => artifact.kind === "report_bundle"));
  const selectedStage = run?.stages.find((stage) => stage.key === selectedKey) || null;
  const selectedMeta = STAGES.find((stage) => stage.key === selectedKey) || null;
  const pending = run?.pending_approval || null;
  const grade = run?.grade || "";
  const budgetUsage = run && run.budget.usd > 0 ? run.spent.usd / run.budget.usd : 0;
  const gpuUsage = run && run.budget.gpu_hours > 0 ? run.spent.gpu_hours / run.budget.gpu_hours : 0;
  const tokenUsage = run && run.budget.max_tokens > 0 ? run.spent.tokens / run.budget.max_tokens : 0;

  const stageOutput = stageSummary(selectedStage);
  const hint = typeof selectedStage?.output?.hint === "string" ? selectedStage.output.hint : "";
  const flowLabel = run ? (run.status === "waiting_human" ? "等待人工审批" : active ? "流水线运行中" : run.status === "succeeded" ? "流水线已完成" : "流水线已结束") : "尚未启动";

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-5">
        <div className="flex items-center justify-between gap-3">
          <Link href="/" className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 transition hover:text-teal-700">
            <ChevronLeft className="h-3.5 w-3.5" />
            项目空间
          </Link>
          <span className="font-mono text-[10px] text-slate-400">{project.id}</span>
        </div>

        <div className="flex flex-col gap-5 xl:flex-row xl:items-start xl:justify-between">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={project.scenario === "demo" ? "success" : "info"}>
                {project.scenario === "demo" ? "内置演示" : "自定义论文"}
              </Badge>
              {run ? (
                <Badge tone={STATUS_TONE[run.status] || "neutral"} dot pulse={run.status === "running"}>
                  {STATUS_LABEL[run.status] || run.status}
                </Badge>
              ) : (
                <Badge tone="neutral">尚未运行</Badge>
              )}
              {grade ? <Badge tone={LEVEL_TONE[grade] || "neutral"}>可复现性 {grade}</Badge> : null}
              <span className="text-[11px] text-slate-400">{flowLabel}</span>
            </div>
            <h1 className="mt-3 text-[26px] font-semibold leading-tight tracking-tight text-slate-900">
              {project.title}
            </h1>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-500">
              {project.description || project.paper?.title || "从论文到可复现实验的完整流水线。"}
            </p>
            {project.paper?.title ? (
              <p className="mt-1.5 flex items-start gap-1.5 text-xs leading-5 text-slate-400">
                <FileText className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span className="line-clamp-1">{project.paper.title}</span>
              </p>
            ) : null}
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-2">
            {hasPatch ? (
              <Button variant="secondary" onClick={() => router.push(`/p/${projectId}/review`)}>
                <GitCompareArrows className="h-4 w-4" />
                审阅代码
              </Button>
            ) : null}
            <Button variant="secondary" onClick={() => router.push(`/p/${projectId}/experiments`)}>
              <BarChart3 className="h-4 w-4" />
              实验矩阵
            </Button>
            {hasReport ? (
              <Button variant="secondary" onClick={() => router.push(`/p/${projectId}/report`)}>
                <FileCode2 className="h-4 w-4" />
                复现报告
              </Button>
            ) : null}
            {!run ? (
              <Button variant="primary" loading={startRunMutation.isPending} onClick={() => startRunMutation.mutate()}>
                <Play className="h-4 w-4" />
                启动运行
              </Button>
            ) : active ? (
              <Button variant="dangerGhost" onClick={() => setCancelOpen(true)}>
                <Square className="h-3.5 w-3.5" />
                取消运行
              </Button>
            ) : run.status === "failed" ? (
              <>
                <Button variant="primary" loading={resumeMutation.isPending} onClick={() => resumeMutation.mutate()}>
                  <RotateCcw className="h-4 w-4" />
                  从失败处续跑
                </Button>
                <Button variant="secondary" loading={startRunMutation.isPending} onClick={() => startRunMutation.mutate()}>
                  新建运行
                </Button>
              </>
            ) : (
              <Button variant="primary" loading={startRunMutation.isPending} onClick={() => startRunMutation.mutate()}>
                <Play className="h-4 w-4" />
                新建运行
              </Button>
            )}
          </div>
        </div>

        {run ? (
          <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 text-[11px] text-slate-400">
            <span className="flex items-center gap-1.5 font-mono text-slate-500">
              <Terminal className="h-3.5 w-3.5" />
              {run.id}
            </span>
            <span className="flex items-center gap-1.5">
              <Clock3 className="h-3.5 w-3.5" />
              创建于 {formatDateTime(run.created_at)}
            </span>
            {run.started_at ? <span>耗时 {formatDuration(run.started_at, run.finished_at)}</span> : null}
            <span>执行器：{run.execution_mode === "runner" ? "Local Runner" : "内置 Python"}</span>
            <span>{run.auto_approve ? "G1 / G2 自动通过" : "G1 / G2 需要人工审批"}</span>
            {run.status === "waiting_human" && run.current_stage ? <span>当前停在 {run.current_stage}</span> : null}
          </div>
        ) : null}
      </div>

      {!run ? (
        <div className="space-y-5">
          <Card className="p-8">
            <EmptyState
              icon={<Sparkles className="h-5 w-5" />}
              title="这条流水线还没有启动"
              description="启动后，确定性工作流会按 S0 → S9 推进；如果关闭了自动审批，流程会在 G1（创新点与预算）和 G2（代码审阅）停下等待你确认。"
              action={
                <Button variant="primary" size="lg" loading={startRunMutation.isPending} onClick={() => startRunMutation.mutate()}>
                  <Play className="h-4 w-4" />
                  启动流水线
                </Button>
              }
            />
            <div className="mx-auto mt-8 grid max-w-4xl grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
              {STAGES.map((stage) => (
                <div key={stage.key} className="rounded-xl border border-slate-100 bg-slate-50/60 px-3 py-2.5">
                  <span className={cn("font-mono text-[10px] font-semibold", stage.kind === "gate" ? "text-amber-600" : "text-teal-600")}>
                    {stage.key}
                  </span>
                  <p className="mt-0.5 text-xs font-medium text-slate-700">{stage.name}</p>
                </div>
              ))}
            </div>
          </Card>
        </div>
      ) : (
        <>
          <div className="grid gap-5 xl:grid-cols-12">
            <div className="min-w-0 space-y-5 xl:col-span-8">
              <Card className="overflow-hidden">
                <CardHeader
                  title="流水线 DAG"
                  description="点击任一节点查看阶段详情；虚线表示降级跳过，黄色脉冲表示等待人工审批。"
                  action={
                    <div className="flex items-center gap-2 text-[11px] text-slate-400">
                      {run.artifacts.some((artifact) => artifact.kind === "report_bundle") ? (
                        <span className="flex items-center gap-1 text-teal-700">
                          <CheckCircle2 className="h-3.5 w-3.5" /> 报告已生成
                        </span>
                      ) : null}
                      <span className="font-mono">{run.current_stage || "—"}</span>
                    </div>
                  }
                />
                <div className="border-t border-slate-100">
                  <RunDag stages={run.stages} selectedKey={selectedKey} onSelect={setSelectedKey} height={410} />
                </div>
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-slate-100 px-5 py-3 text-[10px] text-slate-400">
                  <span className="flex items-center gap-1.5"><i className="h-1.5 w-1.5 rounded-full bg-teal-600" /> 已成功</span>
                  <span className="flex items-center gap-1.5"><i className="h-1.5 w-1.5 rounded-full bg-sky-500" /> 运行中</span>
                  <span className="flex items-center gap-1.5"><i className="h-1.5 w-1.5 rounded-full bg-amber-500" /> 待审批</span>
                  <span className="flex items-center gap-1.5"><i className="h-1.5 w-1.5 rounded-full bg-rose-500" /> 失败</span>
                  <span className="flex items-center gap-1.5"><i className="h-1.5 w-1.5 rounded-full bg-slate-300" /> 待执行 / 已跳过</span>
                </div>
              </Card>

              <Card className="overflow-hidden">
                <div className="flex flex-col gap-3 border-b border-slate-100 px-5 pb-4 pt-5">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex items-center gap-3">
                      <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-900 text-white">
                        <Terminal className="h-4 w-4" />
                      </span>
                      <div>
                        <h2 className="text-sm font-semibold text-slate-900">实时日志</h2>
                        <p className="text-[11px] text-slate-400">
                          SSE 事件流 · {logs.length} 行 · 内存保留最近 5000 行
                        </p>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <Badge tone={streamState === "open" ? "success" : streamState === "error" ? "warn" : "neutral"} dot pulse={streamState === "open"}>
                        {SSE_STATE_LABEL[streamState]}
                      </Badge>
                      {filteredLogs.length ? (
                        <CopyButton
                          text={filteredLogs.map((entry) => `[${formatTime(entry.ts)}] ${entry.level.toUpperCase()}${entry.stage ? ` [${entry.stage}]` : ""} ${entry.text}`).join("\n")}
                          label="复制日志"
                        />
                      ) : null}
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex flex-wrap items-center gap-1">
                      {LOG_LEVELS.map((item) => (
                        <button
                          key={item.value}
                          type="button"
                          onClick={() => setLevelFilter(item.value)}
                          className={cn(
                            "rounded-md px-2.5 py-1 font-mono text-[10px] font-medium transition",
                            levelFilter === item.value
                              ? "bg-slate-900 text-white"
                              : "bg-slate-100 text-slate-500 hover:bg-slate-200 hover:text-slate-700",
                          )}
                        >
                          {item.label}
                        </button>
                      ))}
                      <span className="mx-1 h-4 w-px bg-slate-200" />
                      <button
                        type="button"
                        onClick={() => setStageOnly((value) => !value)}
                        className={cn(
                          "flex items-center gap-1 rounded-md border px-2.5 py-1 text-[10px] font-medium transition",
                          stageOnly ? "border-teal-200 bg-teal-50 text-teal-700" : "border-slate-200 bg-white text-slate-500 hover:bg-slate-50",
                        )}
                        title={selectedKey ? `只看 ${selectedKey} 的日志` : "先选择一个阶段"}
                      >
                        <ListFilter className="h-3 w-3" />
                        仅所选阶段{selectedKey ? ` · ${selectedKey}` : ""}
                      </button>
                    </div>
                    <label className="flex cursor-pointer items-center gap-2 text-[11px] text-slate-500">
                      <input type="checkbox" checked={autoScroll} onChange={(event) => setAutoScroll(event.target.checked)} className="h-3.5 w-3.5 accent-teal-700" />
                      自动滚动
                    </label>
                  </div>
                </div>
                <div ref={logBoxRef} className="h-[380px] overflow-y-auto bg-[#f8faf9] px-2 py-2 font-mono text-[11px] leading-5">
                  {filteredLogs.length === 0 ? (
                    <div className="flex h-full items-center justify-center text-center text-[11px] text-slate-400">
                      {streamState === "connecting" || streamState === "open" ? (
                        <span className="flex items-center gap-2"><Loader2 className="h-3.5 w-3.5 animate-spin" /> 等待事件…</span>
                      ) : (
                        "暂无日志"
                      )}
                    </div>
                  ) : (
                    filteredLogs.map((entry) => (
                      <div key={entry.key} className="group flex items-start gap-2 rounded-md px-2 py-[3px] transition hover:bg-white">
                        <span className="w-[58px] shrink-0 pt-px text-slate-400">{formatTime(entry.ts)}</span>
                        <span className={cn("w-[40px] shrink-0 rounded px-1 text-center text-[9px] font-semibold uppercase leading-4", LOG_LEVEL_BG[entry.level], LOG_LEVEL_STYLE[entry.level])}>
                          {entry.level}
                        </span>
                        {entry.stage ? <span className="w-[26px] shrink-0 text-teal-700">{entry.stage}</span> : <span className="w-[26px] shrink-0" />}
                        <span className="min-w-0 flex-1 whitespace-pre-wrap break-words text-slate-700">{entry.text}</span>
                      </div>
                    ))
                  )}
                </div>
              </Card>
            </div>

            <div className="min-w-0 space-y-5 xl:col-span-4">
              {pending ? (
                <Card className="overflow-hidden border-amber-200 shadow-[0_10px_30px_-18px_rgba(217,119,6,0.35)]">
                  <div className="flex items-start gap-3 bg-gradient-to-r from-amber-50 to-white px-5 py-4">
                    <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-amber-100 text-amber-700">
                      <AlertTriangle className="h-4 w-4" />
                    </span>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="text-sm font-semibold text-slate-900">{pending.gate} · {pending.gate === "G1" ? "确认创新点与预算" : "代码审阅"}</h2>
                        <Badge tone="warn" dot>需要你的决策</Badge>
                      </div>
                      <p className="mt-1 text-xs leading-5 text-slate-500">
                        {pending.payload?.message || (pending.gate === "G1" ? "请确认创新点范围、可复现性等级与预算。" : "请逐 hunk 审阅补丁与测试证据。")}
                      </p>
                    </div>
                  </div>
                  {pending.gate === "G1" ? (
                    <div className="space-y-4 px-5 py-4">
                      <div className="grid grid-cols-3 gap-2">
                        <div className="rounded-xl border border-slate-100 bg-slate-50/70 px-3 py-2.5">
                          <p className="text-[10px] text-slate-400">创新点</p>
                          <p className="mt-1 text-lg font-semibold tabular-nums text-slate-900">{pending.payload?.innovations?.length ?? innovations.length}</p>
                        </div>
                        <div className="rounded-xl border border-slate-100 bg-slate-50/70 px-3 py-2.5">
                          <p className="text-[10px] text-slate-400">矩阵任务</p>
                          <p className="mt-1 text-lg font-semibold tabular-nums text-slate-900">{pending.payload?.estimate?.matrix_tasks ?? "—"}</p>
                        </div>
                        <div className="rounded-xl border border-slate-100 bg-slate-50/70 px-3 py-2.5">
                          <p className="text-[10px] text-slate-400">预估 GPU·h</p>
                          <p className="mt-1 text-lg font-semibold tabular-nums text-slate-900">{pending.payload?.estimate?.estimated_gpu_hours ?? "—"}</p>
                        </div>
                      </div>
                      <div className="space-y-1.5">
                        <p className="text-[11px] font-medium text-slate-500">本次确认范围</p>
                        {(pending.payload?.innovations || []).map((item) => (
                          <div key={item.id} className="flex items-center justify-between gap-3 rounded-lg border border-slate-100 bg-white px-3 py-2 text-xs">
                            <span className="truncate font-medium text-slate-700">{item.title}</span>
                            <span className="flex shrink-0 items-center gap-1.5">
                              {item.module_hint ? <code className="rounded bg-teal-50 px-1.5 py-0.5 font-mono text-[10px] text-teal-700">{item.module_hint}</code> : null}
                              <Badge tone={LEVEL_TONE[item.level || ""] || "neutral"}>{item.level || "—"}</Badge>
                            </span>
                          </div>
                        ))}
                      </div>
                      <Textarea
                        label="审批备注（可选）"
                        placeholder="告诉智能体或后续审计者你确认了什么、还有哪些边界。"
                        value={approvalNote}
                        onChange={(event) => setApprovalNote(event.target.value)}
                        className="min-h-[78px] text-xs"
                      />
                      <div className="flex flex-wrap items-center gap-2">
                        <Button
                          variant="primary"
                          loading={approvalMutation.isPending}
                          onClick={() => approvalMutation.mutate({ decision: "accept", note: approvalNote.trim() || "确认创新点与预算" })}
                        >
                          <CheckCircle2 className="h-4 w-4" />
                          确认并继续
                        </Button>
                        <Button variant="dangerGhost" onClick={() => { setRejectNote(""); setRejectOpen(true); }}>
                          <XCircle className="h-3.5 w-3.5" />
                          驳回
                        </Button>
                      </div>
                      <p className="text-[11px] leading-5 text-slate-400">
                        需要修改卡片？在下方创新点卡片点击编辑图标，保存后再确认。
                      </p>
                    </div>
                  ) : (
                    <div className="space-y-4 px-5 py-4">
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <Badge tone={pending.payload?.test_summary?.passed ? "success" : "warn"} dot>
                          测试证据 {pending.payload?.test_summary?.passed ? "全部通过" : "需要确认"}
                        </Badge>
                        <span className="text-slate-500">{pending.payload?.files?.length ?? 0} 个文件</span>
                        {typeof pending.payload?.changeset?.why === "string" ? <span className="truncate text-slate-400">· {pending.payload.changeset.why}</span> : null}
                      </div>
                      <Button variant="primary" className="w-full" onClick={() => router.push(`/p/${projectId}/review`)}>
                        <GitCompareArrows className="h-4 w-4" />
                        进入代码审阅，逐 hunk 检查
                      </Button>
                      <p className="text-[11px] leading-5 text-slate-400">
                        批准或驳回都在审阅页完成。驳回意见会回流到 S6 的下一轮补丁生成。
                      </p>
                    </div>
                  )}
                </Card>
              ) : null}

              <Card className="p-5">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-400">Budget Ledger</p>
                    <h2 className="mt-1 text-sm font-semibold text-slate-900">花费与预算</h2>
                  </div>
                  <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-teal-50 text-teal-700">
                    <Coins className="h-4 w-4" />
                  </span>
                </div>
                <div className="mt-4 flex items-baseline gap-2">
                  <span className="text-[28px] font-semibold tabular-nums tracking-tight text-slate-900">{formatUsd(run.spent.usd, 3)}</span>
                  <span className="text-xs text-slate-400">/ {formatUsd(run.budget.usd, 2)}</span>
                </div>
                <Progress value={budgetUsage} tone={budgetUsage >= 1 ? "rose" : budgetUsage >= 0.8 ? "amber" : "teal"} className="mt-3" />
                <div className="mt-2 flex items-center justify-between text-[11px]">
                  <span className={cn(budgetUsage >= 1 ? "text-rose-600" : budgetUsage >= 0.8 ? "text-amber-600" : "text-slate-400")}>
                    {run.budget.usd > 0 ? `已使用 ${percent(budgetUsage)}${budgetUsage >= 0.8 ? " · 接近/超过上限" : ""}` : "未设置 USD 预算"}
                  </span>
                  <span className="font-mono text-slate-400">cost_ledger</span>
                </div>
                <div className="mt-4 space-y-0.5 border-t border-slate-100 pt-2">
                  <InfoRow label="GPU 时间" mono>
                    {run.spent.gpu_hours.toFixed(3)} / {run.budget.gpu_hours} h
                  </InfoRow>
                  <div className="px-0 pb-1">
                    <Progress value={gpuUsage} tone={gpuUsage >= 1 ? "rose" : gpuUsage >= 0.8 ? "amber" : "slate"} />
                  </div>
                  <InfoRow label="Token" mono>
                    {formatNumber(run.spent.tokens)} / {formatNumber(run.budget.max_tokens)}
                  </InfoRow>
                  <div>
                    <Progress value={tokenUsage} tone={tokenUsage >= 1 ? "rose" : "slate"} />
                  </div>
                </div>
              </Card>

              <Card className="overflow-hidden">
                <CardHeader
                  title={selectedMeta ? `${selectedMeta.key} · ${selectedMeta.name}` : "阶段详情"}
                  description={selectedMeta?.description || "选择一个 DAG 节点查看该阶段的输入、产出与失败诊断。"}
                  className="pb-4"
                  action={
                    selectedStage ? (
                      <Badge tone={STATUS_TONE[selectedStage.status] || "neutral"} dot>
                        {STATUS_LABEL[selectedStage.status] || selectedStage.status}
                      </Badge>
                    ) : null
                  }
                />
                <div className="border-t border-slate-100 px-5 py-4">
                  {selectedStage ? (
                    <div className="space-y-4">
                      <div className="grid grid-cols-2 gap-2">
                        <div className="rounded-lg bg-slate-50 px-3 py-2">
                          <p className="text-[10px] text-slate-400">尝试次数</p>
                          <p className="mt-0.5 font-mono text-xs font-semibold text-slate-800">{selectedStage.attempts_count}</p>
                        </div>
                        <div className="rounded-lg bg-slate-50 px-3 py-2">
                          <p className="text-[10px] text-slate-400">阶段耗时</p>
                          <p className="mt-0.5 font-mono text-xs font-semibold text-slate-800">{formatDuration(selectedStage.started_at, selectedStage.ended_at)}</p>
                        </div>
                        <div className="rounded-lg bg-slate-50 px-3 py-2">
                          <p className="text-[10px] text-slate-400">开始</p>
                          <p className="mt-0.5 font-mono text-[11px] font-medium text-slate-700">{formatDateTime(selectedStage.started_at)}</p>
                        </div>
                        <div className="rounded-lg bg-slate-50 px-3 py-2">
                          <p className="text-[10px] text-slate-400">运行 ID</p>
                          <p className="mt-0.5 truncate font-mono text-[11px] font-medium text-slate-700">{run.id}</p>
                        </div>
                      </div>

                      {selectedStage.status === "running" ? (
                        <div>
                          <div className="mb-1.5 flex items-center justify-between text-[11px] text-slate-500">
                            <span className="flex items-center gap-1.5"><Loader2 className="h-3.5 w-3.5 animate-spin text-sky-600" /> 阶段执行中</span>
                            <span className="font-mono">{Math.round((selectedStage.progress || 0) * 100)}%</span>
                          </div>
                          <Progress value={selectedStage.progress || 0} />
                        </div>
                      ) : null}

                      {selectedStage.error ? (
                        <div className="rounded-xl border border-rose-200 bg-rose-50/70 px-3.5 py-3">
                          <div className="flex items-center gap-2 text-xs font-semibold text-rose-800">
                            <XCircle className="h-4 w-4" /> 失败原因
                          </div>
                          <p className="mt-1.5 break-words text-xs leading-5 text-rose-700">{selectedStage.error}</p>
                          {selectedStage.error_category ? (
                            <p className="mt-1 font-mono text-[10px] text-rose-500">category: {selectedStage.error_category}</p>
                          ) : null}
                        </div>
                      ) : null}
                      {hint ? (
                        <div className="rounded-xl border border-amber-200 bg-amber-50/70 px-3.5 py-3 text-xs leading-5 text-amber-900/85">
                          <span className="flex items-center gap-1.5 font-semibold text-amber-800"><Info className="h-3.5 w-3.5" /> 下一步建议</span>
                          <p className="mt-1">{hint}</p>
                        </div>
                      ) : null}
                      {selectedStage.status === "skipped" && selectedStage.output?.reason ? (
                        <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-3 text-xs leading-5 text-slate-600">
                          <span className="font-medium text-slate-700">跳过原因：</span>
                          {String(selectedStage.output.reason)}
                        </div>
                      ) : null}

                      {stageOutput.length ? (
                        <div className="divide-y divide-slate-100">
                          {stageOutput.map((row) => (
                            <InfoRow key={row.label} label={row.label} mono={row.mono}>
                              {row.value}
                            </InfoRow>
                          ))}
                        </div>
                      ) : (
                        <p className="text-xs leading-5 text-slate-400">该阶段尚未产出结构化结果。</p>
                      )}
                      {selectedStage.status === "failed" && run.status === "failed" ? (
                        <Button variant="primary" className="w-full" loading={resumeMutation.isPending} onClick={() => resumeMutation.mutate()}>
                          <RotateCcw className="h-4 w-4" />
                          从失败处续跑
                        </Button>
                      ) : null}
                    </div>
                  ) : (
                    <p className="text-xs leading-5 text-slate-400">点击 DAG 中的任一节点，查看该阶段的状态、尝试次数、错误与下一步建议。</p>
                  )}
                </div>
              </Card>
            </div>
          </div>

          <Card className="overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">论文创新点卡片</h2>
                <p className="mt-0.5 text-[11px] text-slate-400">
                  共 {innovations.length} 个；每张卡片都带页码、公式、超参与可审计来源。G1 确认前可修改。
                </p>
              </div>
              {project.paper?.pdf_url ? (
                <a href={project.paper.pdf_url} target="_blank" rel="noreferrer" className="text-xs font-medium text-teal-700 hover:underline">
                  查看论文 PDF
                </a>
              ) : null}
            </div>
            <div className="p-5">
              {innovationsQuery.isLoading ? (
                <div className="grid gap-4 lg:grid-cols-2">
                  <Skeleton className="h-56" />
                  <Skeleton className="h-56" />
                </div>
              ) : innovations.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-200 px-4 py-8 text-center text-xs text-slate-400">
                  S2 完成后，创新点卡片会出现在这里。如果流程在 G1 等待，刷新或检查日志中的 S2 状态。
                </div>
              ) : (
                <div className="grid gap-4 lg:grid-cols-2">
                  {innovations.map((innovation) => (
                    <InnovationCard key={innovation.id} innovation={innovation} onEdit={openEdit} />
                  ))}
                </div>
              )}
            </div>
          </Card>

          <div className="grid gap-5 lg:grid-cols-2">
            <Card className="overflow-hidden">
              <CardHeader title="产物与证据" description="内容寻址存储；下载链接为短期签名 URL。" className="pb-4" />
              <div className="border-t border-slate-100 px-5 py-3">
                {run.artifacts.length ? (
                  <div className="max-h-72 space-y-1 overflow-y-auto pr-1">
                    {[...run.artifacts].reverse().map((artifact) => (
                      <div key={artifact.id} className="flex items-center justify-between gap-3 rounded-lg px-2 py-1.5 text-xs transition hover:bg-slate-50">
                        <span className="flex min-w-0 items-center gap-2">
                          <FileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                          <span className="truncate font-mono text-[10px] text-slate-600">{artifact.name}</span>
                          <span className="shrink-0 text-[10px] text-slate-400">{formatFileSize(artifact.size)}</span>
                        </span>
                        {artifact.download_url ? (
                          <a href={artifact.download_url} target="_blank" rel="noreferrer" className="shrink-0 text-[11px] font-medium text-teal-700 hover:underline">
                            下载
                          </a>
                        ) : null}
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="py-4 text-center text-xs text-slate-400">暂无产物。</p>
                )}
              </div>
            </Card>
            <Card className="overflow-hidden">
              <CardHeader
                title="审批与自愈记录"
                description="G1 / G2 决策会进入审计；自愈记录会标注是否真正恢复。"
                className="pb-4"
              />
              <div className="border-t border-slate-100 px-5 py-4">
                <div className="space-y-2">
                  {run.approvals.length ? (
                    [...run.approvals].reverse().map((approval) => (
                      <div key={approval.id} className="flex items-start justify-between gap-3 rounded-lg border border-slate-100 px-3 py-2.5">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-[10px] font-semibold text-slate-500">{approval.gate}</span>
                            <Badge tone={STATUS_TONE[approval.status] || "neutral"}>{STATUS_LABEL[approval.status] || approval.status}</Badge>
                          </div>
                          <p className="mt-1 line-clamp-2 text-xs text-slate-600">{approval.note || "（无备注）"}</p>
                        </div>
                        <span className="shrink-0 font-mono text-[10px] text-slate-400">{formatDateTime(approval.decided_at || approval.requested_at)}</span>
                      </div>
                    ))
                  ) : (
                    <p className="py-2 text-xs text-slate-400">尚未到达人工 Gate。</p>
                  )}
                </div>
                {run.repairs.length ? (
                  <div className="mt-4 border-t border-slate-100 pt-4">
                    <p className="mb-2 text-[11px] font-semibold text-slate-500">自愈记录</p>
                    <div className="space-y-2">
                      {[...run.repairs].reverse().map((repair) => (
                        <div key={repair.id} className="flex items-start gap-3 rounded-lg border border-slate-100 px-3 py-2.5">
                          <span className="mt-0.5 rounded bg-amber-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-700">{repair.level}</span>
                          <div className="min-w-0 flex-1">
                            <p className="text-xs font-medium text-slate-700">
                              {repair.stage_key} · {repair.category} · {String(repair.plan?.action || "")}
                            </p>
                            <p className="mt-0.5 line-clamp-2 text-[11px] leading-4 text-slate-400">{repair.diagnosis}</p>
                          </div>
                          <Badge tone={repair.outcome === "recovered" ? "success" : repair.outcome === "escalated" ? "danger" : "warn"}>
                            {repair.outcome === "recovered" ? "已恢复" : repair.outcome === "escalated" ? "转人工" : "重试中"}
                          </Badge>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : null}
              </div>
            </Card>
          </div>
        </>
      )}

      <Dialog
        open={cancelOpen}
        onClose={() => setCancelOpen(false)}
        title="取消本次运行？"
        description="未完成的阶段会被标记为已取消，正在执行的任务会尽快停止。已产生的产物仍保留，可之后新建运行重新开始。"
        size="sm"
        footer={
          <>
            <Button variant="ghost" onClick={() => setCancelOpen(false)}>继续运行</Button>
            <Button variant="danger" loading={cancelMutation.isPending} onClick={() => cancelMutation.mutate()}>
              <Square className="h-3.5 w-3.5" />
              确认取消
            </Button>
          </>
        }
      >
        <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs leading-5 text-slate-600">
          运行 <span className="font-mono text-slate-800">{run?.id}</span> 当前处于 <span className="font-medium">{run?.current_stage || "—"}</span> 阶段。
        </div>
      </Dialog>

      <Dialog
        open={rejectOpen}
        onClose={() => setRejectOpen(false)}
        title="驳回 G1 确认"
        description="驳回理由会进入审批记录，并帮助后续排查；本次运行会以 failed 终态结束。"
        size="sm"
        footer={
          <>
            <Button variant="ghost" onClick={() => setRejectOpen(false)}>取消</Button>
            <Button
              variant="danger"
              loading={approvalMutation.isPending}
              disabled={!rejectNote.trim()}
              onClick={() => approvalMutation.mutate({ decision: "reject", note: rejectNote.trim() })}
            >
              提交驳回
            </Button>
          </>
        }
      >
        <Textarea
          label="驳回理由"
          requiredMark
          placeholder="例如：第三个创新点证据不足，请人工补充后再继续；或预算过高，需要缩小矩阵。"
          value={rejectNote}
          onChange={(event) => setRejectNote(event.target.value)}
          autoFocus
        />
      </Dialog>

      <Dialog
        open={editOpen}
        onClose={() => setEditOpen(false)}
        title="编辑创新点卡片"
        description="卡片会在 G1 审批中使用；修改会记录到 audit_logs。"
        size="lg"
        footer={
          <>
            <Button variant="ghost" onClick={() => setEditOpen(false)}>取消</Button>
            <Button variant="primary" loading={editMutation.isPending} onClick={saveEdit}>
              保存修改
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          {editError ? (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">{editError}</div>
          ) : null}
          <Input label="标题" requiredMark value={editTitle} onChange={(event) => setEditTitle(event.target.value)} />
          <Textarea label="主张" requiredMark value={editClaim} onChange={(event) => setEditClaim(event.target.value)} className="min-h-[96px]" />
          <div className="grid gap-4 sm:grid-cols-[1fr_120px]">
            <Input label="模块提示" value={editHint} onChange={(event) => setEditHint(event.target.value)} />
            <Select label="可复现性等级" value={editLevel} onChange={(event) => setEditLevel(event.target.value)}>
              <option value="A">A · 可完全复现</option>
              <option value="B">B · 部分复现</option>
              <option value="C">C · 不可复现</option>
            </Select>
          </div>
          <Input label="公式" value={editEquation} onChange={(event) => setEditEquation(event.target.value)} className="font-mono text-xs" />
          <Textarea
            label="超参数 JSON"
            value={editHyper}
            onChange={(event) => setEditHyper(event.target.value)}
            className="min-h-[140px] font-mono text-xs"
          />
        </div>
      </Dialog>
    </div>
  );
}
