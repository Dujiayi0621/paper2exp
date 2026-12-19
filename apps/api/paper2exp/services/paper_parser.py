from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from ..errors import StageError

try:  # PyMuPDF >= 1.24 exposes both names; keep compatibility across versions.
    import pymupdf as fitz  # type: ignore
except Exception:  # pragma: no cover
    import fitz  # type: ignore

from .rag import embed_text, estimate_tokens


SECTION_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+)?"
    r"(abstract|introduction|related work|background|method(?:ology)?|approach|"
    r"experiments?|evaluation|results?|discussion|conclusion|conclusions|"
    r"limitations?|references|acknowledg(?:e)?ments?|appendix)\b",
    re.I,
)
NUMBERED_HEADING_RE = re.compile(r"^\d+(?:\.\d+)*\.?\s+[A-Z][A-Za-z0-9\-&:, ]{2,76}$")
FIGURE_RE = re.compile(r"^(?:figure|fig\.)\s*\d+", re.I)
TABLE_CAPTION_RE = re.compile(r"^table\s*\d+", re.I)
URL_RE = re.compile(r"https?://[^\s)\]}>\"']+", re.I)
CODE_HOST_RE = re.compile(r"github\.com|gitlab\.com|huggingface\.co|anonymous\.4open\.science", re.I)
EQUATION_NUMBER_RE = re.compile(r"\((\d{1,2})\)\s*$")
MATH_HINT_RE = re.compile(r"(=|\\(?:frac|sum|mathcal|mathbf|hat|tilde|argmax|argmin)|[∑∫λρθαβγμσ])")
CODE_HINT_WORDS = ("code", "github", "implementation", "available at", "open-source", "open source")


def _clean_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _line_parts_for_heading(text: str, size: float, body_size: float, bold: bool, page: int) -> bool:
    t = _clean_line(text)
    if not t or len(t) > 110:
        return False
    if SECTION_RE.match(t):
        return True
    if NUMBERED_HEADING_RE.match(t) and "=" not in t and not t.endswith("."):
        return True
    if page == 1 and size > body_size + 4:
        return False  # paper title on page 1
    if bold and size >= body_size + 1.2 and len(t.split()) <= 12 and not t.endswith("."):
        return True
    if (
        t.isupper()
        and 3 <= len(t) <= 60
        and 2 <= len(t.split()) <= 8
        and not re.search(r"[.,;:!?]$", t)
        and not re.search(r"\d", t)
    ):
        return True
    return False


def _line_is_formula(text: str) -> bool:
    t = _clean_line(text)
    if len(t) > 180 or len(t.split()) > 28:
        return False
    if t.lower().startswith(("figure", "table", "abstract", "keywords")):
        return False
    if t.endswith(".") and "=" not in t:
        return False
    if not MATH_HINT_RE.search(t):
        return False
    word_count = len(re.findall(r"[A-Za-z]{3,}", t))
    return word_count <= 12


def _bbox_center_inside(bbox: list[float], outer: list[float]) -> bool:
    cx = (bbox[0] + bbox[2]) / 2
    cy = (bbox[1] + bbox[3]) / 2
    return outer[0] - 1 <= cx <= outer[2] + 1 and outer[1] - 1 <= cy <= outer[3] + 1


def _rect_to_list(rect: Any) -> list[float]:
    if isinstance(rect, (tuple, list)):
        return [float(v) for v in rect[:4]]
    return [float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1)]


def _extract_code_url(text: str) -> str:
    candidates: list[str] = []
    lines = text.splitlines()
    for idx, line in enumerate(lines):
        for match in URL_RE.finditer(line):
            url = match.group(0).rstrip(".,;:")
            if CODE_HOST_RE.search(url):
                window = " ".join(lines[max(0, idx - 1) : idx + 2]).lower()
                weight = 3 if any(w in window for w in CODE_HINT_WORDS) else 1
                candidates.append((weight, len(candidates), url))
    if not candidates:
        # Also scan every URL, but only accept a repository-like path.
        for match in URL_RE.finditer(text):
            url = match.group(0).rstrip(".,;:")
            if CODE_HOST_RE.search(url):
                candidates.append((1, len(candidates), url))
    if not candidates:
        return ""
    candidates.sort(key=lambda item: (-item[0], item[1]))
    return candidates[0][2]


def _infer_year(meta: dict[str, Any], url: str, text: str) -> int | None:
    for key in ("creationDate", "modDate"):
        value = str(meta.get(key) or "")
        match = re.search(r"(19|20)\d{2}", value)
        if match:
            return int(match.group(0))
    match = re.search(r"arxiv\.org/(?:abs|pdf)/(\d{2})(\d{2})\.", url or "")
    if match:
        return 2000 + int(match.group(1))
    years = re.findall(r"\b(20[0-2]\d)\b", text[:4000])
    return int(Counter(years).most_common(1)[0][0]) if years else None


def _title_from_first_page(page: Any, meta_title: str) -> str:
    if meta_title and meta_title.strip() and not meta_title.strip().lower().startswith("untitled"):
        return meta_title.strip()
    try:
        data = page.get_text("dict", sort=True)
        largest = 0.0
        lines: list[tuple[float, str]] = []
        for block in data.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                if not spans:
                    continue
                size = max(float(s.get("size", 0)) for s in spans)
                text = "".join(s.get("text", "") for s in spans).strip()
                largest = max(largest, size)
                lines.append((size, text))
        title_parts = [text for size, text in lines if size >= largest - 1.0]
        title = " ".join(title_parts).strip()
        return title or (lines[0][1] if lines else "")
    except Exception:
        return meta_title.strip() if meta_title else ""


def _authors_from_first_page(page: Any, title: str, body_size: float, max_chars: int = 300) -> list[str]:
    try:
        data = page.get_text("dict", sort=True)
        pieces: list[str] = []
        seen_title = False
        for block in data.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                if not spans:
                    continue
                text = _clean_line("".join(s.get("text", "") for s in spans))
                if not seen_title and title and _clean_line(title) in text:
                    seen_title = True
                    continue
                if not seen_title and title and text in _clean_line(title):
                    seen_title = True
                    continue
                low = text.lower()
                if low.startswith("abstract") or SECTION_RE.match(text):
                    break
                size = max(float(s.get("size", 0)) for s in spans)
                if seen_title and size <= body_size * 1.5 and len(text) < max_chars:
                    if "@" not in text or "," in text:
                        pieces.append(text)
                if sum(len(p) for p in pieces) > max_chars:
                    break
        if not pieces:
            return []
        joined = ", ".join(pieces)
        joined = re.sub(r"\s+and\s+", ", ", joined, flags=re.I)
        authors = [a.strip(" ,*†‡") for a in re.split(r",|;", joined) if a.strip(" ,*†‡")]
        # Drop likely affiliations.
        authors = [
            a
            for a in authors
            if not re.search(r"university|institute|department|laboratory|college|school|corporation", a, re.I)
        ]
        return authors[:12]
    except Exception:
        return []


def parse_pdf_bytes(data: bytes, *, url: str = "", filename: str = "paper.pdf") -> dict[str, Any]:
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise StageError(f"PDF 无法打开: {exc}", "data", retryable=False, hint="上传可解析的 PDF 文件") from exc
    if doc.page_count < 1:
        raise StageError("PDF 页数为空", "data", retryable=False, hint="确认上传的是完整论文 PDF")

    lines: list[dict[str, Any]] = []
    headings: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    full_text_parts: list[str] = []
    table_regions: dict[int, list[list[float]]] = {}

    for page_index in range(doc.page_count):
        page = doc[page_index]
        page_number = page_index + 1
        try:
            table_finder = page.find_tables()
            found_tables = getattr(table_finder, "tables", []) or []
        except Exception:
            found_tables = []
        page_table_regions: list[list[float]] = []
        for table in found_tables:
            bbox = _rect_to_list(table.bbox)
            page_table_regions.append(bbox)
            try:
                markdown = table.to_markdown() if hasattr(table, "to_markdown") else "\n".join(
                    " | ".join((cell or "").replace("\n", " ").strip() for cell in row) for row in table.extract()
                )
            except Exception:
                continue
            tables.append(
                {
                    "page": page_number,
                    "bbox": bbox,
                    "text": markdown.strip(),
                    "kind": "table",
                }
            )
        table_regions[page_number] = page_table_regions
        try:
            page_data = page.get_text("dict", sort=True)
        except TypeError:
            page_data = page.get_text("dict")
        for block in page_data.get("blocks", []):
            if block.get("type") != 0:
                continue
            block_no = int(block.get("number", 0))
            for line_no, line in enumerate(block.get("lines", [])):
                spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                if not spans:
                    continue
                text = _clean_line("".join(s.get("text", "") for s in spans))
                if not text:
                    continue
                bbox = [float(v) for v in line.get("bbox", [0, 0, 0, 0])]
                size = max(float(s.get("size", 0)) for s in spans)
                bold = any(
                    ("bold" in str(s.get("font", "")).lower())
                    or (int(s.get("flags", 0)) & 16)
                    for s in spans
                )
                lines.append(
                    {
                        "page": page_number,
                        "block": block_no,
                        "line": line_no,
                        "text": text,
                        "bbox": bbox,
                        "size": size,
                        "bold": bold,
                    }
                )
                full_text_parts.append(text)

    if not lines:
        raise StageError("PDF 中没有可抽取的文字层", "data", retryable=False, hint="使用带文字层的 PDF，或先做 OCR")

    sizes = [line["size"] for line in lines if line["size"] > 0]
    body_size = sorted(sizes)[len(sizes) // 2] if sizes else 10.0
    meta = doc.metadata or {}
    first_page = doc[0]
    title = _title_from_first_page(first_page, str(meta.get("title") or ""))
    author_meta = str(meta.get("author") or "").strip()
    if author_meta:
        authors = [a.strip() for a in re.split(r",|;| and ", author_meta) if a.strip()]
    else:
        authors = _authors_from_first_page(first_page, title, body_size)
    full_text = "\n".join(full_text_parts)
    year = _infer_year(meta, url, full_text)
    code_url = _extract_code_url(full_text)

    # Assign sections while walking pages in reading order.
    current_section = "Front Matter"
    section_starts: dict[int, list[tuple[float, str]]] = {}
    page_start_section: dict[int, str] = {}
    annotated: list[dict[str, Any]] = []
    page_numbers_with_text = sorted({line["page"] for line in lines})
    by_page: dict[int, list[dict[str, Any]]] = {}
    for line in lines:
        by_page.setdefault(line["page"], []).append(line)

    for page_number in page_numbers_with_text:
        page_start_section[page_number] = current_section
        page_lines = by_page[page_number]
        # Sort blocks by y and x; get_text(sort=True) already provides reasonable reading order.
        page_lines.sort(key=lambda l: (round(l["bbox"][1], 1), round(l["bbox"][0], 1)))
        for line in page_lines:
            text = line["text"]
            # Remove page numbers and repeated running headers.
            if re.fullmatch(r"\d{1,3}", text) and line["page"] > 1:
                line["skip"] = True
                annotated.append(line)
                continue
            if _line_parts_for_heading(text, line["size"], body_size, line["bold"], page_number):
                heading = re.sub(r"^(\d+(?:\.\d+)*\.?)\s+", lambda m: m.group(1) + " ", text).strip()
                current_section = heading[:200]
                section_starts.setdefault(page_number, []).append((line["bbox"][1], current_section))
                headings.append({"title": current_section, "page": page_number, "bbox": line["bbox"]})
                line["heading"] = True
                annotated.append(line)
                continue
            line["section"] = current_section
            annotated.append(line)
        # Record the running section after this page.
        page_start_section[page_number] = page_start_section.get(page_number, current_section)

    # Determine table sections by page y-position.
    for table in tables:
        p = table["page"]
        y = table["bbox"][1]
        starts = section_starts.get(p, [])
        section = page_start_section.get(p, "Front Matter")
        for top, sec in starts:
            if top <= y:
                section = sec
            else:
                break
        table["section"] = section

    chunks: list[dict[str, Any]] = []

    def add_chunk(kind: str, section: str, page: int, bbox: list[float], text: str, latex: str = "", **meta_extra: Any) -> None:
        if not (text or latex):
            return
        chunks.append(
            {
                "kind": kind,
                "section": section,
                "page": page,
                "bbox": bbox,
                "text": text,
                "latex": latex,
                "token_count": estimate_tokens(text or latex),
                "embedding": embed_text(text or latex),
                "meta": meta_extra,
            }
        )

    # Tables
    for table in tables:
        add_chunk(
            "table",
            table.get("section", "Article"),
            table["page"],
            table["bbox"],
            table["text"],
            latex=table["text"],
            caption="",
        )

    # Group ordinary lines per page/section into text chunks; formulas/captions become own chunks.
    for page_number in page_numbers_with_text:
        page_lines = by_page[page_number]
        buffer: list[dict[str, Any]] = []
        buffer_section = ""
        buffer_chars = 0

        def flush() -> None:
            nonlocal buffer, buffer_chars, buffer_section
            if not buffer:
                return
            text = "\n".join(item["text"] for item in buffer)
            bbox = [
                min(item["bbox"][0] for item in buffer),
                min(item["bbox"][1] for item in buffer),
                max(item["bbox"][2] for item in buffer),
                max(item["bbox"][3] for item in buffer),
            ]
            add_chunk("text", buffer_section, page_number, bbox, text)
            buffer = []
            buffer_chars = 0

        for line in page_lines:
            if line.get("skip") or line.get("heading"):
                continue
            text = line["text"]
            section = line.get("section", "Article")
            # Skip table cell text (the table chunk carries it in structured form).
            if any(_bbox_center_inside(line["bbox"], region) for region in table_regions.get(page_number, [])):
                continue
            # Skip running title repeated in header.
            if title and _clean_line(text) == _clean_line(title) and page_number > 1 and line["bbox"][1] < 80:
                continue
            if FIGURE_RE.match(text) or TABLE_CAPTION_RE.match(text):
                flush()
                add_chunk(
                    "figure" if FIGURE_RE.match(text) else "caption",
                    section,
                    page_number,
                    line["bbox"],
                    text,
                )
                continue
            if _line_is_formula(text):
                flush()
                number_match = EQUATION_NUMBER_RE.search(text)
                number = int(number_match.group(1)) if number_match else None
                add_chunk(
                    "formula",
                    section,
                    page_number,
                    line["bbox"],
                    "",
                    latex=text,
                    equation_number=number,
                )
                continue
            if section != buffer_section and buffer:
                flush()
            buffer_section = section
            if len(text) > 1400:
                # Very long single paragraph: emit in slices keeping the same bbox.
                flush()
                for start in range(0, len(text), 1400):
                    piece = text[start : start + 1400]
                    add_chunk("text", section, page_number, line["bbox"], piece)
                continue
            buffer.append(line)
            buffer_chars += len(text) + 1
            if buffer_chars >= 1500:
                flush()
        flush()

    # Stable ordering: page, block/line order. Our generated order is tables first; sort by page,
    # putting text/formulas before tables at the same page based on bbox y.
    chunks.sort(key=lambda c: (c["page"], c["bbox"][1] if c["bbox"] else 0, 0 if c["kind"] == "text" else 1))
    for idx, chunk in enumerate(chunks):
        chunk["chunk_index"] = idx

    abstract_parts = [
        c["text"] for c in chunks if c["kind"] == "text" and "abstract" in c["section"].lower()
    ]
    abstract = "\n".join(abstract_parts).strip()
    if not abstract:
        match = re.search(r"(?is)\babstract\b[.:]?\s*(.{80,3000}?)(?:\n\s*(?:1\s+)?introduction\b|\n\s*keywords?\b)", full_text)
        abstract = _clean_line(match.group(1))[:2500] if match else ""

    section_titles: list[str] = []
    for h in headings:
        if h["title"] not in section_titles:
            section_titles.append(h["title"])

    result = {
        "title": title or filename.replace(".pdf", ""),
        "authors": authors,
        "year": year,
        "page_count": doc.page_count,
        "abstract": abstract,
        "code_url": code_url,
        "sections": section_titles,
        "chunks": chunks,
        "headings": headings,
        "stats": {
            "text_chunks": sum(1 for c in chunks if c["kind"] == "text"),
            "formulas": sum(1 for c in chunks if c["kind"] == "formula"),
            "tables": sum(1 for c in chunks if c["kind"] == "table"),
            "figures": sum(1 for c in chunks if c["kind"] == "figure"),
            "sections": len(section_titles),
            "degraded": not bool(headings),
        },
        "meta": {
            "parser": "pymupdf",
            "producer": str(meta.get("producer") or ""),
            "subject": str(meta.get("subject") or ""),
            "url": url,
            "filename": filename,
        },
    }
    doc.close()
    return result


def parse_pdf_file(path: str, *, url: str = "") -> dict[str, Any]:
    with open(path, "rb") as fh:
        return parse_pdf_bytes(fh.read(), url=url, filename=path.rsplit("/", 1)[-1])
