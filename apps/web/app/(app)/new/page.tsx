"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Check,
  ChevronLeft,
  Cpu,
  FileText,
  FlaskConical,
  FolderGit2,
  Gauge,
  Info,
  Plus,
  Rocket,
  Sparkles,
  UploadCloud,
  X,
} from "lucide-react";

import {
  Badge,
  Button,
  Card,
  Checkbox,
  FieldLabel,
  InfoRow,
  Input,
  Select,
  Textarea,
  cn,
  useToast,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { formatFileSize } from "@/lib/format";
import type { Budget, Project, RunCreated, SettingsOut } from "@/lib/types";

type Template = "demo" | "repository";
type ExecutionMode = "builtin" | "runner";

const DEMO_TITLE = "SPDRL 屏幕内容修复 · 示例复现";
const STEPS = [
  { id: 0, label: "论文", hint: "链接或 PDF", icon: FileText },
  { id: 1, label: "代码库", hint: "仓库与目录", icon: FolderGit2 },
  { id: 2, label: "环境与审批", hint: "算力与 Gate", icon: Cpu },
  { id: 3, label: "预算与确认", hint: "创建并启动", icon: Gauge },
];

const CONFIG_PLACEHOLDER = `{
  "variants": [
    { "id": "full", "desc": "完整模型" },
    { "id": "wo_spdrl", "desc": "去掉 SPDRL" }
  ],
  "datasets": ["screen"],
  "seeds": [0, 1],
  "metrics": ["psnr", "ssim"],
  "primary_metric": "psnr"
}`;

function FilePicker({
  accept,
  file,
  onSelect,
  title,
  hint,
}: {
  accept: string;
  file: File | null;
  onSelect: (file: File | null) => void;
  title: string;
  hint: string;
}) {
  const inputRef = React.useRef<HTMLInputElement | null>(null);
  return (
    <div>
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        className="hidden"
        onChange={(event) => {
          onSelect(event.target.files?.[0] || null);
          event.target.value = "";
        }}
      />
      {file ? (
        <div className="flex items-center justify-between gap-3 rounded-xl border border-teal-200 bg-teal-50/60 px-4 py-3">
          <div className="flex min-w-0 items-center gap-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-white text-teal-700 shadow-sm">
              <FileText className="h-4 w-4" />
            </span>
            <div className="min-w-0">
              <p className="truncate text-sm font-medium text-slate-800">{file.name}</p>
              <p className="mt-0.5 text-[11px] text-slate-500">{formatFileSize(file.size)} · 将优先于 URL 使用</p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => onSelect(null)}
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-white hover:text-rose-500"
            aria-label="移除文件"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      ) : (
        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          className="group flex w-full flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-slate-50/60 px-4 py-6 text-center transition hover:border-teal-400 hover:bg-teal-50/40"
        >
          <span className="flex h-10 w-10 items-center justify-center rounded-full bg-white text-slate-400 shadow-sm transition group-hover:text-teal-600">
            <UploadCloud className="h-5 w-5" />
          </span>
          <span className="mt-2.5 text-sm font-medium text-slate-700">{title}</span>
          <span className="mt-1 text-[11px] text-slate-400">{hint}</span>
        </button>
      )}
    </div>
  );
}

export default function NewProjectPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [step, setStep] = React.useState(0);
  const [template, setTemplate] = React.useState<Template>("demo");
  const [title, setTitle] = React.useState(DEMO_TITLE);
  const [description, setDescription] = React.useState("");
  const [paperUrl, setPaperUrl] = React.useState("");
  const [paperFile, setPaperFile] = React.useState<File | null>(null);
  const [repoUrl, setRepoUrl] = React.useState("");
  const [repoFile, setRepoFile] = React.useState<File | null>(null);
  const [targetDirs, setTargetDirs] = React.useState("models");
  const [executionMode, setExecutionMode] = React.useState<ExecutionMode>("builtin");
  const [autoApprove, setAutoApprove] = React.useState(true);
  const [budgetUsd, setBudgetUsd] = React.useState("8");
  const [budgetGpu, setBudgetGpu] = React.useState("8");
  const [budgetTokens, setBudgetTokens] = React.useState("6000000");
  const [configText, setConfigText] = React.useState("");
  const initialized = React.useRef(false);

  const settingsQuery = useQuery({
    queryKey: ["settings"],
    queryFn: () => api.get<SettingsOut>("/api/v1/settings"),
    staleTime: 60_000,
  });

  React.useEffect(() => {
    if (!settingsQuery.data || initialized.current) return;
    initialized.current = true;
    const prefs = settingsQuery.data.preferences;
    setBudgetUsd(String(prefs.default_budget_usd));
    setBudgetGpu(String(prefs.default_gpu_hours));
    setBudgetTokens(String(prefs.default_max_tokens));
    setAutoApprove(prefs.default_auto_approve);
    if (prefs.default_execution_mode === "runner" || prefs.default_execution_mode === "builtin") {
      setExecutionMode(prefs.default_execution_mode);
    }
  }, [settingsQuery.data]);

  const switchTemplate = (next: Template) => {
    if (next === template) return;
    setTemplate(next);
    if (next === "demo" && !title.trim()) setTitle(DEMO_TITLE);
    if (next === "repository" && title === DEMO_TITLE) setTitle("");
    setStep(0);
  };

  const platform = settingsQuery.data?.platform;
  const agentMode = platform?.agent_mode || "demo";
  const demoAvailable = settingsQuery.data ? true : true; // demo readiness is enforced by the backend

  const parsedConfig = React.useMemo(() => {
    if (!configText.trim()) return { value: {} as Record<string, unknown>, error: "" };
    try {
      const value = JSON.parse(configText) as unknown;
      if (!value || typeof value !== "object" || Array.isArray(value)) {
        return { value: {} as Record<string, unknown>, error: "实验配置必须是 JSON 对象" };
      }
      return { value: value as Record<string, unknown>, error: "" };
    } catch {
      return { value: {} as Record<string, unknown>, error: "实验配置不是合法 JSON" };
    }
  }, [configText]);

  const validateStep = (targetStep: number): string | null => {
    if (targetStep === 0) {
      if (template === "repository" && !paperUrl.trim() && !paperFile) {
        return "请填写论文链接，或上传论文 PDF。";
      }
    }
    if (targetStep === 1) {
      if (template === "repository" && !repoUrl.trim() && !repoFile) {
        return "请填写目标代码库 Git URL，或上传 zip 压缩包。";
      }
    }
    if (targetStep === 2) {
      if (executionMode === "runner") {
        return null;
      }
    }
    if (targetStep === 3) {
      if (!title.trim()) return "请填写项目标题。";
      if (!Number.isFinite(Number(budgetUsd)) || Number(budgetUsd) < 0) return "USD 预算必须是非负数字。";
      if (!Number.isFinite(Number(budgetGpu)) || Number(budgetGpu) < 0) return "GPU 小时必须是非负数字。";
      if (!Number.isFinite(Number(budgetTokens)) || Number(budgetTokens) < 0) return "Token 上限必须是非负数字。";
      if (parsedConfig.error) return parsedConfig.error;
    }
    return null;
  };

  const goNext = () => {
    const error = validateStep(step);
    if (error) {
      toast.push(error, "error");
      return;
    }
    setStep((current) => Math.min(STEPS.length - 1, current + 1));
  };

  const submitMutation = useMutation({
    mutationFn: async () => {
      const error = validateStep(3);
      if (error) throw new Error(error);
      const budget: Budget = {
        usd: Number(budgetUsd),
        gpu_hours: Number(budgetGpu),
        max_tokens: Math.round(Number(budgetTokens)),
      };
      const dirs = targetDirs
        .split(/[,，\n]/)
        .map((item) => item.trim().replace(/\\/g, "/").replace(/^\/+|\/+$/g, ""))
        .filter(Boolean);
      const payload = {
        title: title.trim(),
        description: description.trim(),
        scenario: template,
        paper_url: template === "demo" ? "builtin://demo-paper" : paperUrl.trim(),
        target_repo_url: template === "demo" ? "builtin://demo-target-repo" : repoUrl.trim(),
        target_dirs: dirs.length ? dirs : ["models"],
        execution_mode: executionMode,
        budget,
        auto_approve: autoApprove,
        experiment_config: parsedConfig.value,
      };
      const project = await api.post<Project>("/api/v1/projects", payload);
      let postCreateError = "";
      try {
        if (template === "repository") {
          if (paperFile) {
            const form = new FormData();
            form.append("file", paperFile);
            await api.upload<Project>(`/api/v1/projects/${project.id}/paper`, form);
          }
          if (repoFile) {
            const form = new FormData();
            form.append("file", repoFile);
            await api.upload<Project>(`/api/v1/projects/${project.id}/repo`, form);
          }
        }
        await api.post<RunCreated>("/api/v1/runs", {
          project_id: project.id,
          budget,
          auto_approve: autoApprove,
        });
      } catch (error) {
        postCreateError = errorMessage(error);
      }
      return { project, postCreateError };
    },
    onSuccess: ({ project, postCreateError }) => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      queryClient.invalidateQueries({ queryKey: ["project", project.id] });
      if (postCreateError) {
        toast.push(`项目已创建，但启动流程失败：${postCreateError}`, "error");
      } else {
        toast.push("项目已创建，流水线已启动", "success");
      }
      router.push(`/p/${project.id}`);
    },
    onError: (error) => toast.push(errorMessage(error), "error"),
  });

  const paperSummary =
    template === "demo"
      ? "内置演示论文"
      : paperFile
        ? paperFile.name
        : paperUrl.trim() || "尚未填写";
  const repoSummary =
    template === "demo"
      ? "内置演示仓库（target demo repo）"
      : repoFile
        ? repoFile.name
        : repoUrl.trim() || "尚未填写";

  return (
    <div className="space-y-7">
      <div>
        <Link href="/" className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 transition hover:text-teal-700">
          <ChevronLeft className="h-3.5 w-3.5" />
          返回项目空间
        </Link>
        <div className="mt-3 flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-[0.22em] text-teal-700/70">New Project</p>
            <h1 className="mt-2 text-[28px] font-semibold tracking-tight text-slate-900">新建复现项目</h1>
            <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-500">
              按四个步骤给出论文、代码库、执行环境与约束。创建工作流后，Gate 会把关键决策留给你。
            </p>
          </div>
          <Badge tone="neutral">
            <Sparkles className="h-3 w-3 text-teal-600" />
            先做输入契约，再跑流水线
          </Badge>
        </div>
      </div>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-5">
          <Card className="overflow-hidden">
            <div className="border-b border-slate-100 px-5 py-4">
              <div className="flex flex-wrap items-center gap-2">
                {STEPS.map((item, index) => {
                  const Icon = item.icon;
                  const done = index < step;
                  const active = index === step;
                  return (
                    <React.Fragment key={item.id}>
                      <button
                        type="button"
                        onClick={() => {
                          if (index < step) setStep(index);
                        }}
                        disabled={index > step}
                        className={cn(
                          "flex items-center gap-2.5 rounded-xl px-2.5 py-2 text-left transition",
                          index < step && "hover:bg-slate-50",
                          index > step && "cursor-default",
                        )}
                      >
                        <span
                          className={cn(
                            "flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border text-[11px] font-semibold transition",
                            active
                              ? "border-teal-700 bg-teal-700 text-white shadow-sm"
                              : done
                                ? "border-teal-200 bg-teal-50 text-teal-700"
                                : "border-slate-200 bg-white text-slate-400",
                          )}
                        >
                          {done ? <Check className="h-3.5 w-3.5" /> : <Icon className="h-3.5 w-3.5" />}
                        </span>
                        <span className="hidden sm:block">
                          <span className={cn("block text-xs font-medium", active ? "text-slate-900" : done ? "text-slate-700" : "text-slate-400")}>
                            {item.label}
                          </span>
                          <span className="mt-0.5 block text-[10px] text-slate-400">{item.hint}</span>
                        </span>
                      </button>
                      {index < STEPS.length - 1 ? (
                        <span className={cn("hidden h-px w-5 shrink-0 sm:block", index < step ? "bg-teal-300" : "bg-slate-200")} />
                      ) : null}
                    </React.Fragment>
                  );
                })}
              </div>
            </div>

            <div className="min-h-[430px] px-5 py-6 sm:px-6">
              {step === 0 ? (
                <div className="space-y-6">
                  <div>
                    <h2 className="text-base font-semibold text-slate-900">从哪篇论文开始？</h2>
                    <p className="mt-1 text-xs leading-5 text-slate-500">
                      系统会抓取 PDF、解析章节/公式/表格，并输出带证据页的创新点卡片。演示模式使用随包论文，可立即跑通。
                    </p>
                  </div>

                  <div className="grid gap-3 sm:grid-cols-2">
                    <button
                      type="button"
                      onClick={() => switchTemplate("demo")}
                      className={cn(
                        "rounded-xl border p-4 text-left transition",
                        template === "demo"
                          ? "border-teal-500 bg-teal-50/60 ring-2 ring-teal-600/10"
                          : "border-slate-200 bg-white hover:border-teal-300",
                      )}
                    >
                      <div className="flex items-center justify-between">
                        <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-teal-700 text-white">
                          <FlaskConical className="h-4 w-4" />
                        </span>
                        {template === "demo" ? <Check className="h-4 w-4 text-teal-600" /> : null}
                      </div>
                      <p className="mt-3 text-sm font-semibold text-slate-900">内置演示</p>
                      <p className="mt-1 text-xs leading-5 text-slate-500">
                        SPDRL 屏幕内容修复：随包论文、目标仓库、补丁夹具与 84 组合成实验，一键完成全流程。
                      </p>
                    </button>
                    <button
                      type="button"
                      onClick={() => switchTemplate("repository")}
                      className={cn(
                        "rounded-xl border p-4 text-left transition",
                        template === "repository"
                          ? "border-teal-500 bg-teal-50/60 ring-2 ring-teal-600/10"
                          : "border-slate-200 bg-white hover:border-teal-300",
                      )}
                    >
                      <div className="flex items-center justify-between">
                        <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-slate-800 text-white">
                          <FolderGit2 className="h-4 w-4" />
                        </span>
                        {template === "repository" ? <Check className="h-4 w-4 text-teal-600" /> : null}
                      </div>
                      <p className="mt-3 text-sm font-semibold text-slate-900">自定义论文 + 代码库</p>
                      <p className="mt-1 text-xs leading-5 text-slate-500">
                        粘贴 arXiv / OpenReview / PDF 链接，上传自己的工程。完整 S6 移植依赖 Codex 与可执行基准适配。
                      </p>
                    </button>
                  </div>

                  {template === "demo" ? (
                    <div className="rounded-xl border border-teal-200/70 bg-teal-50/50 px-4 py-3.5">
                      <div className="flex items-start gap-3">
                        <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-teal-700" />
                        <div className="text-xs leading-5 text-teal-900/80">
                          <p className="font-medium text-teal-900">内置 DEMO 论文已经就绪</p>
                          <p className="mt-1">
                            标题：SPDRL: Structure-Prior Degradation Restoration for Screen Content Images · 3 页 · 3 个创新点 ·
                            4 个合成数据集。所有指标均明确标注为合成基准，不代表真实论文复现。
                          </p>
                        </div>
                      </div>
                    </div>
                  ) : (
                    <div className="space-y-5">
                      <Input
                        label="论文 URL"
                        hint="arXiv / OpenReview / PDF 直链"
                        placeholder="https://arxiv.org/abs/2401.00000 或 https://arxiv.org/pdf/2401.00000.pdf"
                        value={paperUrl}
                        onChange={(event) => setPaperUrl(event.target.value)}
                      />
                      <div>
                        <FieldLabel hint="PDF ≤ 80 MB">或上传论文 PDF（可选）</FieldLabel>
                        <FilePicker
                          accept=".pdf,application/pdf"
                          file={paperFile}
                          onSelect={setPaperFile}
                          title="点击选择论文 PDF"
                          hint="URL 抓取失败时最可靠的路径；上传后优先使用该文件"
                        />
                      </div>
                      <div className="rounded-lg border border-amber-200 bg-amber-50/70 px-3.5 py-2.5 text-[11px] leading-5 text-amber-800">
                        系统只存储论文元数据与必要片段用于检索；抓取非 PDF 页面会失败，请使用 PDF 直链或上传文件。
                      </div>
                    </div>
                  )}
                </div>
              ) : null}

              {step === 1 ? (
                <div className="space-y-6">
                  <div>
                    <h2 className="text-base font-semibold text-slate-900">要改动哪个代码库？</h2>
                    <p className="mt-1 text-xs leading-5 text-slate-500">
                      S3 会把仓库快照到独立 workspace 并建立 AST 符号索引；S6 只允许修改白名单目录。
                    </p>
                  </div>
                  {template === "demo" ? (
                    <div className="rounded-xl border border-slate-200 bg-slate-50/70 px-4 py-4">
                      <div className="flex items-start gap-3">
                        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-white text-teal-700 shadow-sm">
                          <FolderGit2 className="h-4 w-4" />
                        </span>
                        <div>
                          <p className="text-sm font-medium text-slate-900">内置目标仓库：target demo repo</p>
                          <p className="mt-1 text-xs leading-5 text-slate-500">
                            一个只依赖 numpy 的屏幕内容修复小仓库，包含 anchor 基线。S6 会以插件方式加入
                            <code className="mx-1 rounded bg-white px-1 py-0.5 font-mono text-[10px] text-teal-700">models/innovation.py</code>
                            并运行 pytest。
                          </p>
                        </div>
                      </div>
                    </div>
                  ) : (
                    <div className="space-y-5">
                      <Input
                        label="目标代码库 Git URL"
                        hint="http(s) 公开仓库"
                        placeholder="https://github.com/your-org/your-repo.git"
                        value={repoUrl}
                        onChange={(event) => setRepoUrl(event.target.value)}
                      />
                      <div>
                        <FieldLabel hint="zip ≤ 300 MB">或上传代码库 zip（可选）</FieldLabel>
                        <FilePicker
                          accept=".zip,application/zip"
                          file={repoFile}
                          onSelect={setRepoFile}
                          title="点击选择代码库 zip"
                          hint="压缩包会做路径穿越、符号链接与体积校验；zip 优先于 Git URL"
                        />
                      </div>
                    </div>
                  )}

                  <Input
                    label="允许智能体修改的目录"
                    hint="逗号分隔；始终只读白名单之外"
                    placeholder="models, configs"
                    value={targetDirs}
                    onChange={(event) => setTargetDirs(event.target.value)}
                  />
                  <div className="rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-[11px] leading-5 text-slate-500">
                    红线：任何情况下都不允许修改依赖锁文件、CI 配置、vendor 与既有评测断言；
                    <code className="mx-1 rounded bg-slate-100 px-1 py-0.5 font-mono text-[10px]">tests/test_innovation.py</code>
                    是唯一允许新增/修改的测试文件。
                  </div>
                </div>
              ) : null}

              {step === 2 ? (
                <div className="space-y-6">
                  <div>
                    <h2 className="text-base font-semibold text-slate-900">在哪里执行？何时停下来问你？</h2>
                    <p className="mt-1 text-xs leading-5 text-slate-500">
                      本地 Runner 通过出站连接领取任务；内置模式直接使用 API 主机的 Python 环境。两者都会写入环境指纹。
                    </p>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    {(
                      [
                        {
                          value: "builtin" as const,
                          title: "内置执行",
                          text: "开箱即用：API 主机本地 Python 直接执行演示基准与冒烟测试。只应导入可信仓库。",
                          icon: Cpu,
                        },
                        {
                          value: "runner" as const,
                          title: "Local Runner",
                          text: "由用户 GPU 机器主动出站长轮询领取任务；适合数据/算力留在本地的场景。",
                          icon: Rocket,
                        },
                      ]
                    ).map((option) => {
                      const Icon = option.icon;
                      const active = executionMode === option.value;
                      return (
                        <button
                          key={option.value}
                          type="button"
                          onClick={() => setExecutionMode(option.value)}
                          className={cn(
                            "rounded-xl border p-4 text-left transition",
                            active
                              ? "border-teal-500 bg-teal-50/60 ring-2 ring-teal-600/10"
                              : "border-slate-200 bg-white hover:border-teal-300",
                          )}
                        >
                          <div className="flex items-center justify-between">
                            <span className={cn("flex h-9 w-9 items-center justify-center rounded-lg", active ? "bg-teal-700 text-white" : "bg-slate-100 text-slate-500")}>
                              <Icon className="h-4 w-4" />
                            </span>
                            {active ? <Check className="h-4 w-4 text-teal-600" /> : null}
                          </div>
                          <p className="mt-3 text-sm font-semibold text-slate-900">{option.title}</p>
                          <p className="mt-1 text-xs leading-5 text-slate-500">{option.text}</p>
                        </button>
                      );
                    })}
                  </div>
                  {executionMode === "runner" ? (
                    <div className="rounded-lg border border-sky-200 bg-sky-50/70 px-3.5 py-2.5 text-[11px] leading-5 text-sky-800">
                      使用 Runner 前，请先在「设备」页面生成 8 位配对码并启动 <code className="font-mono">paper2exp-runner run</code>；
                      否则 S4 会以“没有在线设备”明确失败，可在设备上线后续跑。
                    </div>
                  ) : null}
                  <div className="rounded-xl border border-slate-200 bg-white px-4 py-4">
                    <Checkbox
                      checked={autoApprove}
                      onChange={setAutoApprove}
                      label="自动通过 G1 / G2 人工 Gate"
                      description="适合演示或无人值守批量运行。审批仍会形成 approval 记录；关闭后，运行会停在创新点确认与代码审阅两处等待你操作。"
                    />
                  </div>
                  {template === "repository" && agentMode !== "codex" ? (
                    <div className="rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-3.5">
                      <div className="flex items-start gap-3">
                        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                        <div className="text-xs leading-5 text-amber-900/85">
                          <p className="font-medium">当前编码智能体为「{agentMode}」</p>
                          <p className="mt-1">
                            自定义仓库的 S6 移植需要 Codex 适配器（<code className="font-mono">PAPER2EXP_CODING_AGENT=codex</code>）。
                            未配置时流水线会如实失败，不会伪造补丁；内置演示仍可完整跑通。
                          </p>
                        </div>
                      </div>
                    </div>
                  ) : null}
                </div>
              ) : null}

              {step === 3 ? (
                <div className="space-y-6">
                  <div>
                    <h2 className="text-base font-semibold text-slate-900">给这次复现设一个边界</h2>
                    <p className="mt-1 text-xs leading-5 text-slate-500">
                      预算会在 S7 裁剪矩阵、在 S8 调度前阻断新任务，并进入 cost_ledger 与报告。
                    </p>
                  </div>

                  <div className="grid gap-4 sm:grid-cols-2">
                    <Input
                      label="项目标题"
                      requiredMark
                      placeholder="例如：SPDRL 在屏幕内容修复上的复现"
                      value={title}
                      onChange={(event) => setTitle(event.target.value)}
                    />
                    <Input
                      label="简短描述"
                      placeholder="可选：这次复现想回答什么问题？"
                      value={description}
                      onChange={(event) => setDescription(event.target.value)}
                    />
                  </div>

                  <div className="grid gap-4 sm:grid-cols-3">
                    <Input
                      label="Token / 调用预算 (USD)"
                      type="number"
                      min={0}
                      step={0.5}
                      value={budgetUsd}
                      onChange={(event) => setBudgetUsd(event.target.value)}
                      hint="硬上限"
                    />
                    <Input
                      label="GPU 小时"
                      type="number"
                      min={0}
                      step={0.5}
                      value={budgetGpu}
                      onChange={(event) => setBudgetGpu(event.target.value)}
                      hint="S7 按此裁剪"
                    />
                    <Input
                      label="最大 Token 数"
                      type="number"
                      min={0}
                      step={100000}
                      value={budgetTokens}
                      onChange={(event) => setBudgetTokens(event.target.value)}
                      hint="会话硬上限"
                    />
                  </div>

                  <div>
                    <Textarea
                      label="高级：实验配置 JSON"
                      hint="留空使用默认 7 × 4 × 3 = 84 项"
                      placeholder={CONFIG_PLACEHOLDER}
                      value={configText}
                      onChange={(event) => setConfigText(event.target.value)}
                      className={cn("min-h-[150px] font-mono text-[11px] leading-5", parsedConfig.error && "border-rose-300")}
                    />
                    {parsedConfig.error ? (
                      <p className="mt-1 text-xs text-rose-600">{parsedConfig.error}</p>
                    ) : (
                      <p className="mt-1.5 text-[11px] leading-5 text-slate-400">
                        可覆盖 variants / datasets / seeds / metrics / primary_metric / gpu_hours_per_experiment。
                        变体 id 必须存在于对应场景；S7 会在预算内优先保留主表（full）和第一个种子。
                      </p>
                    )}
                  </div>

                  <div className="rounded-xl border border-slate-200 bg-slate-50/70 px-4 py-3.5 text-xs leading-5 text-slate-600">
                    <p className="font-medium text-slate-800">启动后会发生什么？</p>
                    <p className="mt-1">
                      S0–S2 解析论文并抽取创新点；如果你关闭了自动审批，流程会停在 G1。确认后才会开始克隆、环境重建与移植；
                      G2 通过后才会展开消融矩阵。所有失败阶段都会留下原因、最后日志与“下一步建议”。
                    </p>
                  </div>
                </div>
              ) : null}
            </div>

            <div className="flex items-center justify-between gap-3 border-t border-slate-100 bg-slate-50/50 px-5 py-4">
              <Button
                variant="ghost"
                onClick={() => (step === 0 ? router.push("/") : setStep((current) => current - 1))}
              >
                <ArrowLeft className="h-4 w-4" />
                {step === 0 ? "取消" : "上一步"}
              </Button>
              {step < STEPS.length - 1 ? (
                <Button variant="primary" onClick={goNext}>
                  下一步
                  <ArrowRight className="h-4 w-4" />
                </Button>
              ) : (
                <Button
                  variant="primary"
                  loading={submitMutation.isPending}
                  onClick={() => submitMutation.mutate()}
                >
                  {!submitMutation.isPending ? <Sparkles className="h-4 w-4" /> : null}
                  创建并启动流水线
                </Button>
              )}
            </div>
          </Card>
        </div>

        <aside className="space-y-4 xl:sticky xl:top-8 xl:self-start">
          <Card className="overflow-hidden">
            <div className="bg-[#0a2f2c] bg-grid-dark px-5 py-5 text-white">
              <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-teal-200/55">Configuration Preview</p>
              <p className="mt-2 text-sm font-semibold">{title.trim() || "未命名复现项目"}</p>
              <div className="mt-4 flex flex-wrap gap-2">
                <span className="rounded-full border border-white/10 bg-white/[0.06] px-2.5 py-1 text-[10px] text-teal-50/75">
                  {template === "demo" ? "内置演示" : "自定义论文"}
                </span>
                <span className="rounded-full border border-white/10 bg-white/[0.06] px-2.5 py-1 text-[10px] text-teal-50/75">
                  {executionMode === "runner" ? "Local Runner" : "内置执行"}
                </span>
                <span className="rounded-full border border-white/10 bg-white/[0.06] px-2.5 py-1 text-[10px] text-teal-50/75">
                  {autoApprove ? "自动通过 Gate" : "人工审批 Gate"}
                </span>
              </div>
            </div>
            <div className="divide-y divide-slate-100 px-5">
              <div className="py-3">
                <InfoRow label="论文">
                  <span className="line-clamp-2 inline-block text-left">{paperSummary}</span>
                </InfoRow>
                <InfoRow label="代码库">
                  <span className="line-clamp-2 inline-block text-left">{repoSummary}</span>
                </InfoRow>
                <InfoRow label="可改目录" mono>
                  {targetDirs
                    .split(/[,，\n]/)
                    .map((x) => x.trim())
                    .filter(Boolean)
                    .join(", ") || "models"}
                </InfoRow>
                <InfoRow label="预算" mono>
                  ${budgetUsd || "0"} · {budgetGpu || "0"} GPU·h
                </InfoRow>
                <InfoRow label="Token 上限" mono>
                  {Number(budgetTokens || 0).toLocaleString("zh-CN")}
                </InfoRow>
                <InfoRow label="实验配置" mono>
                  {configText.trim() ? "自定义" : "默认 84 项"}
                </InfoRow>
              </div>
            </div>
          </Card>

          <Card className="p-5">
            <div className="flex items-start gap-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-teal-50 text-teal-700">
                <Info className="h-4 w-4" />
              </span>
              <div className="min-w-0">
                <p className="text-sm font-semibold text-slate-900">运行前预估</p>
                {template === "demo" ? (
                  <div className="mt-2 space-y-2 text-xs leading-5 text-slate-500">
                    <p>默认矩阵：7 变体 × 4 数据集 × 3 种子 = <span className="font-semibold text-slate-700">84 个实验</span>。</p>
                    <p>本地合成基准全量运行约 <span className="font-semibold text-slate-700">15–30 秒</span>，消耗约 3 GPU·h（演示口径）。</p>
                    <p>如果预算不足以覆盖全部矩阵，S7 会优先保留 full × 各数据集 × 种子 0，并在 UI/报告标注裁剪项。</p>
                  </div>
                ) : (
                  <div className="mt-2 space-y-2 text-xs leading-5 text-slate-500">
                    <p>阶段耗时会随论文解析、仓库克隆与依赖安装波动；完整复现通常需要 2–6 小时（取决于仓库与算力）。</p>
                    <p>建议先关闭自动审批，在 G1 检查创新点卡片与预算，再决定是否继续。</p>
                  </div>
                )}
              </div>
            </div>
          </Card>

          <Card className="border-dashed bg-transparent p-4 shadow-none">
            <p className="flex items-start gap-2 text-[11px] leading-5 text-slate-500">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
              {template === "demo"
                ? "演示指标来自内置合成基准，用于验证工程闭环，不等价于真实论文复现。"
                : "自定义闭环依赖可执行的环境、基准命令与编码智能体；系统会在不可执行处明确失败，而不是编造指标。"}
            </p>
          </Card>
        </aside>
      </div>
    </div>
  );
}
