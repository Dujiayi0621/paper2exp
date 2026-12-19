# 部署、运维与排障

## 1. 本地开发

```powershell
cd D:\Paper2Exp
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e apps\api -e services\demo_lab -e services\runner

cd apps\web
pnpm install
pnpm dev
```

后端单独启动：

```powershell
cd D:\Paper2Exp\apps\api
..\..\.venv\Scripts\python.exe -m uvicorn paper2exp.main:app --port 8000
```

演示环境依赖 Node.js 22+、pnpm 11、Python 3.11+（验证于 3.12），以及 Git。

## 2. WSL2 中安装 Docker（测试机已执行）

测试 Windows 机器一开始没有 Docker。本仓库提供安装脚本：

```powershell
wsl -u root -- bash /mnt/d/Paper2Exp/scripts/install_wsl_docker.sh
wsl --shutdown
```

它会：

1. 添加 Docker 官方 apt 源（Ubuntu 20.04 focal）；
2. 安装 `docker-ce`、`containerd.io`、`docker-buildx-plugin` 与 `docker-compose-plugin`；
3. 把默认用户 `djy` 加入 `docker` 组；
4. 在 `/etc/wsl.conf` 打开 `[boot] systemd=true`，启用 docker/containerd 服务。

重新进入 Ubuntu 后验证：

```bash
docker --version
docker compose version
docker run --rm hello-world
```

注意：

- 该脚本需要 WSL2 与支持 systemd 的较新 WSL；
- 启用 systemd 后需执行一次 `wsl --shutdown`；
- 如果只使用 Docker Desktop，则不要再启用 WSL 内的 Docker Engine，二者选其一；
- Docker 数据根目录在 WSL 虚拟磁盘内（测试机虚拟磁盘位于 D:\WSL，未占用接近满的 C 盘）。

### WSL 中原生 Docker 的生命周期

WSL 的发行版会在没有任何 WSL 会话/进程后自动停止，此时运行在其中的 Docker 容器也会停止（即使启用了 systemd）。
`restart: unless-stopped` 会在下次启动 WSL 时把容器拉起来，但服务不是常驻的。

如果希望 Docker/Compose 服务持续在线，任选其一：

1. **保留一个 WSL 会话**（最直接）。在 Windows PowerShell 中执行并保持该窗口：

   ```powershell
   wsl -d Ubuntu-20.04 --exec sleep infinity
   ```

   或在 Ubuntu 终端里保持一个 shell 不关闭。需要长期后台运行时，可以把上面的命令加入 Windows 任务计划（登录时启动）。
2. 改用 **Docker Desktop for Windows**，它的后台服务会负责 WSL 集成与生命周期，但不要与 WSL 内原生 Docker Engine 同时启用。

本测试环境在验证期间通过一个后台 `wsl -u root -- sleep infinity` 进程保持 WSL 常驻；关闭该进程后容器会随 WSL 停止，需要重新执行 `docker compose up -d`（或重新启动 WSL）。

### 本机（测试机）当前状态

- Docker Engine 28.1.1 与 Compose v2.35.1 安装在 WSL 的 `Ubuntu-20.04` 中，**没有安装 Docker Desktop**；
- Windows PowerShell 中默认没有 `docker` 命令，请在 Ubuntu 终端中操作，或显式调用：

  ```powershell
  wsl -d Ubuntu-20.04 -- docker ps
  wsl -d Ubuntu-20.04 -- bash -lc "cd /mnt/d/Paper2Exp && docker compose -f infra/docker-compose.yml ps"
  ```

- 重新打开 Ubuntu 终端会让 WSL 启动，systemd 会拉起 Docker；使用 `restart: unless-stopped` 的容器通常在 WSL 启动后自动恢复。若没有自动恢复，在 WSL 内重跑 `docker compose -f infra/docker-compose.yml up -d`；
- 当前 Docker 数据卷中保留两个验收项目：一个 84 实验的完整 Demo 和一个 6 实验的人工审批 Demo。

## 3. Docker Compose

```bash
cd /mnt/d/Paper2Exp
cp .env.example .env
docker compose -f infra/docker-compose.yml up --build -d
docker compose -f infra/docker-compose.yml ps
docker compose -f infra/docker-compose.yml logs -f api
```

服务：

| 服务 | 端口 | 说明 |
|---|---|---|
| `api` | 8000 | FastAPI + 编排器 + MCP Hub；镜像内 `/app/data` 使用命名卷 |
| `web` | 3000 | Next.js 生产服务器；构建时把 `/api/*` 代理到 `http://api:8000` |

停止/清理：

```bash
docker compose -f infra/docker-compose.yml down          # 保留数据卷
docker compose -f infra/docker-compose.yml down -v       # 删除数据卷（演示数据清空）
```

### 构建期代理地址

`next.config.mjs` 的 rewrite 目标在构建时固化。`infra/Dockerfile.web` 用
`ARG API_INTERNAL_URL=http://api:8000` 在 builder 阶段注入；运行时再改环境变量不会改变已构建的 proxy 目标。
如需连接其他 API 主机，重新构建：`docker compose build --build-arg API_INTERNAL_URL=http://your-api:8000 web`。

### API 镜像中的资产路径

API 容器内设置 `PAPER2EXP_PROJECT_ROOT=/app`，`fixtures/` 位于 `/app/fixtures`；`PAPER2EXP_DATA_DIR=/app/data`。
镜像包含 `pytest` 以支持 Demo 的 S6 验收测试。

### 端口冲突

Compose 直接发布 3000/8000。若 Windows 本机也有本地 API/Web 在运行：

```powershell
netstat -ano | findstr :8000
taskkill /PID <PID> /F
```

或临时改 `infra/docker-compose.yml` 的 `ports`。

## 4. 配置项

所有后端变量见 `.env.example`。关键项：

| 变量 | 默认 | 运行意义 |
|---|---|---|
| `PAPER2EXP_DATA_DIR` | `<base>/data` | SQLite、workspace、内容寻址产物 |
| `PAPER2EXP_PROJECT_ROOT` | 自动推断 | `fixtures/` 与相对 data 的根；容器为 `/app` |
| `PAPER2EXP_DATABASE_URL` | SQLite | 可切 SQLAlchemy 支持的其他数据库（未测试 PG/pgvector） |
| `PAPER2EXP_SECRET_KEY` | 开发默认 | JWT 签名；生产环境必须改 |
| `PAPER2EXP_DEMO_EMAIL` / `DEMO_PASSWORD` | demo 账号 | 首次启动种子账号 |
| `PAPER2EXP_CODING_AGENT` | `demo` | `codex` 启用 CodexDriver |
| `PAPER2EXP_LLM_BASE_URL` / `LLM_MODEL` | 空 | S2 LLM 抽取 |
| `PAPER2EXP_ALLOW_NETWORK` | `true` | 禁止外网时拒绝论文抓取/仓库克隆/GitHub 搜索 |
| `PAPER2EXP_DEMO_AUTO_APPROVE` | `true` | Demo 一键入口的默认 G1/G2 自动通过 |
| `PAPER2EXP_DEFAULT_BUDGET_USD` / `GPU_HOURS` / `MAX_TOKENS` | 8 / 8 / 6,000,000 | 新建项目默认预算 |

前端构建变量：`API_INTERNAL_URL`（见上）。

## 5. 数据与备份

`data/` 布局（本地开发）：

```text
data/
├─ paper2exp.db          SQLite 主库（+ WAL/SHM）
├─ storage/sha256/...    内容寻址产物
└─ workspaces/<project>/<run>/target/...   每次 Run 的代码工作区
```

Docker 中对应命名卷 `paper2exp_paper2exp-data`，挂载到 `/app/data`。

### 本地备份

```powershell
# 先停止 API 以获得一致的 SQLite 快照
.\scripts\backup.ps1
```

恢复：停止 API → 清空 `data/` → 解压备份到 `data/` → 启动 API。产物是内容寻址文件，与数据库中的 `artifacts.uri` 对应；请整体备份/恢复，不要只拷数据库。

### Docker 卷备份（在 WSL 中）

```bash
cd /mnt/d/Paper2Exp
mkdir -p backups
docker run --rm \
  -v paper2exp_paper2exp-data:/data:ro \
  -v /mnt/d/Paper2Exp/backups:/backup \
  alpine sh -c "tar czf /backup/paper2exp-data-$(date +%Y%m%d-%H%M%S).tar.gz -C /data ."
```

恢复：停掉 compose，使用 `docker run --rm -v paper2exp_paper2exp-data:/data -v /mnt/d/Paper2Exp/backups:/backup alpine tar xzf /backup/<file> -C /data`，再启动。

### 保留策略

方案书的 180 天自动清理尚未实现。当前数据永久保留，需人工定期清理 `storage/` 与旧 `workspaces/`。删除项目会级联删除数据库记录；workdir 与部分共享对象文件按内容寻址不会自动回收，需在停机时清理未被引用的 sha256 文件（无内置 GC）。

## 6. 升级与回滚

- 代码使用 git 管理时，直接更新源码后重新运行 `pnpm build` 与重启 API；Docker 重新 `up --build`。
- **数据库迁移**：当前启动时 `Base.metadata.create_all`，不修改已有表结构；新增列/修改类型需要手工迁移或加 Alembic。演示数据建议 `down -v` 后重建，不适合保留旧实验。
- **应用回滚**：切回旧版本代码前，应使用对应版本的数据库备份恢复。

## 7. 观测

- 每个响应带 `X-Request-ID` 与 `X-Response-Time-ms`；
- 错误响应体包含 `trace_id`，用 `trace_id` 可在服务日志中定位；
- SSE 事件持久化在 `sse_events`，可通过 API 回放；
- 工具调用审计在 `tool_calls`，用户操作审计在 `audit_logs`，成本在 `cost_ledger`。

未内置 Prometheus/Grafana/Langfuse 导出器；生产接入时可在 FastAPI 增加 `/metrics` 与 OTel 中间件。

## 8. 检查清单（交付/答辩前）

```powershell
# 1) 后端测试
.\.venv\Scripts\python.exe -m pytest -q apps\api\tests

# 2) 全量 Demo
.\.venv\Scripts\python.exe scripts\verify_backend_e2e.py

# 3) 前端类型与构建
cd apps\web
pnpm typecheck
pnpm build

# 3.5) 可选：浏览器 UI E2E（需要 playwright 与 Chrome；会写入测试数据/截图）
cd ..\..
.\.venv\Scripts\python.exe scripts\verify_ui_e2e.py --base-url http://127.0.0.1:3000

# 4) Docker（本机）
docker compose -f infra\docker-compose.yml up --build -d
curl http://127.0.0.1:8000/health
curl -I http://127.0.0.1:3000/login
```

在完成的演示卷上可以确认：首页至少有一个“已完成”项目；打开报告能看到 PDF 已就绪；设备页可生成配对码。

## 9. 常见问题

| 问题 | 排查 |
|---|---|
| `pnpm install` 卡在下载 | 切换 registry（例如 `--registry=https://registry.npmmirror.com`）并保证缓存/临时目录在剩余空间充足的盘 |
| C 盘空间不足 | Node/npm 临时与缓存目录改到 D 盘（本测试机 C 盘只有几十 MB 可用）；Docker 卷位于 D:\WSL 下 |
| `EPERM` / `ENOSPC` 在 Windows 构建时 | 将 `TMP/TEMP`、pnpm store、pip cache 放到 D 盘；不要在 C 盘解压依赖 |
| 前端构建报 Module not found | 确认在 `apps/web` 内执行 `pnpm install`；`pnpm-lock.yaml` 必须随代码提交 |
| Docker web 构建报 pnpm 与 Node 不兼容 | Dockerfile 使用 Node 22 + pnpm 11；若手动改基础镜像需保持兼容 |
| Canvas / 字体差异 | 报告 PDF 使用内置 CID 字体（STSong-Light）；不同阅读器可能有字形替换，但正文与表格结构不受影响 |
| 启动后无演示账号 | 删除该账号后需重启 API 触发 seed；或通过已有账号登录 |
| 容器能起但网页 502 | 查看 `docker compose logs web api`；确认 web 构建时 `API_INTERNAL_URL=http://api:8000`；容器内 DNS 是否可解析 `api` |
| 浏览器 SSE 不刷新 | 检查是否存在缓冲响应的反向代理；Next `compress:false` 仅为本地/容器示例；生产代理需关闭对 `text/event-stream` 的缓冲 |

## 10. 安全运行建议

- 生产部署时修改 `PAPER2EXP_SECRET_KEY` 与演示账号密码，并把 `PAPER2EXP_COOKIE_SECURE=true` 放到 HTTPS 反向代理后；
- 不要把内置执行模式暴露给不可信用户；内置模式会导入目标仓库并运行测试；
- 自定义仓库若使用 Runner，请只在内网/可信网络启用 `--allow-commands`；
- 限制对象存储/数据卷的访问权限，定期备份并演练恢复。
