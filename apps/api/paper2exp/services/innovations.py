from __future__ import annotations

import logging
import re
from typing import Any

from .llm import LLMClient
from .rag import tokenize

logger = logging.getLogger("paper2exp.innovations")


STOP_ACRONYMS = {
    "CNN",
    "GPU",
    "CPU",
    "RGB",
    "PDF",
    "API",
    "PSNR",
    "SSIM",
    "LPIPS",
    "SOTA",
    "GAN",
    "VAE",
    "MLP",
    "VIT",
    "LLM",
    "MCP",
    "RAG",
    "SGD",
    "ADAM",
    "CUDA",
    "JSON",
    "HTTP",
    "URL",
}

CONTRIBUTION_MARKER = re.compile(r"\bcontributions?\b", re.I)
CONTRIBUTION_CUE = re.compile(
    r"(we (?:propose|introduce|present|design|develop|build|construct)|"
    r"our (?:key|main|primary|novel) contribution|this paper (?:proposes|introduces))",
    re.I,
)
PRIVATE_DATA_RE = re.compile(
    r"(private dataset|not publicly available|proprietary dataset|cannot be released|"
    r"unable to release|confidential data|internal data|私有数据|未公开)",
    re.I,
)


def _sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", text)
    return [p.strip() for p in parts if len(p.strip()) >= 20]


def _find_candidates(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return contribution candidates with chunk provenance, ordered by document position."""

    candidates: list[dict[str, Any]] = []
    # 1) Explicit contribution lists ("Our contributions are threefold:" followed by bullets).
    for chunk in chunks:
        if chunk["kind"] != "text":
            continue
        lines = chunk["text"].splitlines()
        for idx, line in enumerate(lines):
            clean = line.strip()
            if not clean:
                continue
            if not (
                CONTRIBUTION_MARKER.search(clean)
                and (
                    ":" in clean
                    or " are " in clean.lower()
                    or "threefold" in clean.lower()
                    or "following" in clean.lower()
                )
            ):
                continue
            # Reconstruct bullet items whose visual lines were wrapped by the PDF layout.
            inline = clean.split(":", 1)[1].strip() if ":" in clean else ""
            items: list[str] = []
            current: list[str] | None = None
            pending = [inline] + lines[idx + 1 :] if inline else lines[idx + 1 :]
            for raw_line in pending:
                stripped = raw_line.strip()
                if not stripped:
                    continue
                bullet = re.match(r"^[-•*]\s+(.*)$", stripped)
                if bullet:
                    if current:
                        items.append(" ".join(current))
                    current = [bullet.group(1).strip()]
                    continue
                if current is None:
                    break
                current_text = " ".join(current).rstrip()
                if current_text.endswith((".", "!", "?")) and stripped[:1].isupper():
                    break
                current.append(stripped)
            if current:
                items.append(" ".join(current))
            for item in items:
                item = re.sub(r"\s+", " ", item).strip()
                if len(item) > 25 and CONTRIBUTION_CUE.search(item):
                    candidates.append(
                        {
                            "claim": item,
                            "chunk_id": chunk["chunk_id"],
                            "page": chunk["page"],
                            "section": chunk["section"],
                            "bbox": chunk["bbox"],
                            "priority": 3,
                        }
                    )
    # 2) Cue sentences in abstract/introduction/method prose.
    for chunk in chunks:
        if chunk["kind"] != "text":
            continue
        section_low = (chunk.get("section") or "").lower()
        cue_weight = 2 if any(w in section_low for w in ("abstract", "introduction")) else 1
        for sentence in _sentences(chunk["text"]):
            if re.search(r"(contributions? (?:are|follow)|following contributions?|threefold:)", sentence, re.I):
                continue
            if CONTRIBUTION_CUE.search(sentence):
                candidates.append(
                    {
                        "claim": sentence,
                        "chunk_id": chunk["chunk_id"],
                        "page": chunk["page"],
                        "section": chunk["section"],
                        "bbox": chunk["bbox"],
                        "priority": cue_weight,
                    }
                )
    return candidates


def extract_hyperparameters(text: str) -> dict[str, Any]:
    hyper: dict[str, Any] = {}

    def put(key: str, value: Any) -> None:
        if value is not None and key not in hyper:
            hyper[key] = value

    patterns: list[tuple[str, str, Any]] = [
        ("learning_rate", r"(?:learning\s+rate|\blr\b)\s*(?:of|is|was|set\s+to|=|:|to)?\s*([0-9]+(?:\.[0-9]+)?(?:e[-+]?\d+)?)", None),
        ("batch_size", r"batch\s+size\s*(?:of|is|was|=|:|to)?\s*(\d+)", None),
        ("epochs", r"(?:train(?:ed|ing)?\s+for\s+|epochs?\s*(?:of|is|=|:)?\s*)(\d+)\s*epochs?", None),
        ("rho", r"(?:ρ|\brho\b)\s*(?:of|is|was|=|:|to)?\s*([0-9]+(?:\.[0-9]+)?)", None),
        ("lambda", r"(?:λ|\blambda\b)\s*(?:of|is|was|=|:|to)?\s*([0-9]+(?:\.[0-9]+)?)", None),
        ("window_size", r"(?:structure\s+)?window(?:\s+size)?\s*(?:of|is|=|:)?\s*(\d+)\s*[×xX]\s*(\d+)", None),
        ("temperature", r"temperature\s*(?:of|is|=|:|to)?\s*([0-9]+(?:\.[0-9]+)?)", None),
        ("optimizer", r"(?:optimizer\s*(?:is|:)?\s*|using\s+)(AdamW?|SGD|RMSprop)", None),
        ("gpu", r"((?:single\s+)?(?:NVIDIA\s+)?(?:RTX|A100|H100|V100|L40|4090|3090|A6000)[A-Za-z0-9 ]*)", None),
        ("seeds", r"seeds?\s*(?:of|are|=|:)?\s*(\d+(?:\s*(?:,|and)\s*\d+)*)", None),
    ]
    for key, pattern, _ in patterns:
        match = re.search(pattern, text, re.I)
        if not match:
            continue
        if key == "window_size":
            put(key, f"{match.group(1)}×{match.group(2)}")
        elif key == "seeds":
            values = [int(x) for x in re.findall(r"\d+", match.group(1))]
            put(key, values)
        elif key == "gpu":
            put(key, re.sub(r"\s+", " ", match.group(1)).strip())
        elif key == "optimizer":
            put(key, match.group(1))
        elif key == "learning_rate":
            raw = match.group(1)
            put(key, float(raw) if ("e" in raw.lower() or "." in raw) else int(raw))
        else:
            raw = match.group(1)
            put(key, float(raw) if "." in raw else int(raw))
    return hyper


def _acronyms(claim: str) -> list[str]:
    inside = re.findall(r"\(([A-Z][A-Za-z0-9\-]{1,})\)", claim)
    caps = re.findall(r"\b([A-Z]{3,}[A-Z0-9\-]*)\b", claim)
    camel = re.findall(r"\b([A-Z][a-z]+[A-Z][A-Za-z0-9]+)\b", claim)
    out: list[str] = []
    for item in inside + caps + camel:
        if item.upper() in STOP_ACRONYMS or item in STOP_ACRONYMS:
            continue
        if item not in out:
            out.append(item)
    return out


def _module_hint(claim: str, title: str) -> str:
    acr = _acronyms(claim)
    if acr:
        return acr[0][:80]
    idents = re.findall(r"\b([A-Z][a-zA-Z0-9]+)\b", claim)
    for ident in idents:
        if ident.lower() not in {"we", "the", "this", "our"}:
            return ident[:80]
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]+", title) if w.lower() not in {"a", "an", "the", "for", "of", "and"}]
    return "_".join(words[:3]) or "innovation"


def _title_for_claim(claim: str, hint: str) -> str:
    clean = re.sub(r"^(?:we|our\s+work|this\s+paper)\s+", "", claim.strip(), flags=re.I)
    clean = re.sub(
        r"^(?:propose|introduce|present|design|develop|build|construct|make|show|demonstrate)\s+(?:a|an|the)?\s*",
        "",
        clean,
        flags=re.I,
    )
    clean = clean.split(";", 1)[0].strip(" .,")
    # Use the descriptive full name when the acronym is present in parentheses.
    paren = re.search(r"([A-Z][A-Za-z0-9\- ]{4,}?)\s*\(([A-Z][A-Za-z0-9\-]{1,})\)", clean)
    if paren and paren.group(2).upper() not in STOP_ACRONYMS:
        name = re.sub(r"\b(a|an|the)\b\s*$", "", paren.group(1)).strip(" ,")
        return f"{paren.group(2)}: {name}"[:300]
    portion = re.split(r",|\bfor\b|\bthat\b|\bwhich\b|\bwith\b", clean, maxsplit=1, flags=re.I)[0].strip(" .,")
    if not portion or len(portion) < 3:
        return hint
    return portion[:140]


def _dedupe_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(
        enumerate(candidates),
        key=lambda item: (-item[1].get("priority", 0), item[0]),
    )
    chosen: list[dict[str, Any]] = []
    seen_primary: set[str] = set()
    seen_tokens: list[set[str]] = []
    for _, candidate in ordered:
        claim = candidate["claim"]
        acr = _acronyms(claim)
        if acr:
            primary = acr[0].upper()
            duplicate = primary in seen_primary
        else:
            fingerprint = set(tokenize(claim)[:10])
            duplicate = any(
                len(fingerprint & seen) >= max(5, len(fingerprint) - 1)
                for seen in seen_tokens
                if len(seen) >= 5
            )
        if duplicate:
            continue
        if acr:
            seen_primary.add(acr[0].upper())
        else:
            seen_tokens.append(set(tokenize(claim)[:10]))
        chosen.append(candidate)
        if len(chosen) >= 5:
            break
    # Restore reading order for the final cards.
    chosen.sort(key=lambda c: (c["page"], (c.get("bbox") or [0, 0])[1]))
    return chosen


def _pick_equation(
    claim: str,
    hint: str,
    title: str,
    formulas: list[dict[str, Any]],
    chunks: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    if not formulas:
        return None
    # Prefer explicit cross-references in the method section whose title matches the card title.
    # This disambiguates acronyms such as AGP whose introduction sentence mentions SPDRL.
    if chunks:
        title_terms = set(tokenize(title)) - {
            "a", "an", "the", "for", "of", "and", "with", "via", "using", "module", "framework",
        }
        title_terms.discard(hint.lower())
        for chunk in chunks:
            if chunk.get("kind") != "text":
                continue
            section_terms = set(tokenize(chunk.get("section") or ""))
            if len(title_terms & section_terms) < max(2, int(0.5 * len(title_terms))):
                continue
            for match in re.finditer(r"(?:Equation|Eq\.?)\s*\((\d{1,2})\)", chunk.get("text") or "", re.I):
                number = int(match.group(1))
                for formula in formulas:
                    if (formula.get("meta") or {}).get("equation_number") == number:
                        return formula
    claim_terms = set(tokenize(claim))
    hint_terms = set(tokenize(f"{hint} {title}"))
    best: tuple[float, dict[str, Any]] | None = None
    for formula in formulas:
        terms = set(tokenize(formula.get("latex") or formula.get("text") or ""))
        score = 2.0 * len(terms & hint_terms) + 0.25 * len(terms & claim_terms)
        if formula.get("meta", {}).get("equation_number") is not None:
            score += 0.01
        if best is None or score > best[0]:
            best = (score, formula)
    return best[1] if best and best[0] > 0 else formulas[0]


def heuristic_extract(parsed: dict[str, Any], *, scenario: str = "repository") -> dict[str, Any]:
    chunks = parsed["chunks"]
    text_chunks = [
        {
            "chunk_id": f"c{idx}",
            "kind": c["kind"],
            "section": c["section"],
            "page": c["page"],
            "bbox": c["bbox"],
            "text": c["text"],
            "latex": c.get("latex", ""),
            "meta": c.get("meta", {}),
        }
        for idx, c in enumerate(chunks)
    ]
    # Offer chunk indices to the LLM evidence mapper under the same key used by cards.
    candidates = _find_candidates(text_chunks)
    if not candidates:
        # Last resort: use the first substantive abstract sentence.
        for chunk in text_chunks:
            if "abstract" in (chunk["section"] or "").lower() or chunk["page"] == 1:
                for sentence in _sentences(chunk["text"])[:2]:
                    candidates.append({**chunk, "claim": sentence, "priority": 0})
                    break
            if candidates:
                break
    if not candidates:
        candidates.append(
            {
                "claim": parsed.get("abstract") or parsed.get("title") or "论文方法复现",
                "chunk_id": "c0",
                "page": 1,
                "section": "Article",
                "bbox": [],
                "priority": 0,
            }
        )
    chosen = _dedupe_candidates(candidates)
    formulas = [c for c in text_chunks if c["kind"] == "formula"]
    full_text = "\n".join(c["text"] for c in text_chunks)
    hyper = extract_hyperparameters(full_text)
    level, rationale = grade_reproducibility(parsed, full_text, scenario=scenario)
    cards: list[dict[str, Any]] = []
    for candidate in chosen:
        claim = candidate["claim"]
        hint = _module_hint(claim, candidate["section"])
        title = _title_for_claim(claim, hint)
        equation = _pick_equation(claim, hint, title, formulas, text_chunks)
        priority = candidate.get("priority", 1)
        confidence = min(0.98, 0.60 + 0.09 * priority + (0.05 if equation else 0.0) + (0.03 if hyper else 0.0))
        card = {
            "title": title,
            "claim": claim,
            "equation": (equation.get("latex") or equation.get("text") or "") if equation else "",
            "module_hint": hint,
            "hyper": dict(hyper),
            "level": level,
            "confidence": round(confidence, 2),
            "evidence": {
                "page": candidate["page"],
                "section": candidate["section"],
                "bbox": candidate["bbox"],
                "quote": claim[:600],
                "chunk_id": candidate["chunk_id"],
                "equation_chunk_id": equation["chunk_id"] if equation else None,
                "equation_page": equation["page"] if equation else None,
                "equation_number": (equation.get("meta") or {}).get("equation_number") if equation else None,
                "source": "heuristic",
                "grade_rationale": rationale,
            },
        }
        cards.append(card)
    return {
        "innovations": cards,
        "level": level,
        "rationale": rationale,
        "source": "heuristic",
        "tokens": 0,
        "model": "heuristic",
    }


def grade_reproducibility(
    parsed: dict[str, Any],
    text: str,
    *,
    scenario: str = "repository",
) -> tuple[str, str]:
    code_url = parsed.get("code_url") or ""
    if scenario == "demo":
        return "A", "演示场景内置了论文、参考仓库与可执行基准，满足 A 级流水线条件。"
    if PRIVATE_DATA_RE.search(text) and not code_url:
        return "C", "论文提到私有/未公开数据且未发现公开代码链接，系统仅产出方法卡片与复现方案。"
    if not code_url:
        return "B", "未在论文中稳定抽取到公开代码链接，系统按 B 级（结构与趋势复现）处理。"
    if PRIVATE_DATA_RE.search(text):
        return "B", "存在公开代码，但数据可用性存疑，按 B 级做小规模/替代数据验证。"
    return "A", "发现公开代码链接，暂按 A 级处理；S3 将验证仓库与许可证。"


def llm_extract(parsed: dict[str, Any], *, scenario: str = "repository") -> dict[str, Any] | None:
    client = LLMClient()
    if not client.configured:
        return None
    chunks = parsed["chunks"]
    excerpts: list[str] = []
    references: dict[str, dict[str, Any]] = {}
    for idx, chunk in enumerate(chunks):
        section = chunk.get("section", "")
        if chunk["kind"] not in {"text", "formula"}:
            continue
        if len(excerpts) >= 16:
            break
        if chunk["kind"] == "text" and not any(
            w in section.lower() for w in ("abstract", "introduction", "method", "approach", "conclusion", "experiment")
        ) and chunk["page"] > 2:
            continue
        cid = f"c{idx}"
        references[cid] = chunk
        snippets = chunk["latex"] if chunk["kind"] == "formula" else chunk["text"][:1800]
        excerpts.append(f"[{cid}] page={chunk['page']} section={section} kind={chunk['kind']}\n{snippets}")
    user = (
        "Paper title: "
        + (parsed.get("title") or "")
        + "\nExtract the paper's novel technical contributions as at most 4 innovation cards. "
        "Each card must contain title, claim, equation, module_hint, hyper (mapping), "
        "evidence {chunk_id, page, quote, section}, confidence (0..1). "
        "Only use provided chunks; do not invent numbers. Return strict JSON "
        '{"innovations":[...]}.\n\nChunks:\n' + "\n\n".join(excerpts)
    )
    system = "You are a meticulous research-paper analyst. You output valid JSON only."
    try:
        data, result = client.chat_json(system, user, max_tokens=2200)
    except Exception as exc:  # graceful fallback is the contract
        logger.warning("LLM innovation extraction failed, falling back to heuristics: %s", exc)
        return None
    raw_cards = data.get("innovations") if isinstance(data, dict) else data
    if not isinstance(raw_cards, list) or not raw_cards:
        return None
    full_text = "\n".join(c["text"] for c in chunks if c["kind"] == "text")
    hyper = extract_hyperparameters(full_text)
    level, rationale = grade_reproducibility(parsed, full_text, scenario=scenario)
    cards: list[dict[str, Any]] = []
    for item in raw_cards[:4]:
        if not isinstance(item, dict):
            continue
        claim = str(item.get("claim") or "").strip()
        if not claim:
            continue
        evidence_in = item.get("evidence") if isinstance(item.get("evidence"), dict) else {}
        cid = str(evidence_in.get("chunk_id") or "")
        ref = references.get(cid)
        if ref is None and references:
            cid = next(iter(references))
            ref = references[cid]
        hint = str(item.get("module_hint") or _module_hint(claim, claim[:60])).strip()[:80]
        merged_hyper = dict(hyper)
        if isinstance(item.get("hyper"), dict):
            for k, v in item["hyper"].items():
                if v not in (None, ""):
                    merged_hyper[str(k)] = v
        cards.append(
            {
                "title": str(item.get("title") or _title_for_claim(claim, hint))[:300],
                "claim": claim[:1500],
                "equation": str(item.get("equation") or "")[:2000],
                "module_hint": hint,
                "hyper": merged_hyper,
                "level": level,
                "confidence": float(item.get("confidence") or 0.8),
                "evidence": {
                    "page": ref["page"] if ref else evidence_in.get("page"),
                    "section": ref["section"] if ref else evidence_in.get("section", ""),
                    "bbox": ref["bbox"] if ref else [],
                    "quote": str(evidence_in.get("quote") or claim[:600]),
                    "chunk_id": cid,
                    "source": "llm",
                    "grade_rationale": rationale,
                },
            }
        )
    if not cards:
        return None
    return {
        "innovations": cards,
        "level": level,
        "rationale": rationale,
        "source": "llm",
        "tokens": result.total_tokens,
        "prompt_tokens": result.prompt_tokens,
        "completion_tokens": result.completion_tokens,
        "model": result and getattr(client, "model", "llm"),
    }


def extract_innovations(parsed: dict[str, Any], *, scenario: str = "repository") -> dict[str, Any]:
    if scenario != "demo":
        llm_result = llm_extract(parsed, scenario=scenario)
        if llm_result:
            return llm_result
    return heuristic_extract(parsed, scenario=scenario)
