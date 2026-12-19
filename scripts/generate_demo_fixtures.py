"""Generate the built-in demo paper PDF and validate the demo fixtures.

Run with the project virtualenv:
    python scripts/generate_demo_fixtures.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "demo_lab"))

import pymupdf as fitz  # noqa: E402

from paper2exp_demo.benchmark import paper_table_claims  # noqa: E402


PAGE_W, PAGE_H = 595, 842
MARGIN_X = 58
MARGIN_TOP = 62
MARGIN_BOTTOM = 62
CONTENT_W = PAGE_W - 2 * MARGIN_X
OUTPUT = ROOT / "fixtures" / "demo_paper.pdf"


class PaperBuilder:
    def __init__(self) -> None:
        self.doc = fitz.open()
        self.page = None
        self.page_no = 0
        self.y = 0.0
        self.body_size = 10.5
        self.new_page()

    def new_page(self) -> None:
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        self.page_no += 1
        self.y = MARGIN_TOP

    def ensure(self, needed: float) -> None:
        if self.y + needed > PAGE_H - MARGIN_BOTTOM:
            self.new_page()

    def wrap(self, text: str, size: float, font: str = "helv", width: float = CONTENT_W) -> list[str]:
        words = text.split()
        lines: list[str] = []
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if fitz.get_text_length(candidate, fontname=font, fontsize=size) <= width:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines or [""]

    def paragraph(self, text: str, size: float = 10.5, *, bold: bool = False, before: float = 4, after: float = 6, indent: float = 0) -> None:
        font = "hebo" if bold else "helv"
        lines = self.wrap(text, size, font=font, width=CONTENT_W - indent)
        line_h = size * 1.42
        self.ensure(len(lines) * line_h + before + after)
        self.y += before
        for line in lines:
            self.page.insert_text((MARGIN_X + indent, self.y + size), line, fontsize=size, fontname=font)
            self.y += line_h
        self.y += after

    def heading(self, text: str, size: float = 13.5, *, before: float = 12, after: float = 6) -> None:
        self.paragraph(text, size, bold=True, before=before, after=after)

    def formula(self, text: str, *, before: float = 5, after: float = 7) -> None:
        self.ensure(20 + before + after)
        self.y += before
        center = PAGE_W / 2
        width = fitz.get_text_length(text, fontname="cour", fontsize=10)
        self.page.insert_text((center - width / 2, self.y + 11), text, fontsize=10, fontname="cour")
        self.y += 20 + after

    def table(self, rows: list[list[str]], *, col_widths: list[float] | None = None) -> None:
        col_widths = col_widths or [160, 110, 110, 110]
        row_h = 24
        self.ensure(row_h * len(rows) + 26)
        x0 = MARGIN_X
        top = self.y + 4
        shape = fitz.Rect(x0, top, x0 + sum(col_widths), top + row_h * len(rows))
        self.page.draw_rect(shape, color=(0.1, 0.1, 0.1), width=0.7)
        for r in range(1, len(rows)):
            y_line = top + r * row_h
            self.page.draw_line((x0, y_line), (shape.x1, y_line), color=(0.25, 0.25, 0.25), width=0.5)
        x = x0
        for c in range(1, len(col_widths)):
            x += col_widths[c - 1]
            self.page.draw_line((x, top), (x, shape.y1), color=(0.25, 0.25, 0.25), width=0.5)
        for r, row in enumerate(rows):
            x = x0
            for c, cell in enumerate(row):
                self.page.insert_text(
                    (x + 6, top + r * row_h + 16),
                    cell,
                    fontsize=9.5,
                    fontname="hebo" if r == 0 else "helv",
                )
                x += col_widths[c]
        self.y = shape.y1 + 6

    def page_break(self) -> None:
        self.new_page()

    def finish(self) -> None:
        for idx, page in enumerate(self.doc, start=1):
            page.insert_text((PAGE_W / 2 - 4, PAGE_H - 32), str(idx), fontsize=9, fontname="helv", color=(0.35, 0.35, 0.35))
        self.doc.set_metadata(
            {
                "title": "SPDRL: Structure-Prior Degradation Restoration for Screen Content Images",
                "author": "Jiaqi Lin, Ming Zhou",
                "subject": "Paper2Exp built-in demo paper (synthetic benchmark)",
                "creator": "Paper2Exp fixture generator",
                "creationDate": "D:20261213090000+08'00'",
                "modDate": "D:20261213090000+08'00'",
            }
        )
        self.doc.save(str(OUTPUT), garbage=3, deflate=True)
        self.doc.close()


def build_pdf() -> None:
    claims = paper_table_claims()
    rows = claims["rows"]
    by_variant = {r["variant"]: r for r in rows}
    full = by_variant["full"]
    wo_spdrl = by_variant["wo_spdrl"]
    wo_rcca = by_variant["wo_rcca"]
    b = PaperBuilder()
    b.paragraph(
        "SPDRL: Structure-Prior Degradation Restoration for Screen Content Images",
        20,
        bold=True,
        before=40,
        after=12,
    )
    b.paragraph("Jiaqi Lin, Ming Zhou", 11.5, before=2, after=4)
    b.paragraph("Paper2Exp Demo Research Group", 10, before=0, after=18)
    b.heading("Abstract", 13.5, before=4)
    b.paragraph(
        "Screen content images contain sharp text edges, flat regions and repeated user-interface elements. "
        "Existing restoration models often over-smooth these structures. We propose SPDRL, a structure-prior "
        "degradation restoration framework that predicts a structure-aware residual for screen content restoration. "
        "We further design RCCA, a reliability-calibrated candidate admission module that filters unreliable "
        "candidate residuals before aggregation, and AGP, an anchor-guided prior that supplies stable low-frequency "
        "anchors. Experiments on four synthetic tracks show clear and consistent gains. Code is available at "
        "https://github.com/paper2exp-lab/spdrl-screen-restoration.",
        after=8,
    )
    b.heading("1 Introduction", 14)
    b.paragraph(
        "Screen content restoration is challenging because thin glyph strokes coexist with large flat areas. "
        "A restoration model must recover high-frequency details without inventing artifacts. "
        "We study this problem under a controlled synthetic protocol and make the following contributions.",
    )
    b.paragraph("Our contributions are threefold:", bold=True, before=2, after=2)
    b.paragraph(
        "- We propose a Structure-Prior Degradation Restoration Learning (SPDRL) framework that predicts "
        "a structure-aware residual for screen content restoration."
    )
    b.paragraph(
        "- We design a Reliability-Calibrated Candidate Admission (RCCA) module that filters unreliable "
        "candidate residuals before aggregation."
    )
    b.paragraph(
        "- We introduce an Anchor-Guided Prior (AGP) that supplies stable low-frequency anchors for SPDRL training."
    )
    b.paragraph(
        "Section 2 reviews related work. Section 3 details the method. Section 4 reports the experimental setup "
        "and ablation results, and Section 5 concludes the paper.",
    )
    b.page_break()
    b.heading("2 Related Work", 14, before=0)
    b.paragraph(
        "Learning-based restoration methods have advanced image denoising, super-resolution and compression "
        "artifact reduction. Screen content restoration differs from natural-image restoration because glyph "
        "boundaries and interface elements require sharper transitions. Prior work often relies on large "
        "training corpora and ignores the reliability of individual candidate corrections. Our design keeps "
        "the pipeline compact so that each component can be isolated in an ablation study."
    )
    b.heading("3 Method", 14)
    b.heading("3.1 Overview", 12.5)
    b.paragraph(
        "Given a degraded input x, the anchor branch produces a low-frequency estimate. We decompose the "
        "prediction into an anchor term and a learned residual. The anchor prior is defined as:"
    )
    b.formula("y_anchor = U(x)                                   (1)")
    b.paragraph(
        "where U denotes the anchor operator. The anchor is intentionally simple, and the following modules "
        "learn only the correction on top of it."
    )
    b.heading("3.2 Structure-Prior Degradation Restoration Learning", 12.5)
    b.paragraph(
        "The SPDRL branch predicts a residual from the anchor structure. The SPDRL objective combines a "
        "reconstruction term, a structure term and a prior term:"
    )
    b.formula("L_spdrl = L_rec + lambda * L_struct + rho * L_prior      (2)")
    b.paragraph(
        "We set lambda to 0.2 and rho to 0.91 by validation. The structure window is 5x5. "
        "Training uses a learning rate of 1e-4, a batch size of 16, and seeds 0, 1 and 2 on a single GPU."
    )
    b.heading("3.3 Reliability-Calibrated Candidate Admission", 12.5)
    b.paragraph(
        "RCCA scores candidate corrections and admits only reliable candidates. The admission loss is:"
    )
    b.formula("L_rcca = max(0, m + s_neg - s_pos)                  (3)")
    b.paragraph(
        "This margin objective pushes positive candidates above negative candidates by a margin m before "
        "they are aggregated into the final restoration result."
    )
    b.heading("3.4 Anchor-Guided Prior", 12.5)
    b.paragraph(
        "AGP regularizes the residual prediction so that low-frequency content remains stable. It is "
        "instantiated by Equation (1) and is shared across datasets."
    )
    b.page_break()
    b.heading("4 Experiments", 14, before=0)
    b.heading("4.1 Setup", 12.5)
    b.paragraph(
        "We evaluate on four synthetic tracks: Screen, Game, Figure and Lock. Each track contains 120 "
        "images. Metrics are PSNR, SSIM and LPIPS, and each configuration is repeated with seeds 0, 1 and 2. "
        "We report Screen subset means over the three seeds in Table 1."
    )
    b.heading("4.2 Main Results", 12.5)
    b.paragraph(
        "Table 1 reports the ablation over the full model, the model without SPDRL and the model without RCCA."
    )
    b.table(
        [
            ["Variant", "PSNR (dB)", "SSIM", "LPIPS"],
            ["Full model", f"{full['psnr']:.2f}", f"{full['ssim']:.4f}", f"{full['lpips']:.4f}"],
            ["w/o SPDRL", f"{wo_spdrl['psnr']:.2f}", f"{wo_spdrl['ssim']:.4f}", f"{wo_spdrl['lpips']:.4f}"],
            ["w/o RCCA", f"{wo_rcca['psnr']:.2f}", f"{wo_rcca['ssim']:.4f}", f"{wo_rcca['lpips']:.4f}"],
        ]
    )
    b.paragraph("Table 1: Ablation results on the Screen track (mean over seeds 0, 1 and 2).", 9.5, before=2, after=10)
    b.paragraph(
        f"The full model reaches {full['psnr']:.2f} dB PSNR on Screen, outperforming the model without SPDRL "
        f"({wo_spdrl['psnr']:.2f} dB) and the model without RCCA ({wo_rcca['psnr']:.2f} dB). Removing SPDRL "
        "causes the largest drop, which indicates that the structure-aware residual is the dominant component. "
        "The remaining variants are defined in the configuration registry and evaluated by the ablation matrix."
    )
    b.heading("4.3 Efficiency and Robustness", 12.5)
    b.paragraph(
        "All variants fit on a single consumer GPU. The marginal cost of running the full seven-variant matrix "
        "is modest because the model is compact. We leave a full latency benchmark to future work."
    )
    b.heading("5 Conclusion", 14)
    b.paragraph(
        "We presented SPDRL, a structure-prior restoration framework with reliability-calibrated candidate "
        "admission and an anchor-guided prior. Controlled ablations confirm the contribution of each module. "
        "Future work will validate the approach on real screen-content captures and larger backbones."
    )
    b.heading("References", 14)
    b.paragraph("[1] A. Researcher. Structure-aware image restoration. DemoReferences, 2025.", after=0)
    b.paragraph("[2] B. Engineer. Candidate reranking for restoration. DemoReferences, 2024.", after=0)
    b.finish()


def validate_repo() -> None:
    import importlib.util

    path = ROOT / "fixtures" / "demo_target_repo" / "models" / "restorer.py"
    spec = importlib.util.spec_from_file_location("fixture_restorer", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert hasattr(module, "AnchorRestorer")


def main() -> None:
    build_pdf()
    validate_repo()
    print(json.dumps({"paper": str(OUTPUT), "bytes": OUTPUT.stat().st_size, "claims": paper_table_claims()}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
