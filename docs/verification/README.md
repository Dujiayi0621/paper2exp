# 验证记录（2026-12-18）

本目录保存最终验收运行的原始日志，便于复核前端构建、后端测试、全量流水线与 Docker Compose 的结果。

## 环境

| 项 | 版本 |
|---|---|
| 主机 | Windows，WSL2 Ubuntu 20.04.6 LTS |
| Docker | 28.1.1（WSL 内原生 Docker Engine） |
| Docker Compose | v2.35.1 |
| 浏览器 E2E | Playwright 1.66.0 + 本机 Chrome，headless |
| 后端运行环境 | Windows Python 3.12.14 / 容器 Python 3.12 |
| 前端本地构建 | Node.js 24.22.3、pnpm 11.28.5 |
| 前端容器 | Node.js 22.24.0、pnpm 11.28.5 |

Docker 版本与运行状态见 [environment-wsl.txt](environment-wsl.txt)、[docker-compose-ps.txt](docker-compose-ps.txt)。

## 后端

```powershell
.\.venv\Scripts\python.exe -m pytest -o addopts="" -q -W ignore::DeprecationWarning apps\api\tests
```

结果：**11 passed**（原始输出见 [pytest-api.log](pytest-api.log)）。

```powershell
.\.venv\Scripts\python.exe scripts\verify_backend_e2e.py
```

结果：13/13 项检查 PASS；S0–S9 成功；84/84 个实验；24 条显著性；生成 Markdown / LaTeX / CSV / PDF。
关键输出版本摘要：

```json
{
  "status": "succeeded",
  "spent": {"usd": 0.99764, "gpu_hours": 2.8504, "tokens": 0},
  "grade": "A",
  "experiments": {"total": 84, "completed": 84, "failed": 0}
}
```

原始输出见 [verify_backend_e2e.log](verify_backend_e2e.log)。

## 前端

```powershell
cd apps\web
pnpm typecheck
pnpm build
```

结果：TypeScript 严格检查通过；Next.js 14.2.35 生产构建成功。构建输出见 [web-build.log](web-build.log)。

## Docker Compose

```bash
docker compose -f infra/docker-compose.yml build
docker compose -f infra/docker-compose.yml up -d --no-build
docker compose -f infra/docker-compose.yml ps
```

结果：`paper2exp-api`（healthy）与 `paper2exp-web` 均启动，端口 8000/3000 映射成功。
`API_INTERNAL_URL` 在 Web 镜像构建期固定为 `http://api:8000`，容器内代理可用。
构建日志见 [docker-build.log](docker-build.log) 与 [docker-build-web.log](docker-build-web.log)。

在清空数据卷后的最终 Compose 栈上运行浏览器 E2E；API 容器内的 Demo 与人工审批项目最终均为 `succeeded`。

## 浏览器全流程（Playwright）

```powershell
.\.venv\Scripts\python.exe scripts\verify_ui_e2e.py --base-url http://127.0.0.1:3000
```

覆盖并通过的检查：

- 登录；一键示例生成 84 实验；
- DAG 12 节点、SSE 历史回放包含 `run.finished`、点击 S6 查看阶段详情；
- 代码审阅页加载本地 Monaco Diff（`/monaco/vs`）与三类断言证据；
- 实验矩阵：热力图、ECharts、学习曲线、显著性表；
- 报告：Markdown 预览、LaTeX 表格片段、PDF 浏览器下载；
- 设备页生成 8 位配对码；设置页加载；
- 四步新建向导创建 6 实验手动审批项目；
- G1 确认、G2 逐 hunk 审阅：拒绝一个 hunk 时批准按钮禁用、全部接受后可批准；
- 最终断言：**无 page error、无失败 HTTP 响应**。

原始输出见 [verify_ui_e2e.log](verify_ui_e2e.log)。界面截图位于 [../screenshots/](../screenshots/)。

## 说明

- 该 UI 脚本会向目标实例写入项目并覆盖截图；请只对测试实例运行（已写入 `scripts/verify_ui_e2e.py` 的说明）。
- 本地 Windows 的开发数据库在 `data/`，不参与 Docker 验证；Docker 验证使用命名卷 `paper2exp_paper2exp-data`。
- 本机原生 Docker 在 WSL 中运行；验证期间保持了一个 WSL 常驻会话。见 [../OPERATIONS.md](../OPERATIONS.md)。
