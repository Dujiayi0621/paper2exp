# 方案书实现状态与验收对照

对应《Paper2Exp 技术方案书 v0.2》。本文件按“**已实现并验证 / 已实现待外部验证 / 未实现或替代**”三类记录，
避免把架构设计当成已交付能力。

## 1. 总览

| 能力 | 状态 | 说明 |
|---|---|---|
| 单机 FastAPI + Next.js + SQLite + 本地对象存储闭环 | ✅ 已实现并验证 | 无外部依赖可跑通 |
| S0–S9 阶段编排 + G1/G2 人工门 | ✅ 已实现并验证 | 演示流水线与人工 Gate 流程均跑通 |
| SSE 事件流/回放/Last-Event-ID | ✅ 已实现 | 终态回放与中断恢复见测试 |
| 人工审批 accept/edit/reject、G2 驳回重跑 | ✅ 已实现并验证 | pytest 覆盖 |
| 分类重试、自愈记录、L1/L2 计划 | ✅ 已实现并验证 | 故障注入测试 L1/L2 恢复记录 |
| 预算裁剪与成本台账 | ✅ 已实现并验证 | 小预算矩阵裁剪测试 |
| 补丁白名单/测试红线/三类断言 | ✅ 已实现并验证（Demo） | Codex 路径需外部 CLI 验证 |
| MCP Hub 9 个逻辑 Server + 阶段令牌 + 审计 | ✅ 已实现并验证 | 越权 403 测试 |
| Local Runner 配对/心跳/长轮询/回传 | ✅ 已实现并验证（本机无 GPU） | 真实 GPU 与隔离未验证 |
| 7×4×3 矩阵、统计、报告（MD/LaTeX/CSV/PDF/SVG） | ✅ 已实现并验证 | 84/84 完成 |
| 前端 8 个页面与构建 | ✅ 已实现并验证 | `pnpm build` / `typecheck` 与 Playwright 浏览器全流程通过 |
| Docker Compose 部署包 | ✅ 已实现并验证 | WSL2 Docker Engine 28.1.1 + Compose v2.35.1；API/Web 容器健康，容器内完整 E2E 通过 |
| 真实论文/仓库的完整复现（Codex + Docker 环境重建） | ❌ 未闭环 | 外部适配器与沙箱不在本版验收范围 |
| Temporal / pgvector / MinIO / WSS+mTLS | ❌ 使用单机替代 | 替换点见架构文档 |

## 2. 按方案书章节

### 第 1 章 产品定义

- 目标场景与输入输出契约：项目、论文 URL/PDF、Git/zip 仓库、预算、执行模式、自动审批已实现。
- A/B/C 可复现性分级：启发式规则；C 级路径在 G1 后跳过 S3–S8 并让 S9 生成方案报告（已手工验证）。
- 非目标：未做多租户计费/团队协作、论文代写、通用代码助手。
- 成功指标中的 Demo 数据：84 个实验 + 24 条显著性对比；其余指标（真实论文成功率、环境重建 P95）需要真实论文集统计，本版未测。

### 第 2 章 系统架构

- 技术栈与方案一致的部分：Next.js 14、Tailwind、xyflow、Monaco、ECharts、FastAPI、Pydantic v2、SQLAlchemy 2、SSE。
- 不一致的部分：Temporal、PostgreSQL+pgvector、MinIO、Docker 沙箱、WSS+mTLS 由单机实现替代；见 [ARCHITECTURE.md](ARCHITECTURE.md) §12。
- 13.1 的 Prometheus/Grafana/Langfuse 未接入；`audit_logs`、`tool_calls`、`cost_ledger`、SSE 事件已实现。

### 第 3 章 工作流

- 已实现：阶段清单与顺序、结构化产物交接、Gate 等待、取消/续跑、Run/Stage 状态、SSE 事件类型、分类重试、自愈记录、预算禁止新任务、C 级提前收敛。
- 实现细节与偏差：
  - 平台用 `RunCoordinator` 代替 Temporal，并通过 `recover_active_runs()` 在进程重启后接续；
  - G1/G2 之外的“G3”没有在阶段列表中，故未实现；
  - L2 动作（换镜像/依赖版本/降 batch）在本版未形成真实执行器；记录层与重试链路已实现，具体外部动作需扩展；
  - 幂等键、artifact 内容寻址、阶段输入哈希已实现；没有做“跨 Run artifact 复用跳过 S2”的优化。

### 第 4 章 Codex 驱动层

- 已实现：阶段级 coding-agent 适配器、AGENTS.md 生成、JSONL 事件映射、`agent_sessions` 与 transcript 产物、白名单与红线、CHANGESET、规模限制、patch 产出。
- DemoAgent：完整实现并验证。
- CodexDriver：代码已实现，但本机未安装/调用真实 Codex CLI，因此属于**待验证**。
- 5 个 Agent 角色以阶段/工具白名单体现，没有实现独立的多角色会话编排。
- “三类断言在 Codex 路径全部通过”尚无自动验证；Codex 路径目前只运行 `pytest -q tests/test_innovation.py` 并记录证据。

### 第 5 章 MCP 与 Skill

- 8 个主 Server + `mcp-fs` 全部注册 JSON Schema 工具。
- 阶段白名单：S1/S2 → paper(+report)；S3 → repo/code；S4 → env/runner/test；S5/S8 → runner/eval；S6 → code/test/fs；S9 → eval/report。
- `initialize / tools/list / tools/call / ping`、JSON-RPC 错误、按阶段 JWT、越权 403、`tool_calls` 审计均已测试。
- Skills 注册表已实现并种子化 `paper-parse`、`port-innovation`、`ablation-matrix`；暂未实现从 Skill 规格动态生成 Agent 提示词/自动执行。
- “工具调用 >32 KB 写对象存储并返回 artifact_ref”未全量落实：报告工具会截断文本并提供 `truncated` 标志；大产物本身通过 artifact 下载。
- 5.9 的契约测试/工具评测/注入测试：本项目实现了部分契约与权限集成测试；50 条真实任务评测与系统化注入测试未完成。

### 第 6 章 本地环境接入

- 已实现并验证：配对码（8 位、10 分钟、一次性）、设备令牌哈希、心跳能力、在线判定、长轮询领取、事件回传、任务取消、移除即失效。
- 未实现：SSH 直连模式、云端容器模式、WSS+mTLS、Runner 内 Docker 沙箱执行、数据集只读挂载。
- Runner 执行自定义仓库实验需要 `command` + `--allow-commands`，且仓库文件不会自动同步到 Runner，因此**自定义仓库的 GPU 实验闭环未完成**。

### 第 7 章 RAG 子系统

- 已实现：PyMuPDF 解析、章节/公式/表格切块、BM25 + 本地 hash embedding + RRF + 规则重排、AST 索引与对齐。
- 未实现/未验证：MinerU/Nougat、bge-m3、bge-reranker-v2-m3、pgvector、50 条/120 条评测集与 Recall@5 62%→89% 的复现。
- 报告中的检索与创新点证据来自规则抽取 + 同包合成论文；不宣称达到真实论文的抽取准确率。

### 第 8 章 数据模型

- 21 张核心表 + `sse_events`、`devices`、`pairing_codes`、`runner_jobs`、`repair_records` 已实现。
- 跨数据库兼容性：SQLAlchemy 模型可切换 URL，但只在 SQLite 上运行与测试；pgvector 索引未实现。
- PDF 与必要文本片段的保留策略：默认保留在 data/；未实现 180 天自动清理。

### 第 9 章 后端 API

- 已实现 43 个 OpenAPI 路径（见 `/openapi.json` 或 `/docs`），覆盖：
  - 登录/登出/me、settings、meta、skills；
  - 项目 CRUD、论文/仓库 zip 上传、论文文件、创新点列表/修改；
  - 运行创建、查询、列表、SSE、取消、续跑、diff、审批；
  - 实验列表/指标/汇总；报告查询/生成；artifact 元数据/签名下载；
  - 配对码、Runner 配对/心跳/任务/事件/完成；
  - MCP servers/permissions/token/RPC。
- 错误码映射使用 `{error:{code,message,details,trace_id}}`；参数校验错误为 400 E_INVALID_ARGS。
- 未实现的对象存储 S3 adapter、Temporal API 代理等不在本版。

### 第 10 章 前端

- 8 个页面 + 登录页全部实现；具体见 [apps/web/README.md](../apps/web/README.md)。
- 技术：Next.js 14 App Router、React Query、Zustand 仅作为可用依赖（未大量使用）、xyflow、Monaco、ECharts、Tailwind。
- 浏览器端 E2E 已通过（登录 → 一键示例 → 审查/审批 → 实验 → 报告/PDF → 设备 → 设置）；截图见 [screenshots/](screenshots/)。
- “虚拟化日志列表”未使用专门虚拟列表库：采用 5000 行环形缓冲 + 普通滚动容器，大数据量下可能需换成虚拟列表。

### 第 11 章 实验与消融

- 已实现并验证：7 变体注册表、7×4×3 展开、预算优先级裁剪、单实验失败隔离、预算中止、均值±std、配对 bootstrap（1000 次）、主表/消融表、CSV/LaTeX/PDF、显著性。
- 内置 Demo 的指标是合成响应面，不是真实模型训练；报告与 UI 都标注了这一点。
- 学习曲线：Demo 生成 50 步合成 loss/psnr 序列；不是实际训练曲线。

### 第 12–14 章 安全/观测/部署

- 安全已实现：Cookie JWT、CSRF、PBKDF2、设备令牌哈希、上传校验、zip-slip/符号链接防护、URL 私网拦截、补丁红线、产物签名 URL、错误 trace_id、审计。
- 未实现：Docker/gVisor 隔离执行、mTLS、密钥托管、日志脱敏器（仅有工具参数 key 过滤）、自动保留清理。
- 观测：未接 Prometheus/Grafana/Langfuse；有结构化日志、SSE、审计表、成本台账。
- 部署：提供 `infra/Dockerfile.api`、`infra/Dockerfile.web`、`infra/docker-compose.yml`、`.env.example`、`scripts/backup.ps1`。Docker Compose 已在本机 WSL2 的 Docker Engine 上实际构建并运行（API/Web 均健康）。

### 第 15–17 章 里程碑/验收/白盒

- 本实现覆盖 M0/M1 的绝大部分与 M2 的 Runner 基础能力；不是按 12 周开发排期逐里程碑执行。
- 方案书 17.8 的 A1–A6 证伪实验未在本环境执行（无真实论文/GPU 用户样本）。
- 没有虚假宣称“复现成功”；Demo 使用合成数据并反复声明边界。

## 3. 第 16 章验收标准的逐条对照

| # | 验收条件 | 状态 | 说明/证据 |
|---|---|---|---|
| 1 | 输入 arXiv 链接，10 分钟内产出含页码公式的创新点卡片 | ⚠️ 代码实现，未在离线测试中验证 | arXiv URL 规范化/下载/解析/抽取已实现；需要外网与真实论文；本机验收用内置 PDF |
| 2 | 自动找到官方仓库并完成环境重建，冒烟通过 | ⚠️ 部分 | 论文 code_url/GitHub 搜索工具已实现；S4 只生成 Dockerfile/指纹并做主机导入冒烟，未实际 docker build；官方仓库发现的外部路径未做现场验证 |
| 3 | 补丁逐 hunk 审阅，可批准/驳回/回滚 | ⚠️ 部分 | 批准/驳回/带意见重跑已验证；**没有实现已批准补丁的一键回滚接口/按钮**；Codex 真补丁待验证 |
| 4 | 补丁附带三类断言证据 | ✅ Demo 通过；⚠️ Codex 路径部分 | Demo 的 assert_shape/hyper/numeric + pytest 全绿；Codex 仅 pytest |
| 5 | 一键生成 7×4×3=84 矩阵并完成至少 20 项 | ✅ 通过 | `scripts/verify_backend_e2e.py` 84/84 完成 |
| 6 | 报告给出主表、消融表、显著性，LaTeX 可编译 | ⚠️ 数据与导出通过；未实际用 TeX 编译 | LaTeX 生成 booktabs 表格，已移除中文字符与错误箭头；环境无 TeX 发行版 |
| 7 | 附可复现清单，换机按清单重跑 | ⚠️ 部分 | 清单/环境指纹/commit/种子/配置哈希已生成；未做跨机器实测 |
| 8 | 真实 GPU 机器配对 5 分钟内接到任务 | ⚠️ 部分 | 配对/领取/执行/回传在本机跑通；无真实 GPU；非 WSS/mTLS |
| 9 | 任意失败阶段显示原因、最后日志、下一步建议 | ✅ 已实现 | 后端 stage.error + hint + repair 记录；前端阶段详情与日志 |
| 10 | 单篇总成本可见且不超预算，超预算阻断 | ✅ 通过（Demo） | 成本卡/成本台账/预算裁剪/阻断逻辑；合成 GPU 口径 |

## 4. 验证命令与最近结果

```powershell
# 后端测试（临时数据库）
.\.venv\Scripts\python.exe -m pytest -q apps\api\tests

# 全量后端 E2E（默认 84 实验，临时数据库）
.\.venv\Scripts\python.exe scripts\verify_backend_e2e.py

# 浏览器 UI E2E（可选，需要 Playwright 与 Chrome；会写入测试数据）
.\.venv\Scripts\python.exe scripts\verify_ui_e2e.py --base-url http://127.0.0.1:3000

# 前端类型检查与生产构建
cd apps\web
pnpm typecheck
pnpm build
```

已验证结果（本机 Windows，2026-12-18）：

- `pytest`：11 项通过；
- `verify_backend_e2e.py`：13/13 项检查通过，84/84 个实验成功，24 条显著性，Markdown/LaTeX/CSV/PDF 均生成；
- 人工 Gate 流程（G1 接受、G2 驳回后重跑、再接受）：7.3 s 完成；
- 故障注入（S1 瞬时、S4 环境）：两次重试后恢复，repair 记录为 L1/L2 recovered；
- 预算裁剪：剩余 GPU 预算仅允许 1 个实验时，S7 正确裁剪并在报告中标注；
- Local Runner（Windows，无 GPU）：配对 → 冒烟 → 4 个实验 → 报告，状态 succeeded；
- MCP：S9 Token 调 `mcp-eval` 成功，调 `mcp-paper` 被 403 拒绝并审计；S2 Token 调 `mcp-paper` 成功、调 `mcp-code` 被拒；
- 前端 `pnpm build` / `pnpm typecheck`：通过（TypeScript strict）；
- Docker Compose：`docker compose -f infra/docker-compose.yml build` 成功；API 与 Web 容器 Up（API healthy）；84 实验 Demo 在容器内跑通；该栈上浏览器全流程通过；
- 浏览器 UI E2E：登录、一键示例、人工 G1/G2、Monaco 审阅、实验矩阵、报告与 PDF 下载、设备配对码、设置全部通过；最终运行无 page error、无失败 HTTP 响应；
- 在最终 Docker Compose 栈上，84 实验 Demo 与 6 实验人工审批 Demo 均 succeeded；报告、PDF artifact 与浏览器下载均通过。

> 测试数据库位于临时目录；生产开发库在 `data/`，已通过 `.gitignore` 排除。

## 5. 尚未实现的关键项（按影响排序）

1. **真实论文/代码库的完整自动复现**：需要真实 Codex 智能体（含 MCP 工具调用）与 Docker 环境构建/执行；
2. **已批准补丁的一键回滚**：可在 G2 前通过 git checkout/clean 实现工作区回滚；当前未提供 API/UI；
3. **Runner 自定义仓库执行与隔离**：需要 Runner 接收镜像/工作区、安全挂载和容器执行；
4. **Temporal 持久化工作流**：当前单进程协调器在崩溃恢复与并发调度方面有边界；
5. **pgvector + 真实 embedding/rerank 及检索评测**；
6. **S3 对象存储、WSS+mTLS、可观测性接入**；
7. **完整工具评测/注入测试/50 条任务基准**；
8. **数据保留自动清理与更完整的审计/脱敏**。
