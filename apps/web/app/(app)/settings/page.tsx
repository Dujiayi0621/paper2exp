"use client";

import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  Database,
  Gauge,
  Network,
  RefreshCw,
  Save,
  Server,
  ShieldCheck,
  SlidersHorizontal,
  Wrench,
} from "lucide-react";

import {
  Badge,
  Button,
  Card,
  CardHeader,
  Checkbox,
  EmptyState,
  InfoRow,
  Input,
  Select,
  Skeleton,
  cn,
  useToast,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import type { Preferences, SettingsOut, Skill, SkillList } from "@/lib/types";

function asStringArray(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
}

function SkillCard({ skill }: { skill: Skill }) {
  const spec = skill.spec || {};
  const tools = asStringArray(spec.tools);
  const acceptance = asStringArray(spec.acceptance);
  return (
    <div className="rounded-xl border border-slate-100 bg-white px-4 py-3.5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs font-semibold text-slate-800">{skill.name}</span>
            <Badge tone="neutral">v{skill.version}</Badge>
            <Badge tone={skill.enabled ? "success" : "neutral"} dot>{skill.enabled ? "已启用" : "已停用"}</Badge>
          </div>
          <p className="mt-1.5 text-xs leading-5 text-slate-500">{skill.description}</p>
        </div>
      </div>
      {tools.length || acceptance.length ? (
        <div className="mt-3 space-y-2 border-t border-slate-100 pt-3">
          {tools.length ? (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="mr-1 text-[10px] font-medium text-slate-400">工具</span>
              {tools.map((tool) => (
                <code key={tool} className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">{tool}</code>
              ))}
            </div>
          ) : null}
          {acceptance.length ? (
            <div className="space-y-1">
              <p className="text-[10px] font-medium text-slate-400">验收断言</p>
              {acceptance.map((item) => (
                <p key={item} className="flex items-start gap-1.5 font-mono text-[10px] leading-4 text-slate-600">
                  <CheckCircle2 className="mt-0.5 h-3 w-3 shrink-0 text-teal-600" />
                  {item}
                </p>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export default function SettingsPage() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const initialized = React.useRef(false);

  const [budgetUsd, setBudgetUsd] = React.useState("8");
  const [gpuHours, setGpuHours] = React.useState("8");
  const [maxTokens, setMaxTokens] = React.useState("6000000");
  const [autoApprove, setAutoApprove] = React.useState(true);
  const [executionMode, setExecutionMode] = React.useState<"builtin" | "runner">("builtin");

  const settingsQuery = useQuery({
    queryKey: ["settings"],
    queryFn: () => api.get<SettingsOut>("/api/v1/settings"),
  });
  const skillsQuery = useQuery({
    queryKey: ["skills"],
    queryFn: () => api.get<SkillList>("/api/v1/skills"),
  });

  const applyPreferences = React.useCallback((prefs: SettingsOut["preferences"]) => {
    setBudgetUsd(String(prefs.default_budget_usd));
    setGpuHours(String(prefs.default_gpu_hours));
    setMaxTokens(String(prefs.default_max_tokens));
    setAutoApprove(prefs.default_auto_approve);
    setExecutionMode(prefs.default_execution_mode === "runner" ? "runner" : "builtin");
  }, []);

  React.useEffect(() => {
    if (!settingsQuery.data || initialized.current) return;
    initialized.current = true;
    applyPreferences(settingsQuery.data.preferences);
  }, [applyPreferences, settingsQuery.data]);

  const saveMutation = useMutation({
    mutationFn: (preferences: Preferences) => api.patch<SettingsOut>("/api/v1/settings", { preferences }),
    onSuccess: (data) => {
      queryClient.setQueryData(["settings"], data);
      applyPreferences(data.preferences);
      toast.push("偏好设置已保存", "success");
      queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
    onError: (error) => toast.push(errorMessage(error), "error"),
  });

  const save = () => {
    const usd = Number(budgetUsd);
    const gpu = Number(gpuHours);
    const tokens = Number(maxTokens);
    if (!Number.isFinite(usd) || usd < 0) {
      toast.push("默认预算必须是非负数字", "error");
      return;
    }
    if (!Number.isFinite(gpu) || gpu < 0) {
      toast.push("默认 GPU 小时必须是非负数字", "error");
      return;
    }
    if (!Number.isFinite(tokens) || tokens < 0) {
      toast.push("默认 Token 上限必须是非负数字", "error");
      return;
    }
    saveMutation.mutate({
      default_budget_usd: usd,
      default_gpu_hours: gpu,
      default_max_tokens: Math.round(tokens),
      default_auto_approve: autoApprove,
      default_execution_mode: executionMode,
    });
  };

  if (settingsQuery.isLoading) {
    return (
      <div className="space-y-5">
        <Skeleton className="h-10 w-48" />
        <div className="grid gap-5 xl:grid-cols-12">
          <Skeleton className="h-[480px] xl:col-span-7" />
          <Skeleton className="h-[480px] xl:col-span-5" />
        </div>
      </div>
    );
  }
  if (settingsQuery.isError || !settingsQuery.data) {
    return (
      <EmptyState
        icon={<AlertTriangle className="h-5 w-5" />}
        title="设置加载失败"
        description={settingsQuery.isError ? errorMessage(settingsQuery.error) : "无法读取设置。"}
        action={<Button variant="primary" onClick={() => settingsQuery.refetch()}>重新加载</Button>}
      />
    );
  }

  const platform = settingsQuery.data.platform;
  const skills = skillsQuery.data?.items || platform.skills || [];
  const securityNotes = platform.security_notes || [];

  return (
    <div className="space-y-7">
      <div>
        <p className="text-[10px] font-semibold uppercase tracking-[0.22em] text-teal-700/70">Settings</p>
        <h1 className="mt-2 text-[28px] font-semibold tracking-tight text-slate-900">设置</h1>
        <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-500">
          偏好只影响新建项目的默认值，不会重写已有项目或进行中的运行。平台能力与环境变量绑定，修改需要重启 API。
        </p>
      </div>

      <div className="grid gap-5 xl:grid-cols-12">
        <Card className="overflow-hidden xl:col-span-7">
          <CardHeader
            title="项目默认偏好"
            description="新建项目时自动带入，可在四步表单中逐项目覆盖。"
            icon={<SlidersHorizontal className="h-4 w-4" />}
            className="pb-4"
          />
          <div className="space-y-5 border-t border-slate-100 px-5 py-5">
            <div className="grid gap-4 sm:grid-cols-3">
              <Input
                label="默认 USD 预算"
                type="number"
                min={0}
                step={0.5}
                value={budgetUsd}
                onChange={(event) => setBudgetUsd(event.target.value)}
                hint="费用/token 上限"
              />
              <Input
                label="默认 GPU 小时"
                type="number"
                min={0}
                step={0.5}
                value={gpuHours}
                onChange={(event) => setGpuHours(event.target.value)}
                hint="S7 预算裁剪依据"
              />
              <Input
                label="默认最大 Token"
                type="number"
                min={0}
                step={100000}
                value={maxTokens}
                onChange={(event) => setMaxTokens(event.target.value)}
                hint="单次会话硬上限"
              />
            </div>
            <Select
              label="默认执行模式"
              value={executionMode}
              onChange={(event) => setExecutionMode(event.target.value === "runner" ? "runner" : "builtin")}
              containerClassName="max-w-xs"
            >
              <option value="builtin">内置 Python（开箱即用）</option>
              <option value="runner">Local Runner（出站领取任务）</option>
            </Select>
            <div className="rounded-xl border border-slate-200 bg-white px-4 py-4">
              <Checkbox
                checked={autoApprove}
                onChange={setAutoApprove}
                label="新项目默认自动通过 G1 / G2"
                description="仍会写入审批记录。关闭后，每个新项目启动时都会停在 G1 与 G2 等待人工确认。"
              />
            </div>
            <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-4">
              <Button variant="primary" loading={saveMutation.isPending} onClick={save}>
                <Save className="h-4 w-4" />
                保存偏好
              </Button>
              <Button variant="ghost" onClick={() => applyPreferences(settingsQuery.data.preferences)}>
                <RefreshCw className="h-3.5 w-3.5" />
                还原为已保存值
              </Button>
              <span className="text-[11px] text-slate-400">影响当前登录账号</span>
            </div>
          </div>
        </Card>

        <Card className="overflow-hidden xl:col-span-5">
          <CardHeader
            title="平台能力"
            description="这些值来自后端 .env，不在 UI 中直接修改，避免不同节点配置漂移。"
            icon={<Server className="h-4 w-4" />}
            className="pb-4"
          />
          <div className="divide-y divide-slate-100 border-t border-slate-100 px-5 py-3">
            <InfoRow label="版本 / 环境">
              <span className="font-mono">v{platform.version}</span> · {platform.environment}
            </InfoRow>
            <InfoRow label="编码智能体">
              <Badge tone={platform.agent_mode === "codex" ? "success" : "warn"}>{platform.agent_mode}</Badge>
            </InfoRow>
            <InfoRow label="LLM 抽取">
              <Badge tone={platform.llm_configured ? "success" : "neutral"}>
                {platform.llm_configured ? `已配置 · ${platform.llm_model || "LLM"}` : "启发式回退"}
              </Badge>
            </InfoRow>
            <InfoRow label="入站网络">
              <Badge tone={platform.allow_network ? "info" : "neutral"}>{platform.allow_network ? "允许抓取/克隆" : "仅本地数据"}</Badge>
            </InfoRow>
            <InfoRow label="产物存储" mono>{platform.storage_driver || "local"}</InfoRow>
            <InfoRow label="GPU 单价" mono>${Number(platform.gpu_cost_per_hour ?? 0.35).toFixed(2)} / GPU·h</InfoRow>
            <InfoRow label="Token 单价" mono>${Number(platform.token_cost_per_1k ?? 0.01).toFixed(3)} / 1K</InfoRow>
          </div>
          <div className="border-t border-slate-100 px-5 py-4">
            <p className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold text-slate-500">
              <Network className="h-3.5 w-3.5" /> MCP Servers
            </p>
            <div className="flex flex-wrap gap-1.5">
              {(platform.mcp_servers || []).map((server) => (
                <code key={server} className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[10px] text-slate-600">
                  {server}
                </code>
              ))}
            </div>
          </div>
        </Card>
      </div>

      <div className="grid gap-5 xl:grid-cols-12">
        <Card className="overflow-hidden xl:col-span-7">
          <CardHeader
            title="Skills"
            description="Skill = 提示词 + 工具白名单 + 验收断言 + 示例，按阶段挂载，版本化管理。"
            icon={<Wrench className="h-4 w-4" />}
            className="pb-4"
            action={
              skills.length ? (
                <Badge tone="neutral">{skills.length} 个流程包</Badge>
              ) : null
            }
          />
          <div className="space-y-3 border-t border-slate-100 px-5 py-5">
            {skillsQuery.isLoading && !skills.length ? (
              <Skeleton className="h-24" />
            ) : skills.length === 0 ? (
              <p className="rounded-xl border border-dashed border-slate-200 px-4 py-6 text-center text-xs text-slate-400">
                暂无 Skill 注册记录。
              </p>
            ) : (
              skills.map((skill) => <SkillCard key={`${skill.name}-${skill.version}`} skill={skill} />)
            )}
          </div>
        </Card>

        <div className="space-y-5 xl:col-span-5">
          <Card className="overflow-hidden">
            <CardHeader
              title="安全说明"
              description="实现层面的边界，有助于评审者判断哪些地方可以信任、哪些必须配置。"
              icon={<ShieldCheck className="h-4 w-4" />}
              className="pb-4"
            />
            <div className="space-y-2.5 border-t border-slate-100 px-5 py-4">
              {securityNotes.map((note) => (
                <p key={note} className="flex items-start gap-2 text-xs leading-5 text-slate-600">
                  <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal-600" />
                  {note}
                </p>
              ))}
              <p className="flex items-start gap-2 border-t border-slate-100 pt-2.5 text-xs leading-5 text-slate-500">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" />
                内置执行模式会在 API 主机 Python 中运行目标仓库的导入冒烟测试，不适合不可信代码。
              </p>
            </div>
          </Card>

          <Card className="border-dashed bg-transparent p-4 shadow-none">
            <div className="flex items-start gap-3">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-white text-slate-500 shadow-sm">
                <Database className="h-3.5 w-3.5" />
              </span>
              <div>
                <p className="text-xs font-medium text-slate-600">SQLite / 本地产物存储</p>
                <p className="mt-1 text-[11px] leading-5 text-slate-400">
                  当前单机版以 SQLite + 内容寻址目录运行；Temporal、pgvector、MinIO 等生产形态替换点见
                  <code className="mx-1 rounded bg-white px-1 py-0.5 font-mono text-[10px]">docs/IMPLEMENTATION_STATUS.md</code>。
                </p>
              </div>
            </div>
          </Card>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-[11px] text-slate-400">
        <span className="flex items-center gap-1.5"><Bot className="h-3.5 w-3.5" /> 会话上限、预算与模型路由必须可被审计，才允许长时间自动运行。</span>
        <span className="flex items-center gap-1.5"><Gauge className="h-3.5 w-3.5" /> 单机优先，组件能少则少。</span>
      </div>
    </div>
  );
}
