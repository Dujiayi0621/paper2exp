"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  CheckCircle2,
  Eye,
  EyeOff,
  FileCode2,
  FlaskConical,
  GitBranch,
  LineChart,
  ShieldCheck,
  Sparkles,
} from "lucide-react";

import { Button, Input } from "@/components/ui";
import { ApiError, api, errorMessage } from "@/lib/api";
import type { AuthOut } from "@/lib/types";

const FEATURES = [
  { icon: FileCode2, title: "九阶段可恢复工作流", text: "S0–S9 阶段契约，G1/G2 人工审批，失败自愈与预算硬上限。" },
  { icon: GitBranch, title: "代码改动可审计", text: "AGENTS.md 白名单、逐 hunk Diff、三类断言证据与 CHANGESET。" },
  { icon: LineChart, title: "消融到论文表格", text: "7×4×3 矩阵编排、配对 bootstrap 显著性与 LaTeX 导出。" },
];

const PIPELINE = ["解析论文", "创新点卡片", "仓库与环境", "创新点移植", "消融矩阵", "复现报告"];

export default function LoginPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [email, setEmail] = React.useState("demo@paper2exp.local");
  const [password, setPassword] = React.useState("paper2exp");
  const [showPassword, setShowPassword] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const loginMutation = useMutation({
    mutationFn: () =>
      api.post<AuthOut>(
        "/api/v1/auth/login",
        { email: email.trim(), password },
        { skipAuthRedirect: true },
      ),
    onSuccess: (data) => {
      queryClient.setQueryData(["me"], data.user);
      router.replace("/");
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError(errorMessage(err));
      }
    },
  });

  const submit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    loginMutation.mutate();
  };

  return (
    <div className="grid min-h-screen bg-[#f3f6f5] lg:grid-cols-[1.08fr_0.92fr]">
      <section className="relative hidden overflow-hidden bg-[#0a2f2c] px-12 py-10 text-white lg:flex lg:flex-col xl:px-16">
        <div className="pointer-events-none absolute inset-0 bg-grid-dark" />
        <div className="pointer-events-none absolute -left-40 -top-48 h-[34rem] w-[34rem] rounded-full bg-teal-500/20 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-56 right-[-10rem] h-[34rem] w-[34rem] rounded-full bg-emerald-400/10 blur-3xl" />
        <div className="relative z-10 flex flex-1 flex-col">
          <div className="flex items-center gap-3">
            <span className="relative flex h-10 w-10 items-center justify-center rounded-xl bg-teal-400/15 text-teal-200 ring-1 ring-inset ring-teal-300/30">
              <FlaskConical className="h-[19px] w-[19px]" />
            </span>
            <div>
              <p className="text-[17px] font-semibold leading-5 tracking-tight">Paper2Exp</p>
              <p className="mt-0.5 text-[10px] uppercase tracking-[0.2em] text-teal-200/55">
                Research Reproduction Workbench
              </p>
            </div>
          </div>

          <div className="mt-16 max-w-2xl">
            <div className="inline-flex items-center gap-2 rounded-full border border-teal-300/20 bg-teal-300/[0.08] px-3 py-1 text-[11px] font-medium text-teal-100/80">
              <Sparkles className="h-3.5 w-3.5 text-teal-300" />
              Paper → Repo → Environment → Innovation → Ablation → Report
            </div>
            <h1 className="mt-6 text-[2.6rem] font-semibold leading-[1.2] tracking-tight xl:text-[3.15rem]">
              把论文里的创新点，
              <br />
              变成<span className="text-teal-300">被测过、被量化过</span>的代码改动。
            </h1>
            <p className="mt-6 max-w-xl text-[15px] leading-7 text-teal-50/65">
              确定性工作流负责编排，编码智能体只负责改代码，工具经 MCP 按阶段授权。
              每一个结论都绑定一张可点击的证据。
            </p>
          </div>

          <div className="mt-10 grid max-w-2xl gap-3">
            {FEATURES.map((feature) => {
              const Icon = feature.icon;
              return (
                <div
                  key={feature.title}
                  className="flex items-start gap-3.5 rounded-2xl border border-white/[0.08] bg-white/[0.045] px-4 py-3.5 backdrop-blur-sm"
                >
                  <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-teal-300/10 text-teal-300">
                    <Icon className="h-4 w-4" />
                  </span>
                  <div>
                    <p className="text-[13px] font-medium text-white">{feature.title}</p>
                    <p className="mt-0.5 text-xs leading-5 text-teal-50/50">{feature.text}</p>
                  </div>
                </div>
              );
            })}
          </div>

          <div className="mt-auto pt-12">
            <div className="flex flex-wrap items-center gap-2 text-[11px] text-teal-100/45">
              {PIPELINE.map((step, index) => (
                <React.Fragment key={step}>
                  <span className="rounded-full border border-white/10 px-2.5 py-1">{step}</span>
                  {index < PIPELINE.length - 1 ? <ArrowRight className="h-3 w-3 text-teal-200/30" /> : null}
                </React.Fragment>
              ))}
            </div>
            <p className="mt-6 flex items-center gap-2 text-[11px] text-teal-100/35">
              <ShieldCheck className="h-3.5 w-3.5" />
              本地优先部署 · Cookie + CSRF · 工具白名单 · 全量审计
            </p>
          </div>
        </div>
      </section>

      <section className="flex flex-col justify-center px-5 py-10 sm:px-10 lg:px-14">
        <div className="mx-auto w-full max-w-[420px]">
          <div className="mb-10 flex items-center gap-3 lg:hidden">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-teal-700 text-white">
              <FlaskConical className="h-[19px] w-[19px]" />
            </span>
            <div>
              <p className="text-[17px] font-semibold leading-5 text-slate-900">Paper2Exp</p>
              <p className="mt-0.5 text-[10px] uppercase tracking-[0.18em] text-slate-400">
                Research Workbench
              </p>
            </div>
          </div>

          <div className="inline-flex items-center gap-2 rounded-full border border-teal-200 bg-teal-50 px-3 py-1 text-[11px] font-medium text-teal-800">
            <span className="h-1.5 w-1.5 rounded-full bg-teal-500" />
            本地研究环境
          </div>
          <h2 className="mt-4 text-2xl font-semibold tracking-tight text-slate-900">欢迎回来</h2>
          <p className="mt-2 text-sm leading-6 text-slate-500">
            登录后继续你的论文复现与消融实验。
          </p>

          <form className="mt-8 space-y-5" onSubmit={submit}>
            <Input
              label="邮箱"
              type="email"
              autoComplete="username"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="you@example.com"
              required
              className="h-11"
            />
            <div className="relative">
              <Input
                label="密码"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                placeholder="输入密码"
                required
                className="h-11 pr-11"
              />
              <button
                type="button"
                onClick={() => setShowPassword((value) => !value)}
                className="absolute right-2 top-[30px] rounded-md p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
                aria-label={showPassword ? "隐藏密码" : "显示密码"}
              >
                {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>

            {error ? (
              <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs leading-5 text-rose-700">
                {error}
              </div>
            ) : null}

            <Button
              type="submit"
              variant="primary"
              size="lg"
              className="w-full"
              loading={loginMutation.isPending}
            >
              {loginMutation.isPending ? "登录中…" : "进入工作台"}
              {!loginMutation.isPending ? <ArrowRight className="h-4 w-4" /> : null}
            </Button>
          </form>

          <div className="mt-6 rounded-xl border border-slate-200 bg-white/70 px-4 py-3">
            <div className="flex items-start gap-2.5">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-teal-600" />
              <p className="text-xs leading-5 text-slate-500">
                演示账号已预填：<span className="font-mono text-slate-700">demo@paper2exp.local</span> /{" "}
                <span className="font-mono text-slate-700">paper2exp</span>。首次启动自动创建。
              </p>
            </div>
          </div>

          <p className="mt-10 text-center text-[11px] text-slate-400">
            Paper2Exp v0.3.0 · 编排确定性 · 改码交给智能体 · 测试即证据
          </p>
        </div>
      </section>
    </div>
  );
}
