from __future__ import annotations

import ast
import hashlib
import ipaddress
import json
import re
import shutil
import socket
import subprocess
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from ..config import settings
from ..errors import AppError, StageError
from ..models import Alignment, CodeSymbol, Innovation, Project, Repo, Run
from ..storage import storage
from .rag import symbol_search


LANGUAGE_BY_EXT = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".go": "go",
    ".java": "java",
    ".rs": "rust",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".c": "c",
    ".h": "c",
    ".sh": "shell",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".json": "json",
    ".md": "markdown",
}
IGNORE_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    ".next",
    ".pytest_cache",
    ".mypy_cache",
    ".idea",
    ".vscode",
}
MAX_INDEX_FILES = 2500
MAX_FILE_BYTES = 1_500_000
MAX_ZIP_BYTES = 300 * 1024 * 1024
MAX_ZIP_FILES = 6000


def _run(cmd: list[str], cwd: str | Path | None = None, timeout: int = 180) -> subprocess.CompletedProcess[str]:
    env = dict(**__import__("os").environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_ASKPASS"] = "echo"
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )


def validate_repo_url(url: str) -> None:
    url = (url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        raise StageError(
            "仅支持 http(s) Git 仓库地址",
            "security",
            retryable=False,
            hint="请填写 https://github.com/... 形式的公开仓库地址",
        )
    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
        raise StageError("不允许访问本机或内网仓库地址", "security", retryable=False)
    try:
        literal = ipaddress.ip_address(host)
        if literal.is_private or literal.is_loopback or literal.is_link_local or literal.is_reserved:
            raise StageError("不允许访问内网/保留地址", "security", retryable=False)
    except ValueError:
        pass
    try:
        info = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
        for _, _, _, _, sockaddr in info:
            ip = ipaddress.ip_address(sockaddr[0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                raise StageError("仓库域名解析到内网地址，已拒绝访问", "security", retryable=False)
    except socket.gaierror:
        pass  # let git produce the concrete network error
    if parsed.username and parsed.password:
        raise StageError("仓库 URL 不允许内嵌口令", "security", retryable=False)


def safe_extract_zip(zip_path: Path, dest: Path) -> tuple[Path, int]:
    if not zip_path.exists():
        raise StageError("仓库压缩包不存在", "data", retryable=False)
    dest.mkdir(parents=True, exist_ok=True)
    total = 0
    count = 0
    top_entries: set[str] = set()
    try:
        with zipfile.ZipFile(zip_path) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                count += 1
                if count > MAX_ZIP_FILES:
                    raise StageError("压缩包文件数量超过限制", "security", retryable=False)
                total += info.file_size
                if total > MAX_ZIP_BYTES:
                    raise StageError("解压后的仓库超过 300 MB 限制", "too_large", retryable=False)
                name = info.filename.replace("\\", "/")
                parts = [p for p in name.split("/") if p not in {"", "."}]
                if not parts:
                    continue
                top_entries.add(parts[0])
                target = (dest / Path(*parts)).resolve()
                if not str(target).lower().startswith(str(dest.resolve()).lower()):
                    raise StageError("压缩包包含路径穿越条目，已拒绝解压", "security", retryable=False)
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise StageError("压缩包包含符号链接条目，已拒绝解压", "security", retryable=False)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, open(target, "wb") as out:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
    except zipfile.BadZipFile as exc:
        raise StageError("上传的仓库不是合法 zip 文件", "data", retryable=False) from exc
    root = dest
    if len(top_entries) == 1:
        candidate = dest / next(iter(top_entries))
        if candidate.is_dir() and not any(p.is_file() for p in dest.iterdir()):
            root = candidate
    return root, count


def _copy_demo_repo(dest: Path) -> Path:
    fixture = settings.fixture_path / "demo_target_repo"
    if not fixture.is_dir():
        raise StageError(
            "缺少内置演示仓库 fixtures/demo_target_repo，请运行 scripts/generate_demo_fixtures.py",
            "data",
            retryable=False,
        )
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(fixture, dest)
    return dest


def detect_license(repo_dir: Path, fallback: str = "") -> str:
    for name in ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING"):
        path = repo_dir / name
        if not path.exists():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")[:4000].lower()
        except OSError:
            continue
        if "apache license" in text:
            return "Apache-2.0"
        if "gnu affero general public license" in text:
            return "AGPL-3.0"
        if "gnu general public license" in text:
            return "GPL-3.0"
        if "mit license" in text or "permission is hereby granted, free of charge" in text:
            return "MIT"
        if "bsd" in text:
            return "BSD"
    return fallback or "Unknown"


def _ensure_git(repo_dir: Path) -> tuple[str, str]:
    if not (repo_dir / ".git").exists():
        _run(["git", "init", "-q"], cwd=repo_dir)
    head = _run(["git", "rev-parse", "HEAD"], cwd=repo_dir)
    if head.returncode != 0:
        _run(["git", "add", "-A"], cwd=repo_dir)
        _run(
            [
                "git",
                "-c",
                "user.name=Paper2Exp",
                "-c",
                "user.email=runner@paper2exp.local",
                "-c",
                "commit.gpgsign=false",
                "commit",
                "-q",
                "-m",
                "Paper2Exp baseline snapshot",
            ],
            cwd=repo_dir,
        )
    commit = _run(["git", "rev-parse", "HEAD"], cwd=repo_dir).stdout.strip()
    branch = _run(["git", "branch", "--show-current"], cwd=repo_dir).stdout.strip() or "main"
    return commit, branch


def clone_github(url: str, dest: Path, *, timeout: int = 180) -> Path:
    validate_repo_url(url)
    if not settings.allow_network:
        raise StageError("当前部署禁止访问外网，无法克隆仓库", "security", retryable=False)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        shutil.rmtree(dest)
    try:
        result = _run(["git", "clone", "--depth", "1", "--no-tags", url, str(dest)], timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise StageError("git clone 超时", "transient", hint="检查网络或稍后重试") from exc
    except FileNotFoundError as exc:
        raise StageError("未找到 git 可执行文件", "environment", hint="安装 git 后重试") from exc
    if result.returncode != 0:
        message = (result.stderr or result.stdout).strip()[-500:]
        raise StageError(f"git clone 失败: {message}", "transient", hint="检查仓库地址、网络代理或访问权限")
    return dest


def target_workspace(run: Run, project: Project) -> Path:
    return settings.workspaces_path / project.id / run.id / "target"


def official_workspace(run: Run, project: Project) -> Path:
    return settings.workspaces_path / project.id / run.id / "official"


def prepare_target(
    db: Session,
    run: Run,
    project: Project,
    paper_id: str | None,
) -> tuple[Repo, Path]:
    dest = target_workspace(run, project)
    if dest.exists():
        shutil.rmtree(dest)
    url = project.target_repo_url.strip()
    source = "provided"
    if url.startswith("builtin://") or (project.scenario == "demo" and not url):
        repo_dir = _copy_demo_repo(dest)
        url = url or "builtin://demo-target-repo"
        source = "demo-fixture"
    elif project.target_repo_zip:
        zip_path = storage._path(project.target_repo_zip)
        extracted, _ = safe_extract_zip(zip_path, dest)
        if extracted != dest:
            # Move the single top-level directory up one level for predictable workspace paths.
            tmp = dest.parent / (dest.name + "-root")
            shutil.move(str(extracted), str(tmp))
            shutil.rmtree(dest, ignore_errors=True)
            shutil.move(str(tmp), str(dest))
        repo_dir = dest
        url = url or "upload://repository.zip"
        source = "upload"
    elif url:
        repo_dir = clone_github(url, dest)
        source = "git"
    else:
        raise StageError("未提供目标代码库（Git URL、zip 或演示）。", "data", retryable=False, hint="编辑项目并上传代码库")
    commit, branch = _ensure_git(repo_dir)
    languages = _scan_languages(repo_dir)
    license_name = detect_license(repo_dir)
    repo = (
        db.query(Repo)
        .filter(Repo.project_id == project.id, Repo.role == "target")
        .order_by(Repo.created_at.desc())
        .first()
    )
    if not repo:
        repo = Repo(project_id=project.id, role="target")
        db.add(repo)
    repo.paper_id = paper_id
    repo.url = url
    repo.name = repo_dir.name
    repo.description = f"{len(list(repo_dir.rglob('*')))} files; target codebase"
    repo.commit_sha = commit
    repo.branch = branch
    repo.local_path = str(repo_dir)
    repo.match_score = 1.0 if project.scenario == "demo" else 0.8
    repo.license = license_name
    repo.verified = project.scenario == "demo"
    repo.source = source
    repo.languages = languages
    repo.indexed = False
    repo.meta = {"file_count": sum(1 for p in repo_dir.rglob("*") if p.is_file())}
    db.flush()
    return repo, repo_dir


def _scan_languages(repo_dir: Path) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for path in repo_dir.rglob("*"):
        if not path.is_file() or any(part in IGNORE_DIRS for part in path.parts):
            continue
        lang = LANGUAGE_BY_EXT.get(path.suffix.lower())
        if lang:
            counts[lang] += 1
    return dict(counts.most_common())


def discover_official(
    db: Session,
    run: Run,
    project: Project,
    paper: Any,
    target_repo: Repo,
) -> Repo | None:
    """Best-effort official repository discovery. Never blocks the pipeline on GitHub availability."""

    if project.scenario == "demo":
        repo = db.query(Repo).filter(Repo.project_id == project.id, Repo.role == "official").first()
        if not repo:
            repo = Repo(project_id=project.id, role="official")
            db.add(repo)
        repo.paper_id = paper.id
        repo.url = paper.code_url or "builtin://demo-paper-repo"
        repo.name = "demo-spdrl-reference"
        repo.description = "Demo paper reference implementation bundled with Paper2Exp"
        repo.commit_sha = target_repo.commit_sha
        repo.branch = target_repo.branch
        repo.local_path = target_repo.local_path
        repo.match_score = 1.0
        repo.license = target_repo.license or "MIT"
        repo.verified = True
        repo.source = "demo-fixture"
        repo.languages = target_repo.languages
        repo.indexed = True
        repo.meta = {"note": "Reuses the target workspace for the demo scenario."}
        db.flush()
        return repo
    code_url = (paper.code_url or "").strip()
    if not code_url:
        return None
    if code_url.rstrip("/") == (project.target_repo_url or "").rstrip("/"):
        # The user already supplied the paper's code repository as the target.
        target_repo.role = "target"
        return target_repo
    dest = official_workspace(run, project)
    try:
        repo_dir = clone_github(code_url, dest)
    except StageError:
        return None
    commit, branch = _ensure_git(repo_dir)
    license_name = detect_license(repo_dir)
    repo = Repo(project_id=project.id, role="official")
    repo.paper_id = paper.id
    repo.url = code_url
    repo.name = repo_dir.name
    repo.description = "Official code linked from the paper"
    repo.commit_sha = commit
    repo.branch = branch
    repo.local_path = str(repo_dir)
    repo.match_score = 0.95
    repo.license = license_name
    repo.verified = True
    repo.source = "paper-code-url"
    repo.languages = _scan_languages(repo_dir)
    repo.meta = {"file_count": sum(1 for p in repo_dir.rglob("*") if p.is_file())}
    db.add(repo)
    db.flush()
    return repo


def _module_name_for(path: Path, repo_root: Path) -> str:
    rel = path.relative_to(repo_root).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _call_names(node: ast.AST) -> list[str]:
    calls: list[str] = []
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            func = child.func
            if isinstance(func, ast.Name):
                calls.append(func.id)
            elif isinstance(func, ast.Attribute):
                calls.append(func.attr)
    return sorted(set(calls))[:200]


def _import_names(node: ast.AST) -> list[str]:
    imports: list[str] = []
    for child in ast.walk(node):
        if isinstance(child, ast.Import):
            imports.extend(alias.name for alias in child.names)
        elif isinstance(child, ast.ImportFrom):
            module = child.module or ""
            imports.extend(module for _ in child.names)
    return sorted(set(imports))[:100]


def _signature_from_source(source: str, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> str:
    if isinstance(node, ast.ClassDef):
        bases = ", ".join(ast.unparse(base) for base in node.bases)
        return f"class {node.name}" + (f"({bases})" if bases else "")
    try:
        args = ast.unparse(node.args)
    except Exception:
        args = ""
    returns = ""
    if node.returns is not None:
        try:
            returns = " -> " + ast.unparse(node.returns)
        except Exception:
            returns = ""
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    return f"{prefix} {node.name}({args}){returns}"[:500]


def _infer_symbols_from_python(path: Path, repo_dir: Path) -> list[dict[str, Any]]:
    try:
        source = path.read_text(encoding="utf-8", errors="ignore")
        tree = ast.parse(source)
    except (OSError, SyntaxError, ValueError):
        return []
    module = _module_name_for(path, repo_dir)
    imports = _import_names(tree)
    symbols: list[dict[str, Any]] = []

    def add(node: ast.AST, name: str, kind: str, qualified: str, parent_calls: list[str] | None = None) -> None:
        if not hasattr(node, "lineno"):
            return
        sig = _signature_from_source(source, node)  # type: ignore[arg-type]
        doc = ast.get_docstring(node, clean=True) or ""  # type: ignore[arg-type]
        code_hash = hashlib.sha256(ast.get_source_segment(source, node).encode() if ast.get_source_segment(source, node) else b"").hexdigest()
        symbols.append(
            {
                "path": str(path.relative_to(repo_dir)).replace("\\", "/"),
                "kind": kind,
                "name": name,
                "qualified_name": qualified,
                "signature": sig,
                "start_line": int(getattr(node, "lineno", 0)),
                "end_line": int(getattr(node, "end_lineno", 0) or getattr(node, "lineno", 0)),
                "docstring": doc[:2000],
                "calls": _call_names(node) if not isinstance(node, ast.ClassDef) else (parent_calls or []),
                "imports": imports,
                "language": "python",
                "code_hash": code_hash,
            }
        )

    for top in tree.body:
        if isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)):
            add(top, top.name, "function", f"{module}.{top.name}")
        elif isinstance(top, ast.ClassDef):
            add(top, top.name, "class", f"{module}.{top.name}", _call_names(top))
            for child in top.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    add(child, child.name, "method", f"{module}.{top.name}.{child.name}")
    return symbols


def _infer_symbols_from_regex(path: Path, repo_dir: Path, language: str) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    rel = str(path.relative_to(repo_dir)).replace("\\", "/")
    lines = text.splitlines()
    symbols: list[dict[str, Any]] = []
    patterns: list[tuple[str, re.Pattern[str]]] = [
        ("function", re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)")),
        ("function", re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\(([^)]*)\)\s*=>")),
        ("function", re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\(([^)]*)\)")),
        ("class", re.compile(r"^\s*(?:export\s+)?(?:public\s+)?class\s+([A-Za-z_]\w*)")),
    ]
    for idx, line in enumerate(lines, start=1):
        for kind, pattern in patterns:
            match = pattern.match(line)
            if not match:
                continue
            name = match.group(1)
            symbols.append(
                {
                    "path": rel,
                    "kind": kind,
                    "name": name,
                    "qualified_name": f"{path.stem}.{name}",
                    "signature": line.strip()[:500],
                    "start_line": idx,
                    "end_line": idx,
                    "docstring": "",
                    "calls": [],
                    "imports": [],
                    "language": language,
                    "code_hash": hashlib.sha256(line.encode()).hexdigest(),
                }
            )
            break
    return symbols


def index_repo(db: Session, repo: Repo) -> dict[str, Any]:
    root = Path(repo.local_path)
    if not root.is_dir():
        raise StageError("仓库工作区不存在，请重新运行 S3", "data", retryable=False)
    db.query(CodeSymbol).filter(CodeSymbol.repo_id == repo.id).delete(synchronize_session=False)
    db.flush()
    symbols: list[dict[str, Any]] = []
    files_scanned = 0
    languages: Counter[str] = Counter()
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in IGNORE_DIRS for part in path.relative_to(root).parts):
            continue
        files_scanned += 1
        if files_scanned > MAX_INDEX_FILES:
            break
        lang = LANGUAGE_BY_EXT.get(path.suffix.lower())
        if not lang:
            continue
        languages[lang] += 1
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
        except OSError:
            continue
        if lang == "python":
            symbols.extend(_infer_symbols_from_python(path, root))
        elif lang in {"javascript", "typescript", "go", "java"}:
            symbols.extend(_infer_symbols_from_regex(path, root, lang))
    for item in symbols:
        db.add(CodeSymbol(repo_id=repo.id, **item))
    repo.indexed = True
    repo.languages = dict(languages.most_common())
    repo.meta = {**(repo.meta or {}), "indexed_files": files_scanned, "symbols": len(symbols)}
    db.flush()
    return {
        "files_scanned": files_scanned,
        "symbols": len(symbols),
        "languages": dict(languages.most_common()),
    }


def code_map_text(db: Session, repo: Repo, *, max_symbols: int = 300) -> str:
    symbols = (
        db.query(CodeSymbol)
        .filter(CodeSymbol.repo_id == repo.id)
        .order_by(CodeSymbol.path, CodeSymbol.start_line)
        .limit(max_symbols)
        .all()
    )
    lines = [f"repository: {repo.name} @ {repo.commit_sha[:12]}", ""]
    current_path = ""
    for symbol in symbols:
        if symbol.path != current_path:
            lines.append(f"FILE {symbol.path}")
            current_path = symbol.path
        lines.append(f"  {symbol.kind} {symbol.name} {symbol.signature}")
    if not symbols:
        lines.append("(no indexed symbols)")
    return "\n".join(lines)


def align_innovations(db: Session, project: Project, repo: Repo, innovations: list[Innovation]) -> list[Alignment]:
    alignments: list[Alignment] = []
    for innovation in innovations:
        existing = (
            db.query(Alignment)
            .filter(Alignment.innovation_id == innovation.id, Alignment.source == "auto")
            .all()
        )
        for row in existing:
            db.delete(row)
        query = f"{innovation.module_hint} {innovation.title} {innovation.claim[:500]}"
        results = symbol_search(db, repo.id, query, limit=3)
        for rank, result in enumerate(results[:2]):
            if result["score"] <= 0:
                continue
            alignment = Alignment(
                innovation_id=innovation.id,
                symbol_id=result["symbol_id"],
                repo_id=repo.id,
                confidence=round(min(0.95, 0.25 + result["score"] / 12.0 - rank * 0.1), 3),
                source="auto",
                hyper_map=innovation.hyper or {},
                note=f"module_hint={innovation.module_hint}; score={result['score']}",
            )
            db.add(alignment)
            alignments.append(alignment)
    db.flush()
    return alignments


def grep_repo(repo: Repo, pattern: str, *, max_results: int = 50) -> list[dict[str, Any]]:
    root = Path(repo.local_path)
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        raise AppError("E_INVALID_ARGS", f"非法正则表达式: {exc}", 400) from exc
    results: list[dict[str, Any]] = []
    for path in root.rglob("*"):
        if not path.is_file() or any(part in IGNORE_DIRS for part in path.parts):
            continue
        if path.suffix.lower() not in LANGUAGE_BY_EXT or path.suffix.lower() not in {".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".java", ".md", ".yaml", ".yml", ".json", ".sh"}:
            continue
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
            for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
                if regex.search(line):
                    results.append(
                        {
                            "path": str(path.relative_to(root)).replace("\\", "/"),
                            "line": lineno,
                            "text": line.strip()[:500],
                        }
                    )
                    if len(results) >= max_results:
                        return results
        except OSError:
            continue
    return results


def git_diff(repo_dir: Path) -> str:
    _run(["git", "add", "-N", "."], cwd=repo_dir)
    result = _run(["git", "diff", "--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/"], cwd=repo_dir)
    return result.stdout


def changed_files(repo_dir: Path) -> list[str]:
    result = _run(["git", "status", "--porcelain"], cwd=repo_dir)
    files: list[str] = []
    for line in result.stdout.splitlines():
        if len(line) < 4:
            continue
        path = line[3:].strip().strip('"')
        if " -> " in path:
            path = path.split(" -> ")[-1]
        files.append(path)
    return files
