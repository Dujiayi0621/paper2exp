"use client";

import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Clock3,
  Cpu,
  KeyRound,
  Laptop,
  RefreshCw,
  ShieldCheck,
  Terminal,
  Trash2,
  Wifi,
  WifiOff,
} from "lucide-react";

import {
  Badge,
  Button,
  Card,
  CardHeader,
  CopyButton,
  Dialog,
  EmptyState,
  Skeleton,
  cn,
  useToast,
} from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { formatDateTime, formatRelative } from "@/lib/format";
import type { Device, PairingCode } from "@/lib/types";

function formatCountdown(ms: number): string {
  if (ms <= 0) return "已过期";
  const total = Math.floor(ms / 1000);
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

function DeviceCard({ device, onRemove }: { device: Device; onRemove: (device: Device) => void }) {
  const caps = device.capabilities || {};
  const chips = [
    caps.python ? `Python ${caps.python}` : null,
    caps.torch ? `torch ${caps.torch}` : null,
    caps.docker ? "Docker" : null,
    caps.cuda ? `CUDA ${caps.cuda}` : null,
  ].filter(Boolean) as string[];
  return (
    <Card className={cn("overflow-hidden", device.online ? "border-teal-200" : "border-slate-200")}>
      <div className="flex items-start justify-between gap-3 p-4">
        <div className="flex min-w-0 items-start gap-3">
          <span className={cn("flex h-10 w-10 shrink-0 items-center justify-center rounded-xl", device.online ? "bg-teal-50 text-teal-700" : "bg-slate-100 text-slate-400")}>
            <Laptop className="h-[18px] w-[18px]" />
          </span>
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-slate-900">{device.name}</p>
            <p className="mt-0.5 truncate font-mono text-[10px] text-slate-400">{device.id}</p>
            <div className="mt-2 flex flex-wrap items-center gap-1.5">
              <Badge tone={device.online ? "success" : "neutral"} dot pulse={device.online}>
                {device.online ? "在线" : "离线"}
              </Badge>
              <Badge tone="neutral">{device.gpu_summary || "CPU only"}</Badge>
            </div>
          </div>
        </div>
        <button
          type="button"
          onClick={() => onRemove(device)}
          className="rounded-lg p-1.5 text-slate-400 transition hover:bg-rose-50 hover:text-rose-500"
          aria-label="移除设备"
          title="移除设备"
        >
          <Trash2 className="h-4 w-4" />
        </button>
      </div>
      <div className="grid gap-x-4 gap-y-2 border-t border-slate-100 bg-slate-50/40 px-4 py-3 text-[11px] text-slate-500 sm:grid-cols-2">
        <span className="flex items-center gap-1.5">
          <Clock3 className="h-3.5 w-3.5 text-slate-400" />
          最近心跳：{formatRelative(device.last_seen_at)}
        </span>
        <span className="flex items-center gap-1.5">
          <CheckCircle2 className="h-3.5 w-3.5 text-slate-400" />
          配对于 {formatDateTime(device.paired_at)}
        </span>
      </div>
      {chips.length ? (
        <div className="flex flex-wrap gap-1.5 border-t border-slate-100 px-4 py-3">
          {chips.map((chip) => (
            <span key={chip} className="rounded-md border border-slate-200 bg-white px-2 py-0.5 font-mono text-[10px] text-slate-500">
              {chip}
            </span>
          ))}
        </div>
      ) : null}
    </Card>
  );
}

export default function DevicesPage() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [code, setCode] = React.useState<PairingCode | null>(null);
  const [origin, setOrigin] = React.useState("");
  const [now, setNow] = React.useState(0);
  const [removeTarget, setRemoveTarget] = React.useState<Device | null>(null);

  React.useEffect(() => {
    setOrigin(window.location.origin);
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const devicesQuery = useQuery({
    queryKey: ["devices"],
    queryFn: () => api.get<Device[]>("/api/v1/devices"),
    refetchInterval: 5000,
  });
  const devices = devicesQuery.data || [];
  const online = devices.filter((device) => device.online).length;

  const codeMutation = useMutation({
    mutationFn: () => api.post<PairingCode>("/api/v1/devices/pairing-codes"),
    onSuccess: (data) => {
      setCode(data);
      toast.push("配对码已生成，10 分钟内有效", "success");
    },
    onError: (error) => toast.push(errorMessage(error), "error"),
  });

  const removeMutation = useMutation({
    mutationFn: (id: string) => api.delete<{ ok: boolean }>(`/api/v1/devices/${id}`),
    onSuccess: () => {
      setRemoveTarget(null);
      toast.push("设备已移除，其令牌立即失效", "success");
      queryClient.invalidateQueries({ queryKey: ["devices"] });
    },
    onError: (error) => toast.push(errorMessage(error), "error"),
  });

  const remainingMs = code ? new Date(code.expires_at).getTime() - now : 0;
  const expired = Boolean(code && now > 0 && remainingMs <= 0);
  const apiOrigin = origin || "http://127.0.0.1:8000";
  const codeText = code?.code || "XXXXXXXX";
  const installCommand = "pip install -e services/runner";
  const pairCommand = `paper2exp-runner pair --api ${apiOrigin} --code ${codeText} --name "我的 GPU"`;
  const runCommand = "paper2exp-runner run";

  return (
    <div className="space-y-7">
      <div className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-[0.22em] text-teal-700/70">Compute</p>
          <h1 className="mt-2 text-[28px] font-semibold tracking-tight text-slate-900">设备</h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-500">
            Local Runner 安装在你的 GPU 机器上，只通过出站连接领取任务。配对码 8 位、10 分钟有效且只能使用一次。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone={online > 0 ? "success" : "neutral"} dot pulse={online > 0}>
            {online} 台设备在线
          </Badge>
          <Button variant="secondary" onClick={() => devicesQuery.refetch()} loading={devicesQuery.isFetching}>
            <RefreshCw className="h-4 w-4" />
            刷新
          </Button>
        </div>
      </div>

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)]">
        <Card className="overflow-hidden">
          <CardHeader
            title="配对 Local Runner"
            description="不需要端口映射、VPN 或公网 IP。Runner 只需要能访问本平台 API。"
            icon={<KeyRound className="h-4 w-4" />}
            className="pb-4"
          />
          <div className="border-t border-slate-100 px-5 py-5">
            {!code ? (
              <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-slate-200 bg-slate-50/50 px-5 py-10 text-center">
                <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-white text-teal-700 shadow-card">
                  <Terminal className="h-5 w-5" />
                </span>
                <p className="mt-4 text-sm font-semibold text-slate-800">先生成一个一次性配对码</p>
                <p className="mt-2 max-w-md text-xs leading-5 text-slate-500">
                  生成后在 GPU 机器上执行 <code className="rounded bg-white px-1 py-0.5 font-mono text-[10px] text-teal-700">paper2exp-runner pair</code>，
                  再运行 <code className="rounded bg-white px-1 py-0.5 font-mono text-[10px] text-teal-700">paper2exp-runner run</code>。
                </p>
                <Button
                  variant="primary"
                  className="mt-5"
                  loading={codeMutation.isPending}
                  onClick={() => codeMutation.mutate()}
                >
                  <KeyRound className="h-4 w-4" />
                  生成 8 位配对码
                </Button>
              </div>
            ) : (
              <div className="space-y-5">
                <div className={cn("rounded-2xl border p-5", expired ? "border-slate-200 bg-slate-50" : "border-teal-200 bg-gradient-to-br from-teal-50/80 to-white")}>
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-400">Pairing Code</p>
                      <div className="mt-2 flex items-center gap-3">
                        <span className={cn("font-mono text-[34px] font-semibold tracking-[0.22em]", expired ? "text-slate-400 line-through" : "text-slate-900")}>
                          {code.code.slice(0, 4)}
                          <span className="mx-1.5 text-slate-300">·</span>
                          {code.code.slice(4)}
                        </span>
                        <CopyButton text={code.code} label="复制配对码" />
                      </div>
                    </div>
                    <div className="text-right">
                      <span className={cn("inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium", expired ? "bg-slate-100 text-slate-500" : "bg-white text-teal-700 shadow-sm")}>
                        <Clock3 className="h-3.5 w-3.5" />
                        {expired ? "已过期" : `剩余 ${formatCountdown(remainingMs)}`}
                      </span>
                      <p className="mt-1.5 text-[10px] text-slate-400">有效至 {formatDateTime(code.expires_at)}</p>
                    </div>
                  </div>
                  <p className="mt-4 text-xs leading-5 text-slate-500">
                    配对码只使用一次。过期后请重新生成；已经在线的设备不受影响。
                  </p>
                </div>

                <div>
                  <div className="mb-2 flex items-center justify-between">
                    <p className="text-xs font-semibold text-slate-700">在 GPU 机器上执行</p>
                    <span className="text-[10px] text-slate-400">Python 3.11+</span>
                  </div>
                  <div className="space-y-2">
                    {[
                      { command: installCommand, note: "在仓库根目录安装 Runner（首次）" },
                      { command: pairCommand, note: "使用当前配对码换取长期设备身份" },
                      { command: runCommand, note: "启动心跳与任务领取循环" },
                    ].map((item) => (
                      <div key={item.command} className="overflow-hidden rounded-xl border border-slate-200 bg-slate-950">
                        <div className="flex items-center justify-between border-b border-white/[0.06] px-3 py-1.5">
                          <span className="text-[10px] text-slate-400">{item.note}</span>
                          <CopyButton text={item.command} label="复制" variant="ghost" className="!text-slate-300 hover:!bg-white/10 hover:!text-white" />
                        </div>
                        <pre className="overflow-x-auto px-3.5 py-2.5 font-mono text-[11px] leading-5 text-teal-100">{item.command}</pre>
                      </div>
                    ))}
                  </div>
                </div>
                <Button variant="secondary" size="sm" loading={codeMutation.isPending} onClick={() => codeMutation.mutate()}>
                  <RefreshCw className="h-3.5 w-3.5" />
                  重新生成配对码
                </Button>
              </div>
            )}
          </div>
          <div className="grid gap-2 border-t border-slate-100 bg-slate-50/50 px-5 py-4 text-[11px] leading-5 text-slate-500 sm:grid-cols-3">
            <span className="flex items-start gap-2"><ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal-600" /> 出站连接，无需开放端口</span>
            <span className="flex items-start gap-2"><ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal-600" /> 令牌哈希存储，可随时移除</span>
            <span className="flex items-start gap-2"><ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal-600" /> 能力指纹随心跳上报</span>
          </div>
        </Card>

        <Card className="overflow-hidden">
          <CardHeader
            title="已配对设备"
            description={devices.length ? `共 ${devices.length} 台；在线设备将在 S4 冒烟与 S8 实验中领取任务。` : "还没有设备配对。"}
            icon={<Cpu className="h-4 w-4" />}
            className="pb-4"
            action={
              devices.length ? (
                <span className="flex items-center gap-1.5 text-[11px] text-slate-400">
                  {online > 0 ? <Wifi className="h-3.5 w-3.5 text-teal-600" /> : <WifiOff className="h-3.5 w-3.5" />}
                  {online} / {devices.length} 在线
                </span>
              ) : null
            }
          />
          <div className="space-y-3 border-t border-slate-100 p-5">
            {devicesQuery.isLoading ? (
              <>
                <Skeleton className="h-32" />
                <Skeleton className="h-32" />
              </>
            ) : devicesQuery.isError ? (
              <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
                设备列表加载失败：{errorMessage(devicesQuery.error)}
              </div>
            ) : devices.length === 0 ? (
              <EmptyState
                icon={<Laptop className="h-5 w-5" />}
                title="等待第一台 GPU 机器"
                description="按左侧步骤生成配对码并在 GPU 机器上启动 Runner；设备上线后会以 15 秒心跳出现在这里。"
              />
            ) : (
              devices.map((device) => <DeviceCard key={device.id} device={device} onRemove={setRemoveTarget} />)
            )}
          </div>
        </Card>
      </div>

      <div className="flex items-start gap-3 rounded-2xl border border-amber-200 bg-amber-50/60 px-4 py-3.5 text-xs leading-5 text-amber-900/80">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
        <p>
          <span className="font-medium">安全边界：</span>
          当前 Runner 使用 HTTP 长轮询 + 设备哈希令牌，不是方案书中的 WSS + mTLS 形态；执行器也未集成 Docker/gVisor 隔离。
          仅在你信任的代码库和网络环境中启用 Runner 的任意命令执行能力（<code className="font-mono">--allow-commands</code>）。
        </p>
      </div>

      <Dialog
        open={Boolean(removeTarget)}
        onClose={() => setRemoveTarget(null)}
        title="移除设备"
        description="设备令牌会立即失效，Runner 将无法继续心跳、领取任务或回传结果。尚未被领取的任务会重新排队。"
        size="sm"
        footer={
          <>
            <Button variant="ghost" onClick={() => setRemoveTarget(null)}>取消</Button>
            <Button
              variant="danger"
              loading={removeMutation.isPending}
              onClick={() => removeTarget && removeMutation.mutate(removeTarget.id)}
            >
              <Trash2 className="h-4 w-4" />
              确认移除
            </Button>
          </>
        }
      >
        <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
          <p className="text-sm font-medium text-slate-900">{removeTarget?.name}</p>
          <p className="mt-1 text-xs text-slate-500">{removeTarget?.gpu_summary || "CPU only"}</p>
        </div>
      </Dialog>
    </div>
  );
}
