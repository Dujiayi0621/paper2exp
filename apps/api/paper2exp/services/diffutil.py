from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any


HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")
FILE_RE = re.compile(r"^diff --git a/(.*?) b/(.*)$")
CONTENT_LIMIT = 600_000


def _git_show(workspace: Path, path: str) -> str:
    try:
        result = subprocess.run(
            ["git", "show", f"HEAD:{path}"],
            cwd=str(workspace),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        if result.returncode == 0:
            return result.stdout
    except Exception:
        pass
    return ""


def _read_workspace(workspace: Path, path: str) -> str:
    try:
        target = (workspace / path).resolve()
        if str(target).lower().startswith(str(workspace.resolve()).lower()) and target.is_file():
            data = target.read_bytes()
            if len(data) > CONTENT_LIMIT:
                return data[:CONTENT_LIMIT].decode("utf-8", errors="replace")
            return data.decode("utf-8", errors="replace")
    except Exception:
        pass
    return ""


def parse_unified_diff(diff_text: str, workspace: Path | None = None) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    hunk: dict[str, Any] | None = None
    old_ln = 0
    new_ln = 0
    lines = diff_text.splitlines()
    i = 0

    def new_hunk(header: str, old_start: int, new_start: int) -> dict[str, Any]:
        return {
            "id": f"f{len(files)}h{len(current['hunks']) if current else 0}",
            "index": len(current["hunks"]) if current else 0,
            "header": header.strip(),
            "old_start": old_start,
            "new_start": new_start,
            "lines": [],
        }

    while i < len(lines):
        line = lines[i]
        if line.startswith("diff --git "):
            match = FILE_RE.match(line)
            if not match:
                i += 1
                continue
            current = {
                "path": match.group(2),
                "old_path": match.group(1),
                "new_path": match.group(2),
                "status": "modified",
                "added": 0,
                "deleted": 0,
                "hunks": [],
                "is_binary": False,
                "deleted_file": False,
                "new_file": False,
                "renamed": False,
            }
            files.append(current)
            hunk = None
            i += 1
            continue
        if current is None:
            i += 1
            continue
        if line.startswith("new file mode"):
            current["status"] = "added"
            current["new_file"] = True
            current["old_path"] = None
        elif line.startswith("deleted file mode"):
            current["status"] = "deleted"
            current["deleted_file"] = True
            current["new_path"] = None
        elif line.startswith("rename from "):
            current["renamed"] = True
            current["old_path"] = line[len("rename from ") :].strip()
            current["status"] = "renamed"
        elif line.startswith("rename to "):
            current["renamed"] = True
            current["new_path"] = line[len("rename to ") :].strip()
            current["path"] = current["new_path"] or current["path"]
            current["status"] = "renamed"
        elif line.startswith("Binary files ") or line.startswith("GIT binary patch"):
            current["is_binary"] = True
        elif line.startswith("--- "):
            raw = line[4:].strip()
            raw = raw.split("\t", 1)[0]
            if raw == "/dev/null":
                current["old_path"] = None
                current["status"] = "added"
                current["new_file"] = True
            else:
                current["old_path"] = raw[2:] if raw.startswith("a/") else raw
        elif line.startswith("+++ "):
            raw = line[4:].strip()
            raw = raw.split("\t", 1)[0]
            if raw == "/dev/null":
                current["new_path"] = None
                current["status"] = "deleted"
                current["deleted_file"] = True
            else:
                current["new_path"] = raw[2:] if raw.startswith("b/") else raw
                current["path"] = current["new_path"]
        elif line.startswith("@@"):
            match = HUNK_RE.match(line)
            if match and current is not None:
                old_start = int(match.group(1))
                new_start = int(match.group(3))
                hunk = new_hunk(line, old_start, new_start)
                hunk["section"] = match.group(5).strip()
                current["hunks"].append(hunk)
                old_ln = old_start
                new_ln = new_start
        elif hunk is not None:
            if line.startswith("\\ No newline"):
                i += 1
                continue
            if line.startswith("+"):
                hunk["lines"].append({"kind": "add", "content": line[1:], "old_lineno": None, "new_lineno": new_ln})
                current["added"] += 1
                new_ln += 1
            elif line.startswith("-"):
                hunk["lines"].append({"kind": "del", "content": line[1:], "old_lineno": old_ln, "new_lineno": None})
                current["deleted"] += 1
                old_ln += 1
            elif line.startswith(" "):
                hunk["lines"].append({"kind": "context", "content": line[1:], "old_lineno": old_ln, "new_lineno": new_ln})
                old_ln += 1
                new_ln += 1
        i += 1
    result: list[dict[str, Any]] = []
    for fidx, item in enumerate(files):
        old_path = item.get("old_path")
        new_path = item.get("new_path")
        path = new_path or old_path or item["path"]
        old_content = ""
        new_content = ""
        if workspace is not None and workspace.is_dir():
            if old_path and not item["new_file"]:
                old_content = _git_show(workspace, old_path)
            if new_path and not item["deleted_file"]:
                new_content = _read_workspace(workspace, new_path)
        if len(old_content) > CONTENT_LIMIT:
            old_content = old_content[:CONTENT_LIMIT]
        if len(new_content) > CONTENT_LIMIT:
            new_content = new_content[:CONTENT_LIMIT]
        result.append(
            {
                "path": path,
                "old_path": old_path,
                "new_path": new_path or path,
                "status": item["status"],
                "added": item["added"],
                "deleted": item["deleted"],
                "old_content": old_content,
                "new_content": new_content,
                "hunks": [
                    {
                        "id": f"f{fidx}h{hidx}",
                        "index": hidx,
                        "header": h["header"],
                        "old_start": h["old_start"],
                        "new_start": h["new_start"],
                        "lines": h["lines"],
                    }
                    for hidx, h in enumerate(item["hunks"])
                ],
                "is_binary": item["is_binary"],
            }
        )
    return result
