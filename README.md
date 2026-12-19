# Paper2Exp

**把一篇论文的“创新点”，变成代码库里一段被测过、被量化过的改动。**

Paper2Exp 是一个把 **Paper → Repo → Environment → Innovation → Ablation → Report** 做成可编排、可审批、可审计、可复现流水线的 Web 平台。本项目按照《Paper2Exp 技术方案书 v0.2》实现，包含：

- **前端**：Next.js 14 App Router + TypeScript + Tailwind + xyflow + Monaco + ECharts
- **后端**：FastAPI + Pydantic v2 + SQLAlchemy 2.0 + SQLite（可切 PostgreSQL）
- **工作流服务**：持久化、可恢复的 S0–S9 阶段编排，G1/G2 人工 Gate，分类重试、自愈记录、预算控制器
- **工具服务**：MCP Hub（`mcp-paper / code / repo / env / runner / test / eval / report` 与受控 `mcp-fs`），按阶段签发 15 分钟白名单令牌并全量审计
- **执行服务**：内置 Python 执行模式（非安全隔离）+ Local Runner（HTTP 长轮询、设备配对、心跳、任务领取、日志/指标回传）
- **内置演示**：随包论文 PDF、目标仓库、补丁与合成基准，一键跑通 **84 个实验（7 变体 × 4 数据集 × 3 种子）** 并生成 Markdown/LaTeX/CSV/PDF 报告

> 当前版本是可本地运行的 M1/M2 形态。与方案书完整生产形态的差异（Temporal、pgvector、MinIO、WSS/mTLS、Docker 沙箱等）在 [docs/IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md) 中逐项披露，不做“已实现”的虚报。

## 快速开始

### 环境要求

- Python 3.11+（验证环境：3.12）
- Node.js 22+（验证环境：24.22）与 pnpm 11（验证环境：11.28.5）
- Git（用于 S3/S6 的工作区快照与 diff；演示模式会用到）
- 可选：Docker / Docker Compose（仅部署时需要）

### 1. 后端

```powershell
cd Paper2Exp
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e apps\api -e services\demo_lab -e services\runner

# 启动 API（默认 sqlite:///data/paper2exp.db，首次启动自动建表与写入演示账号）
cd apps\api
..\..\.venv\Scripts\python.exe -m uvicorn paper2exp.main:app --reload --port 8000
```

API 文档：<http://127.0.0.1:8000/docs> · 健康检查：<http://127.0.0.1:8000/health>

首次启动的演示账号：

```text
邮箱：demo@paper2exp.local
密码：paper2exp
```

### 2. 前端

```powershell
cd apps\web
pnpm install
pnpm dev
```

打开 <http://127.0.0.1:3000>，登录后点击 **“体验示例项目”**。前端把 `/api/*` 反向代理到 `API_INTERNAL_URL`（默认 `http://127.0.0.1:8000`），因此浏览器只访问 Next.js 端口，Cookie 与 SSE 天然同源。

### 3. 一键体验

在首页点击 **“体验示例项目”**：

1. 后端创建 Demo 项目并启动 Run；
2. S0–S2 解析内置论文 PDF，抽取 **SPDRL / RCCA / AGP** 三张创新点卡片（带页码、公式、超参）；
3. G1/G2 在 Demo 模式下自动通过（仍会落审批记录，可在运行页关闭自动通过来手动审阅）；
4. S6 写入真实补丁（`models/innovation.py` 等 3 个文件），执行 shape / hyper / numeric 三类断言与 pytest；
5. S7 展开 7×4×3 = 84 个实验，S8 全部跑完，S9 生成带配对 bootstrap 的消融报告；
6. 约 15–30 秒后可在运行页进入 **实验矩阵** 与 **报告**。

### 4. Docker Compose

```bash
cp .env.example .env       # 按需修改密钥/模型配置
docker compose -f infra/docker-compose.yml up --build
```

浏览器打开 <http://127.0.0.1:3000>。容器内 API 默认使用 SQLite + 本地产物存储，数据卷为 `paper2exp-data`。Docker Compose 不包含 Local Runner；Runner 应安装在用户自己的 GPU 机器上（见下）。

> 本机验收使用 WSL2 Ubuntu 20.04 内的 Docker Engine 28.1.1 + Compose v2.35.1。原生 Docker Engine 不会让 WSL 常驻：如果关闭所有 WSL 会话，容器会停止，下次启动 WSL 时由 `restart: unless-stopped` 拉起。需要持续在线时请看 [docs/OPERATIONS.md](docs/OPERATIONS.md) 的“WSL 中原生 Docker 的生命周期”。

### 5. 接入真实 GPU 机器（Local Runner）

1. 网页进入 **设备**，点击“生成配对码”（8 位、10 分钟有效、一次性）。
2. 在 GPU 机器上，使用相同 Python 环境安装 Runner 包：

   ```bash
   pip install -e services/runner      # 或从仓库根目录安装
   paper2exp-runner pair --api http://<API地址>:8000 --code <8位配对码> --name "我的 GPU"
   paper2exp-runner run
   ```

3. 设备卡片亮起“在线”；把项目执行模式设为 **runner** 后启动 Run。S4 冒烟测试与 S8 实验任务将下发到 Runner。
4. 在网页移除设备后，Runner 的长期令牌立即失效。

> Runner 当前使用出站 HTTP 长轮询 + 设备哈希令牌，不是方案书中的 WSS + mTLS 形态。

## 功能总览

| 方案书章节 | 本仓库实现 |
|---|---|
| 第 1 章 产品定义 | 项目 CRUD、G1 人工确认、A/B/C 可复现性分级、C 级只出方案路径 |
| 第 2 章 系统架构 | Next.js 前端 / FastAPI 接入 / `RunCoordinator` 编排 / Agent 适配 / 内置与 Runner 执行 / SQLAlchemy 数据层 |
| 第 3 章 工作流 | S0–S9 + G1/G2，SSE 事件流，阶段级重试矩阵，L1/L2/L4 自愈记录，预算裁剪与阻断，断点恢复 |
| 第 4 章 Codex 驱动层 | `DemoAgent`（可验证）+ `CodexDriver` 适配器（`PAPER2EXP_CODING_AGENT=codex`）；`AGENTS.md` 契约、白名单校验、CHANGESET、三类断言证据 |
| 第 5 章 MCP 工具层 | 9 个逻辑 Server（8 个主 Server + `mcp-fs`），JSON-RPC `initialize/tools/list/tools/call`，按阶段白名单令牌，`tool_calls` 审计 |
| 第 6 章 本地环境接入 | 8 位配对码、心跳与能力、在线判定、任务队列、日志/进度/指标回传、移除即失效；设备哈希令牌与全链路审计 |
| 第 7 章 RAG 子系统 | PyMuPDF 版面/公式/表格解析，BM25 + 本地 hash 向量 + RRF 混合检索；可选 OpenAI-compatible LLM 抽取与重排；AST 符号索引 |
| 第 8 章 数据模型 | `users, projects, papers, paper_chunks, innovations, repos, code_symbols, alignments, environments, runs, stages, artifacts, agent_sessions, tool_calls, approvals, experiments, metrics, reports, skills, cost_ledger, audit_logs` 及设备/任务/修复记录 |
| 第 9 章 后端 API | 43 个 OpenAPI 路径：鉴权、CSRF、项目/论文/仓库上传、运行、SSE、审批、diff、实验、报告、产物签名下载、设备与 Runner、MCP |
| 第 10 章 前端 | 项目空间、四步新建、DAG 运行详情、代码审阅（Monaco + hunk 决策）、实验矩阵、报告、设备、设置 |
| 第 11 章 实验与消融 | 变体注册表、矩阵展开、预算优先级裁剪、隔离失败、均值±标准差、配对 bootstrap、CSV/LaTeX/PDF 导出 |
| 第 12 章 安全与合规 | Cookie+CSRF、PBKDF2 密码、设备令牌哈希、仓库 URL 公网校验、zip-slip 防护、补丁白名单、测试红线、API 错误码与 trace_id |
| 第 13–14 章 观测/部署 | 结构化审计表、SSE 实时事件、单机 Compose、备份脚本、环境变量模板 |
| 第 15–17 章 里程碑/验收/白盒 | [docs/IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md) 给出 DoD 对照、验证方式与未实现项 |

## 核心流水线

```mermaid
flowchart LR
  S0[S0 摄入<br/>PDF/URL] --> S1[S1 结构化解析]
  S1 --> S2[S2 创新点卡片<br/>A/B/C 分级]
  S2 --> G1{{G1 人工确认}}
  G1 --> S3[S3 仓库发现<br/>克隆/AST 索引]
  S3 --> S4[S4 环境重建<br/>Dockerfile/冒烟]
  S4 --> S5[S5 基线复现]
  S5 --> S6[S6 创新点移植<br/>补丁/三类断言]
  S6 --> G2{{G2 代码审阅}}
  G2 --> S7[S7 消融矩阵<br/>预算裁剪]
  S7 --> S8[S8 实验执行]
  S8 --> S9[S9 聚合报告<br/>CSV/LaTeX/PDF]
  G2 -- 驳回带意见 --> S6
  G1 -- C 级 --> S9
```

阶段之间只通过数据库中的结构化产物交接，任何结论都能回溯到阶段、工具调用、会话/补丁、实验与 artifact。

## 目录结构

```text
Paper2Exp/
├─ apps/
│  ├─ api/                    FastAPI 后端、编排器、MCP Hub、测试
│  │  ├─ paper2exp/
│  │  │  ├─ routers/          REST + SSE + MCP 路由
│  │  │  ├─ services/         阶段、解析、RAG、仓库、环境、报告、统计、Runner 队列
│  │  │  ├─ mcp/              工具注册表、白名单、审计
│  │  │  └─ main.py           FastAPI 应用、异常/CSRF/请求追踪
│  │  └─ tests/
│  └─ web/                    Next.js 前端（App Router）
├─ services/
│  ├─ demo_lab/               合成演示基准（可独立运行/测试的透明引擎）
│  └─ runner/                 Local Runner（配对、心跳、长轮询、执行、回传）
├─ fixtures/                  演示论文 PDF、目标仓库、补丁夹具
├─ infra/                     Dockerfile.api / Dockerfile.web / docker-compose.yml
├─ scripts/                   演示资产生成、后端 E2E、启动与备份脚本
├─ docs/                      架构、验收状态、演示/运维指南、截图
└─ .env.example
```

## 验证与测试

```powershell
# 后端单元 + API 集成测试（临时数据库，不污染 data/）
.\.venv\Scripts\python.exe -m pytest -q apps\api\tests

# 完整 84 实验后端 E2E（临时数据库，约 15 秒）
.\.venv\Scripts\python.exe scripts\verify_backend_e2e.py

# 可选：Playwright 真实浏览器 UI E2E（需要 pip install playwright 与 Chrome）
.\.venv\Scripts\python.exe scripts\verify_ui_e2e.py --base-url http://127.0.0.1:3000
```

当前验证证据：

- 后端 pytest：**11 passed**（含人工 Gate、G2 驳回重跑、幂等、取消、故障注入自愈、预算裁剪、MCP 拒绝越权、设备撤销）
- 全量 E2E：`84/84` 实验成功、`24` 条显著性对比、报告导出 Markdown/LaTeX/CSV/PDF 通过
- Local Runner E2E：完成配对 → 心跳 → 冒烟任务 → 4 个实验任务 → 报告（见 `docs/DEMO_GUIDE.md`）
- 前端：`pnpm build` / `pnpm typecheck` 通过；Playwright 真实浏览器全流程通过（登录 → 一键示例 → 人工 G1/G2 → 审阅 → 实验矩阵 → 报告 → PDF 下载 → 设备/设置）
- Docker Compose：API/Web 镜像在 WSL2 Docker Engine 28.1.1 + Compose v2.35.1 上构建并运行；容器内 84 实验 Demo 成功（详见 `docs/OPERATIONS.md`）

> UI E2E 会在目标实例里真实创建项目并覆盖 `docs/screenshots/`，请只在测试实例上运行。

## 配置

所有后端配置使用 `PAPER2EXP_` 环境变量（见 [.env.example](.env.example)）。常用项：

| 变量 | 默认 | 说明 |
|---|---|---|
| `PAPER2EXP_DATA_DIR` | `<repo>/data` | SQLite、workspace 与内容寻址产物目录 |
| `PAPER2EXP_DATABASE_URL` | `sqlite:///.../paper2exp.db` | SQLAlchemy URL；如使用 PostgreSQL，需安装 `psycopg[binary]` 并自行验证 |
| `PAPER2EXP_SECRET_KEY` | 开发默认值 | JWT 签名密钥；生产必须修改 |
| `PAPER2EXP_DEMO_PASSWORD` | `paper2exp` | 首次启动种子账号密码 |
| `PAPER2EXP_CODING_AGENT` | `demo` | `demo` 使用内置可复现的演示编码器；`codex` 启用 Codex CLI 适配器 |
| `PAPER2EXP_LLM_BASE_URL` / `MODEL` | 空 | 可选 OpenAI-compatible 服务，用于 S2 创新点抽取 |
| `PAPER2EXP_ALLOW_NETWORK` | `true` | 关闭后拒绝论文抓取、仓库克隆、GitHub 搜索 |
| `PAPER2EXP_DEMO_AUTO_APPROVE` | `true` | Demo 一键入口是否自动通过 G1/G2 |

## 重要边界与诚实声明

1. **内置 Demo 是合成基准**：`paper2exp_demo` 使用确定性响应面模拟“屏幕内容修复”的 PSNR/SSIM/LPIPS 与 GPU 小时，用于验证流水线、审批、证据链与报告，不应当被当作真实论文的复现结果。论文 PDF 与“论文指标”由同一脚本生成，报告与界面中都会明确标注。
2. **真实论文/仓库路径需要外部能力**：S4 的镜像构建、S5 的基线命令、S6 的编码智能体分别依赖 Docker/基准适配器/Codex。未配置时流水线会明确失败或标记未运行，不伪造成功或数值。
3. **内置模式在 API 主机的 Python 环境执行冒烟测试**，不是安全沙箱；只应导入可信仓库。不可信代码请使用 Runner 侧隔离（当前 Runner 同样未集成 Docker 隔离执行，待补齐）。
4. **未实现的生产组件**：Temporal、pgvector/bge-m3、MinIO/S3、Kafka、多租户计费、团队协作、WSS+mTLS、Docker-in-Docker 沙箱、Docker 镜像实际构建。替换点与原因见 [docs/IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md)。
5. **法律/合规**：GPL/AGPL 仓库会给出传染性许可提示，但不在本版自动做法律判断；导出报告附来源与许可证信息供人工核查。

## 文档索引

- [架构与关键设计](docs/ARCHITECTURE.md)
- [方案书逐项实现状态 / 验收对照](docs/IMPLEMENTATION_STATUS.md)
- [演示与验证指南](docs/DEMO_GUIDE.md)
- [部署、备份与排障](docs/OPERATIONS.md)
- [最终验证记录与原始日志](docs/verification/README.md)
- [前端 README](apps/web/README.md)
- [自动生成的 OpenAPI（运行后）](http://127.0.0.1:8000/docs)

## 界面预览

| 项目空间 | 运行详情 |
|---|---|
| ![项目空间](docs/screenshots/dashboard.png) | ![运行详情](docs/screenshots/run_detail.png) |

| 代码审阅 | 实验矩阵 |
|---|---|
| ![代码审阅](docs/screenshots/review.png) | ![实验矩阵](docs/screenshots/experiments.png) |

![复现报告](docs/screenshots/report.png)

---

设计与实现遵循方案书的核心取舍：**编排确定性、改码交给可替换的编码智能体、工具标准化并受阶段白名单约束、算力贴着数据、测试即证据、不伪造结果。**
