"use client";

import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertTriangle,
  ArrowLeft,
  BarChart3,
  BookOpen,
  CheckCircle2,
  ChevronLeft,
  Code2,
  Download,
  FileDown,
  FileText,
  Image as ImageIcon,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";

import {
  Badge,
  Button,
  Card,
  CardHeader,
  CopyButton,
  EmptyState,
  InfoRow,
  Skeleton,
  cn,
  useToast,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { STATUS_LABEL, STATUS_TONE } from "@/lib/constants";
import { formatDateTime, formatNumber, formatUsd, shortHash } from "@/lib/format";
import type { Artifact, Project, ReportBundle } from "@/lib/types";

const EXPORT_ITEMS = [
  { key: "pdf", label: "PDF 报告", description: "适合打印与归档", icon: FileText },
  { key: "latex", label: "LaTeX 源码", description: "booktabs 表格片段", icon: Code2 },
  { key: "markdown", label: "Markdown", description: "可编辑的完整报告", icon: BookOpen },
  { key: "csv", label: "结果 CSV", description: "逐实验明细", icon: BarChart3 },
  { key: "reproducibility", label: "可复现清单", description: "镜像/commit/种子 JSON", icon: ShieldCheck },
  { key: "figure", label: "主指标图 SVG", description: "报告内嵌图", icon: ImageIcon },
] as const;

type ExportKey = (typeof EXPORT_ITEMS)[number]["key"];

function FigurePreview({ artifactId }: { artifactId: string | null }) {
  const query = useQuery({
    queryKey: ["artifact", artifactId],
    queryFn: () => api.get<Artifact>(`/api/v1/artifacts/${artifactId}`),
    enabled: Boolean(artifactId),
  });
  if (!artifactId) {
    return (
      <div className="flex h-[200px] items-center justify-center rounded-xl border border-dashed border-slate-200 text-xs text-slate-400">
        未找到主指标图 artifact
      </div>
    );
  }
  if (query.isLoading) {
    return <Skeleton className="h-[200px] w-full" />;
  }
  if (query.isError || !query.data?.download_url) {
    return (
      <div className="flex h-[200px] items-center justify-center rounded-xl border border-dashed border-slate-200 px-4 text-center text-xs text-slate-400">
        主指标图加载失败
      </div>
    );
  }
  return (
    <div className="overflow-hidden rounded-xl border border-slate-100 bg-white">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={query.data.download_url} alt="主指标按变体对比图" className="h-auto max-h-[300px] w-full object-contain" />
    </div>
  );
}

export default function ReportPage() {
  const params = useParams<{ id: string }>();
  const projectId = params.id;
  const router = useRouter();
  const toast = useToast();
  const [tab, setTab] = React.useState<"preview" | "latex">("preview");
  const [downloadingKey, setDownloadingKey] = React.useState<string | null>(null);

  const projectQuery = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => api.get<Project>(`/api/v1/projects/${projectId}`),
  });
  const project = projectQuery.data;
  const runId = project?.latest_run?.id ?? null;
  const reportQuery = useQuery({
    queryKey: ["report", runId],
    queryFn: () => api.get<ReportBundle>(`/api/v1/runs/${runId}/report`),
    enabled: Boolean(runId),
    retry: false,
  });
  const bundle = reportQuery.data;

  const downloadArtifact = async (key: ExportKey | string) => {
    if (!bundle) return;
    const artifactId = bundle.artifact_ids[key];
    if (!artifactId) {
      toast.push("该格式尚未生成，请先等待报告导出完成", "info");
      return;
    }
    setDownloadingKey(key);
    try {
      const artifact = await api.get<Artifact>(`/api/v1/artifacts/${artifactId}`);
      if (!artifact.download_url) {
        toast.push("下载链接不可用", "error");
        return;
      }
      const link = document.createElement("a");
      link.href = artifact.download_url;
      link.rel = "noopener noreferrer";
      link.target = "_blank";
      link.download = artifact.name || `${key}`;
      document.body.appendChild(link);
      link.click();
      link.remove();
    } catch (error) {
      toast.push(errorMessage(error), "error");
    } finally {
      setDownloadingKey(null);
    }
  };

  const primaryDownloadKey: ExportKey = bundle?.artifact_ids.pdf ? "pdf" : bundle?.artifact_ids.markdown ? "markdown" : "pdf";

  if (projectQuery.isLoading) {
    return (
      <div className="space-y-5">
        <Skeleton className="h-4 w-28" />
        <Skeleton className="h-10 w-1/2" />
        <div className="grid gap-5 xl:grid-cols-12">
          <Skeleton className="h-[700px] xl:col-span-8" />
          <Skeleton className="h-[700px] xl:col-span-4" />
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

  if (!runId) {
    return (
      <div className="space-y-5">
        <Link href={`/p/${projectId}`} className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-teal-700">
          <ChevronLeft className="h-3.5 w-3.5" /> 返回运行
        </Link>
        <EmptyState
          icon={<FileText className="h-5 w-5" />}
          title="尚未启动复现运行"
          description="报告只会在 S9 聚合完成后生成；请先回到项目页启动流水线。"
          action={<Button variant="primary" onClick={() => router.push(`/p/${projectId}`)}>前往运行详情</Button>}
        />
      </div>
    );
  }

  if (reportQuery.isLoading) {
    return (
      <div className="space-y-5">
        <Skeleton className="h-4 w-28" />
        <Skeleton className="h-10 w-1/2" />
        <div className="grid gap-5 xl:grid-cols-12">
          <Skeleton className="h-[700px] xl:col-span-8" />
          <Skeleton className="h-[700px] xl:col-span-4" />
        </div>
      </div>
    );
  }

  if (reportQuery.isError || !bundle) {
    const message = reportQuery.isError ? errorMessage(reportQuery.error) : "报告尚未生成";
    return (
      <div className="space-y-5">
        <Link href={`/p/${projectId}`} className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-teal-700">
          <ChevronLeft className="h-3.5 w-3.5" /> 返回运行
        </Link>
        <EmptyState
          icon={<FileText className="h-5 w-5" />}
          title="报告尚未生成"
          description={`${message}。报告在 S9 聚合实验、计算显著性与导出 CSV/LaTeX/PDF 后出现；如果流程停在前面的阶段，请先查看运行页的诊断与下一步建议。`}
          action={
            <div className="flex flex-wrap justify-center gap-2">
              <Button variant="secondary" onClick={() => reportQuery.refetch()}>
                <RefreshCw className="h-4 w-4" /> 刷新
              </Button>
              <Button variant="primary" onClick={() => router.push(`/p/${projectId}`)}>
                查看运行进度
              </Button>
            </div>
          }
        />
      </div>
    );
  }

  const repro = bundle.reproducibility as Record<string, unknown>;
  const completeness = (bundle.meta.completeness || {}) as Record<string, unknown>;
  const repos = Array.isArray(repro.repos) ? (repro.repos as Record<string, unknown>[]) : [];
  const workflow = (repro.workflow || {}) as Record<string, unknown>;
  const seeds = Array.isArray(repro.seeds) ? (repro.seeds as unknown[]) : [];
  const models = (repro.models || {}) as Record<string, unknown>;
  const artifacts = bundle.artifact_ids;
  const generatedAt = String(bundle.meta.generated_at || "");
  const missingPdf = !artifacts.pdf;
  const runBrief = project.latest_run;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link href={`/p/${projectId}`} className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 transition hover:text-teal-700">
          <ChevronLeft className="h-3.5 w-3.5" />
          返回运行
        </Link>
        <div className="flex items-center gap-2">
          <span className="font-mono text-[10px] text-slate-400">{runId}</span>
          <Button variant="ghost" size="sm" onClick={() => reportQuery.refetch()}>
            <RefreshCw className={cn("h-3.5 w-3.5", reportQuery.isFetching && "animate-spin")} />
            刷新
          </Button>
        </div>
      </div>

      <div className="flex flex-col gap-5 xl:flex-row xl:items-start xl:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="success">S9 · 聚合报告</Badge>
            {runBrief ? (
              <Badge tone={STATUS_TONE[runBrief.status] || "neutral"}>
                {STATUS_LABEL[runBrief.status] || runBrief.status}
              </Badge>
            ) : null}
            {missingPdf ? (
              <Badge tone="warn">PDF 尚未生成</Badge>
            ) : (
              <span className="flex items-center gap-1 text-[11px] text-teal-700"><CheckCircle2 className="h-3.5 w-3.5" /> PDF 已就绪</span>
            )}
          </div>
          <h1 className="mt-3 text-[28px] font-semibold tracking-tight text-slate-900">复现报告</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-500">
            {bundle.title} · 数值直接来自实验库，表格与显著性均可追溯到单个 seed 与实验记录。
          </p>
          <p className="mt-1.5 text-[11px] text-slate-400">
            生成于 {generatedAt ? formatDateTime(generatedAt) : "—"} · {formatNumber(Number(completeness.completed || 0))} / {formatNumber(Number(completeness.total || 0))} 个实验完成
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <Button variant="secondary" onClick={() => router.push(`/p/${projectId}/experiments`)}>
            <BarChart3 className="h-4 w-4" />
            实验矩阵
          </Button>
          <Button
            variant="primary"
            loading={downloadingKey === primaryDownloadKey}
            onClick={() => downloadArtifact(primaryDownloadKey)}
          >
            <FileDown className="h-4 w-4" />
            {missingPdf ? "下载 Markdown" : "下载 PDF 报告"}
          </Button>
        </div>
      </div>

      <div className="grid gap-5 xl:grid-cols-12">
        <div className="min-w-0 xl:col-span-8">
          <Card className="overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-3.5">
              <div className="flex items-center gap-1 rounded-lg bg-slate-100 p-1">
                <button
                  type="button"
                  onClick={() => setTab("preview")}
                  className={cn(
                    "flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition",
                    tab === "preview" ? "bg-white text-teal-700 shadow-sm" : "text-slate-500 hover:text-slate-700",
                  )}
                >
                  <BookOpen className="h-3.5 w-3.5" /> 报告预览
                </button>
                <button
                  type="button"
                  onClick={() => setTab("latex")}
                  className={cn(
                    "flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition",
                    tab === "latex" ? "bg-white text-teal-700 shadow-sm" : "text-slate-500 hover:text-slate-700",
                  )}
                >
                  <Code2 className="h-3.5 w-3.5" /> LaTeX 源码
                </button>
              </div>
              <div className="flex items-center gap-2">
                {tab === "latex" ? <CopyButton text={bundle.latex} label="复制 LaTeX" /> : null}
                <Badge tone="neutral">{tab === "preview" ? "Markdown 渲染" : "booktabs 表格片段"}</Badge>
              </div>
            </div>
            {tab === "preview" ? (
              <div className="px-5 py-6 sm:px-7 sm:py-7">
                <div className="report-prose">
                  <ReactMarkdown
                    remarkPlugins={[remarkGfm]}
                    components={{
                      table: ({ children }) => (
                        <div className="overflow-x-auto">
                          <table>{children}</table>
                        </div>
                      ),
                      a: ({ href, children }) => (
                        <a href={href} target="_blank" rel="noreferrer">
                          {children}
                        </a>
                      ),
                    }}
                  >
                    {bundle.markdown}
                  </ReactMarkdown>
                </div>
              </div>
            ) : (
              <div className="px-5 py-6 sm:px-7">
                <p className="mb-3 text-xs leading-5 text-slate-500">
                  以下是当前实验库生成的 LaTeX 片段，可直接粘贴进论文或 Overleaf；不包含中文正文，可用 pdflatex 编译。
                </p>
                <pre className="max-h-[680px] overflow-auto rounded-xl border border-slate-800 bg-[#0b1f1c] p-4 font-mono text-[11px] leading-5 text-teal-50">
                  {bundle.latex}
                </pre>
              </div>
            )}
          </Card>
        </div>

        <aside className="min-w-0 space-y-5 xl:col-span-4">
          <Card className="overflow-hidden">
            <CardHeader
              title="主指标图"
              description={`${String((bundle.meta as Record<string, unknown>).primary_metric || "psnr")} · 按变体均值`}
              className="pb-4"
            />
            <div className="border-t border-slate-100 p-4">
              <FigurePreview artifactId={artifacts.figure || null} />
              {artifacts.figure ? (
                <Button variant="secondary" size="sm" className="mt-3 w-full" loading={downloadingKey === "figure"} onClick={() => downloadArtifact("figure")}>
                  <Download className="h-3.5 w-3.5" /> 下载 SVG 图
                </Button>
              ) : null}
            </div>
          </Card>

          <Card className="overflow-hidden">
            <CardHeader title="导出中心" description="产物由服务端生成，逐项校验签名后下载。" className="pb-4" />
            <div className="space-y-1 border-t border-slate-100 p-2">
              {EXPORT_ITEMS.map((item) => {
                const Icon = item.icon;
                const available = Boolean(artifacts[item.key]);
                return (
                  <button
                    key={item.key}
                    type="button"
                    disabled={!available || downloadingKey === item.key}
                    onClick={() => downloadArtifact(item.key)}
                    className={cn(
                      "flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left transition",
                      available ? "hover:bg-slate-50" : "cursor-not-allowed opacity-45",
                    )}
                  >
                    <span className={cn("flex h-8 w-8 shrink-0 items-center justify-center rounded-lg", available ? "bg-teal-50 text-teal-700" : "bg-slate-100 text-slate-400")}>
                      {downloadingKey === item.key ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Icon className="h-4 w-4" />}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block text-xs font-medium text-slate-700">{item.label}</span>
                      <span className="mt-0.5 block text-[10px] text-slate-400">{item.description}</span>
                    </span>
                    <Download className={cn("h-3.5 w-3.5 shrink-0", available ? "text-slate-400" : "text-slate-200")} />
                  </button>
                );
              })}
            </div>
          </Card>

          <Card className="overflow-hidden">
            <CardHeader title="可复现清单" description="换一台机器重跑时，以这些不可变引用为准。" className="pb-4" icon={<ShieldCheck className="h-4 w-4" />} />
            <div className="border-t border-slate-100 px-5 py-3">
              <div className="divide-y divide-slate-100">
                <InfoRow label="论文 SHA-256" mono>{shortHash(String(repro.paper_sha256 || "—"), 24)}</InfoRow>
                <InfoRow label="镜像摘要" mono>{shortHash(String(repro.image_digest || "—"), 24)}</InfoRow>
                <InfoRow label="Python / CUDA" mono>
                  {String(repro.python || "—")} / {String(repro.cuda || "—")}
                </InfoRow>
                {repos.map((repo, index) => (
                  <InfoRow key={index} label={`仓库 ${String(repo.role || index)}`} mono>
                    {String(repo.commit || "—").slice(0, 12)} · {String(repo.license || "Unknown")}
                  </InfoRow>
                ))}
                <InfoRow label="Seeds" mono>{seeds.join(", ") || "—"}</InfoRow>
                <InfoRow label="实验" mono>
                  {String(repro.completed_experiments ?? 0)} / {String(repro.experiment_count ?? 0)}
                </InfoRow>
                <InfoRow label="GPU 小时" mono>{Number(repro.gpu_hours || 0).toFixed(3)}</InfoRow>
                <InfoRow label="累计花费" mono>{formatUsd(Number(repro.spent_usd || 0), 3)}</InfoRow>
                <InfoRow label="工作流版本" mono>{String(workflow.version || models.version || "—")}</InfoRow>
                <InfoRow label="演示引擎" mono>{String(models.demo_engine || "—")}</InfoRow>
                <InfoRow label="编码智能体" mono>{String(models.driver || "—")}</InfoRow>
              </div>
              <p className="mt-3 text-[11px] leading-5 text-slate-400">
                完整清单（镜像 digest、commit、数据哈希、变体配置哈希、模型版本、工具版本与总算力）已包含在报告正文的「可复现清单」与 JSON 导出中。
              </p>
            </div>
          </Card>
        </aside>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-[11px] text-slate-400">
        <span>报告中的所有指标均来自实验库；缺失项标注为“未完成”，不做静默补零。</span>
        <span className="flex items-center gap-1.5">
          <ArrowLeft className="h-3.5 w-3.5" /> 返回运行详情可继续审批或查看日志
        </span>
      </div>
    </div>
  );
}
