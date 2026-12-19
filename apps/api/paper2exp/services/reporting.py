from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    Alignment,
    Approval,
    Artifact,
    CodeSymbol,
    Environment,
    Experiment,
    Innovation,
    Paper,
    Project,
    RepairRecord,
    Repo,
    Report,
    Run,
    Stage,
)
from . import demo_adapter
from .artifacts import create_artifact
from ..storage import storage
from .stats import compute_aggregates, compute_significance, overall_metric_means
from .pdf_report import render_report_pdf


DEFAULT_METRICS = ["psnr", "ssim", "lpips"]
METRIC_LABELS = {"psnr": "PSNR (dB)", "ssim": "SSIM", "lpips": "LPIPS"}
METRIC_ARROWS = {"psnr": "↑", "ssim": "↑", "lpips": "↓"}
METRIC_LATEX_ARROWS = {"psnr": "uparrow", "ssim": "uparrow", "lpips": "downarrow"}


def latex_escape(value: Any) -> str:
    text = str(value if value is not None else "")
    replacements = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    return "".join(replacements.get(ch, ch) for ch in text)


def fmt_metric(value: Any, metric: str) -> str:
    if value is None:
        return "未完成"
    if metric == "psnr":
        return f"{float(value):.2f}"
    return f"{float(value):.4f}"


def fmt_cell(cell: dict[str, Any] | None, metric: str) -> str:
    if not cell:
        return "未完成"
    std = cell.get("std", 0.0) or 0.0
    return f"{fmt_metric(cell['mean'], metric)} ± {std:.3f}" if metric != "psnr" else f"{fmt_metric(cell['mean'], metric)} ± {std:.2f}"


def _table_md(headers: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        out.append("| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in row) + " |")
    return "\n".join(out)


def _matrix_from_run(run: Run, project: Project) -> dict[str, Any]:
    matrix = (run.context or {}).get("matrix") or {}
    if not matrix:
        matrix = (project.experiment_config or {}).get("matrix") or {}
    return {
        "variants": matrix.get("variants") or [],
        "datasets": matrix.get("datasets") or [],
        "seeds": matrix.get("seeds") or [],
        "metrics": matrix.get("metrics") or DEFAULT_METRICS,
        "primary_metric": matrix.get("primary_metric") or "psnr",
        "higher_is_better": matrix.get("higher_is_better", True),
    }


def _collect_context(db: Session, run: Run, project: Project) -> dict[str, Any]:
    paper = db.query(Paper).filter(Paper.project_id == project.id).first()
    innovations = (
        db.query(Innovation).filter(Innovation.project_id == project.id).order_by(Innovation.created_at).all()
    )
    repos = db.query(Repo).filter(Repo.project_id == project.id).order_by(Repo.created_at).all()
    env = (
        db.query(Environment)
        .filter(Environment.project_id == project.id)
        .order_by(Environment.created_at.desc())
        .first()
    )
    experiments = db.query(Experiment).filter(Experiment.run_id == run.id).all()
    approvals = db.query(Approval).filter(Approval.run_id == run.id).order_by(Approval.requested_at).all()
    repairs = db.query(RepairRecord).filter(RepairRecord.run_id == run.id).order_by(RepairRecord.created_at).all()
    stages = db.query(Stage).filter(Stage.run_id == run.id).order_by(Stage.attempt).all()
    artifacts = db.query(Artifact).filter(Artifact.run_id == run.id).order_by(Artifact.created_at).all()
    alignments = (
        db.query(Alignment)
        .filter(Alignment.innovation_id.in_([i.id for i in innovations]))
        .all()
        if innovations
        else []
    )
    return {
        "paper": paper,
        "innovations": innovations,
        "repos": repos,
        "env": env,
        "experiments": experiments,
        "approvals": approvals,
        "repairs": repairs,
        "stages": stages,
        "artifacts": artifacts,
        "alignments": alignments,
    }


def _test_evidence(db: Session, run: Run, artifacts: list[Artifact]) -> dict[str, Any]:
    for artifact in reversed(artifacts):
        if artifact.name == "test_evidence.json":
            try:
                return json.loads(storage.read_bytes(artifact.uri))
            except Exception:
                return {}
    return {}


def _changeset(db: Session, run: Run, artifacts: list[Artifact]) -> dict[str, Any]:
    for artifact in reversed(artifacts):
        if artifact.name == "CHANGESET.json":
            try:
                return json.loads(storage.read_bytes(artifact.uri))
            except Exception:
                return {}
    return {}


def _svg_bar_chart(metric: str, values: dict[str, float], title: str) -> str:
    width, height = 760, 320
    left, bottom, top = 64, 48, 40
    chart_w = width - left - 24
    chart_h = height - top - bottom
    if not values:
        return f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}"><text x="24" y="40" font-family="sans-serif" font-size="14">暂无指标数据</text></svg>'
    vmax = max(values.values()) or 1.0
    vmin = min(0.0, min(values.values()))
    span = max(vmax - vmin, 1e-9)
    bar_w = chart_w / max(len(values), 1) * 0.6
    gap = chart_w / max(len(values), 1)
    colors = ["#0f766e", "#14b8a6", "#0ea5e9", "#6366f1", "#f59e0b", "#ef4444", "#8b5cf6"]
    bars: list[str] = []
    for i, (name, value) in enumerate(values.items()):
        h = (value - vmin) / span * chart_h
        x = left + i * gap + (gap - bar_w) / 2
        y = top + chart_h - h
        color = colors[i % len(colors)]
        bars.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{h:.1f}" rx="4" fill="{color}"/>'
            f'<text x="{x + bar_w / 2:.1f}" y="{y - 6:.1f}" text-anchor="middle" font-family="sans-serif" font-size="11" fill="#0f172a">{value:.3f}</text>'
            f'<text x="{x + bar_w / 2:.1f}" y="{top + chart_h + 18}" text-anchor="middle" font-family="sans-serif" font-size="11" fill="#334155">{name}</text>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
        f'<rect width="100%" height="100%" fill="#ffffff"/>'
        f'<text x="{left}" y="24" font-family="sans-serif" font-size="15" font-weight="700" fill="#0f172a">{title}</text>'
        f'<line x1="{left}" y1="{top + chart_h}" x2="{width - 24}" y2="{top + chart_h}" stroke="#cbd5e1"/>'
        + "".join(bars)
        + "</svg>"
    )


def _build_markdown(
    *,
    run: Run,
    project: Project,
    ctx: dict[str, Any],
    matrix: dict[str, Any],
    aggregates: list[dict[str, Any]],
    significance: list[dict[str, Any]],
    test_evidence: dict[str, Any],
    changeset: dict[str, Any],
    reproducibility: dict[str, Any],
    missing_rows: list[dict[str, Any]],
    generated_at: str,
) -> str:
    paper: Paper | None = ctx["paper"]
    env: Environment | None = ctx["env"]
    innovations: list[Innovation] = ctx["innovations"]
    experiments: list[Experiment] = ctx["experiments"]
    metrics = matrix["metrics"] or DEFAULT_METRICS
    primary = matrix["primary_metric"]
    variants_meta = {v["id"]: v for v in matrix["variants"]}
    datasets = matrix["datasets"] or sorted({e.dataset for e in experiments})
    metrics = [m for m in metrics if isinstance(m, str)]
    succeeded = [e for e in experiments if e.status == "succeeded"]
    failed = [e for e in experiments if e.status == "failed"]
    canceled = [e for e in experiments if e.status == "canceled"]
    lines: list[str] = []
    lines.append(f"# Paper2Exp 复现报告：{project.title}")
    lines.append("")
    display_status = "succeeded" if run.current_stage == "S9" and run.status in {"running", "pending"} else run.status
    lines.append(f"> 生成时间：{generated_at} · Run `{run.id}` · 状态 **{display_status}** · 可复现性等级 **{run.grade or '未分级'}**")
    lines.append("")
    lines.append("## 1. 结论摘要")
    lines.append("")
    lines.append(
        f"- 论文：{('**' + paper.title + '**') if paper else '未记录'}；识别创新点 {len(innovations)} 个。"
    )
    if test_evidence:
        passed = test_evidence.get("passed")
        shape = (test_evidence.get("shape") or {})
        numeric = (test_evidence.get("numeric") or {})
        lines.append(
            f"- 移植校验：三类断言{'全部通过' if passed else '存在失败'}；数值断言 max|Δ| = "
            f"{numeric.get('max_abs_delta', 'n/a')}（atol=1e-3），输入张量哈希 `{(test_evidence.get('input_tensor_hash') or '')[:16]}…`。"
        )
    if env:
        lines.append(
            f"- 环境：{env.status}，镜像摘要 `{env.image_digest[:23]}…`，Python {env.python_version}，"
            f"冒烟测试{'通过' if env.smoke_ok else '未通过'}。"
        )
    lines.append(
        f"- 实验矩阵：计划 {len(experiments) if experiments else 0} 项，已完成 {len(succeeded)}，失败 {len(failed)}，"
        f"取消/裁剪 {len(canceled)}。"
    )
    if matrix.get("trimmed"):
        lines.append(
            f"- 矩阵预算裁剪：展开 {matrix.get('original_total')} 项，预算内保留 "
            f"{matrix.get('selected_total')} 项，裁剪 {len(matrix.get('trimmed') or [])} 项"
            "（主表优先、消融次之、种子最后）。"
        )
    if succeeded:
        overall = overall_metric_means(experiments, primary)
        if overall:
            best = max(overall.items(), key=lambda kv: kv[1] if matrix["higher_is_better"] else -kv[1])
            lines.append(
                f"- 主指标 **{METRIC_LABELS.get(primary, primary)}** 的跨数据集均值最佳变体为 **{best[0]}**"
                f"（{best[1]:.4f}）。"
            )
    else:
        lines.append("- 尚未获得可聚合的实验指标；本文档不填充任何占位数值。")
    if run.grade == "C":
        lines.append("- 可复现性等级为 C：按产品边界只输出方法卡片与复现方案，不空跑算力。")
    lines.append("")
    lines.append("## 2. 论文与创新点卡片")
    lines.append("")
    if paper:
        lines.append(
            f"- **标题**：{paper.title}\n- **作者**：{', '.join(paper.authors or []) or '未识别'}\n"
            f"- **年份 / 页数**：{paper.year or '未知'} / {paper.page_count}\n"
            f"- **代码链接**：{paper.code_url or '未从论文中抽取'}\n- **PDF SHA-256**：`{paper.sha256}`"
        )
        if paper.abstract:
            lines.append("")
            lines.append(f"**摘要**：{paper.abstract[:700]}{'…' if len(paper.abstract) > 700 else ''}")
        lines.append("")
    if innovations:
        rows = []
        for inn in innovations:
            rows.append(
                [
                    inn.title,
                    inn.module_hint or "—",
                    inn.level,
                    f"p.{inn.evidence.get('page', '?')}",
                    inn.equation or "—",
                    f"{inn.confidence:.2f}",
                ]
            )
        lines.append(_table_md(["创新点", "模块提示", "等级", "证据页", "公式", "置信度"], rows))
        lines.append("")
        for inn in innovations:
            lines.append(f"### {inn.title}")
            lines.append("")
            lines.append(f"- **主张**：{inn.claim}")
            if inn.equation:
                lines.append(f"- **公式**：`{inn.equation}`")
            if inn.hyper:
                lines.append(f"- **超参**：`{json.dumps(inn.hyper, ensure_ascii=False)}`")
            lines.append(
                f"- **证据**：第 {inn.evidence.get('page', '?')} 页 · {inn.evidence.get('section', '')} · "
                f"来源 {inn.evidence.get('source', 'heuristic')}"
            )
            lines.append("")
    else:
        lines.append("未生成创新点卡片。")
        lines.append("")
    lines.append("## 3. 仓库、环境与移植证据")
    lines.append("")
    if ctx["repos"]:
        repo_rows = [
            [
                r.role,
                r.name,
                (r.commit_sha or "")[:12],
                r.license or "Unknown",
                f"{r.match_score:.2f}",
                "是" if r.verified else "否",
            ]
            for r in ctx["repos"]
        ]
        lines.append(_table_md(["角色", "仓库", "Commit", "许可证", "匹配分", "已验证"], repo_rows))
        lines.append("")
    if env:
        lines.append(f"- **Dockerfile 摘要**：\n\n```dockerfile\n{env.dockerfile.strip()}\n```")
        lines.append("")
        lines.append(f"- **环境指纹**：`{json.dumps(env.fingerprint, ensure_ascii=False)[:900]}`")
        lines.append("")
        if env.smoke_log:
            lines.append(f"- **冒烟日志（末尾）**：\n\n```text\n{env.smoke_log[-1200:]}\n```")
            lines.append("")
    if changeset:
        lines.append(
            f"- **改动文件**：{', '.join(changeset.get('files') or []) or '—'}\n"
            f"- **改动说明**：{changeset.get('why', '')}\n"
            f"- **风险声明**：{changeset.get('risks', '')}"
        )
        lines.append("")
    if test_evidence:
        shape = test_evidence.get("shape") or {}
        hyper = test_evidence.get("hyper") or {}
        numeric = test_evidence.get("numeric") or {}
        lines.append(
            _table_md(
                ["断言", "结果", "关键证据"],
                [
                    [
                        "assert_shape",
                        "通过" if shape.get("passed") else "未通过",
                        f"input={shape.get('input_shape')} output={shape.get('output_shape')} dtype={shape.get('dtype')}",
                    ],
                    [
                        "assert_hyper",
                        "通过" if hyper.get("passed") else "未通过",
                        json.dumps(hyper.get("checks") or {}, ensure_ascii=False)[:240],
                    ],
                    [
                        "assert_numeric",
                        "通过" if numeric.get("passed") else "未通过",
                        f"max|Δ|={numeric.get('max_abs_delta')} atol={numeric.get('atol')}",
                    ],
                ],
            )
        )
        lines.append("")
    lines.append("## 4. 主表与消融表")
    lines.append("")
    if not succeeded:
        lines.append("本 Run 尚未产生成功的实验，以下表格保留结构但明确标注“未完成”，不进行均值填充。")
        lines.append("")
    base_variant = "full" if "full" in variants_meta else None
    if not base_variant:
        variants_in_exp = sorted({e.variant for e in experiments})
        base_variant = variants_in_exp[0] if variants_in_exp else None
    lines.append(f"### 4.1 主表（{base_variant or '—'}，均值 ± 标准差）")
    lines.append("")
    main_rows: list[list[str]] = []
    for dataset in datasets:
        row = [dataset]
        for metric in metrics:
            cell = next(
                (
                    a
                    for a in aggregates
                    if a["variant"] == base_variant and a["dataset"] == dataset and a["metric"] == metric
                ),
                None,
            )
            row.append(fmt_cell(cell, metric))
        main_rows.append(row)
    if datasets:
        lines.append(_table_md(["数据集"] + [METRIC_LABELS.get(m, m) for m in metrics], main_rows))
    else:
        lines.append("尚未展开实验矩阵。")
    lines.append("")
    lines.append("### 4.2 消融表（各数据集，主指标）")
    lines.append("")
    all_variants = list(variants_meta.keys()) or sorted({e.variant for e in experiments})
    for dataset in datasets or ["—"]:
        rows = []
        for variant in all_variants:
            cell = next(
                (a for a in aggregates if a["variant"] == variant and a["dataset"] == dataset and a["metric"] == primary),
                None,
            )
            rows.append([variants_meta.get(variant, {}).get("desc", variant), variant, fmt_cell(cell, primary)])
        lines.append(f"**{dataset}**")
        lines.append("")
        lines.append(_table_md(["变体", "ID", METRIC_LABELS.get(primary, primary)], rows))
        lines.append("")
    if len(datasets) >= 1:
        dataset = datasets[0]
        rows = []
        for variant in all_variants:
            row = [variant]
            for metric in metrics:
                cell = next(
                    (a for a in aggregates if a["variant"] == variant and a["dataset"] == dataset and a["metric"] == metric),
                    None,
                )
                row.append(fmt_cell(cell, metric))
            rows.append(row)
        lines.append(f"### 4.3 {dataset} 全指标消融")
        lines.append("")
        lines.append(_table_md(["变体"] + [METRIC_LABELS.get(m, m) for m in metrics], rows))
        lines.append("")
    lines.append("## 5. 显著性与条件鲁棒性")
    lines.append("")
    if significance:
        rows = [
            [
                s["variant"],
                s["dataset"],
                f"{s['base_mean']:.4f}",
                f"{s['candidate_mean']:.4f}",
                f"{s['abs_diff']:+.4f}",
                f"{s['rel_diff_pct']:+.2f}%",
                f"[{s['ci_low']:+.4f}, {s['ci_high']:+.4f}]",
                f"{s['p_value']:.4f}",
                "显著" if s["significant"] else "未达显著",
            ]
            for s in significance
        ]
        lines.append(
            _table_md(
                ["对比变体", "数据集", "基准均值", "变体均值", "绝对差", "相对差", "95% CI", "p（bootstrap）", "判定"],
                rows,
            )
        )
        lines.append("")
        lines.append(
            f"说明：对同数据集、同种子配对差值做 {1000} 次 bootstrap 重采样；CI 为 2.5%–97.5% 分位。"
            "样本量较小时区间可能很宽，报告不以“看起来更高”替代统计判断。"
        )
    else:
        lines.append("尚无可做配对 bootstrap 的完整数据；缺失项不做均值填充。")
    lines.append("")
    lines.append("## 6. 失败、裁剪与局限")
    lines.append("")
    if failed:
        for exp in failed[:20]:
            lines.append(f"- 失败：{exp.variant} / {exp.dataset} / seed {exp.seed} — {exp.error or 'unknown'}")
        if len(failed) > 20:
            lines.append(f"- 其余 {len(failed) - 20} 项失败记录已省略。")
    if missing_rows:
        lines.append(f"- 矩阵计划中仍有 {len(missing_rows)} 项未产出结果（详见可复现清单与实验矩阵页）。")
    if run.grade != "C" and not experiments:
        lines.append("- 本 Run 未执行实验矩阵。")
    if project.scenario == "demo":
        lines.append(
            "- **演示声明**：内置 Demo 使用透明的合成基准（合成数据与确定性响应面）驱动整条流水线，"
            "用于验证工程闭环，不等价于对真实论文指标的独立复现。"
        )
    lines.append("- 失败实验按缺失处理，未用均值/零值静默填充。")
    lines.append("")
    if ctx["repairs"]:
        lines.append("### 自愈与重试记录")
        lines.append("")
        rows = [
            [r.stage_key, str(r.attempt), r.category, r.level, r.outcome, r.diagnosis[:160]]
            for r in ctx["repairs"]
        ]
        lines.append(_table_md(["阶段", "尝试", "类别", "层级", "结果", "诊断"], rows))
        lines.append("")
    lines.append("## 7. 审批记录")
    lines.append("")
    if ctx["approvals"]:
        rows = [
            [
                a.gate,
                a.status,
                a.decision or "—",
                a.note or "—",
                a.decided_at.isoformat() if a.decided_at else "—",
            ]
            for a in ctx["approvals"]
        ]
        lines.append(_table_md(["Gate", "状态", "决定", "备注", "时间"], rows))
    else:
        lines.append("Run 尚未到达人工 Gate。")
    lines.append("")
    lines.append("## 8. 可复现清单")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(reproducibility, ensure_ascii=False, indent=2))
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def _build_latex(
    *,
    run: Run,
    project: Project,
    ctx: dict[str, Any],
    matrix: dict[str, Any],
    aggregates: list[dict[str, Any]],
    generated_at: str,
) -> str:
    metrics = matrix["metrics"] or DEFAULT_METRICS
    datasets = matrix["datasets"] or sorted({e.dataset for e in ctx["experiments"]})
    variants = [v["id"] for v in matrix["variants"]] or sorted({e.variant for e in ctx["experiments"]})
    variants_meta = {v["id"]: v for v in matrix["variants"]}
    labels = {"full": "Full model", "wo_spdrl": "w/o SPDRL", "wo_rcca": "w/o RCCA"}
    lines: list[str] = [
        f"% Paper2Exp report for run {run.id}",
        f"% Generated: {generated_at}",
        "% This fragment is self-contained for the appendices. All numbers come from the experiment DB.",
    ]
    if not datasets:
        lines.append("% No experiment matrix was executed for this run.")
        return "\n".join(lines) + "\n"
    for dataset in datasets:
        caption = f"Ablation on {dataset.capitalize()} content."
        colspec = "l" + "c" * len(metrics)
        header_cells = []
        for m in metrics:
            arrow = METRIC_LATEX_ARROWS.get(m)
            label = METRIC_LABELS.get(m, m)
            header_cells.append(f"{label}$\\{arrow}$" if arrow else label)
        header = " & ".join(header_cells)
        lines += [
            r"\begin{table}[t]",
            r"\centering",
            f"\\caption{{{latex_escape(caption)}}}",
            f"\\begin{{tabular}}{{{colspec}}}",
            r"\toprule",
            f"Variant & {header} \\\\",
            r"\midrule",
        ]
        for variant in variants:
            label = labels.get(variant) or variant.replace("_", " ")
            cells = [latex_escape(label)]
            for metric in metrics:
                cell = next(
                    (a for a in aggregates if a["variant"] == variant and a["dataset"] == dataset and a["metric"] == metric),
                    None,
                )
                cells.append(fmt_metric(cell["mean"], metric) if cell else "---")
            lines.append(" & ".join(cells) + r" \\")
        lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}", ""]
    lines += [
        "% Reproducibility checklist",
        f"% image_digest: {ctx['env'].image_digest if ctx.get('env') else 'n/a'}",
        f"% repo_commit: {ctx['repos'][0].commit_sha if ctx['repos'] else 'n/a'}",
        f"% paper_sha256: {ctx['paper'].sha256 if ctx.get('paper') else 'n/a'}",
        "",
    ]
    return "\n".join(lines)


def _build_csv(experiments: list[Experiment], metrics: list[str]) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["run_id", "variant", "dataset", "seed", "status", "gpu_hours"] + metrics + ["error"])
    for exp in sorted(experiments, key=lambda e: (e.variant, e.dataset, e.seed)):
        writer.writerow(
            [
                exp.run_id,
                exp.variant,
                exp.dataset,
                exp.seed,
                exp.status,
                exp.gpu_hours,
            ]
            + [(exp.metrics or {}).get(metric, "") for metric in metrics]
            + [exp.error or ""]
        )
    return output.getvalue()


def build_report_bundle(
    db: Session,
    *,
    run: Run,
    project: Project,
    stage: Stage | None = None,
    write_reports: bool = True,
) -> dict[str, Any]:
    ctx = _collect_context(db, run, project)
    matrix = _matrix_from_run(run, project)
    experiments: list[Experiment] = ctx["experiments"]
    metrics = [m for m in matrix["metrics"] if isinstance(m, str)] or DEFAULT_METRICS
    aggregates = compute_aggregates(experiments, metrics)
    base_variant = "full" if any(e.variant == "full" for e in experiments) else None
    if base_variant:
        significance = compute_significance(experiments, metric=matrix["primary_metric"], base_variant=base_variant)
    else:
        significance = []
    test_evidence = _test_evidence(db, run, ctx["artifacts"])
    changeset = _changeset(db, run, ctx["artifacts"])
    generated_at = datetime.now(timezone.utc).isoformat()
    # Build missing matrix rows from run context if available.
    planned = (run.context or {}).get("matrix", {}).get("planned") or []
    if planned:
        done = {(e.variant, e.dataset, e.seed) for e in experiments if e.status == "succeeded"}
        missing_rows = [
            {"variant": p.get("variant"), "dataset": p.get("dataset"), "seed": p.get("seed")}
            for p in planned
            if (p.get("variant"), p.get("dataset"), p.get("seed")) not in done
        ]
    else:
        missing_rows = [
            {"variant": e.variant, "dataset": e.dataset, "seed": e.seed}
            for e in experiments
            if e.status != "succeeded"
        ]
    model_versions = sorted({a.kind + ":" + a.sha256[:12] for a in ctx["artifacts"]})
    reproducibility = {
        "paper_sha256": ctx["paper"].sha256 if ctx.get("paper") else None,
        "paper_title": ctx["paper"].title if ctx.get("paper") else None,
        "paper_code_url": ctx["paper"].code_url if ctx.get("paper") else None,
        "image_digest": ctx["env"].image_digest if ctx.get("env") else None,
        "python": ctx["env"].python_version if ctx.get("env") else None,
        "torch": ctx["env"].torch_version if ctx.get("env") else None,
        "cuda": ctx["env"].cuda_version if ctx.get("env") else None,
        "lockfile_hash": ctx["env"].lockfile_hash if ctx.get("env") else None,
        "repos": [
            {
                "role": r.role,
                "url": r.url,
                "commit": r.commit_sha,
                "license": r.license,
                "match_score": r.match_score,
            }
            for r in ctx["repos"]
        ],
        "datasets": matrix["datasets"],
        "seeds": matrix["seeds"],
        "variants": matrix["variants"],
        "variant_config_hashes": {
            f"{e.variant}/{e.dataset}/{e.seed}": e.config_hash for e in experiments if e.config_hash
        },
        "experiment_count": len(experiments),
        "completed_experiments": sum(1 for e in experiments if e.status == "succeeded"),
        "failed_experiments": sum(1 for e in experiments if e.status == "failed"),
        "gpu_hours": round(run.spent_gpu_hours, 6),
        "spent_usd": round(run.spent_usd, 6),
        "models": {
            "driver": settings.coding_agent,
            "version": settings.version,
            "demo_engine": demo_adapter.engine_version() if project.scenario == "demo" else None,
            "llm_configured": bool(settings.llm_base_url and settings.llm_model),
        },
        "workflow": {
            "stages": sorted({s.key for s in ctx["stages"]}),
            "steps": (run.context or {}).get("workflow_steps") or sorted({s.key for s in ctx["stages"]}),
            "version": settings.version,
        },
        "tools": {"mcp_servers": "paper,code,repo,env,runner,test,eval,report", "runner": True},
        "artifact_digests": model_versions,
        "approvals": [
            {"gate": a.gate, "decision": a.decision, "note": a.note, "status": a.status}
            for a in ctx["approvals"]
        ],
    }
    markdown = _build_markdown(
        run=run,
        project=project,
        ctx=ctx,
        matrix=matrix,
        aggregates=aggregates,
        significance=significance,
        test_evidence=test_evidence,
        changeset=changeset,
        reproducibility=reproducibility,
        missing_rows=missing_rows,
        generated_at=generated_at,
    )
    latex = _build_latex(
        run=run,
        project=project,
        ctx=ctx,
        matrix=matrix,
        aggregates=aggregates,
        generated_at=generated_at,
    )
    csv_text = _build_csv(experiments, metrics)
    title = f"{project.title} · 复现报告"
    artifact_ids: dict[str, str] = {}
    # figure only when there is data
    overall = overall_metric_means(experiments, matrix["primary_metric"])
    figure_svg = _svg_bar_chart(matrix["primary_metric"], overall, f"Mean {METRIC_LABELS.get(matrix['primary_metric'], matrix['primary_metric'])} by variant")
    if write_reports:
        md_art = create_artifact(
            db,
            run_id=run.id,
            project_id=project.id,
            stage_id=stage.id if stage else None,
            kind="report",
            name="report.md",
            data=markdown,
            content_type="text/markdown",
        )
        tex_art = create_artifact(
            db,
            run_id=run.id,
            project_id=project.id,
            stage_id=stage.id if stage else None,
            kind="report",
            name="report.tex",
            data=latex,
            content_type="application/x-tex",
        )
        csv_art = create_artifact(
            db,
            run_id=run.id,
            project_id=project.id,
            stage_id=stage.id if stage else None,
            kind="results",
            name="results.csv",
            data=csv_text,
            content_type="text/csv",
        )
        rep_art = create_artifact(
            db,
            run_id=run.id,
            project_id=project.id,
            stage_id=stage.id if stage else None,
            kind="reproducibility",
            name="reproducibility.json",
            data=reproducibility,
            content_type="application/json",
        )
        fig_art = create_artifact(
            db,
            run_id=run.id,
            project_id=project.id,
            stage_id=stage.id if stage else None,
            kind="figure",
            name="figure_primary.svg",
            data=figure_svg,
            content_type="image/svg+xml",
        )
        pdf_art: Artifact | None = None
        try:
            pdf_art = create_artifact(
                db,
                run_id=run.id,
                project_id=project.id,
                stage_id=stage.id if stage else None,
                kind="report",
                name="report.pdf",
                data=render_report_pdf(title, markdown),
                content_type="application/pdf",
            )
        except Exception:
            pdf_art = None
        artifact_ids = {
            "markdown": md_art.id,
            "latex": tex_art.id,
            "csv": csv_art.id,
            "reproducibility": rep_art.id,
            "figure": fig_art.id,
        }
        if pdf_art is not None:
            artifact_ids["pdf"] = pdf_art.id
        for fmt, art, content_type in [
            ("md", md_art, "text/markdown"),
            ("tex", tex_art, "application/x-tex"),
            ("csv", csv_art, "text/csv"),
        ] + ([("pdf", pdf_art, "application/pdf")] if pdf_art is not None else []):
            existing = (
                db.query(Report).filter(Report.run_id == run.id, Report.format == fmt).first()
            )
            if existing:
                existing.artifact_id = art.id
                existing.uri = art.uri
                existing.title = title
                existing.meta = {"content_type": content_type}
            else:
                db.add(
                    Report(
                        run_id=run.id,
                        project_id=project.id,
                        format=fmt,
                        uri=art.uri,
                        title=title,
                        artifact_id=art.id,
                        meta={"content_type": content_type},
                    )
                )
        meta = {
            "primary_metric": matrix["primary_metric"],
            "datasets": matrix["datasets"],
            "variants": matrix["variants"],
            "generated_at": generated_at,
            "artifact_ids": artifact_ids,
            "completeness": {
                "total": len(experiments),
                "completed": sum(1 for e in experiments if e.status == "succeeded"),
                "failed": sum(1 for e in experiments if e.status == "failed"),
                "canceled": sum(1 for e in experiments if e.status == "canceled"),
            },
        }
        bundle = {
            "run_id": run.id,
            "title": title,
            "markdown": markdown,
            "latex": latex,
            "csv": csv_text,
            "reproducibility": reproducibility,
            "meta": meta,
            "artifact_ids": artifact_ids,
        }
        bundle_art = create_artifact(
            db,
            run_id=run.id,
            project_id=project.id,
            stage_id=stage.id if stage else None,
            kind="report_bundle",
            name="report_bundle.json",
            data=bundle,
            content_type="application/json",
        )
        artifact_ids["bundle"] = bundle_art.id
        bundle["artifact_ids"] = artifact_ids
        db.commit()
        return bundle
    return {
        "run_id": run.id,
        "title": title,
        "markdown": markdown,
        "latex": latex,
        "csv": csv_text,
        "reproducibility": reproducibility,
        "meta": {},
        "artifact_ids": {},
    }
