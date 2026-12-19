# Paper2Exp Web

Next.js 14（App Router）+ TypeScript + Tailwind CSS 前端，覆盖 Paper2Exp 的全部八个业务页面。
需要 Node.js 22+ 与 pnpm 11（`packageManager` 已锁定为 pnpm@11.28.5）。

## 启动

```powershell
pnpm install
pnpm dev
```

- 前端：<http://127.0.0.1:3000>
- 默认把 `/api/*` rewrite 到 `http://127.0.0.1:8000`（由 `API_INTERNAL_URL` 覆盖）
- 演示账号：`demo@paper2exp.local` / `paper2exp`

后端需要先启动：

```powershell
cd ..\..\apps\api
..\..\.venv\Scripts\python.exe -m uvicorn paper2exp.main:app --port 8000
```

## 构建

```powershell
pnpm build
pnpm start
```

`pnpm build` 已在本机通过（Next.js 14.2.35，严格 TypeScript）。

## 页面

| 路由 | 页面 | 关键交互 |
|---|---|---|
| `/login` | 登录 | 预填演示账号，登录后写入 Cookie，所有写请求自动附带 `X-CSRF-Token` |
| `/` | 项目空间 | 统计卡、筛选/搜索、删除确认、示例项目一键创建、状态与预算进度 |
| `/new` | 新建项目 | 四步表单；论文/仓库 URL 或上传；执行模式、预算、自动审批与实验配置 |
| `/p/[id]` | 运行详情 | 12 节点 DAG（xyflow）、阶段详情、SSE 实时日志、费用卡、G1/G2 审批、创新点卡片编辑、产物与自愈记录 |
| `/p/[id]/review` | 代码审阅 | Monaco DiffEditor、逐 hunk 接受/拒绝、测试证据、CHANGESET、批准/驳回 |
| `/p/[id]/experiments` | 实验矩阵 | 指标切换热力图、ECharts 分组柱状图、单实验学习曲线、配对 bootstrap 显著性表、缺失项 |
| `/p/[id]/report` | 复现报告 | Markdown 渲染、LaTeX 源码、SVG 主图、Markdown/LaTeX/CSV/PDF/JSON 导出 |
| `/devices` | 设备 | 8 位一次性配对码与倒计时、配对命令、设备在线状态、移除设备 |
| `/settings` | 设置 | 默认预算/执行模式/自动审批偏好、平台能力、Skills 与安全说明 |

## 目录

```text
app/
├─ login/                    登录页
├─ (app)/                    鉴权后的应用壳层（侧边栏 + 顶栏）
│  ├─ page.tsx               项目空间
│  ├─ new/page.tsx           新建项目
│  ├─ p/[id]/                         运行详情
│  ├─ p/[id]/review/                  代码审阅
│  ├─ p/[id]/experiments/             实验矩阵
│  ├─ p/[id]/report/                  复现报告
│  ├─ devices/               设备
│  └─ settings/              设置
├─ globals.css               Tailwind + 报告排版
├─ layout.tsx / providers.tsx
components/
├─ app-shell.tsx             鉴权守卫、侧边栏、移动端抽屉
├─ run-dag.tsx               xyflow 自定义节点/边（Gate 菱形）
└─ ui.tsx                    Button/Input/Card/Badge/Dialog/Toast 等
lib/
├─ api.ts                    fetch + CSRF + 统一错误
├─ use-run-events.ts         EventSource 订阅，run.finished 后主动关闭
├─ types.ts / constants.ts / format.ts
```

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `API_INTERNAL_URL` | `http://127.0.0.1:8000` | Next 服务端 rewrite 的目标。Docker 构建时通过 build arg 固定为 `http://api:8000` |

> Next.js 的 `rewrites` 在构建时固化，因此修改 `API_INTERNAL_URL` 后需要重新 `pnpm build`（或重新构建镜像）。

## 实时日志与 SSE

- 只建立一个 `EventSource` 连接 `/api/v1/runs/{runId}/events`；
- 订阅 `stage.started/completed/failed/log`、`run.*`、`approval.*`、`artifact.*`、`repair.recorded`、`agent.event`、`experiment.*`、`cost.updated` 等事件；
- 服务端会从 `Last-Event-ID` 或事件表起点回放，所以刷新/终态页面也能重建完整日志；
- 收到 `run.finished` 后页面主动关闭连接，避免服务端正常关闭引发浏览器自动重连-回放循环；
- 日志最多保留 5000 行，支持按 level 与所选阶段过滤、自动滚动、复制；
- SSE 事件 380ms 节流触发 React Query 精确失效，避免每个日志/实验事件都打一次完整详情。

## Monaco 本地资产

为了不依赖 CDN，审阅页从本地 `/monaco/vs` 加载 Monaco：

```text
node_modules/monaco-editor/min/vs  ->  public/monaco/vs
```

`scripts/copy-monaco.mjs` 在 `postinstall`、`predev`、`prebuild` 自动运行。`public/monaco` 不提交到版本库，但 Docker 构建与本地构建都会自动复制。

## 已知限制

- `API_INTERNAL_URL` 是构建期配置（见上）；若要让同一镜像指向多个 API 地址，需要把 rewrite 改为运行时代理（中间件或 Route Handler）。
- 自定义仓库若未配置 Codex 或可执行基准，流水线会在 S6/S8 明确失败；前端会展示失败原因与下一步建议，不会伪造成功。
- 内置 Demo 指标来自合成基准，界面与报告中均明确标注。
