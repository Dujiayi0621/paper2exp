from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


def detect_gpus() -> list[dict[str, Any]]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        result = subprocess.run(
            [exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=8,
        )
    except Exception:
        return []
    gpus: list[dict[str, Any]] = []
    if result.returncode == 0:
        for line in result.stdout.splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 3:
                try:
                    mem = int(float(parts[1]) / 1024)
                except ValueError:
                    mem = 0
                gpus.append({"name": parts[0], "mem_gb": mem, "driver": parts[2]})
    return gpus


def capabilities() -> dict[str, Any]:
    try:
        import torch  # type: ignore

        torch_version = getattr(torch, "__version__", "")
        cuda = getattr(torch.version, "cuda", "") if hasattr(torch, "version") else ""
    except Exception:
        torch_version = ""
        cuda = ""
    return {
        "os": platform.platform(),
        "hostname": platform.node(),
        "python": platform.python_version(),
        "python_executable": sys.executable,
        "torch": torch_version,
        "cuda": cuda,
        "gpus": detect_gpus(),
        "docker": bool(shutil.which("docker")),
        "git": bool(shutil.which("git")),
        "cpu_count": __import__("os").cpu_count(),
        "runner_version": "0.3.0",
    }


def smoke_test(payload: dict[str, Any]) -> dict[str, Any]:
    scenario = payload.get("scenario") or "demo"
    if scenario != "demo":
        raise RuntimeError("Local Runner smoke_test 当前仅支持 demo 场景")
    from paper2exp_demo.restoration import build_test_tensor, reference_restore

    x, anchor = build_test_tensor(seed=7)
    out = reference_restore(x, anchor)
    ok = tuple(out.shape) == tuple(x.shape) and str(out.dtype) == "float32"
    log = (
        "runner smoke: importing paper2exp_demo benchmark ok\n"
        f"runner smoke: input={list(x.shape)} output={list(out.shape)} dtype={out.dtype}\n"
        + ("SMOKE_OK" if ok else "SMOKE_FAILED")
    )
    return {"ok": bool(ok), "log": log, "mode": "runner-demo"}


def run_demo_experiment(payload: dict[str, Any], log) -> dict[str, Any]:
    from paper2exp_demo.benchmark import run_experiment

    variant = str(payload["variant"])
    dataset = str(payload["dataset"])
    seed = int(payload["seed"])
    log("info", f"runner: {variant}/{dataset}/seed={seed} 开始执行")
    result = run_experiment(variant, dataset, seed)
    metrics = result.get("metrics") or {}
    log("info", f"runner: 完成 {variant}/{dataset}/seed={seed} " + json.dumps(metrics, ensure_ascii=False))
    result["mode"] = "runner-demo"
    return result


def run_command_job(payload: dict[str, Any], log, *, allow_commands: bool) -> dict[str, Any]:
    if not allow_commands:
        raise RuntimeError("Runner 未开启 --allow-commands，拒绝执行任意命令任务")
    command = payload.get("command")
    if isinstance(command, str):
        argv = command
    elif isinstance(command, list) and all(isinstance(x, str) for x in command):
        argv = command
    else:
        raise RuntimeError("任务缺少 command（字符串或字符串列表）")
    cwd = payload.get("cwd")
    timeout = int(payload.get("timeout_seconds") or 3600)
    log("info", f"runner: 执行命令 {argv!r}")
    started = time.time()
    result = subprocess.run(
        argv,
        cwd=cwd,
        shell=isinstance(command, str),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    output = ((result.stdout or "") + ("\n" + result.stderr if result.stderr else ""))[-20000:]
    log("info" if result.returncode == 0 else "error", output[-4000:] or "(no output)")
    if result.returncode != 0:
        raise RuntimeError(f"command exited with {result.returncode}: {output[-800:]}")
    metrics: dict[str, Any] = {}
    series: list[dict[str, Any]] = []
    # The last stdout line may be a JSON object with metrics (and optionally series).
    for line in reversed((result.stdout or "").splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            metrics = parsed.get("metrics") if isinstance(parsed.get("metrics"), dict) else parsed
            series = parsed.get("series") if isinstance(parsed.get("series"), list) else []
            break
    return {
        "metrics": metrics,
        "series": series,
        "gpu_hours": payload.get("gpu_hours_estimate", 0.0),
        "duration_seconds": round(time.time() - started, 3),
        "mode": "runner-command",
    }


def execute_job(job: dict[str, Any], log, *, allow_commands: bool = False) -> dict[str, Any]:
    kind = str(job.get("kind") or "")
    payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
    if kind == "smoke_test":
        return {"smoke": smoke_test(payload)}
    if kind == "experiment":
        if payload.get("scenario") == "demo":
            return run_demo_experiment(payload, log)
        return run_command_job(payload, log, allow_commands=allow_commands)
    if kind in {"custom", "command"}:
        return run_command_job(payload, log, allow_commands=allow_commands)
    raise RuntimeError(f"未知 Runner 任务类型：{kind}")

