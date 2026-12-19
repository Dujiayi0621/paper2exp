from __future__ import annotations

from pathlib import Path

import pytest

from paper2exp.config import settings
from paper2exp.errors import StageError
from paper2exp.services import coding_agent, diffutil, innovations, paper_parser, repos
from paper2exp.services.rag import hybrid_search
from paper2exp.services.stats import paired_bootstrap
from paper2exp.services.artifacts import artifact_text


FIXTURES = settings.fixture_path


def test_demo_pdf_parser_and_three_cards():
    parsed = paper_parser.parse_pdf_bytes((FIXTURES / "demo_paper.pdf").read_bytes(), filename="demo_paper.pdf")
    assert parsed["page_count"] >= 3
    assert "SPDRL" in parsed["title"]
    assert parsed["authors"] == ["Jiaqi Lin", "Ming Zhou"]
    assert parsed["stats"]["formulas"] == 3
    assert parsed["stats"]["tables"] == 1
    assert parsed["code_url"].startswith("https://github.com/")
    result = innovations.extract_innovations(parsed, scenario="demo")
    assert result["level"] == "A"
    cards = result["innovations"]
    assert len(cards) == 3
    hints = [c["module_hint"] for c in cards]
    assert hints == ["SPDRL", "RCCA", "AGP"]
    equations = {c["module_hint"]: c["equation"] for c in cards}
    assert "L_spdrl" in equations["SPDRL"]
    assert "L_rcca" in equations["RCCA"]
    assert "y_anchor" in equations["AGP"]
    for card in cards:
        assert card["evidence"]["page"] >= 1
        assert card["hyper"].get("learning_rate") == pytest.approx(0.0001)
        assert card["hyper"].get("seeds") == [0, 1, 2]


def test_reproducibility_grading():
    parsed = {"code_url": "", "title": "x"}
    level, rationale = innovations.grade_reproducibility(parsed, "We use a private dataset that is not publicly available.", scenario="repository")
    assert level == "C" and "私有" in rationale
    parsed = {"code_url": "https://github.com/x/y", "title": "x"}
    level, _ = innovations.grade_reproducibility(parsed, "public data", scenario="repository")
    assert level == "A"
    level, _ = innovations.grade_reproducibility({"code_url": "", "title": "x"}, "no url in text", scenario="repository")
    assert level == "B"


def test_patch_red_lines():
    coding_agent.validate_change_scope(
        ["models/innovation.py", "models/__init__.py", "tests/test_innovation.py"],
        ["models"],
    )
    with pytest.raises(StageError) as exc:
        coding_agent.validate_change_scope(["tests/test_baseline.py"], ["models"])
    assert exc.value.category == "security"
    with pytest.raises(StageError):
        coding_agent.validate_change_scope(["requirements.lock"], ["models"])
    with pytest.raises(StageError):
        coding_agent.validate_change_scope(["other/file.py"], ["models"])
    with pytest.raises(StageError):
        coding_agent.validate_change_scope([".github/workflows/ci.yml"], ["models"])


def test_unified_diff_parser(tmp_path):
    diff = """diff --git a/models/a.py b/models/a.py
index 1111111..2222222 100644
--- a/models/a.py
+++ b/models/a.py
@@ -1,3 +1,4 @@
 def f(x):
-    return x
+    y = x + 1
+    return y
 # tail
"""
    files = diffutil.parse_unified_diff(diff)
    assert len(files) == 1
    file = files[0]
    assert file["path"] == "models/a.py"
    assert file["added"] == 2 and file["deleted"] == 1
    assert file["hunks"][0]["lines"][0] == {"kind": "context", "content": "def f(x):", "old_lineno": 1, "new_lineno": 1}
    assert file["hunks"][0]["lines"][1]["kind"] == "del"


def test_paired_bootstrap_effect():
    base = {0: 20.0, 1: 20.2, 2: 20.1}
    candidate = {0: 14.0, 1: 14.3, 2: 14.1}
    result = paired_bootstrap(base, candidate, iterations=1000)
    assert result is not None
    assert result["abs_diff"] < -5
    assert result["significant"] is True
    assert result["ci_low"] <= result["abs_diff"] <= result["ci_high"]
    assert result["n"] == 3


def test_change_scope_for_zip_paths_is_strict():
    for bad in ["../escape.py", "models/../../etc/passwd", "pyproject.toml", "vendor/a.py", "package-lock.json"]:
        with pytest.raises(StageError):
            coding_agent.validate_change_scope([bad], ["models"])
