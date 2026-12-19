"""Optional browser E2E verification for Paper2Exp.

Requires Playwright and a local Chrome/Chromium:
    pip install playwright
    python scripts/verify_ui_e2e.py --base-url http://127.0.0.1:3000

The script creates real projects in the target instance (one full 84-experiment
demo and one 6-experiment manual-approval project) and overwrites docs/screenshots.
Run it only against a test instance.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

from playwright.sync_api import Page, sync_playwright


SMALL_CONFIG = json.dumps(
    {
        "variants": [
            {"id": "full", "desc": "完整模型"},
            {"id": "wo_spdrl", "desc": "去掉 SPDRL"},
            {"id": "wo_rcca", "desc": "去掉 RCCA"},
        ],
        "datasets": ["screen"],
        "seeds": [0, 1],
        "metrics": ["psnr", "ssim"],
        "primary_metric": "psnr",
    },
    ensure_ascii=False,
)
MANUAL_TITLE = "人工审批演示 · 小矩阵验证"


def find_chrome() -> str:
    candidates = [
        os.environ.get("CHROME_PATH", ""),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    raise SystemExit("Chrome not found; set CHROME_PATH.")


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)
    print(f"  ok: {message}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--base-url",
        default=os.environ.get("PAPER2EXP_WEB_URL", "http://127.0.0.1:3000"),
    )
    parser.add_argument("--chrome", default=find_chrome())
    parser.add_argument(
        "--screenshots",
        default=str(Path(__file__).resolve().parents[1] / "docs" / "screenshots"),
    )
    parser.add_argument("--no-screenshots", action="store_true")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    shots = Path(args.screenshots)
    shots.mkdir(parents=True, exist_ok=True)
    page_errors: list[str] = []
    bad_responses: list[tuple[int, str]] = []

    def snap(page: Page, name: str) -> None:
        if not args.no_screenshots:
            page.screenshot(path=str(shots / name), full_page=False)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=args.chrome, headless=True, args=["--no-sandbox"]
        )
        context = browser.new_context(
            viewport={"width": 1440, "height": 1000},
            locale="zh-CN",
            accept_downloads=True,
        )
        page = context.new_page()
        page.set_default_timeout(30000)
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        page.on(
            "response",
            lambda response: bad_responses.append((response.status, response.url))
            if response.status >= 400
            else None,
        )

        print("1. login")
        page.goto(f"{base}/login", wait_until="networkidle")
        page.get_by_role("button", name="进入工作台").click()
        page.wait_for_url(re.compile(r".*/$"), timeout=15000)
        page.get_by_role("heading", name="项目空间").wait_for()
        print("  ok: logged in")

        print("2. one-click demo (full 84-experiment matrix)")
        page.get_by_role("button", name="体验示例项目").first.click()
        page.wait_for_url(re.compile(r".*/p/p_.*"), timeout=15000)
        demo_id = page.url.rstrip("/").split("/")[-1]
        page.get_by_text("流水线 DAG").wait_for()
        page.get_by_role("button", name="复现报告").wait_for(timeout=90000)
        page.wait_for_timeout(1200)
        snap(page, "run_detail.png")
        expect(page.locator(".react-flow__node").count() == 12, "DAG has 12 nodes")
        expect(
            page.get_by_text("Run 结束：succeeded").count() >= 1,
            "SSE replay contains run.finished",
        )
        page.locator(".react-flow__node").filter(has_text="创新点移植").first.click()
        page.locator("h2", has_text="S6 · 创新点移植").wait_for(timeout=5000)
        page.wait_for_timeout(500)
        snap(page, "run_detail_stage.png")

        print("3. review page (Monaco Diff + evidence)")
        page.goto(f"{base}/p/{demo_id}/review", wait_until="domcontentloaded")
        page.get_by_text("逐 hunk 决策").wait_for()
        page.wait_for_selector(".monaco-editor .view-lines", state="visible", timeout=40000)
        expect(page.get_by_text("assert_numeric").count() >= 1, "numeric evidence visible")
        snap(page, "review.png")

        print("4. experiments page")
        page.goto(f"{base}/p/{demo_id}/experiments", wait_until="domcontentloaded")
        page.get_by_text("主指标热力图").wait_for()
        page.locator('button[title*="均值"]').first.wait_for(timeout=20000)
        page.wait_for_timeout(1200)
        expect(page.locator('button[title*="均值"]').count() >= 20, "heatmap loaded")
        page.locator('button[title*="均值"]').first.click()
        page.get_by_text("单元详情 · 各种子").wait_for()
        page.wait_for_timeout(1200)
        expect(page.locator("canvas").count() >= 2, "ECharts rendered")
        expect(page.get_by_text("显著性与条件鲁棒性").count() >= 1, "significance table visible")
        snap(page, "experiments.png")

        print("5. report page and PDF download")
        page.goto(f"{base}/p/{demo_id}/report", wait_until="domcontentloaded")
        page.get_by_text("PDF 已就绪").wait_for(timeout=20000)
        page.get_by_role("button", name="LaTeX 源码", exact=True).click()
        page.wait_for_timeout(300)
        expect(page.locator("pre").filter(has_text="\\begin{table}").count() >= 1, "LaTeX table present")
        page.get_by_role("button", name="报告预览").click()
        page.wait_for_timeout(500)
        snap(page, "report.png")
        with page.expect_download(timeout=15000) as download_info:
            page.get_by_role("button", name="下载 PDF 报告").click()
        download = download_info.value
        expect(download.suggested_filename.endswith(".pdf"), "browser download is a PDF")

        print("6. devices and settings")
        page.goto(f"{base}/devices", wait_until="domcontentloaded")
        page.get_by_role("heading", name="设备", exact=True).wait_for()
        page.get_by_role("button", name="生成 8 位配对码").click()
        page.wait_for_timeout(700)
        body = page.locator("body").inner_text()
        expect(re.search(r"\b[A-Z2-9]{4}\s*·\s*[A-Z2-9]{4}\b", body) is not None, "pairing code visible")
        snap(page, "devices.png")
        page.goto(f"{base}/settings", wait_until="domcontentloaded")
        page.get_by_text("项目默认偏好").wait_for()
        page.get_by_text("安全说明").wait_for()
        snap(page, "settings.png")

        print("7. new-project wizard + manual G1/G2 approval")
        page.goto(f"{base}/new", wait_until="domcontentloaded")
        page.get_by_role("heading", name="新建复现项目").wait_for()
        page.wait_for_timeout(800)
        snap(page, "new_project.png")
        page.get_by_role("button", name="下一步").click()
        page.get_by_text("要改动哪个代码库？").wait_for()
        page.get_by_role("button", name="下一步").click()
        page.get_by_text("在哪里执行？何时停下来问你？").wait_for()
        auto_checkbox = page.locator('input[type="checkbox"]').first
        if auto_checkbox.is_checked():
            auto_checkbox.click()
        page.get_by_role("button", name="下一步").click()
        page.get_by_text("给这次复现设一个边界").wait_for()
        page.get_by_label(re.compile("项目标题")).fill(MANUAL_TITLE)
        page.get_by_label(re.compile("高级：实验配置 JSON")).fill(SMALL_CONFIG)
        page.get_by_role("button", name="创建并启动流水线").click()
        page.wait_for_url(re.compile(r".*/p/p_.*"), timeout=20000)
        manual_id = page.url.rstrip("/").split("/")[-1]
        page.get_by_role("button", name="确认并继续").wait_for(timeout=30000)
        page.wait_for_timeout(400)
        expect(page.get_by_text("等待人工审批").count() >= 1, "run waiting at G1")
        expect(page.get_by_text("矩阵任务").count() >= 1, "G1 estimate rendered")
        manual_project = page.evaluate(
            f"async () => await (await fetch('/api/v1/projects/{manual_id}')).json()"
        )
        manual_run_id = manual_project["latest_run"]["id"]
        manual_run = page.evaluate(
            f"async () => await (await fetch('/api/v1/runs/{manual_run_id}')).json()"
        )
        estimate = manual_run["pending_approval"]["payload"]["estimate"]
        expect(
            estimate["matrix_tasks"] == 6 and abs(estimate["estimated_gpu_hours"] - 0.3) < 1e-6,
            "G1 estimate reflects the custom 6-experiment config",
        )
        snap(page, "run_g1_pending.png")
        page.get_by_role("button", name="确认并继续").click()
        page.get_by_role("button", name="进入代码审阅，逐 hunk 检查").wait_for(timeout=30000)
        page.get_by_role("button", name="进入代码审阅，逐 hunk 检查").click()
        page.wait_for_url(re.compile(r".*/review$"), timeout=15000)
        page.get_by_role("heading", name="代码审阅").wait_for()
        page.wait_for_selector(".monaco-editor .view-lines", state="visible", timeout=40000)
        approve = page.get_by_role("button", name="批准并继续").first
        approve.wait_for(timeout=30000)
        # The approve button must be blocked while a hunk is rejected.
        page.get_by_role("button", name="拒绝").first.click()
        page.wait_for_timeout(300)
        expect(approve.is_disabled(), "approve disabled with a rejected hunk")
        page.get_by_role("button", name="全部接受").click()
        page.wait_for_timeout(300)
        expect(not approve.is_disabled(), "approve enabled after accepting all hunks")
        snap(page, "review_pending.png")
        approve.click()
        page.wait_for_url(re.compile(r".*/p/p_[^/]+$"), timeout=15000)
        page.get_by_role("button", name="复现报告").wait_for(timeout=60000)
        page.wait_for_timeout(600)
        print(f"  ok: manual project {manual_id} reached succeeded")

        page.goto(f"{base}/", wait_until="domcontentloaded")
        page.get_by_role("heading", name="项目空间").wait_for()
        page.wait_for_timeout(1000)
        snap(page, "dashboard.png")

        expect(not page_errors, f"no browser page errors (got {page_errors[:3]})")
        expect(not bad_responses, f"no failed HTTP responses (got {bad_responses[:3]})")
        browser.close()
        print(f"UI E2E passed. Projects created: {demo_id}, {manual_id}")


if __name__ == "__main__":
    main()
