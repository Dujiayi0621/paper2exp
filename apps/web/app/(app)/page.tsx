"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock3,
  Coins,
  FlaskConical,
  FolderGit2,
  FolderKanban,
  PlusCircle,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Wallet,
} from "lucide-react";

import {
  Badge,
  Button,
  Card,
  Dialog,
  EmptyState,
  Input,
  Progress,
  Skeleton,
  StatCard,
  cn,
  useToast,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import {
  ACTIVE_RUN_STATUSES,
  STATUS_LABEL,
  STATUS_TONE,
  TERMINAL_RUN_STATUSES,
} from "@/lib/constants";
import { formatDateTime, formatRelative, formatUsd, truncate } from "@/lib/format";
import type { Project, ProjectPage } from "@/lib/types";

type FilterKey = "all" | "active" | "waiting" | "succeeded" | "failed";

const FILTERS: { key: FilterKey; label: string }[] = [
  { key: "all", label: "全部" },
  { key: "active", label: "进行中" },
  { key: "waiting", label: "待审批" },
  { key: "succeeded", label: "已完成" },
  { key: "failed", label: "失败/取消" },
];

function matchesFilter(project: Project, filter: FilterKey): boolean {
  const status = project.status;
  if (filter === "all") return true;
  if (filter === "active") return ACTIVE_RUN_STATUSES.has(status);
  if (filter === "waiting") return status === "waiting_human";
  if (filter === "succeeded") return status === "succeeded";
  if (filter === "failed") return status === "failed" || status === "canceled";
  return true;
}

function ProjectCard({
  project,
  onDelete,
}: {
  project: Project;
  onDelete: (project: Project) => void;
}) {
  const run = project.latest_run;
  const active = ACTIVE_RUN_STATUSES.has(project.status);
  const pct = run ? Math.round(run.progress * 100) : 0;
  const budgetUsage = run && run.budget_usd > 0 ? run.spent_usd / run.budget_usd : 0;
  const isDemo = project.scenario === "demo";
  return (
    <Card className="group relative flex h-full flex-col overflow-hidden transition duration-200 hover:-translate-y-0.5 hover:border-teal-200 hover:shadow-raised">
      <Link
        href={`/p/${project.id}`}
        aria-label={`打开项目 ${project.title}`}
        className="absolute inset-0 z-10 rounded-2xl focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500"
      />
      <div
        className={cn(
          "absolute inset-x-0 top-0 h-[3px]",
          isDemo ? "bg-gradient-to-r from-teal-600 via-teal-400 to-emerald-300" : "bg-gradient-to-r from-slate-700 via-slate-500 to-slate-300",
        )}
      />
      <div className="flex flex-1 flex-col p-5">
        <div className="flex items-start justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={isDemo ? "success" : "info"}>
              {isDemo ? <FlaskConical className="h-3 w-3" /> : <FolderGit2 className="h-3 w-3" />}
              {isDemo ? "内置演示" : "自定义论文"}
            </Badge>
            <Badge tone={STATUS_TONE[project.status] || "neutral"} dot pulse={project.status === "running"}>
              {STATUS_LABEL[project.status] || project.status}
            </Badge>
          </div>
          <button
            type="button"
            onClick={() => onDelete(project)}
            className="relative z-20 rounded-lg p-1.5 text-slate-300 opacity-0 transition hover:bg-rose-50 hover:text-rose-500 group-hover:opacity-100"
            aria-label="删除项目"
            title="删除项目"
          >
            <Trash2 className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 min-w-0">
          <h3 className="truncate text-[15px] font-semibold tracking-tight text-slate-900">
            {project.title}
          </h3>
          <p className="mt-1.5 line-clamp-2 min-h-[40px] text-xs leading-5 text-slate-500">
            {project.description || project.paper?.title || "尚未添加描述。"}
          </p>
        </div>

        <div className="mt-4 rounded-xl border border-slate-100 bg-slate-50/70 px-3.5 py-3">
          {run ? (
            <>
              <div className="flex items-center justify-between gap-2 text-[11px]">
                <span className="flex items-center gap-1.5 font-medium text-slate-600">
                  {run.status === "waiting_human" ? (
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-500" />
                  ) : active ? (
                    <Clock3 className="h-3.5 w-3.5 text-sky-500" />
                  ) : run.status === "succeeded" ? (
                    <CheckCircle2 className="h-3.5 w-3.5 text-teal-600" />
                  ) : (
                    <AlertTriangle className="h-3.5 w-3.5 text-rose-500" />
                  )}
                  {run.status === "waiting_human" ? `等待 G${run.current_stage === "G1" ? "1" : "2"} 审批` : STATUS_LABEL[run.status] || run.status}
                </span>
                <span className="font-mono text-slate-400">
                  {run.completed_stages}/{run.total_stages} 节点
                </span>
              </div>
              <Progress
                value={run.progress}
                tone={run.status === "failed" ? "rose" : run.status === "waiting_human" ? "amber" : "teal"}
                className="mt-2.5"
              />
              <div className="mt-2.5 flex items-center justify-between gap-3 text-[11px] text-slate-500">
                <span className="flex items-center gap-1.5">
                  <Coins className="h-3 w-3 text-slate-400" />
                  {formatUsd(run.spent_usd, 2)}
                  <span className="text-slate-300">/</span>
                  {formatUsd(run.budget_usd, 0)}
                </span>
                <span className="flex min-w-0 items-center gap-1.5">
                  <span className={cn("h-1.5 w-1.5 rounded-full", budgetUsage >= 1 ? "bg-rose-500" : budgetUsage >= 0.8 ? "bg-amber-500" : "bg-teal-500")} />
                  {run.budget_usd > 0 ? `${Math.round(budgetUsage * 100)}% 预算` : "未设预算"}
                </span>
              </div>
              {run.error ? (
                <p className="mt-2.5 line-clamp-2 rounded-lg bg-rose-50 px-2.5 py-1.5 text-[11px] leading-4 text-rose-700">
                  {truncate(run.error, 120)}
                </p>
              ) : null}
            </>
          ) : (
            <div className="flex items-center justify-between text-[11px] text-slate-500">
              <span>尚未启动运行</span>
              <span className="font-mono text-slate-400">{project.target_dirs.join(" / ") || "models"}</span>
            </div>
          )}
        </div>

        <div className="mt-4 flex items-center justify-between gap-3 text-[11px] text-slate-400">
          <span className="flex items-center gap-3">
            <span>{project.innovation_count} 个创新点</span>
            <span className="h-3 w-px bg-slate-200" />
            <span>{project.execution_mode === "runner" ? "Local Runner" : "内置执行"}</span>
          </span>
          <span title={formatDateTime(project.updated_at)}>{formatRelative(project.updated_at)}</span>
        </div>
      </div>
      <div className="flex items-center justify-between border-t border-slate-100 bg-slate-50/40 px-5 py-3">
        <span className="truncate font-mono text-[10px] text-slate-400">
          {run ? `run ${run.id}` : `project ${project.id}`}
        </span>
        <span className="flex items-center gap-1 text-xs font-medium text-teal-700 transition group-hover:gap-2">
          查看运行 <ArrowRight className="h-3.5 w-3.5" />
        </span>
      </div>
    </Card>
  );
}

export default function ProjectsPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [filter, setFilter] = React.useState<FilterKey>("all");
  const [search, setSearch] = React.useState("");
  const [deleteTarget, setDeleteTarget] = React.useState<Project | null>(null);

  const projectsQuery = useQuery({
    queryKey: ["projects"],
    queryFn: () => api.get<ProjectPage>("/api/v1/projects?limit=60"),
    refetchInterval: 6000,
  });

  const projects = projectsQuery.data?.items || [];

  const demoMutation = useMutation({
    mutationFn: () => api.post<Project>("/api/v1/demo/projects"),
    onSuccess: (project) => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      toast.push("演示项目已创建，运行已启动", "success");
      router.push(`/p/${project.id}`);
    },
    onError: (error) => toast.push(errorMessage(error), "error"),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => api.delete<{ ok: boolean }>(`/api/v1/projects/${id}`),
    onSuccess: (_result, id) => {
      setDeleteTarget(null);
      toast.push("项目已删除", "success");
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      queryClient.removeQueries({ queryKey: ["project", id] });
    },
    onError: (error) => toast.push(errorMessage(error), "error"),
  });

  const counts = React.useMemo(() => {
    const result: Record<FilterKey, number> = { all: projects.length, active: 0, waiting: 0, succeeded: 0, failed: 0 };
    for (const project of projects) {
      if (ACTIVE_RUN_STATUSES.has(project.status)) result.active += 1;
      if (project.status === "waiting_human") result.waiting += 1;
      if (project.status === "succeeded") result.succeeded += 1;
      if (project.status === "failed" || project.status === "canceled") result.failed += 1;
    }
    return result;
  }, [projects]);

  const stats = React.useMemo(() => {
    const active = projects.filter((p) => ACTIVE_RUN_STATUSES.has(p.status)).length;
    const succeeded = projects.filter((p) => p.status === "succeeded").length;
    const spend = projects.reduce((sum, p) => sum + (p.latest_run?.spent_usd || 0), 0);
    const finished = projects.filter((p) => TERMINAL_RUN_STATUSES.has(p.status)).length;
    return {
      total: projectsQuery.data?.total ?? projects.length,
      active,
      succeeded,
      spend,
      finished,
    };
  }, [projects, projectsQuery.data?.total]);

  const filtered = projects.filter(
    (project) =>
      matchesFilter(project, filter) &&
      (!search.trim() ||
        project.title.toLowerCase().includes(search.trim().toLowerCase()) ||
        (project.paper?.title || "").toLowerCase().includes(search.trim().toLowerCase())),
  );

  return (
    <div className="space-y-7">
      <div className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-[0.22em] text-teal-700/70">Workspace</p>
          <h1 className="mt-2 text-[28px] font-semibold tracking-tight text-slate-900">项目空间</h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-500">
            每一个项目都是一条从论文到可复现实验的完整流水线。选择已有项目，或从一篇论文和一个代码库开始。
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <Button
            variant="secondary"
            size="lg"
            onClick={() => demoMutation.mutate()}
            loading={demoMutation.isPending}
            title="使用内置论文、仓库与合成基准，一键跑通整个闭环"
          >
            {!demoMutation.isPending ? <Sparkles className="h-4 w-4 text-teal-600" /> : null}
            体验示例项目
          </Button>
          <Button variant="primary" size="lg" onClick={() => router.push("/new")}>
            <PlusCircle className="h-4 w-4" />
            新建项目
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3.5 xl:grid-cols-4">
        <StatCard label="项目总数" value={stats.total} hint="包含演示与自定义项目" icon={<FolderKanban className="h-4 w-4" />} />
        <StatCard label="进行中" value={stats.active} hint="含排队、运行与待审批" icon={<RefreshCw className={cn("h-4 w-4", stats.active > 0 && "animate-spin")} />} />
        <StatCard label="已完成" value={stats.succeeded} hint={`已终态 ${stats.finished} 个项目`} icon={<CheckCircle2 className="h-4 w-4" />} />
        <StatCard label="可见花费" value={formatUsd(stats.spend, 2)} hint="各项目最新运行累计" icon={<Wallet className="h-4 w-4" />} />
      </div>

      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-slate-100 px-5 py-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-wrap items-center gap-1">
            {FILTERS.map((item) => (
              <button
                key={item.key}
                type="button"
                onClick={() => setFilter(item.key)}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition",
                  filter === item.key
                    ? "bg-teal-700 text-white shadow-sm"
                    : "text-slate-500 hover:bg-slate-100 hover:text-slate-800",
                )}
              >
                {item.label}
                <span className={cn("rounded-full px-1.5 py-0.5 text-[10px] leading-none", filter === item.key ? "bg-white/15 text-white" : "bg-slate-100 text-slate-400")}>
                  {counts[item.key]}
                </span>
              </button>
            ))}
          </div>
          <div className="flex items-center gap-2">
            <div className="relative w-full lg:w-64">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <Input
                aria-label="搜索项目"
                placeholder="搜索项目或论文标题"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                className="h-9 pl-9 text-xs"
              />
            </div>
            <Button variant="ghost" size="icon" onClick={() => projectsQuery.refetch()} title="刷新项目列表">
              <RefreshCw className={cn("h-4 w-4", projectsQuery.isFetching && "animate-spin")} />
            </Button>
          </div>
        </div>

        <div className="p-5">
          {projectsQuery.isLoading ? (
            <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              {[0, 1, 2].map((item) => (
                <div key={item} className="space-y-3 rounded-2xl border border-slate-100 p-5">
                  <Skeleton className="h-5 w-28" />
                  <Skeleton className="h-4 w-3/4" />
                  <Skeleton className="h-14 w-full" />
                  <Skeleton className="h-3 w-1/2" />
                </div>
              ))}
            </div>
          ) : projectsQuery.isError ? (
            <EmptyState
              icon={<AlertTriangle className="h-5 w-5" />}
              title="项目列表加载失败"
              description={errorMessage(projectsQuery.error)}
              action={
                <Button variant="primary" onClick={() => projectsQuery.refetch()}>
                  重新加载
                </Button>
              }
            />
          ) : filtered.length === 0 ? (
            <EmptyState
              icon={projects.length === 0 ? <Sparkles className="h-5 w-5" /> : <FolderKanban className="h-5 w-5" />}
              title={projects.length === 0 ? "还没有项目" : "没有符合条件的项目"}
              description={
                projects.length === 0
                  ? "先用内置示例体验完整闭环：论文解析 → 创新点卡片 → 仓库与环境 → 代码移植 → 84 组消融 → 复现报告。"
                  : "尝试调整筛选条件或清空搜索关键词。"
              }
              action={
                projects.length === 0 ? (
                  <div className="flex flex-wrap justify-center gap-2">
                    <Button variant="primary" onClick={() => demoMutation.mutate()} loading={demoMutation.isPending}>
                      <Sparkles className="h-4 w-4" />
                      体验示例项目
                    </Button>
                    <Button variant="secondary" onClick={() => router.push("/new")}>
                      新建自定义项目
                    </Button>
                  </div>
                ) : (
                  <Button variant="secondary" onClick={() => { setFilter("all"); setSearch(""); }}>
                    清空筛选
                  </Button>
                )
              }
            />
          ) : (
            <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              {filtered.map((project) => (
                <ProjectCard key={project.id} project={project} onDelete={setDeleteTarget} />
              ))}
            </div>
          )}
        </div>
      </Card>

      <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-[11px] text-slate-400">
        <span>共 {projectsQuery.data?.total ?? 0} 个项目 · 同一项目同一时间只允许 1 个进行中的运行</span>
        <span>使用左侧「新建项目」接入你自己的论文与代码库</span>
      </div>

      <Dialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title="删除项目"
        description="项目下的论文、运行、补丁产物、实验与报告记录都会一并删除，操作不可恢复。"
        size="sm"
        footer={
          <>
            <Button variant="ghost" onClick={() => setDeleteTarget(null)}>
              取消
            </Button>
            <Button
              variant="danger"
              loading={deleteMutation.isPending}
              onClick={() => deleteTarget && deleteMutation.mutate(deleteTarget.id)}
            >
              <Trash2 className="h-4 w-4" />
              确认删除
            </Button>
          </>
        }
      >
        <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
          <p className="text-sm font-medium text-slate-900">{deleteTarget?.title}</p>
          <p className="mt-1 text-xs text-slate-500">
            {deleteTarget?.latest_run ? `最新运行：${deleteTarget.latest_run.id}` : "项目尚未运行"}
          </p>
        </div>
      </Dialog>
    </div>
  );
}
