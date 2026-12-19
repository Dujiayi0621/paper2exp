from __future__ import annotations

import html
import io
import re
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import (
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


_FONT = "STSong-Light"
_FONT_REGISTERED = False


def _ensure_font() -> None:
    global _FONT_REGISTERED
    if _FONT_REGISTERED:
        return
    pdfmetrics.registerFont(UnicodeCIDFont(_FONT))
    _FONT_REGISTERED = True


def _styles() -> dict[str, ParagraphStyle]:
    _ensure_font()
    return {
        "h1": ParagraphStyle("P2E-H1", fontName=_FONT, fontSize=18, leading=25, spaceAfter=10, textColor=colors.HexColor("#0f3d38")),
        "h2": ParagraphStyle("P2E-H2", fontName=_FONT, fontSize=14, leading=20, spaceBefore=12, spaceAfter=6, textColor=colors.HexColor("#0f766e")),
        "h3": ParagraphStyle("P2E-H3", fontName=_FONT, fontSize=11.5, leading=16, spaceBefore=9, spaceAfter=4, textColor=colors.HexColor("#115e59")),
        "body": ParagraphStyle("P2E-Body", fontName=_FONT, fontSize=9.3, leading=14.5, spaceAfter=5, textColor=colors.HexColor("#1f2937")),
        "bullet": ParagraphStyle("P2E-Bullet", fontName=_FONT, fontSize=9.3, leading=14.5, leftIndent=12, bulletIndent=2, spaceAfter=3, textColor=colors.HexColor("#1f2937")),
        "quote": ParagraphStyle("P2E-Quote", fontName=_FONT, fontSize=8.8, leading=13.5, leftIndent=10, textColor=colors.HexColor("#475569"), spaceAfter=5),
        "code": ParagraphStyle("P2E-Code", fontName=_FONT, fontSize=7.8, leading=10.8, leftIndent=6, backColor=colors.HexColor("#f1f5f4"), borderPadding=5, spaceBefore=3, spaceAfter=7),
        "cell": ParagraphStyle("P2E-Cell", fontName=_FONT, fontSize=7.8, leading=10.5, textColor=colors.HexColor("#1f2937")),
        "head": ParagraphStyle("P2E-Head", fontName=_FONT, fontSize=7.9, leading=10.8, textColor=colors.white),
    }


def _inline(text: str) -> str:
    text = html.escape(text)
    text = re.sub(r"`([^`]+)`", r'<font color="#0f766e">\1</font>', text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<link href="\2" color="#0f766e">\1</link>', text)
    return text


def _table_block(lines: list[str], styles: dict[str, ParagraphStyle], width: float) -> Table:
    rows: list[list[str]] = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [
            c.strip().replace("\\|", "|")
            for c in re.split(r"(?<!\\)\|", stripped.strip("|"))
        ]
        if all(re.fullmatch(r":?-{3,}:?", c or "---") for c in cells):
            continue
        rows.append(cells)
    if not rows:
        return Table([])
    columns = max(len(r) for r in rows)
    rows = [r + [""] * (columns - len(r)) for r in rows]
    data: list[list[Any]] = []
    for ridx, row in enumerate(rows):
        style = styles["head"] if ridx == 0 else styles["cell"]
        data.append([Paragraph(_inline(cell), style) for cell in row])
    col_width = width / columns
    table = Table(data, colWidths=[col_width] * columns, repeatRows=1, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f766e")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#f8faf9")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f7f6")]),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cbd5e1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


def render_report_pdf(title: str, markdown: str) -> bytes:
    """Render the Markdown report bundle to PDF using a built-in CJK CID font.

    The layout intentionally favours dependable structure over perfect typography: headings,
    bullet lists, code blocks and tables are preserved so the report can be archived/shared.
    """

    styles = _styles()
    page_width, _ = A4
    content_width = page_width - 36 * mm
    buffer = io.BytesIO()

    def footer(canvas, doc):  # noqa: ARG001
        canvas.saveState()
        canvas.setFont(_FONT, 7.5)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawString(18 * mm, 11 * mm, "Paper2Exp · 论文创新点复现与消融实验报告")
        canvas.drawRightString(page_width - 18 * mm, 11 * mm, f"第 {doc.page} 页")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=17 * mm,
        bottomMargin=17 * mm,
        title=title,
        author="Paper2Exp",
    )
    story: list[Any] = [Paragraph(html.escape(title), styles["h1"]), Spacer(1, 2)]
    lines = markdown.splitlines()
    idx = 0
    paragraph_buffer: list[str] = []

    def flush_paragraph() -> None:
        nonlocal paragraph_buffer
        if paragraph_buffer:
            text = " ".join(x.strip() for x in paragraph_buffer if x.strip())
            if text:
                story.append(Paragraph(_inline(text), styles["body"]))
            paragraph_buffer = []

    while idx < len(lines):
        line = lines[idx]
        stripped = line.strip()
        if stripped.startswith("```"):
            flush_paragraph()
            code_lines: list[str] = []
            idx += 1
            while idx < len(lines) and not lines[idx].strip().startswith("```"):
                code_lines.append(lines[idx])
                idx += 1
            story.append(Preformatted("\n".join(code_lines), styles["code"], maxLineLength=115))
            idx += 1
            continue
        if stripped.startswith("# "):
            flush_paragraph()
            # The document title is already rendered as the PDF title.
            pass
        elif stripped.startswith("## "):
            flush_paragraph()
            story.append(Paragraph(_inline(stripped[3:].strip()), styles["h2"]))
        elif stripped.startswith("### "):
            flush_paragraph()
            story.append(Paragraph(_inline(stripped[4:].strip()), styles["h3"]))
        elif stripped.startswith(">"):
            flush_paragraph()
            story.append(Paragraph(_inline(stripped.lstrip("> ").strip()), styles["quote"]))
        elif stripped.startswith("|") and idx + 1 < len(lines) and lines[idx + 1].strip().startswith("|"):
            flush_paragraph()
            block: list[str] = []
            while idx < len(lines) and lines[idx].strip().startswith("|"):
                block.append(lines[idx])
                idx += 1
            story.append(_table_block(block, styles, content_width))
            story.append(Spacer(1, 7))
            continue
        elif re.match(r"^[-*]\s+", stripped):
            flush_paragraph()
            story.append(Paragraph(_inline(stripped[2:].strip()), styles["bullet"], bulletText="-"))
        elif re.match(r"^\d+\.\s+", stripped):
            flush_paragraph()
            number = re.match(r"^(\d+)\.\s+(.*)$", stripped)
            story.append(Paragraph(_inline(number.group(2)) if number else _inline(stripped), styles["bullet"], bulletText=(number.group(1) if number else "•")))
        elif stripped == "":
            flush_paragraph()
        else:
            paragraph_buffer.append(line)
        idx += 1
    flush_paragraph()
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
