"use client";

import * as React from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { loader } from "@monaco-editor/react";
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckCircle2,
  ChevronLeft,
  Download,
  FileCode2,
  FileDiff,
  GitCompareArrows,
  Loader2,
  MessageSquare,
  RefreshCw,
  ShieldCheck,
  X,
  XCircle,
} from "lucide-react";

import {
  Badge,
  Button,
  Card,
  CardHeader,
  Dialog,
  EmptyState,
  Skeleton,
  Textarea,
  cn,
  useToast,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { STATUS_LABEL, STATUS_TONE } from "@/lib/constants";
import { shortHash } from "@/lib/format";
import type { DiffFile, DiffHunk, DiffTest, Project, Run, RunDiff } from "@/lib/types";

const DiffEditor = dynamic(
  () => import("@monaco-editor/react").then((mod) => mod.DiffEditor),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-[520px] items-center justify-center bg-slate-50 text-xs text-slate-400">
        <Loader2 className="mr-2 h-4 w-4 animate-spin" /> 正在加载 Monaco Diff 编辑器…
      </div>
    ),
  },
);

const TEST_LABELS: Record<string, string> = {
  assert_shape: "形状断言",
  assert_hyper: "超参核对",
  assert_numeric: "数值对齐",
  pytest: "Pytest 验收",
};

const FILE_STATUS_LABEL: Record<string, string> = {
  added: "新增",
  modified: "修改",
  deleted: "删除",
  renamed: "重命名",
};

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

function languageFor(path: string): string {
  if (path.endsWith(".py")) return "python";
  if (path.endsWith(".ts") || path.endsWith(".tsx")) return "typescript";
  if (path.endsWith(".js") || path.endsWith(".jsx")) return "javascript";
  if (path.endsWith(".json")) return "json";
  if (path.endsWith(".yaml") || path.endsWith(".yml")) return "yaml";
  if (path.endsWith(".md")) return "markdown";
  if (path.endsWith(".sh")) return "shell";
  if (path.endsWith(".go")) return "go";
  if (path.endsWith(".rs")) return "rust";
  return "plaintext";
}

function testSummaryLine(test: DiffTest): string {
  const detail = record(test.detail);
  if (test.name === "assert_shape") {
    const input = Array.isArray(detail.input_shape) ? `[${(detail.input_shape as unknown[]).join(", ")}]` : "—";
    const output = Array.isArray(detail.output_shape) ? `[${(detail.output_shape as unknown[]).join(", ")}]` : "—";
    return `${input} → ${output} · ${String(detail.dtype || "unknown")}`;
  }
  if (test.name === "assert_hyper") {
    const checks = record(detail.checks);
    const parts = Object.entries(checks).map(([key, value]) => {
      const c = record(value);
      return `${key}=${String(c.actual ?? "?")}`;
    });
    return parts.join(" · ") || "超参与论文一致";
  }
  if (test.name === "assert_numeric") {
    return `max|Δ| = ${String(detail.max_abs_delta ?? "—")} · atol = ${String(detail.atol ?? "—")}`;
  }
  if (test.name === "pytest") {
    return `${test.command || "pytest"}${test.duration_ms !== undefined ? ` · ${test.duration_ms} ms` : ""}`;
  }
  return test.passed ? "通过" : "未通过";
}

function HunkBlock({
  hunk,
  filePath,
  decision,
  onDecision,
}: {
  hunk: DiffHunk;
  filePath: string;
  decision: "accept" | "reject";
  onDecision: (value: "accept" | "reject") => void;
}) {
  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-3.5 py-2.5">
        <div className="min-w-0">
          <p className="truncate font-mono text-[10px] text-slate-400">{filePath}</p>
          <p className="mt-0.5 truncate font-mono text-[11px] text-slate-600">{hunk.header}</p>
        </div>
        <div className="flex shrink-0 items-center overflow-hidden rounded-lg border border-slate-200 bg-white text-[10px] font-medium">
          <button
            type="button"
            onClick={() => onDecision("accept")}
            className={cn(
              "flex items-center gap-1 px-2.5 py-1.5 transition",
              decision === "accept" ? "bg-teal-700 text-white" : "text-slate-500 hover:bg-slate-50",
            )}
          >
            {decision === "accept" ? <Check className="h-3 w-3" /> : null}
            接受
          </button>
          <button
            type="button"
            onClick={() => onDecision("reject")}
            className={cn(
              "flex items-center gap-1 border-l border-slate-200 px-2.5 py-1.5 transition",
              decision === "reject" ? "bg-rose-600 text-white" : "text-slate-500 hover:bg-slate-50",
            )}
          >
            {decision === "reject" ? <X className="h-3 w-3" /> : null}
            拒绝
          </button>
        </div>
      </div>
      <div className="overflow-x-auto">
        <div className="min-w-[560px] font-mono text-[11px] leading-[1.55]">
          {hunk.lines.map((line, index) => (
            <div
              key={`${hunk.id}-${index}`}
              className={cn(
                "grid grid-cols-[44px_44px_22px_minmax(0,1fr)]",
                line.kind === "add" && "bg-teal-50/70",
                line.kind === "del" && "bg-rose-50/70",
              )}
            >
              <span className="select-none border-r border-slate-100 px-1.5 text-right text-slate-300">{line.old_lineno ?? ""}</span>
              <span className="select-none border-r border-slate-100 px-1.5 text-right text-slate-300">{line.new_lineno ?? ""}</span>
              <span
                className={cn(
                  "select-none pl-1.5",
                  line.kind === "add" && "text-teal-700",
                  line.kind === "del" && "text-rose-600",
                  line.kind === "context" && "text-slate-300",
                )}
              >
                {line.kind === "add" ? "+" : line.kind === "del" ? "-" : " "}
              </span>
              <span className="whitespace-pre-wrap break-all pr-3 text-slate-700">{line.content || " "}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export default function ReviewPage() {
  const params = useParams<{ id: string }>();
  const projectId = params.id;
  const router = useRouter();
  const queryClient = useQueryClient();
  const toast = useToast();

  const [monacoReady, setMonacoReady] = React.useState(false);
  const [selectedPath, setSelectedPath] = React.useState<string | null>(null);
  const [hunkDecisions, setHunkDecisions] = React.useState<Record<string, "accept" | "reject">>({});
  const [rejectOpen, setRejectOpen] = React.useState(false);
  const [rejectNote, setRejectNote] = React.useState("");
  const [downloading, setDownloading] = React.useState(false);
  const decisionsRunRef = React.useRef<string | null>(null);
  const diffModelsRef = React.useRef<{
    original: { dispose: () => void } | null;
    modified: { dispose: () => void } | null;
  } | null>(null);

  React.useEffect(() => {
    // Configure the loader before mounting DiffEditor so Monaco is served from public/monaco/vs.
    loader.config({ paths: { vs: "/monaco/vs" } });
    setMonacoReady(true);
  }, []);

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
  });
  const run = runQuery.data;
  const diffQuery = useQuery({
    queryKey: ["diff", runId],
    queryFn: () => api.get<RunDiff>(`/api/v1/runs/${runId}/diff`),
    enabled: Boolean(runId),
  });
  const diff = diffQuery.data;

  const files = React.useMemo(() => diff?.files || [], [diff]);
  const allHunks = React.useMemo(() => files.flatMap((file) => file.hunks), [files]);
  const selectedFile = files.find((file) => file.path === selectedPath) || files[0] || null;
  const allAccepted = allHunks.every((hunk) => (hunkDecisions[hunk.id] || "accept") === "accept");
  const rejectedHunks = allHunks.filter((hunk) => hunkDecisions[hunk.id] === "reject").length;
  const pending = run?.pending_approval || null;
  const isG2Pending = Boolean(run?.status === "waiting_human" && pending?.gate === "G2");
  const lastG2 = run ? [...run.approvals].reverse().find((approval) => approval.gate === "G2") : undefined;

  React.useEffect(() => {
    if (!diff || !diff.available) return;
    if (decisionsRunRef.current === diff.run_id) return;
    decisionsRunRef.current = diff.run_id;
    const initial: Record<string, "accept" | "reject"> = {};
    for (const file of diff.files) {
      for (const hunk of file.hunks) initial[hunk.id] = "accept";
    }
    setHunkDecisions(initial);
    setSelectedPath(diff.files[0]?.path || null);
  }, [diff]);

  React.useEffect(() => {
    // @monaco-editor/react disposes its models *before* the diff widget. Monaco then
    // occasionally throws "TextModel got disposed before DiffEditorWidget model got reset"
    // on route changes. Keep the models until the widget is disposed, then release them.
    return () => {
      const models = diffModelsRef.current;
      diffModelsRef.current = null;
      if (!models) return;
      window.setTimeout(() => {
        if (models.modified && models.modified !== models.original) models.modified.dispose();
        models.original?.dispose();
      }, 50);
    };
  }, [selectedFile?.path]);

  const decisionPayload = React.useMemo(() => {
    const payload: Record<string, string> = {};
    for (const hunk of allHunks) payload[hunk.id] = hunkDecisions[hunk.id] || "accept";
    return payload;
  }, [allHunks, hunkDecisions]);

  const approvalMutation = useMutation({
    mutationFn: (variables: { decision: "accept" | "reject"; note: string }) =>
      api.post(`/api/v1/runs/${runId}/approvals`, {
        decision: variables.decision,
        note: variables.note,
        hunk_decisions: decisionPayload,
      }),
    onSuccess: (_data, variables) => {
      setRejectOpen(false);
      setRejectNote("");
      toast.push(variables.decision === "accept" ? "补丁已批准，流水线继续" : "已驳回，意见会回流到 S6", "success");
      queryClient.invalidateQueries({ queryKey: ["run", runId] });
      queryClient.invalidateQueries({ queryKey: ["project", projectId] });
      queryClient.invalidateQueries({ queryKey: ["diff", runId] });
      router.push(`/p/${projectId}`);
    },
    onError: (error) => toast.push(errorMessage(error), "error"),
  });

  const downloadPatch = async () => {
    if (!diff?.patch_artifact_id) return;
    setDownloading(true);
    try {
      const artifact = await api.get<{ download_url: string | null }>(`/api/v1/artifacts/${diff.patch_artifact_id}`);
      if (artifact.download_url) {
        window.open(artifact.download_url, "_blank", "noopener,noreferrer");
      } else {
        toast.push("产物下载链接不可用", "error");
      }
    } catch (error) {
      toast.push(errorMessage(error), "error");
    } finally {
      setDownloading(false);
    }
  };

  if (projectQuery.isLoading) {
    return (
      <div className="space-y-5">
        <Skeleton className="h-4 w-28" />
        <Skeleton className="h-12 w-1/2" />
        <div className="grid gap-4 md:grid-cols-4">
          {[0, 1, 2, 3].map((item) => (
            <Skeleton key={item} className="h-28" />
          ))}
        </div>
        <div className="grid gap-5 xl:grid-cols-[260px_1fr]">
          <Skeleton className="h-80" />
          <Skeleton className="h-[580px]" />
        </div>
      </div>
    );
  }

  if (projectQuery.isError || !project) {
    return (
      <EmptyState
        icon={<AlertTriangle className="h-5 w-5" />}
        title="项目加载失败"
        description={projectQuery.isError ? errorMessage(projectQuery.error) : "项目不存在。"}
        action={<Button variant="primary" onClick={() => projectQuery.refetch()}>重新加载</Button>}
      />
    );
  }

  if (diffQuery.isLoading || runQuery.isLoading) {
    return (
      <div className="space-y-5">
        <Skeleton className="h-4 w-28" />
        <Skeleton className="h-12 w-1/2" />
        <Skeleton className="h-[620px]" />
      </div>
    );
  }

  if (diffQuery.isError) {
    return (
      <EmptyState
        icon={<AlertTriangle className="h-5 w-5" />}
        title="补丁加载失败"
        description={errorMessage(diffQuery.error)}
        action={
          <div className="flex gap-2">
            <Button variant="secondary" onClick={() => router.push(`/p/${projectId}`)}>返回运行</Button>
            <Button variant="primary" onClick={() => diffQuery.refetch()}>重新加载</Button>
          </div>
        }
      />
    );
  }

  if (!runId || !run || !diff || !diff.available) {
    return (
      <div className="space-y-5">
        <Link href={`/p/${projectId}`} className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-teal-700">
          <ChevronLeft className="h-3.5 w-3.5" /> 返回运行
        </Link>
        <EmptyState
          icon={<FileDiff className="h-5 w-5" />}
          title={run ? "还没有可审阅的补丁" : "尚未启动运行"}
          description={
            diff?.message ||
            (pending?.gate === "G1"
              ? "当前停在 G1。请先回到运行页确认创新点与预算，S6 产出补丁后这里会自动出现审阅内容。"
              : "S6 完成后，补丁、测试证据与逐 hunk 审阅会出现在这里。")
          }
          action={
            <Button variant="primary" onClick={() => router.push(`/p/${projectId}`)}>
              返回运行详情
            </Button>
          }
        />
      </div>
    );
  }

  const patchFiles = files;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link href={`/p/${projectId}`} className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 transition hover:text-teal-700">
          <ChevronLeft className="h-3.5 w-3.5" />
          返回运行
        </Link>
        <span className="font-mono text-[10px] text-slate-400">{runId}</span>
      </div>

      <div className="flex flex-col gap-5 xl:flex-row xl:items-start xl:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="warn">G2 · 代码审阅</Badge>
            <Badge tone={STATUS_TONE[run.status] || "neutral"} dot pulse={run.status === "running"}>
              {STATUS_LABEL[run.status] || run.status}
            </Badge>
            {isG2Pending ? <span className="text-[11px] text-amber-600">等待你的逐 hunk 决策</span> : (
              <span className="text-[11px] text-slate-400">
                {lastG2
                  ? `最近决定：${lastG2.decision === "accept" ? "已批准" : lastG2.decision === "reject" ? "已驳回" : STATUS_LABEL[lastG2.status] || lastG2.status}`
                  : "只读视图"}
              </span>
            )}
          </div>
          <h1 className="mt-3 text-[28px] font-semibold tracking-tight text-slate-900">代码审阅</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-500">
            {project.title} · 逐文件、逐 hunk 检查智能体的改动。批准会放行到 S7 消融矩阵；驳回意见会回流到 S6 重新生成补丁。
          </p>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <Button variant="secondary" loading={downloading} onClick={downloadPatch}>
            <Download className="h-4 w-4" />
            下载补丁
          </Button>
          <Button variant="secondary" onClick={() => diffQuery.refetch()}>
            <RefreshCw className={cn("h-4 w-4", diffQuery.isFetching && "animate-spin")} />
            刷新
          </Button>
          {isG2Pending ? (
            <>
              <Button variant="dangerGhost" onClick={() => { setRejectNote(""); setRejectOpen(true); }}>
                <XCircle className="h-3.5 w-3.5" />
                驳回
              </Button>
              <Button
                variant="primary"
                disabled={!allAccepted || approvalMutation.isPending}
                loading={approvalMutation.isPending}
                title={!allAccepted ? "存在未接受的 hunk，请先处理或整体驳回" : "批准并进入消融矩阵"}
                onClick={() => approvalMutation.mutate({ decision: "accept", note: "逐 hunk 审阅通过" })}
              >
                <CheckCircle2 className="h-4 w-4" />
                批准并继续
              </Button>
            </>
          ) : null}
        </div>
      </div>

      {!isG2Pending && lastG2 ? (
        <div className="flex items-start gap-3 rounded-2xl border border-slate-200 bg-white px-4 py-3 text-xs leading-5 text-slate-500">
          {lastG2.status === "accepted" ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-teal-600" />
          ) : (
            <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-500" />
          )}
          <div>
            <p className="font-medium text-slate-700">
              G2 已{STATUS_LABEL[lastG2.status] || lastG2.status}
            </p>
            <p className="mt-0.5">{lastG2.note || "无备注"} · 当前为只读视图。</p>
          </div>
        </div>
      ) : null}

      {isG2Pending && !allAccepted ? (
        <div className="flex items-start gap-3 rounded-2xl border border-amber-200 bg-amber-50/70 px-4 py-3 text-xs leading-5 text-amber-900/85">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <div>
            <p className="font-medium text-amber-900">有 {rejectedHunks} 个 hunk 被标记为拒绝</p>
            <p className="mt-0.5">此时不能“批准并继续”。请改用「驳回」并填写理由，让智能体在下一轮处理这些改动。</p>
          </div>
        </div>
      ) : null}

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {diff.tests.length ? (
          diff.tests.map((test) => {
            const isPytest = test.name === "pytest";
            return (
              <Card key={test.name} className={cn("p-4", !test.passed && "border-rose-200")}>
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className={cn("flex h-8 w-8 items-center justify-center rounded-lg", test.passed ? "bg-teal-50 text-teal-700" : "bg-rose-50 text-rose-600")}>
                      {test.passed ? <ShieldCheck className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}
                    </span>
                    <div>
                      <p className="text-xs font-semibold text-slate-800">{TEST_LABELS[test.name] || test.name}</p>
                      <p className="mt-0.5 font-mono text-[10px] text-slate-400">{test.name}</p>
                    </div>
                  </div>
                  <Badge tone={test.passed ? "success" : "danger"}>{test.passed ? "通过" : "未通过"}</Badge>
                </div>
                <p className="mt-3 line-clamp-2 text-[11px] leading-5 text-slate-500">{testSummaryLine(test)}</p>
                {test.name === "assert_numeric" ? (
                  <p className="mt-1 truncate font-mono text-[10px] text-slate-400">
                    input_hash {shortHash(String(record(test.detail).reference_tensor_hash || record(test.detail).input_tensor_hash || "—"), 18)}
                  </p>
                ) : null}
                {isPytest && test.output ? (
                  <details className="mt-2">
                    <summary className="cursor-pointer text-[10px] font-medium text-teal-700">查看 pytest 输出</summary>
                    <pre className="mt-2 max-h-32 overflow-auto rounded-lg bg-slate-950 p-2.5 text-[10px] leading-4 text-slate-200">{test.output}</pre>
                  </details>
                ) : null}
              </Card>
            );
          })
        ) : (
          <Card className="p-4 md:col-span-2 xl:col-span-4">
            <div className="flex items-start gap-3 text-xs leading-5 text-slate-500">
              <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" />
              <span>这份补丁还没有测试证据。请谨慎批准；自定义仓库路径需要配置编码智能体和真实的 mcp-test 断言。</span>
            </div>
          </Card>
        )}
      </div>

      <Card className="overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">改动说明</h2>
            <p className="mt-0.5 text-xs leading-5 text-slate-500">{diff.changeset.why || "智能体未提供额外说明。"}</p>
          </div>
          {diff.changeset.risks ? (
            <div className="max-w-xl rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2 text-[11px] leading-5 text-amber-900/80">
              <span className="font-semibold">风险声明：</span>
              {diff.changeset.risks}
            </div>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 px-5 py-3 text-xs text-slate-500">
          <span className="flex items-center gap-1.5"><FileCode2 className="h-3.5 w-3.5 text-teal-600" /> {diff.files.length} 个文件</span>
          <span>+{diff.additions} 新增行</span>
          <span>-{diff.deletions} 删除行</span>
          <span>{allHunks.length} 个 hunk</span>
          {diff.changeset.files?.length ? (
            <span className="font-mono text-[10px] text-slate-400">
              {diff.changeset.files.join(" · ")}
            </span>
          ) : null}
        </div>
      </Card>

      <div className="grid gap-5 xl:grid-cols-[260px_minmax(0,1fr)]">
        <aside className="space-y-4">
          <Card className="overflow-hidden xl:sticky xl:top-8">
            <CardHeader title="改动文件" description="点击切换 Monaco Diff 视图" className="pb-3" />
            <div className="border-t border-slate-100 p-2">
              {patchFiles.map((file) => {
                const active = file.path === selectedFile?.path;
                const base = file.path.split("/").pop() || file.path;
                const dir = file.path.includes("/") ? file.path.slice(0, file.path.lastIndexOf("/")) : "";
                return (
                  <button
                    key={file.path}
                    type="button"
                    onClick={() => setSelectedPath(file.path)}
                    className={cn(
                      "group mb-1 w-full rounded-xl px-3 py-2.5 text-left transition",
                      active ? "bg-teal-50 ring-1 ring-teal-200" : "hover:bg-slate-50",
                    )}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className={cn("truncate text-xs font-medium", active ? "text-teal-900" : "text-slate-700")}>{base}</p>
                        {dir ? <p className="mt-0.5 truncate font-mono text-[10px] text-slate-400">{dir}</p> : null}
                      </div>
                      <span className={cn("mt-0.5 shrink-0 rounded px-1.5 py-0.5 text-[9px] font-semibold", file.status === "added" ? "bg-teal-100 text-teal-700" : file.status === "deleted" ? "bg-rose-100 text-rose-700" : "bg-sky-100 text-sky-700")}>
                        {FILE_STATUS_LABEL[file.status] || file.status}
                      </span>
                    </div>
                    <p className="mt-2 flex items-center gap-2 font-mono text-[10px]">
                      <span className="text-teal-700">+{file.added}</span>
                      <span className="text-rose-600">-{file.deleted}</span>
                      <span className="text-slate-300">·</span>
                      <span className="text-slate-400">{file.hunks.length} hunk</span>
                    </p>
                  </button>
                );
              })}
            </div>
            <div className="border-t border-slate-100 px-5 py-3">
              <div className="flex items-center justify-between text-[11px] text-slate-400">
                <span className="flex items-center gap-1.5"><CheckCircle2 className="h-3.5 w-3.5 text-teal-600" /> 已接受 {allHunks.length - rejectedHunks}</span>
                <span className="flex items-center gap-1.5"><XCircle className="h-3.5 w-3.5 text-rose-500" /> 已拒绝 {rejectedHunks}</span>
              </div>
            </div>
          </Card>
        </aside>

        <div className="min-w-0 space-y-5">
          <Card className="overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-3.5">
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-slate-900">{selectedFile?.path || "选择文件"}</p>
                <p className="mt-0.5 text-[11px] text-slate-400">
                  {selectedFile ? `${FILE_STATUS_LABEL[selectedFile.status] || selectedFile.status} · +${selectedFile.added} / -${selectedFile.deleted}` : "从左侧选择文件"}
                </p>
              </div>
              {selectedFile ? (
                <Badge tone="neutral">
                  <GitCompareArrows className="h-3 w-3" />
                  Monaco Diff
                </Badge>
              ) : null}
            </div>
            {selectedFile ? (
              selectedFile.is_binary ? (
                <div className="flex h-[520px] items-center justify-center text-xs text-slate-400">
                  二进制文件不可在 Diff 视图中展开，请下载补丁查看。
                </div>
              ) : monacoReady ? (
                <div className="bg-white">
                  <DiffEditor
                    key={selectedFile.path}
                    keepCurrentOriginalModel
                    keepCurrentModifiedModel
                    original={selectedFile.old_content}
                    modified={selectedFile.new_content}
                    language={languageFor(selectedFile.path)}
                    theme="vs"
                    height="540px"
                    loading={
                      <div className="flex h-[520px] items-center justify-center bg-slate-50 text-xs text-slate-400">
                        <Loader2 className="mr-2 h-4 w-4 animate-spin" /> 加载编辑器…
                      </div>
                    }
                    onMount={(editor) => {
                      diffModelsRef.current = {
                        original: editor.getOriginalEditor().getModel(),
                        modified: editor.getModifiedEditor().getModel(),
                      };
                    }}
                    options={{
                      readOnly: true,
                      renderSideBySide: true,
                      minimap: { enabled: false },
                      fontSize: 12,
                      lineNumbersMinChars: 3,
                      scrollBeyondLastLine: false,
                      wordWrap: "on",
                      automaticLayout: true,
                      fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
                      renderOverviewRuler: false,
                      overviewRulerLanes: 0,
                      glyphMargin: false,
                      folding: false,
                      ignoreTrimWhitespace: false,
                      padding: { top: 14, bottom: 14 },
                    }}
                  />
                </div>
              ) : (
                <div className="flex h-[520px] items-center justify-center text-xs text-slate-400">
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" /> 准备本地 Monaco 资产…
                </div>
              )
            ) : null}
          </Card>

          <Card className="overflow-hidden">
            <CardHeader
              title="逐 hunk 决策"
              description="默认接受全部 hunk。拒绝任意 hunk 后，“批准并继续”会被禁用，你需要驳回并说明理由。"
              className="pb-4"
              action={
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => {
                    const next: Record<string, "accept" | "reject"> = {};
                    for (const hunk of allHunks) next[hunk.id] = "accept";
                    setHunkDecisions(next);
                  }}
                >
                  全部接受
                </Button>
              }
            />
            <div className="space-y-5 border-t border-slate-100 px-5 py-5">
              {patchFiles.map((file) => (
                <div key={file.path}>
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <p className="truncate font-mono text-[11px] font-medium text-slate-600">{file.path}</p>
                    <span className="shrink-0 font-mono text-[10px] text-slate-400">{file.hunks.length} hunk</span>
                  </div>
                  <div className="space-y-3">
                    {file.hunks.map((hunk) => (
                      <HunkBlock
                        key={hunk.id}
                        hunk={hunk}
                        filePath={file.path}
                        decision={hunkDecisions[hunk.id] || "accept"}
                        onDecision={(value) => setHunkDecisions((current) => ({ ...current, [hunk.id]: value }))}
                      />
                    ))}
                    {!file.hunks.length ? (
                      <p className="rounded-xl border border-dashed border-slate-200 px-3 py-4 text-xs text-slate-400">该文件没有可审阅的 hunk。</p>
                    ) : null}
                  </div>
                </div>
              ))}
            </div>
          </Card>

          {isG2Pending ? (
            <Card className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <p className="text-sm font-semibold text-slate-900">审阅完成了吗？</p>
                <p className="mt-1 text-xs leading-5 text-slate-500">
                  {allAccepted
                    ? "全部 hunk 已接受。批准后 S7 会展开消融矩阵。"
                    : `有 ${rejectedHunks} 个 hunk 被拒绝；请驳回并填写原因，或先把它们改回接受。`}
                </p>
              </div>
              <div className="flex shrink-0 flex-wrap items-center gap-2">
                <Button variant="dangerGhost" onClick={() => { setRejectNote(""); setRejectOpen(true); }}>
                  <MessageSquare className="h-4 w-4" />
                  驳回并说明
                </Button>
                <Button
                  variant="primary"
                  disabled={!allAccepted}
                  loading={approvalMutation.isPending}
                  onClick={() => approvalMutation.mutate({ decision: "accept", note: "逐 hunk 审阅通过" })}
                >
                  <CheckCircle2 className="h-4 w-4" />
                  批准并继续
                </Button>
              </div>
            </Card>
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-dashed border-slate-200 bg-white/60 px-5 py-4">
              <p className="text-xs leading-5 text-slate-500">
                {run.status === "failed" ? "本次 Run 已失败或已被驳回；你可以回到运行页创建新运行/续跑。" : "当前没有待处理的 G2 审批。"}
              </p>
              <Button variant="secondary" onClick={() => router.push(`/p/${projectId}`)}>
                <ArrowLeft className="h-4 w-4" /> 返回运行
              </Button>
            </div>
          )}
        </div>
      </div>

      <Dialog
        open={rejectOpen}
        onClose={() => setRejectOpen(false)}
        title="驳回 G2 审阅"
        description="你的意见会作为下一轮 S6 的上下文；本次 Run 会带着拒绝记录回到移植阶段重新生成补丁。"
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
        <div className="space-y-3">
          <Textarea
            label="驳回理由"
            requiredMark
            placeholder="例如：models/innovation.py 中 window 默认值与论文不一致；请补充形状说明并重新生成测试证据。"
            value={rejectNote}
            onChange={(event) => setRejectNote(event.target.value)}
            autoFocus
          />
          <p className="text-[11px] leading-5 text-slate-400">
            系统会记录 {allHunks.length} 个 hunk 的决策，其中 {rejectedHunks} 个为拒绝。
          </p>
        </div>
      </Dialog>
    </div>
  );
}
