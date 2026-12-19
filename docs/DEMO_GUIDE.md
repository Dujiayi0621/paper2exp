# 演示与验证指南

## 1. 启动

### 方式 A：Windows 本机

```powershell
cd D:\Paper2Exp
.\.venv\Scripts\python.exe -m uvicorn paper2exp.main:app --app-dir apps\api --port 8000
```

另开一个终端：

```powershell
cd D:\Paper2Exp\apps\web
$env:API_INTERNAL_URL='http://127.0.0.1:8000'
pnpm dev
```

打开 <http://127.0.0.1:3000>，使用 `demo@paper2exp.local / paper2exp` 登录。

### 方式 B：Docker Compose（推荐给装了 Docker 的机器）

```bash
cd /mnt/d/Paper2Exp
docker compose -f infra/docker-compose.yml up --build -d
```

或 Windows 本机已安装 Docker Desktop 并完成 WSL 集成时：

```powershell
cd D:\Paper2Exp
docker compose -f infra/docker-compose.yml up --build -d
```

打开 <http://localhost:3000>。停止：`docker compose -f infra/docker-compose.yml down`。
如需清空演示数据：加 `-v`（会删除 `paper2exp-data` 卷）。

> 当前测试机没有额外 GPU；Docker 验证在 WSL2 的 Ubuntu 20.04 中完成（Docker Engine 28.1.1 + Compose v2.35.1）。

## 2. 一键 Demo

登录后，在「项目空间」点击 **体验示例项目**。后端会创建内置 SPDRL 演示项目并启动 Run；页面自动跳到运行详情。

正常序列（约 15–30 秒）：

```text
S0 论文摄入 → S1 结构化解析 → S2 创新点抽取 → G1 自动通过
  → S3 仓库发现 → S4 环境重建 → S5 基线 → S6 移植 → G2 自动通过
  → S7 展开 84 实验 → S8 全部执行 → S9 聚合报告 → succeeded
```

可以确认：

- 总预算约 `$0.9976`、GPU 时间约 `2.85 h`（Demo 合成口径）；预算未超。
- 生成了 **3 个创新点卡片**：SPDRL / RCCA / AGP，分别带 `Equation (2)/(3)/(1)`、页码与超参。
- 补丁为 3 个文件：`models/__init__.py`、`models/innovation.py`、`tests/test_innovation.py`；三类断言全部通过（`max|Δ| = 0.0`，atol=1e-3）。
- 矩阵为 **84/84 完成**，24 条显著性对比（主指标 PSNR）。
- 报告包含主表、消融表、配对 bootstrap CI/p 值、自愈与审批记录、可复现清单，可导出 Markdown / LaTeX / CSV / PDF / SVG。
- 主表 Screen 完整模型约 PSNR `21.28 ± 0.05`，去掉 SPDRL 约 `14.31 ± 0.05`（合成基准数值）。

然后依次浏览：

1. **运行详情**：DAG、点击节点看详情、实时日志（SSE 回放）、成本卡、创新点卡片、产物与自愈记录。
2. **实验矩阵**：指标切换、热力图单元格点击、学习曲线、显著性表。
3. **复现报告**：Markdown 预览、LaTeX 源码面板、导出中心。

## 3. 人工 Gate 演练

1. 进入「新建项目」，选择「内置演示」，在第三步关闭 **自动通过 G1 / G2**，然后创建。
2. 运行会在 **G1** 停下，右侧出现黄色审批卡：
   - 可先在下方创新点卡片点击编辑图标修改标题/主张/公式/超参/等级；
   - 填备注后点「确认并继续」；
   - 若点「驳回」，必须填写理由，Run 进入 failed，并可在运行页续跑或新建运行。
3. 继续后到 **G2**：
   - 点击「进入代码审阅，逐 hunk 检查」；
   - 在审阅页查看 Monaco Diff、4 张测试证据卡、改动说明；
   - 可把任意 hunk 标为「拒绝」；此时「批准并继续」禁用，只能驳回；
   - 填写理由驳回后，S6 会重新运行一次、生成新补丁并再次停在 G2；
   - 再次批准所有 hunk，流程进入 S7–S9 并成功。

同一项目同时只允许一个活动 Run；重复启动返回 409；使用相同 `idempotency_key` 的重复请求返回同一 Run。

## 4. Local Runner 演练

1. 启动 API（本机或 Compose），登录 Web。
2. 打开「设备」→「生成 8 位配对码」。
3. 在 GPU 机器（Windows 本机或同一 WSL）安装 Runner 包并配对：

   ```powershell
   cd D:\Paper2Exp
   .\.venv\Scripts\pip.exe install -e services\runner
   .\.venv\Scripts\paper2exp-runner.exe pair --api http://127.0.0.1:8000 --code <CODE> --name "我的 GPU"
   .\.venv\Scripts\paper2exp-runner.exe run
   ```

   （`Docker Compose` 暴露 8000，Windows 侧 `http://127.0.0.1:8000` 亦可。）

4. 设备页卡片变为「在线」，显示 GPU/CPU、Python 等能力。
5. 新建一个内置演示项目，在第三步选择执行模式 **Local Runner**，启动：
   - S4 向 Runner 下发 `smoke_test`；
   - S8 下发各 `experiment`；
   - 运行页日志会同步 Runner 回传。
6. 在设备页移除设备，Runner 下一次心跳收到 401 并退出。

本机无 NVIDIA GPU，`nvidia-smi` 为空时会显示 `CPU only`；这不影响 Demo 基准任务，但不代表真实 GPU 训练验证。

## 5. 自愈与预算演练（测试覆盖）

`apps/api/tests/test_api_flow.py` 中提供了可直接参考的用例：

- `test_self_heal_and_budget_trimming`：
  - 通过 `fault_injection={"S1":"transient:once","S4":"environment:once"}` 注入故障；
  - 阶段重试后成功，修复记录为 `L1/transient/recovered` 与 `L2/environment/recovered`；
  - 将 GPU 预算设为 0.18 h 后，S7 只保留 1 个实验，并在报告标注裁剪。
- 只运行该用例：

  ```powershell
  .\.venv\Scripts\python.exe -m pytest -q apps\api\tests\test_api_flow.py -k self_heal
  ```

## 6. 全量验收脚本

```powershell
.\.venv\Scripts\python.exe scripts\verify_backend_e2e.py
```

在临时数据库运行完整的默认 84 实验 Demo，逐项打印 PASS/FAIL；大约 15 秒。

### 浏览器 UI 自动化（可选）

```powershell
.\.venv\Scripts\pip.exe install playwright
.\.venv\Scripts\python.exe scripts\verify_ui_e2e.py --base-url http://127.0.0.1:3000
```

- 需要本机 Chrome；找不到时用 `--chrome "C:\路径\chrome.exe"` 或设置 `CHROME_PATH`；
- 脚本真实执行：登录 → 一键示例 → 人工 G1/G2（先验证 hunk 拒绝会禁用批准，再全部接受）→ Monaco 审阅 → 实验矩阵 → 报告 LaTeX/PDF 下载 → 设备配对码 → 设置；
- 会在目标实例创建两个项目，并直接覆盖 `docs/screenshots/` 的截图；请只用测试实例运行；
- 加 `--no-screenshots` 可跳过截图。

## 7. API 快速验证

```powershell
$login = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/auth/login `
  -ContentType 'application/json' -Body '{"email":"demo@paper2exp.local","password":"paper2exp"}'
$h = @{ 'X-CSRF-Token' = $login.csrf_token }
$project = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/demo/projects -Headers $h
$project.latest_run.id
```

浏览器调试可用 `http://127.0.0.1:8000/docs`（Swagger UI）。

## 8. 常见现象

| 现象 | 原因/处理 |
|---|---|
| 点击「体验示例项目」报 `E_STATE` / 资产缺失 | 仓库缺少 `fixtures/demo_paper.pdf` 或 `fixtures/demo_target_repo`；运行 `python scripts/generate_demo_fixtures.py` |
| 运行在 S4 失败「没有在线设备」 | 选择了 Runner 模式但设备离线；到「设备」配对并 `paper2exp-runner run` 后在运行页续跑 |
| 运行在 S6 失败「编码智能体未配置」 | 自定义仓库需要 `PAPER2EXP_CODING_AGENT=codex` 与 Codex CLI；先用内置演示验证闭环 |
| 运行在 S6 失败「补丁触碰白名单/红线」 | 智能体改动了测试/锁文件/CI/白名单外路径；按错误详情修正后重试 |
| 报告页 404 | S9 尚未完成；返回运行页查看停留在哪一阶段，完成后刷新 |
| SSE 日志不更新 | 确认浏览器经 Next 端口访问（不是直接跨端口访问 API）；确认反向代理没有缓冲 `text/event-stream` |
| 端口被占用 | 先停掉本机旧的 API(8000)/Web(3000) 或修改 `infra/docker-compose.yml` 的端口映射 |

## 9. 已知边界（演示时请主动说明）

- 内置论文、论文中的指标和实验曲线均由同包合成基准生成，用来验证工程闭环；**不是**对真实论文的复现。
- 自定义论文/仓库的 S4 镜像构建、S6 Codex 移植、S8 基准执行仍依赖外部能力；未配置时系统会明确失败。
- 方案书中的召回率提升、GPU 集群、多租户等不在本版验证范围。
