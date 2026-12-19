# 架构与关键设计

本文描述**实际运行的实现**，而不是完整的远期生产蓝图。与方案书 v0.2 的差异在最后一节和
[IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) 中明确列出。

## 1. 设计目标与硬约束

1. **编排确定性**：流程走向由工作流代码决定，不由模型决定；阶段之间只交接结构化产物。
2. **模型可替换**：编码智能体通过窄接口接入；内置 DemoAgent 可复现，CodexDriver 可选。
3. **工具可授权**：所有工具经 MCP Hub 暴露，按阶段下发短期白名单令牌并审计。
4. **事实不伪造**：任何失败/缺失都落库并在 UI 与报告中展示；测试即证据；不填充缺失指标。
5. **单机可运行**：本地只需要 Python/Node；数据、产物、工作区全部可迁移到 `data/`。
6. **可追溯**：结论可回溯到 Run → Stage → Artifact → AgentSession/ToolCall/Approval → Experiment/Metric。

## 2. 单机运行拓扑

```mermaid
flowchart TB
  subgraph Browser[浏览器]
    Web[Next.js 14 App Router<br/>React Query · xyflow · Monaco · ECharts]
  end
  Web -->|/api/* rewrite| API[FastAPI 网关<br/>JWT Cookie + CSRF + SSE + 签名下载]
  API --> Coord[RunCoordinator<br/>DB-backed S0–S9 推进]
  Coord --> Exec[StageExecutor<br/>同步阶段实现，在工作线程执行]
  Exec --> Tools[MCP Hub<br/>9 个逻辑 Server]
  Exec --> RunnerQ[RunnerJob 队列]
  Runner[Local Runner<br/>配对 · 心跳 · 长轮询 · 执行 · 回传] -->|出站 HTTP| API
  RunnerQ --> Runner
  Exec --> Store[(内容寻址产物<br/>data/storage)]
  Exec --> Work[(每次 Run 独立 workspace)]
  API --> DB[(SQLite / SQLAlchemy)]
  API --> Store
  API --> OpenAI[可选 OpenAI-compatible LLM / Codex CLI]
```

- **API、Orchestrator、MCP Hub 在同一 FastAPI 进程**；这是单机形态的取舍，减少运维组件。
- **StageExecutor 在线程中执行**，避免阻塞事件循环；阶段通过独立 SQLAlchemy Session 提交进度与事件。
- **SSE 事件是持久化的**（`sse_events` 表），服务重启/页面刷新可从 `Last-Event-ID` 或起点回放。
- **Runner 独立部署在用户 GPU 机器**；不开放入站端口。

## 3. 方案书六个关键决策的落地

| ADR | 方案书决策 | 本实现 |
|---|---|---|
| ADR-1 | 编排与智能体分离 | `services/orchestrator.py` + `services/stages.py`，状态落库；模型只出现在 S2 可选抽取与 S6 适配层 |
| ADR-2 | 工具统一走 MCP | `mcp/registry.py`、`routers/mcp.py`，JSON-RPC `initialize/tools/list/tools/call`，阶段白名单令牌 |
| ADR-3 | Agent 只改代码，不做编排 | DemoAgent 只写允许文件；Codex 通过 `AGENTS.md` 契约工作，不允许决定阶段 |
| ADR-4 | 本地算力出站连接 | Local Runner 主动心跳与长轮询；设备哈希令牌；移除设备即失效 |
| ADR-5 | 版本快照锁定 | `runs.context`、artifact SHA-256、`config_hash`、环境指纹与工具/工作流版本进入报告 |
| ADR-6 | SSE 而非 WebSocket | `GET /api/v1/runs/{id}/events`，自动重连与 `Last-Event-ID`；审批走 REST |

## 4. 工作流

### 4.1 节点

`STAGES = S0, S1, S2, G1, S3, S4, S5, S6, G2, S7, S8, S9`

十个执行阶段 + 两个人工门，共 12 个 DAG 节点。方案书文字称“九阶段”，但同一份文档的阶段列表为
S0–S9 与 G1/G2；本实现以后者为准。

### 4.2 阶段实现

| 节点 | 实现要点 |
|---|---|
| **S0 摄入** | 支持 `arXiv /abs/`（转 `/pdf/`）、OpenReview forum（转 PDF）、PDF 直链、手动上传 PDF、内置 `builtin://demo-paper`。校验 `%PDF`、80 MB 上限、页数 ≥ 3。PyMuPDF 抽取标题/作者/年份/摘要/代码链接，同时把完整解析结果存为 artifact，S1 复用。 |
| **S1 解析** | 逐页 `get_text("dict", sort=True)` 保留坐标；识别章节标题、公式（如 `L = ...`）、图注与表格；写入 `paper_chunks` 并生成检索向量；公式/表格独立成块。`stats.degraded` 在没有章节时标降级。 |
| **S2 创新点抽取** | 规则优先：贡献列表（含 PDF 折行重组）与“We propose/design/introduce”句式；抽取模块缩写/名称、公式（含 Method 章节的 “Equation (N)” 交叉引用）、全局超参；生成证据页/章节/bbox/来源。可选 OpenAI-compatible LLM 抽取，失败自动回退。给出 A/B/C 分级。 |
| **G1 确认** | 运行停在 `waiting_human`；审批载荷包含创新点摘要、预算与矩阵估算。支持 accept / edit（配合 `PATCH /innovations/{id}`）/ reject。C 级确认后跳过 S3–S8，直接进入 S9 生成方案报告（阶段标 `skipped`）。 |
| **S3 仓库发现** | 目标库来自 Git URL、zip 或内置夹具；复制到 `data/workspaces/{project}/{run}/target` 并做本地 git baseline commit。论文 code_url 可克隆官方仓库；无官方源时降级为 B（演示场景除外）。AST 解析 Python 顶层函数/类/方法、签名、调用与 import；非 Python 使用轻量正则。生成 code_map 与 auto alignment。 |
| **S4 环境重建** | 解析 requirements.txt / pyproject.toml / environment.yml，生成 Dockerfile、依赖锁哈希与环境指纹。内置模式对仓库做**导入冒烟测试**；Runner 模式把 `smoke_test` 任务下发并等待。 |
| **S5 基线复现** | Demo：运行 full 模型 Screen × seeds，并与随包论文表比较偏差（同一确定性合成引擎，因此偏差约为 0，报告中声明）。自定义场景：未配置可执行基准时标记 `not_configured` 并降级 B，绝不伪造基线数值。 |
| **S6 移植** | 演示：DemoAgent 将夹具补丁写入 workspace（仅 models/**、tests/test_innovation.py），执行 `pytest -q tests/test_innovation.py`，并动态加载 `models/innovation.py` 做 shape/hyper/numeric 三类断言。真实 Codex 路径通过 `PAPER2EXP_CODING_AGENT=codex` 启用适配器。改动经过范围/红线/规模（≤400 行）/CHANGESET 校验，生成 diff、证据 artifact 与 `agent_sessions`。 |
| **G2 审阅** | 等待人工 accept/reject；前端按 hunk 提供决定并随审批提交。驳回带意见回到 S6 重试一次，再驳回则失败。 |
| **S7 矩阵** | 变体×数据集×种子展开；按预算计算可执行数量；排序优先级：full 且首种子（主表）→ 其他变体首种子（消融）→ full 其他种子 → 其他变体其他种子；记录 trimmed 清单。 |
| **S8 执行** | 内置模式逐实验调度 Demo 基准并流式写入 `metrics`、成本与 SSE；Runner 模式逐个入队并等待回传。单实验失败隔离，预算耗尽时将剩余任务标 canceled 并在报告中体现。 |
| **S9 报告** | `compute_aggregates` 计算均值/std；在每个数据集上对 full 与各变体做同种子配对差值的 1000 次 bootstrap，输出 95% CI 与双侧近似 p 值；生成 Markdown、LaTeX、CSV、PDF、SVG、reproducibility JSON 与 report bundle。 |

### 4.3 状态机

```text
Run:   pending → running → waiting_human → running → succeeded
                              │                       ├→ failed
                              └── reject ─────────────┘
                              └── cancel → canceled
Stage: pending / running / waiting_human / succeeded / failed / skipped / exhausted / canceled
Experiment: queued / dispatched / running / succeeded / failed / canceled
```

- 每个 Stage 每次重试创建新行 `attempt+1`；UI 与序列化显示最新 attempt 和 attempts_count。
- `waiting_human` 阶段通过轮询审批行（0.25 s）决定后续；不依赖内存事件，所以进程重启可恢复。
- Run 成对提交状态与 SSE 事件；应用重启由 `lifespan` 调用 `recover_active_runs()` 重新接续。
- 取消路径会标记未完成阶段、待处理审批与 Run 为 canceled，并取消协调器任务。线程中的阶段若仍在运行，会在下一个安全点检查 Run 已取消。

### 4.4 重试与自愈

- `StageError` 带分类：`transient / tool / model / environment / resource / code / data / security / budget / too_large`。
- 分类决定重试次数与退避（`workflow_spec.CATEGORY_RETRY` 与 `STAGE_TIMEOUT_SECONDS`）。
- 每次失败写 `repair_records`，包含 category、signal、diagnosis、plan(action, delay, retry_limit 等)、level 与 outcome。重试成功后将最近的 retrying 记录更新为 `recovered`。
- 层次：瞬时/工具/模型为 L1；环境/资源为 L2（重新解析/调整参数后重试）；数据/安全/预算转 L4 失败或待人工。
- **实现诚实性**：当前的 L2 动作会改变重试上下文与提示，但未内置完整的“换依赖版本/降 batch/换镜像”执行器；这些是后续接入点。当前可用真实故障注入（`project.fault_injection`）验证分类重试与记录链路。
- **红线**：`coding_agent.validate_change_scope` 拒绝依赖锁、`.github`、vendor、除 `tests/test_innovation.py` 外的测试路径与路径穿越；失败立即 `security` 分类且不重试。

### 4.5 预算与成本

- `cost_ledger` 记账 `token` / `gpu` 用量；`runs.spent_usd / spent_gpu_hours / spent_tokens` 同步更新（`budget.py`）。
- S6 前检查 USD 与 Token 硬上限；S7 依据剩余 GPU 小时与 USD 计算可执行矩阵数并按优先级裁剪；S8 每任务前再次检查，不足标记剩余任务 canceled。
- Demo 的 GPU 小时是按数据集/变体/种子确定的合成估算，单价由 `PAPER2EXP_GPU_COST_PER_HOUR` 决定；报告与界面明确标识。

### 4.6 幂等与内容寻址

- `POST /runs` 支持 `idempotency_key`；同一项目存在 active run 时拒绝新运行（重复同键返回原运行）。
- Artifacts 写入本地内容寻址目录（SHA-256），同 run/stage/name 相同内容复用行。
- Stage 记录 `input_hash` 与 `idempotency_key`；演示中阶段成功后再执行新 Run 会重建独立 workspace，不复用半成品。
- 实验有唯一约束 `(run_id, variant, dataset, seed)`；S7 在重新展开矩阵时先清理旧实验，S8 对已成功的实验跳过以避免重复记账。

## 5. 智能体层

### 5.1 接口

`CodingAgent` 的语义对应 `start / stream / approve / cancel`。本版本实现的是更窄的**阶段级适配器**：
在 S6 内启动一次会话、消费事件、验证产物。Codex 路径由 `services/coding_agent.run_codex_stage` 调用 CLI，
展示如何替换为真正的长会话 driver。

### 5.2 内置 DemoAgent

- 输入：`fixtures/demo_patch` 的 3 个文件（`models/innovation.py`、`models/__init__.py`、`tests/test_innovation.py`）。
- 输出：真实 git diff、`CHANGESET.json`、三类断言证据与 pytest 输出。
- 价值：不依赖外网/LLM，使整条工作流、人工审批、重试和报告都可重复验证。

### 5.3 Codex 路径

`PAPER2EXP_CODING_AGENT=codex` 时：

1. 生成 `AGENTS.md`，写入 workspace 的 `.paper2exp/` 并加入 `.git/info/exclude`；
2. 执行 `codex exec --json --cd ...`，逐行解析事件映射为 `agent.event`；
3. 校验改动白名单/锁文件/测试红线/400 行上限与 CHANGESET；
4. 执行 `pytest -q tests/test_innovation.py`；
5. 将 transcript、patch、CHANGESET 存为 artifact。

该适配器未在本环境用真实 Codex CLI 验证，属于“接口与代码已存在、能力依赖外部 CLI/凭据”的部分。

### 5.4 上下文与校验原则

本版本的证据包由解析块、hooks 与代码地图组成；白名单、禁改路径与测试红线在服务端强制。
三类断言的演示证据包含：输入张量 shape/哈希、dtype/device、ρ/window/λ 超参核对、max|Δ| 与相对误差、
参考输出哈希、随机种子。

## 6. MCP 工具层

### 6.1 Server 清单

| Server | 工具 | 允许阶段（令牌白名单） | 说明 |
|---|---|---|---|
| `mcp-paper` | parse_pdf / get_section / get_equation / get_table / search | S1、S2 | 解析结果读取与混合检索 |
| `mcp-code` | index_repo / search_symbol / get_symbol / call_graph / grep | S3、S4、S6 | AST/符号索引 |
| `mcp-repo` | search_github / clone / verify_match / license_check | S3、S4 | 仓库发现；克隆需通过 URL 安全校验 |
| `mcp-env` | probe / resolve_deps / build_image / smoke_test | S4 | 依赖解析、指纹、冒烟 |
| `mcp-runner` | submit_job / job_status / stream_logs / cancel | S5、S8 | 任务队列与日志 |
| `mcp-test` | run_pytest / assert_shape / assert_hyper / assert_numeric | S4、S6 | 测试证据 |
| `mcp-eval` | compute_metrics / compare_runs / significance | S5、S8、S9 | 聚合与统计 |
| `mcp-report` | render_table / export_latex / export_figure | S1、S2、S9 | 表格/LaTeX/图 |
| `mcp-fs` | read_file / write_file | S6 | 白名单目录与 `tests/test_innovation.py` 的受限写 |

`mcp-fs` 是方案书 5.5/5.6 提到但未列入八个 Server 清单的额外逻辑 Server。所有 Server 在同一个 FastAPI 进程中注册，
但工具权限、schema 与审计记录彼此独立。

### 6.2 协议与鉴权

- HTTP 端：`POST /api/v1/mcp/{server}`，JSON-RPC 2.0：`initialize`、`tools/list`、`tools/call`、`ping`；
- `POST /api/v1/runs/{id}/mcp-token {"stage":"S6"}` 签发 15 分钟 JWT（用户登录 + CSRF），claims 绑定 run 与 stage；
- 请求头 `X-MCP-Token`；越权调用返回 HTTP 403 / JSON-RPC `-32003`，并写入 `tool_calls` 的 `denied` 记录；
- 使用 Cookie 调用 MCP HTTP 端时同样校验 `X-CSRF-Token`；
- 每次工具调用记录 server/tool、参数摘要（过滤 token/password/secret/key）、耗时、结果摘要、错误。若来自 agent token，还会同时发出 `agent.event(tool_call)` SSE。

### 6.3 工具契约

- **Schema 先行**：每个工具都有完整 JSON Schema，`validate_args` 检查必填字段、参数类型与未知参数。
- **统一错误码**：`E_INVALID_ARGS / E_AUTH / E_PERM / E_NOT_FOUND / E_STATE / E_TOO_LARGE / E_BUDGET / E_INTERNAL`。
- **幂等**：写类业务（任务提交、审批、运行启动）在资源层有唯一约束/幂等键；工具入参中的 idempotency_key 语义由具体工具能力决定。
- **大对象引用**：报告/补丁等大产物落对象存储并暴露 artifact id + 签名下载 URL；MCP 文本结果在 30 KB 处截断文本预览，结构化结果仍可通过 artifact 读取。
- **版本**：每个 Server 暴露 `version`；run 上下文记录阶段/工作流/工具版本，报告包含对应版本快照。

## 7. RAG 与代码索引

### 7.1 论文解析

- 版面：PyMuPDF 页面文本 dict（带 bbox 与字号）；对双栏论文只做了 `sort=True` 的阅读序近似。
- 章节：支持 Abstract / Introduction / Related Work / Method / Experiments / Results / Discussion / Conclusion / References / Acknowledgements 以及编号标题、加粗标题；无法识别时降级为 text chunks 并标记。
- 公式/表格/图注独立成块；表格使用 PyMuPDF `find_tables()` 输出 Markdown。
- 不跨页切块，chunk 保留 `page + bbox`。

### 7.2 检索

`search` / 内部 S1 探针：

1. BM25（自实现，k1=1.5, b=0.75）取前 50；
2. 稠密向量（本地 256 维特征哈希 embedding）余弦取前 50；
3. RRF（k=60）融合；
4. 轻量重排：词项重叠 + 指标/公式类型加权；
5. 返回 top-k 的 chunk_id、页码、section、bbox 与分数。

未使用 `bge-m3` 与 cross-encoder；本地 hash embedding 只用于演示检索链路，不能宣称达到方案书中的 Recall 目标。
如配置 OpenAI-compatible 服务，S2 可用 LLM 做创新点抽取；检索层的外部 embedding 适配点已保留在 `services/rag.py`。

### 7.3 AST 索引

- Python：`ast` 提取 class/function/method、源码位置、参数签名、docstring、import 与调用名。
- JS/TS/Go/Java：轻量正则提取函数与类。
- 粗粒度调用图：依据同名符号与 calls 列表构造；用于 `mcp-code.call_graph`。
- 文件限制：≤2500 文件、单文件 ≤1.5 MB；忽略 `.git/node_modules/.venv` 等目录。

### 7.4 三对齐

- 公式 → 模块：规则为模块提示/名称匹配 + Method 章节中的 Equation 交叉引用；
- 模块 → 代码：对 innovation 的 title/claim/module_hint 做符号搜索，取前 2 条写 `alignments`；
- 超参 → 配置：抽取到的 hyper 字典随 alignment 保存，G1 可人工编辑 innovation 卡片；
- 这是启发式对齐，不是完整的程序图分析。

## 8. Local Runner 协议

### 8.1 配对

`POST /api/v1/devices/pairing-codes` → 8 位码（字符集排除 0/O/1/I 等易混字符），10 分钟过期、一次性。
Runner 端 `pair` 上报能力并换取 `p2e_dev_` 开头的长期令牌；服务端只存 SHA-256。

### 8.2 心跳与任务

- 心跳：`POST /api/v1/runner/heartbeat`，默认 15 s；超时 60 s 判离线。
- 领取：`GET /api/v1/runner/jobs?wait=20` 长轮询，在单个事务中领取最老且优先级最高的 `queued` 任务；
- 事件：`POST /api/v1/runner/jobs/{id}/events` 批量日志/进度/指标，转为 SSE 事件；
- 完成：`POST /api/v1/runner/jobs/{id}/complete`，服务端更新 `runner_jobs`，若带 `experiment_id` 则同步更新实验与 metrics；
- 移除设备：令牌立即吊销；未领取任务重新排队。

### 8.3 执行器能力

- 支持 `smoke_test`（演示场景）与 `experiment`（演示场景：调用 `paper2exp_demo` 基准）；
- `custom/command` 任务仅在启动参数带 `--allow-commands` 时执行，属于显式信任开关；
- Runner 与 API 的通信目前是 HTTP 长轮询 + 设备令牌，不是 WSS + mTLS。
- Runner 不内置 Docker 隔离，也不能把任意仓库文件自动同步到 Runner；这是“自定义仓库 GPU 实验”尚未闭环的部分。

## 9. 数据模型

核心表（SQLAlchemy 2.0）：

```
users, projects, papers, paper_chunks, innovations
repos, code_symbols, alignments, environments
runs, stages, artifacts, agent_sessions, tool_calls, approvals
experiments, metrics, reports, skills, cost_ledger, audit_logs
devices, pairing_codes, runner_jobs, repair_records, sse_events
```

关键约束/索引：

- `paper_chunks(paper_id, kind)`、`repos(project_id, role)`、`code_symbols(repo_id, name)`；
- `stages(run_id, key, attempt)` 唯一；
- `experiments(run_id, variant, dataset, seed)` 唯一；
- `tool_calls(session_id, server)`、`approvals(run_id, gate)`、`cost_ledger(run_id)`；
- `runs(project_id, idempotency_key)` 索引；
- artifacts 按内容 SHA-256 命名存储，但 DB 行保留 run 归属与元数据。

默认 SQLite（WAL、外键开启），通过 `PAPER2EXP_DATABASE_URL` 可切换 SQLAlchemy 兼容数据库；
本版未在 PostgreSQL + pgvector 上完成集成测试。

## 10. 安全模型

### 10.1 已实现

- 浏览器：HttpOnly JWT（HS256）Cookie，SameSite=Lax；非安全方法做 Cookie + Header 双提交 CSRF。
- 密码：PBKDF2-HMAC-SHA256（390k iterations，随机盐）；登录失败不区分用户是否存在。
- 设备：长期随机令牌仅存哈希；移除即失效；配对码 10 分钟一次性。
- 上传：PDF 80 MB、zip 300 MB，校验文件头/zip 合法性；zip 解压防路径穿越、符号链接、文件数与总大小限制。
- 仓库 URL：仅 http(s)；拒绝 localhost/内网/保留 IP 与 DNS 解析到内网的目标；禁止内嵌口令。
- 补丁红线：依赖锁、CI、vendor、其他测试文件、路径穿越一律拒绝；
- 内置执行：在 API 主机的 Python 运行冒烟测试/测试，**不是安全沙箱**。生产必须切换到容器/Runner 隔离。
- 产物下载使用 30 分钟签名 URL（JWT），不暴露存储路径。
- 统一错误响应附带 trace_id；未知异常不返回堆栈。
- 审计：项目/审批/删除/设置/设备操作写 `audit_logs`；工具调用写 `tool_calls`；凭证类键名不会进入工具参数摘要。

### 10.2 未实现/需外部补齐

- gVisor / seccomp / 网络命名空间 / 只读根文件系统的沙箱执行；
- WSS + mTLS、mTLS 证书轮换、Redis 速率限制；
- 对象级加密、Secret Manager 集成、凭证扫描器；
- 180 天数据保留自动清理任务；
- 多租户隔离与配额/计费。

## 11. 前端架构

- App Router。`(app)` 路由组通过 `AppShell` 做会话守卫与侧边导航。
- React Query 管理服务端状态；API 层统一处理 cookie/CSRF、错误 envelope 与 401 重定向。
- SSE：`useRunEvents` 单一连接；收到 `run.finished` 主动关闭，避免终态重连回放；SSE 事件 380ms 节流触发查询失效；
- 日志：客户端环形缓冲最多 5000 行，按 level/阶段过滤，可复制；
- 图表：ECharts（柱状图、学习曲线）；DAG：xyflow 自定义节点与四向 Handle；
- Diff：Monaco 本地资源（`public/monaco/vs`），逐 hunk 决策与批准/驳回绑定；
- 可访问性：按钮语义/aria-label、键盘 Esc 关闭对话框、焦点可见环、移动端抽屉；
- 响应式：xl 以下按列堆叠，表格/热力图可横向滚动。

## 12. 与生产蓝图的替换点

| 方案书组件 | 当前实现 | 迁移路径 |
|---|---|---|
| Temporal | DB-backed `RunCoordinator` + 持久化事件/阶段状态 | 把 StageExecutor 注入 Temporal Activity；run/stage 状态机与重建逻辑复用；Gate 用 signals；history 驱动重试 |
| PostgreSQL + pgvector | SQLite + JSON 向量（可配 SQLAlchemy URL） | 切 Postgres，chunks 增加 vector 列与 HNSW；embedding 列迁移；RAG 检索函数改 SQL |
| MinIO / S3 | 本地内容寻址目录 + 签名 URL | 实现 `Storage` 的 S3 adapter，artifact URI 保持内容寻址 |
| Docker-in-Docker 沙箱 | 内置主机 Python / Runner 演示执行 | 在 Runner 中实现容器执行与资源限制；S4 构建镜像验证；执行器接收镜像 digest |
| 真实 Codex CLI | `DemoAgent` + 可选 CodexDriver | 配置 Codex CLI / MCP 接入，启用 `PAPER2EXP_CODING_AGENT=codex`；补充真实三类断言工具调用 |
| bge-m3 + reranker | 本地 hash embedding + 规则重排 | 在 `rag.embed_text` 与 reranker 注入模型服务；新增离线评测集与指标记录 |
| WSS + mTLS | HTTP 长轮询 + device token | 在 API 前接 TLS 代理；Runner 改 WSS 双向认证；仍保持“只出不进” |
| Prometheus / Grafana / Langfuse | `audit_logs` / `cost_ledger` / SSE | 暴露 `/metrics`，OTel spans，LLM 调用上报 Langfuse；成本表保持为事实源 |
