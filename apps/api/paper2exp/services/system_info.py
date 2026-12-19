from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
from typing import Any


def _run_quiet(cmd: list[str], timeout: int = 8) -> str:
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return result.stdout.strip() if result.returncode == 0 else ""
    except Exception:
        return ""


def detect_gpus() -> list[dict[str, Any]]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    out = _run_quiet(
        [
            exe,
            "--query-gpu=name,memory.total,driver_version",
            "--format=csv,noheader,nounits",
        ]
    )
    gpus: list[dict[str, Any]] = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3:
            try:
                mem = int(float(parts[1]) / 1024)
            except ValueError:
                mem = 0
            gpus.append({"name": parts[0], "mem_gb": mem, "driver": parts[2]})
    return gpus


def detect_cuda() -> str:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return ""
    out = _run_quiet([exe, "--query-gpu=driver_version", "--format=csv,noheader"])
    # Driver version is not CUDA version, but it is the stable value available without torch.
    return out.splitlines()[0].strip() if out else ""


def detect_torch() -> str:
    try:
        import importlib.metadata as md

        return md.version("torch")
    except Exception:
        return ""


def local_fingerprint() -> dict[str, Any]:
    return {
        "os": platform.platform(),
        "hostname": platform.node(),
        "python": platform.python_version(),
        "python_executable": sys.executable,
        "torch": detect_torch(),
        "cuda": detect_cuda(),
        "cpu_count": __import__("os").cpu_count(),
        "gpu": detect_gpus(),
    }


def runner_capabilities() -> dict[str, Any]:
    gpus = detect_gpus()
    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "torch": detect_torch(),
        "cuda": detect_cuda(),
        "gpus": gpus,
        "docker": bool(shutil.which("docker")),
        "git": bool(shutil.which("git")),
        "cpu_count": __import__("os").cpu_count(),
    }
