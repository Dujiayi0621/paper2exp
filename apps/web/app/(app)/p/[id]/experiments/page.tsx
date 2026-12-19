"use client";

import * as React from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { useParams, useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  ChevronLeft,
  Clock3,
  Database,
  FlaskConical,
  LineChart as LineChartIcon,
  RefreshCw,
  Sigma,
  XCircle,
} from "lucide-react";

import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyState,
  InfoRow,
  Progress,
  Skeleton,
  StatCard,
  cn,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import {
  ACTIVE_RUN_STATUSES,
  METRIC_LABELS,
  METRIC_SHORT,
  STATUS_DOT_CLASS,
  STATUS_LABEL,
  STATUS_TONE,
} from "@/lib/constants";
import {
  formatMetric,
  formatMetricWithStd,
  formatNumber,
  formatUsd,
  shortHash,
} from "@/lib/format";
import type {
  ExperimentAggregate,
  ExperimentMetrics,
  ExperimentSummary,
  Project,
  Run,
  Significance,
} from "@/lib/types";

const ReactECharts = dynamic(() => import("echarts-for-react").then((mod) => mod.default), {
  ssr: false,
  loading: () => (
    <div className="flex h-[280px] items-center justify-center text-xs text-slate-400">加载图表…</div>
  ),
});

const PALETTE = ["#0f766e", "#0ea5e9", "#8b5cf6", "#f59e0b", "#14b8a6", "#ef4444", "#64748b"];

function aggKey(variant: string, dataset: string, metric: string) {
  return `${variant}||${dataset}||${metric}`;
}

function higherIsBetter(metric: string): boolean {
  return metric !== "lpips";
}

function qualityColor(t: number): { backgroundColor: string; color: string } {
  const clamped = Math.max(0, Math.min(1, t));
  const alpha = 0.06 + clamped * 0.55;
  return {
    backgroundColor: `rgba(15, 118, 110, ${alpha.toFixed(3)})`,
    color: clamped > 0.64 ? "#ffffff" : "#0f172a",
  };
}

function directionOf(value: number, significant: boolean, metric: string): "better" | "worse" | "neutral" {
  if (!significant) return "neutral";
  const positive = value > 0;
  const better = metric === "lpips" ? !positive : positive;
  return better ? "better" : "worse";
}

function SignificanceTable({ rows }: { rows: Significance[] }) {
  if (!rows.length) {
    return (
      <p className="rounded-xl border border-dashed border-slate-200 px-4 py-6 text-center text-xs text-slate-400">
        暂无可做配对 bootstrap 的完整数据。结果缺失不会被均值填充，也不会被静默丢弃。
      </p>
    );
  }
  return (
    <>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[820px] text-left text-xs">
          <thead>
            <tr className="border-b border-slate-100 text-[11px] font-medium text-slate-400">
              <th className="pb-2.5 pr-3 font-medium">数据集</th>
              <th className="pb-2.5 pr-3 font-medium">对比变体</th>
              <th className="pb-2.5 pr-3 text-right font-medium">基准均值</th>
              <th className="pb-2.5 pr-3 text-right font-medium">变体均值</th>
              <th className="pb-2.5 pr-3 text-right font-medium">绝对差</th>
              <th className="pb-2.5 pr-3 text-right font-medium">相对差</th>
              <th className="pb-2.5 pr-3 font-medium">95% CI</th>
              <th className="pb-2.5 pr-3 text-right font-medium">p</th>
              <th className="pb-2.5 text-center font-medium">判定</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const dir = directionOf(row.abs_diff, row.significant, row.metric);
              return (
                <tr key={`${row.variant}-${row.dataset}-${row.metric}`} className="border-b border-slate-50 last:border-0 hover:bg-slate-50/60">
                  <td className="py-2.5 pr-3 text-slate-600">{row.dataset}</td>
                  <td className="py-2.5 pr-3">
                    <span className="font-mono text-[10px] text-slate-700">{row.variant}</span>
                    <span className="ml-1.5 text-[10px] text-slate-400">vs {row.base_variant}</span>
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono tabular-nums text-slate-500">{formatMetric(row.base_mean, row.metric)}</td>
                  <td className="py-2.5 pr-3 text-right font-mono tabular-nums text-slate-700">{formatMetric(row.candidate_mean, row.metric)}</td>
                  <td className={cn("py-2.5 pr-3 text-right font-mono tabular-nums font-medium", dir === "better" ? "text-teal-700" : dir === "worse" ? "text-rose-600" : "text-slate-500")}>
                    {row.abs_diff > 0 ? "+" : ""}{formatMetric(row.abs_diff, row.metric)}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono tabular-nums text-slate-500">
                    {row.rel_diff_pct > 0 ? "+" : ""}{row.rel_diff_pct.toFixed(2)}%
                  </td>
                  <td className="py-2.5 pr-3 font-mono text-[10px] tabular-nums text-slate-500">
                    [{row.ci_low > 0 ? "+" : ""}{formatMetric(row.ci_low, row.metric)}, {row.ci_high > 0 ? "+" : ""}{formatMetric(row.ci_high, row.metric)}]
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono tabular-nums text-slate-500">{row.p_value.toFixed(4)}</td>
                  <td className="py-2.5 text-center">
                    <Badge tone={row.significant ? "success" : "neutral"}>{row.significant ? "显著" : "未达显著"}</Badge>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-4 text-[11px] leading-5 text-slate-400">
        对同数据集、同种子的配对差值做 1000 次 bootstrap 重采样，CI 为 2.5%–97.5% 分位；p 值由重采样分布两侧比例近似。
        样本量（n = {rows[0]?.n ?? "—"}）较小时区间可能很宽，报告不以“看起来更高”替代统计判断；“未达显著”也不等于“无差异”。
      </p>
    </>
  );
}

export default function ExperimentsPage() {
  const params = useParams<{ id: string }>();
  const projectId = params.id;
  const router = useRouter();

  const [selectedMetric, setSelectedMetric] = React.useState<string | null>(null);
  const [selectedCell, setSelectedCell] = React.useState<{ variant: string; dataset: string } | null>(null);
  const [selectedExperimentId, setSelectedExperimentId] = React.useState<string | null>(null);

  const projectQuery = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => api.get<Project>(`/api/v1/projects/${projectId}`),
  });
  const project = projectQuery.data;
  const runId = project?.latest_run?.id ?? null;
  const summaryQuery = useQuery({
    queryKey: ["experiments-summary", runId],
    queryFn: () => api.get<ExperimentSummary>(`/api/v1/runs/${runId}/experiments/summary`),
    enabled: Boolean(runId),
    refetchInterval: (query) => {
      const data = query.state.data as ExperimentSummary | undefined;
      if (!data) return 3000;
      return data.queued > 0 ? 3000 : false;
    },
  });
  const summary = summaryQuery.data;
  const runQuery = useQuery({
    queryKey: ["run", runId],
    queryFn: () => api.get<Run>(`/api/v1/runs/${runId}`),
    enabled: Boolean(runId),
  });
  const run = runQuery.data;

  React.useEffect(() => {
    setSelectedMetric(null);
    setSelectedCell(null);
    setSelectedExperimentId(null);
  }, [runId]);

  const metric = selectedMetric || summary?.primary_metric || summary?.metrics[0] || "psnr";
  const experiments = summary?.experiments || [];
  const aggregates = summary?.aggregates || [];
  const variants = summary?.variants || [];
  const datasets = summary?.datasets || [];
  const metricOptions = summary?.metrics?.length ? summary.metrics : [metric];

  const aggMap = React.useMemo(() => {
    const map = new Map<string, ExperimentAggregate>();
    for (const row of aggregates) map.set(aggKey(row.variant, row.dataset, row.metric), row);
    return map;
  }, [aggregates]);

  const metricCells = React.useMemo(
    () => aggregates.filter((row) => row.metric === metric),
    [aggregates, metric],
  );
  const values = metricCells.map((row) => row.mean);
  const minValue = values.length ? Math.min(...values) : 0;
  const maxValue = values.length ? Math.max(...values) : 1;

  const cellExperiments = React.useMemo(() => {
    if (!selectedCell) return [];
    return experiments
      .filter((exp) => exp.variant === selectedCell.variant && exp.dataset === selectedCell.dataset)
      .sort((a, b) => a.seed - b.seed);
  }, [experiments, selectedCell]);

  const curveExperimentId =
    selectedExperimentId && cellExperiments.some((exp) => exp.id === selectedExperimentId)
      ? selectedExperimentId
      : cellExperiments.find((exp) => exp.status === "succeeded")?.id || cellExperiments[0]?.id || null;
  const curveExperiment = cellExperiments.find((exp) => exp.id === curveExperimentId) || null;
  const curveQuery = useQuery({
    queryKey: ["experiment-metrics", curveExperimentId],
    queryFn: () => api.get<ExperimentMetrics>(`/api/v1/experiments/${curveExperimentId}/metrics`),
    enabled: Boolean(curveExperimentId),
  });

  const barOption = React.useMemo<EChartsOption>(() => {
    const variantIds = variants.length ? variants.map((variant) => variant.id) : Array.from(new Set(experiments.map((exp) => exp.variant)));
    return {
      color: PALETTE,
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
      legend: {
        top: 0,
        textStyle: { fontSize: 10, color: "#64748b" },
        itemWidth: 8,
        itemHeight: 8,
        icon: "roundRect",
      },
      grid: { left: 42, right: 14, top: 36, bottom: 44 },
      xAxis: {
        type: "category",
        data: variantIds,
        axisTick: { show: false },
        axisLine: { lineStyle: { color: "#e2e8f0" } },
        axisLabel: { fontSize: 10, color: "#64748b", interval: 0, width: 68, overflow: "truncate" },
      },
      yAxis: {
        type: "value",
        name: METRIC_SHORT[metric] || metric,
        nameTextStyle: { fontSize: 10, color: "#94a3b8" },
        axisLabel: { fontSize: 10, color: "#94a3b8" },
        splitLine: { lineStyle: { color: "#f1f5f9" } },
      },
      series: datasets.map((dataset, index) => ({
        name: dataset,
        type: "bar" as const,
        barMaxWidth: 22,
        itemStyle: { borderRadius: [3, 3, 0, 0], color: PALETTE[index % PALETTE.length] },
        data: variantIds.map((variant) => aggMap.get(aggKey(variant, dataset, metric))?.mean ?? null),
      })),
    };
  }, [aggMap, datasets, experiments, metric, variants]);

  const curveOption = React.useMemo<EChartsOption | null>(() => {
    const points = curveQuery.data?.points || [];
    if (!points.length) return null;
    const steps = Array.from(new Set(points.map((point) => point.step))).sort((a, b) => a - b);
    const seriesNames = Array.from(new Set(points.map((point) => point.name)));
    const leftNames: string[] = seriesNames.filter((name) => name !== "loss");
    const rightNames: string[] = seriesNames.filter((name) => name === "loss");
    const allNames = [...leftNames, ...rightNames];
    const colors = ["#0f766e", "#0ea5e9", "#8b5cf6", "#f59e0b", "#ef4444"];
    return {
      color: colors,
      tooltip: { trigger: "axis" },
      legend: {
        top: 0,
        textStyle: { fontSize: 10, color: "#64748b" },
        itemWidth: 8,
        itemHeight: 8,
        icon: "roundRect",
      },
      grid: { left: 44, right: rightNames.length ? 46 : 18, top: 36, bottom: 32 },
      xAxis: {
        type: "category",
        boundaryGap: false,
        data: steps.map(String),
        name: "step",
        nameTextStyle: { fontSize: 10, color: "#94a3b8" },
        axisTick: { show: false },
        axisLine: { lineStyle: { color: "#e2e8f0" } },
        axisLabel: { fontSize: 10, color: "#94a3b8" },
      },
      yAxis: [
        {
          type: "value",
          name: leftNames.length ? leftNames[0] : "",
          nameTextStyle: { fontSize: 10, color: "#94a3b8" },
          axisLabel: { fontSize: 10, color: "#94a3b8" },
          splitLine: { lineStyle: { color: "#f1f5f9" } },
        },
        {
          type: "value",
          show: rightNames.length > 0,
          name: rightNames.length ? "loss" : "",
          nameTextStyle: { fontSize: 10, color: "#94a3b8" },
          axisLabel: { fontSize: 10, color: "#94a3b8" },
          splitLine: { show: false },
        },
      ],
      series: allNames.map((name, index) => ({
        name,
        type: "line" as const,
        smooth: true,
        symbol: "none",
        lineStyle: { width: 2 },
        yAxisIndex: rightNames.includes(name) ? 1 : 0,
        data: steps.map((step) => {
          const point = points.find((item) => item.step === step && item.name === name);
          return point ? Number(point.value) : null;
        }),
        areaStyle: name === allNames[0] ? { opacity: 0.06, color: colors[index % colors.length] } : undefined,
      })),
    };
  }, [curveQuery.data]);

  if (projectQuery.isLoading) {
    return (
      <div className="space-y-5">
        <Skeleton className="h-4 w-28" />
        <Skeleton className="h-10 w-1/2" />
        <div className="grid grid-cols-4 gap-4">
          {[0, 1, 2, 3].map((item) => <Skeleton key={item} className="h-28" />)}
        </div>
        <Skeleton className="h-[420px]" />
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

  if (summaryQuery.isLoading && runId) {
    return (
      <div className="space-y-5">
        <Skeleton className="h-4 w-28" />
        <Skeleton className="h-10 w-1/2" />
        <Skeleton className="h-[520px]" />
      </div>
    );
  }

  if (!runId || summaryQuery.isError || !summary) {
    return (
      <div className="space-y-5">
        <Link href={`/p/${projectId}`} className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-teal-700">
          <ChevronLeft className="h-3.5 w-3.5" /> 返回运行
        </Link>
        <EmptyState
          icon={<BarChart3 className="h-5 w-5" />}
          title={runId ? "实验矩阵暂时无法加载" : "还没有运行"}
          description={
            summaryQuery.isError
              ? errorMessage(summaryQuery.error)
              : "启动流水线并完成 S7/S8 后，变体 × 数据集 × 种子的结果会在这里聚合、着色并做显著性检验。"
          }
          action={<Button variant="primary" onClick={() => router.push(`/p/${projectId}`)}>返回运行详情</Button>}
        />
      </div>
    );
  }

  const total = summary.total;
  const queued = summary.queued;
  const completed = summary.completed;
  const failed = summary.failed;
  const progress = total > 0 ? completed / total : 0;
  const baseVariant = summary.significance[0]?.base_variant || summary.variants[0]?.id || "full";
  const variantLabel = (variantId: string) => {
    const found = variants.find((variant) => variant.id === variantId);
    return found?.desc || variantId;
  };
  const env = summary.env || {};
  const envGpu = Array.isArray(env.gpu) ? env.gpu : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link href={`/p/${projectId}`} className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 transition hover:text-teal-700">
          <ChevronLeft className="h-3.5 w-3.5" />
          返回运行
        </Link>
        <div className="flex items-center gap-2">
          <span className="font-mono text-[10px] text-slate-400">{runId}</span>
          <Button variant="ghost" size="sm" onClick={() => summaryQuery.refetch()}>
            <RefreshCw className={cn("h-3.5 w-3.5", summaryQuery.isFetching && "animate-spin")} />
            刷新
          </Button>
        </div>
      </div>

      <div className="flex flex-col gap-5 xl:flex-row xl:items-end xl:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="active">S7 / S8 · 消融矩阵</Badge>
            {project.latest_run ? (
              <Badge tone={STATUS_TONE[project.latest_run.status] || "neutral"} dot pulse={project.latest_run.status === "running"}>
                {STATUS_LABEL[project.latest_run.status] || project.latest_run.status}
              </Badge>
            ) : null}
          </div>
          <h1 className="mt-3 text-[28px] font-semibold tracking-tight text-slate-900">实验矩阵</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-500">
            {project.title} · {variants.length} 个变体 × {datasets.length} 个数据集 × {summary.seeds.length} 个种子 =
            <span className="font-medium text-slate-700"> {total} 个实验</span>。缺失项显式标注，禁止均值填充。
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[11px] text-slate-400">主指标</span>
          <Badge tone="success">{METRIC_LABELS[summary.primary_metric] || summary.primary_metric}</Badge>
          <span className="text-[11px] text-slate-400">·</span>
          <span className="text-[11px] text-slate-400">{summary.higher_is_better ? "越高越好" : "越低越好"}</span>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3.5 xl:grid-cols-4">
        <StatCard label="实验总数" value={total} hint={`${variants.length} 变体 × ${datasets.length} 数据集 × ${summary.seeds.length} 种子`} icon={<FlaskConical className="h-4 w-4" />} />
        <StatCard
          label="已完成"
          value={completed}
          hint={total > 0 ? `${Math.round(progress * 100)}% 完成率` : "等待展开矩阵"}
          icon={<CheckCircle2 className="h-4 w-4" />}
        />
        <StatCard label="失败 / 待执行" value={`${failed} / ${queued}`} hint="失败隔离，不阻塞其他任务" icon={<XCircle className="h-4 w-4" />} />
        <StatCard
          label="缺失项"
          value={summary.missing.length}
          hint="来自预算裁剪、失败或未调度"
          icon={<AlertTriangle className="h-4 w-4" />}
        />
      </div>

      {total === 0 ? (
        <EmptyState
          icon={<BarChart3 className="h-5 w-5" />}
          title="矩阵还没有展开"
          description="完成 S6 且 G2 批准后，S7 会按变体注册表与预算展开实验计划；S8 执行完成后，这个页面才会出现可聚合的结果与显著性检验。"
          action={<Button variant="primary" onClick={() => router.push(`/p/${projectId}`)}>查看运行进度</Button>}
        />
      ) : (
        <>
          <div className="grid gap-5 xl:grid-cols-12">
            <Card className="overflow-hidden xl:col-span-7">
              <CardHeader
                title="主指标热力图"
                description="颜色按列值归一；单元格显示均值 ± 标准差。点击单元格查看各 seed 与学习曲线。"
                className="pb-4"
                action={
                  <div className="flex flex-wrap items-center gap-1 rounded-lg bg-slate-100 p-1">
                    {metricOptions.map((item) => (
                      <button
                        key={item}
                        type="button"
                        onClick={() => setSelectedMetric(item)}
                        className={cn(
                          "rounded-md px-2.5 py-1 text-[10px] font-medium transition",
                          metric === item ? "bg-white text-teal-700 shadow-sm" : "text-slate-500 hover:text-slate-700",
                        )}
                      >
                        {METRIC_SHORT[item] || item}
                      </button>
                    ))}
                  </div>
                }
              />
              <div className="border-t border-slate-100 px-4 pb-4 pt-3">
                {metricCells.length === 0 ? (
                  <p className="rounded-xl border border-dashed border-slate-200 px-4 py-8 text-center text-xs text-slate-400">
                    该指标暂无可聚合结果（可能是 S8 尚未完成或配置中不包含该指标）。
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <div
                      className="min-w-[640px]"
                      style={{ display: "grid", gridTemplateColumns: `minmax(190px, 1.25fr) repeat(${datasets.length}, minmax(108px, 1fr))`, gap: "6px" }}
                    >
                      <div className="px-2 py-1.5 text-[10px] font-semibold uppercase tracking-wide text-slate-400">变体 / 数据集</div>
                      {datasets.map((dataset) => (
                        <div key={dataset} className="rounded-lg bg-slate-50 px-2 py-1.5 text-center text-[11px] font-semibold text-slate-500">
                          {dataset}
                        </div>
                      ))}
                      {variants.map((variant) => (
                        <React.Fragment key={variant.id}>
                          <div className="flex flex-col justify-center rounded-lg px-2 py-2">
                            <span className="flex items-center gap-1.5">
                              {variant.id === baseVariant ? <span className="h-1.5 w-1.5 rounded-full bg-teal-600" /> : <span className="h-1.5 w-1.5 rounded-full bg-slate-300" />}
                              <span className="font-mono text-[10px] font-semibold text-slate-700">{variant.id}</span>
                            </span>
                            <span className="mt-0.5 line-clamp-2 text-[10px] leading-4 text-slate-400">{variant.desc || "—"}</span>
                          </div>
                          {datasets.map((dataset) => {
                            const cell = aggMap.get(aggKey(variant.id, dataset, metric));
                            const isHigherBetter = higherIsBetter(metric);
                            const normalized = cell
                              ? isHigherBetter
                                ? (cell.mean - minValue) / (maxValue - minValue || 1)
                                : 1 - (cell.mean - minValue) / (maxValue - minValue || 1)
                              : null;
                            const selected = selectedCell?.variant === variant.id && selectedCell?.dataset === dataset;
                            return (
                              <button
                                key={`${variant.id}-${dataset}`}
                                type="button"
                                title={
                                  cell
                                    ? `${variantLabel(variant.id)} · ${dataset} · ${METRIC_LABELS[metric] || metric}\n均值 ${formatMetric(cell.mean, metric)} ± ${formatMetric(cell.std, metric)} · n=${cell.count}`
                                    : `${variantLabel(variant.id)} · ${dataset} · 未完成`
                                }
                                onClick={() => {
                                  setSelectedCell({ variant: variant.id, dataset });
                                  setSelectedExperimentId(null);
                                }}
                                className={cn(
                                  "flex min-h-[62px] flex-col items-center justify-center rounded-lg border px-2 py-1.5 text-center transition",
                                  selected ? "border-teal-500 ring-2 ring-teal-600/20" : cell ? "border-transparent hover:border-teal-300" : "border-dashed border-slate-200 bg-white hover:border-slate-300",
                                )}
                                style={cell && normalized !== null ? qualityColor(normalized) : undefined}
                              >
                                {cell ? (
                                  <>
                                    <span className={cn("font-mono text-xs font-semibold tabular-nums", normalized !== null && normalized > 0.64 ? "text-white" : "text-slate-800")}>
                                      {formatMetric(cell.mean, metric)}
                                    </span>
                                    <span className={cn("mt-0.5 font-mono text-[10px] tabular-nums", normalized !== null && normalized > 0.64 ? "text-white/70" : "text-slate-500")}>
                                      ± {formatMetric(cell.std, metric)}
                                    </span>
                                  </>
                                ) : (
                                  <span className="text-[10px] text-slate-400">未完成</span>
                                )}
                              </button>
                            );
                          })}
                        </React.Fragment>
                      ))}
                    </div>
                  </div>
                )}
                <div className="mt-4 flex flex-col gap-2 border-t border-slate-100 pt-3 text-[11px] text-slate-400 sm:flex-row sm:items-center sm:justify-between">
                  <span>颜色越深表示 {METRIC_LABELS[metric] || metric} 越好（按指标方向归一）。</span>
                  <span className="flex items-center gap-1.5">
                    <span className="h-2 w-8 rounded-full bg-gradient-to-r from-teal-50 to-teal-600" />
                    低 → 高
                  </span>
                </div>
              </div>
            </Card>

            <Card className="overflow-hidden xl:col-span-5">
              <CardHeader title="分数据集对比" description="按变体分组的均值柱状图；缺失结果不补零。" className="pb-4" />
              <div className="border-t border-slate-100 px-2 pb-2 pt-2">
                {aggregates.length ? (
                  <ReactECharts option={barOption} style={{ height: 300 }} notMerge lazyUpdate />
                ) : (
                  <div className="flex h-[300px] items-center justify-center text-xs text-slate-400">等待指标数据</div>
                )}
              </div>
            </Card>
          </div>

          <div className="grid gap-5 xl:grid-cols-12">
            <Card className="overflow-hidden xl:col-span-5">
              <CardHeader
                title={selectedCell ? "单元详情 · 各种子" : "选择一个单元格"}
                description={
                  selectedCell
                    ? `${variantLabel(selectedCell.variant)} · ${selectedCell.dataset} · ${METRIC_LABELS[metric] || metric}`
                    : "点击热力网格中的任意单元格，查看该条件下的各 seed 结果并读取曲线。"
                }
                className="pb-4"
              />
              <div className="border-t border-slate-100 px-5 py-4">
                {!selectedCell ? (
                  <div className="flex h-[220px] flex-col items-center justify-center rounded-xl border border-dashed border-slate-200 text-center">
                    <BarChart3 className="h-5 w-5 text-slate-300" />
                    <p className="mt-2 text-xs text-slate-400">尚未选择单元格</p>
                  </div>
                ) : cellExperiments.length === 0 ? (
                  <p className="rounded-xl border border-dashed border-slate-200 px-4 py-8 text-center text-xs text-slate-400">
                    该组合未出现在已调度实验中（可能是预算裁剪或 S7 尚未展开）。
                  </p>
                ) : (
                  <div className="space-y-2">
                    {cellExperiments.map((exp) => {
                      const value = exp.metrics?.[metric];
                      const active = exp.id === curveExperiment?.id;
                      return (
                        <button
                          key={exp.id}
                          type="button"
                          onClick={() => setSelectedExperimentId(exp.id)}
                          className={cn(
                            "flex w-full items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-left transition",
                            active ? "border-teal-400 bg-teal-50/60 ring-2 ring-teal-600/10" : "border-slate-100 hover:border-slate-200 hover:bg-slate-50",
                          )}
                        >
                          <div className="flex items-center gap-2.5">
                            <span className={cn("h-1.5 w-1.5 rounded-full", STATUS_DOT_CLASS[exp.status] || "bg-slate-300")} />
                            <span className="font-mono text-xs font-medium text-slate-700">seed {exp.seed}</span>
                            <Badge tone={exp.status === "succeeded" ? "success" : exp.status === "failed" ? "danger" : exp.status === "queued" ? "info" : "neutral"}>
                              {exp.status === "succeeded" ? "完成" : exp.status === "failed" ? "失败" : exp.status === "queued" ? "排队中" : exp.status}
                            </Badge>
                          </div>
                          <span className="font-mono text-sm font-semibold tabular-nums text-slate-900">
                            {value !== undefined ? formatMetric(value, metric) : "—"}
                          </span>
                        </button>
                      );
                    })}
                    {cellExperiments.some((exp) => exp.status === "failed") ? (
                      <div className="mt-2 space-y-1 rounded-lg bg-rose-50 px-3 py-2 text-[11px] leading-5 text-rose-700">
                        {cellExperiments.filter((exp) => exp.status === "failed").map((exp) => (
                          <p key={exp.id}>seed {exp.seed}: {exp.error || "未提供错误信息"}</p>
                        ))}
                      </div>
                    ) : null}
                    {curveExperiment && curveExperiment.gpu_hours > 0 ? (
                      <p className="pt-1 text-[11px] text-slate-400">当前选中 seed {curveExperiment.seed} · {curveExperiment.gpu_hours} GPU·h</p>
                    ) : null}
                  </div>
                )}
              </div>
            </Card>

            <Card className="overflow-hidden xl:col-span-7">
              <CardHeader
                title="单实验学习曲线"
                description={curveExperiment ? `${variantLabel(curveExperiment.variant)} · ${curveExperiment.dataset} · seed ${curveExperiment.seed}` : "在左侧选择一个实验查看指标随 step 的变化。"}
                className="pb-4"
                action={
                  curveQuery.isFetching ? (
                    <span className="flex items-center gap-1.5 text-[11px] text-slate-400">
                      <RefreshCw className="h-3 w-3 animate-spin" /> 加载中
                    </span>
                  ) : null
                }
              />
              <div className="border-t border-slate-100 px-2 pb-2 pt-2">
                {curveOption ? (
                  <ReactECharts option={curveOption} style={{ height: 300 }} notMerge lazyUpdate />
                ) : curveQuery.isLoading ? (
                  <div className="flex h-[300px] items-center justify-center text-xs text-slate-400">加载指标曲线…</div>
                ) : (
                  <div className="flex h-[300px] flex-col items-center justify-center text-center text-xs text-slate-400">
                    <LineChartIcon className="h-5 w-5 text-slate-300" />
                    <p className="mt-2">{curveExperiment ? "该实验没有保存时序指标点。" : "选择左侧一个 experiment 查看曲线。"}</p>
                  </div>
                )}
              </div>
            </Card>
          </div>

          <Card className="overflow-hidden">
            <CardHeader
              title="显著性与条件鲁棒性"
              description={`主指标 ${METRIC_LABELS[metric] || metric} · 基准变体 ${baseVariant} 与各消融变体在相同数据集、相同种子上的配对比较`}
              className="pb-4"
              icon={<Sigma className="h-4 w-4" />}
            />
            <div className="border-t border-slate-100 px-5 py-4">
              <SignificanceTable rows={summary.significance} />
            </div>
          </Card>

          <div className="grid gap-5 xl:grid-cols-12">
            <Card className="overflow-hidden xl:col-span-5">
              <CardHeader
                title="缺失项"
                description="缺失任务不会被均值填充；它们可能来自预算裁剪、失败，或尚未调度。"
                className="pb-4"
                action={<Badge tone={summary.missing.length ? "warn" : "success"}>{summary.missing.length} 项</Badge>}
              />
              <div className="border-t border-slate-100 px-5 py-4">
                {summary.missing.length === 0 ? (
                  <p className="flex items-center gap-2 rounded-xl border border-teal-100 bg-teal-50/60 px-3.5 py-3 text-xs text-teal-800">
                    <CheckCircle2 className="h-4 w-4" /> 计划内实验全部完成。
                  </p>
                ) : (
                  <div className="flex max-h-56 flex-wrap gap-1.5 overflow-y-auto pr-1">
                    {summary.missing.map((task) => (
                      <span key={`${task.variant}-${task.dataset}-${task.seed}`} className="rounded-md border border-amber-200 bg-amber-50 px-2 py-1 font-mono text-[10px] text-amber-800">
                        {task.variant} / {task.dataset} / seed {task.seed}
                      </span>
                    ))}
                  </div>
                )}
                {failed > 0 ? (
                  <div className="mt-3">
                    <p className="mb-1.5 text-[11px] font-semibold text-rose-700">失败实验</p>
                    <div className="max-h-32 space-y-1 overflow-y-auto">
                      {experiments.filter((exp) => exp.status === "failed").map((exp) => (
                        <p key={exp.id} className="rounded-lg bg-rose-50 px-2.5 py-1.5 text-[11px] leading-5 text-rose-700">
                          {exp.variant} / {exp.dataset} / seed {exp.seed} — {exp.error || "未知错误"}
                        </p>
                      ))}
                    </div>
                  </div>
                ) : null}
              </div>
            </Card>

            <Card className="overflow-hidden xl:col-span-7">
              <CardHeader
                title="执行环境指纹"
                description="环境差异是复现失败的常见原因；每个实验都绑定同一份指纹快照。"
                className="pb-4"
                icon={<Database className="h-4 w-4" />}
              />
              <div className="border-t border-slate-100 px-5 py-4">
                {Object.keys(env).length === 0 ? (
                  <p className="text-xs text-slate-400">尚无环境记录。S4 完成后会写入环境指纹与镜像摘要。</p>
                ) : (
                  <div className="grid gap-x-8 sm:grid-cols-2">
                    <div className="divide-y divide-slate-100">
                      <InfoRow label="镜像摘要" mono>{shortHash(String(env.image_digest || "—"), 26)}</InfoRow>
                      <InfoRow label="Python" mono>{String(env.python || "—")}</InfoRow>
                      <InfoRow label="操作系统">{String(env.os || "—")}</InfoRow>
                      <InfoRow label="执行模式">{String(env.mode || "—")}</InfoRow>
                    </div>
                    <div className="divide-y divide-slate-100">
                      <InfoRow label="CUDA" mono>{String(env.cuda || "—")}</InfoRow>
                      <InfoRow label="Seeds" mono>{Array.isArray(env.seeds) ? (env.seeds as unknown[]).join(", ") : "—"}</InfoRow>
                      <InfoRow label="GPU">{envGpu.length ? envGpu.map((gpu) => String((gpu as Record<string, unknown>).name || "GPU")).join(" · ") : "CPU / 未检测到"}</InfoRow>
                      <InfoRow label="数据哈希" mono>{shortHash(String(env.dataset_hash || "—"), 26)}</InfoRow>
                    </div>
                  </div>
                )}
              </div>
            </Card>
          </div>
        </>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-[11px] text-slate-400">
        <span className="flex items-center gap-1.5">
          <Clock3 className="h-3.5 w-3.5" />
          {completed === total && total > 0 ? "全部计划内实验已完成 · 可以生成/查看报告" : "实验仍在执行或部分任务未完成"}
        </span>
        <div className="flex items-center gap-2">
          {run?.artifacts.some((artifact) => artifact.kind === "report_bundle") ? (
            <Button variant="primary" size="sm" onClick={() => router.push(`/p/${projectId}/report`)}>
              查看复现报告
            </Button>
          ) : (
            <span>报告将在 S9 聚合完成后出现</span>
          )}
        </div>
      </div>
    </div>
  );
}
