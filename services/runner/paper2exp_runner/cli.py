from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from .config import RunnerConfig, default_config_path
from .execution import capabilities, execute_job


def _normalize_api(api: str) -> str:
    api = api.strip().rstrip("/")
    if not api.startswith(("http://", "https://")):
        raise SystemExit("--api 需要以 http:// 或 https:// 开头")
    return api


def _print(message: str) -> None:
    print(message, flush=True)


def pair_command(args: argparse.Namespace) -> int:
    api = _normalize_api(args.api)
    caps = capabilities()
    with httpx.Client(timeout=20.0) as client:
        response = client.post(
            f"{api}/api/v1/runner/pair",
            json={"code": args.code, "name": args.name, "capabilities": caps},
        )
    if response.status_code >= 400:
        try:
            detail = response.json()
        except Exception:
            detail = response.text[:500]
        _print(f"配对失败（HTTP {response.status_code}）：{detail}")
        return 1
    data = response.json()
    config = RunnerConfig(
        api_url=api,
        device_id=data["device_id"],
        device_token=data["device_token"],
        name=args.name,
    )
    path = config.save(Path(args.config) if args.config else None)
    _print("配对成功")
    _print(f"  设备 ID: {config.device_id}")
    _print(f"  配置文件: {path}")
    if caps.get("gpus"):
        _print(f"  GPU: {caps['gpus'][0].get('name')} · {caps['gpus'][0].get('mem_gb')} GB")
    else:
        _print("  未检测到 NVIDIA GPU（仍可执行演示任务）")
    _print("接下来执行：paper2exp-runner run")
    return 0


def _heartbeat_loop(api: str, token: str, stop: threading.Event, interval: int = 15) -> None:
    headers = {"Authorization": f"Bearer {token}"}
    while not stop.wait(interval):
        try:
            with httpx.Client(timeout=10.0) as client:
                response = client.post(
                    f"{api}/api/v1/runner/heartbeat",
                    headers=headers,
                    json={"capabilities": capabilities(), "status": "online"},
                )
            if response.status_code == 401:
                _print("设备令牌已失效（可能已在网页上移除），停止心跳。")
                stop.set()
                return
        except Exception:
            continue


def _post_events(client: httpx.Client, api: str, token: str, job_id: str, events: list[dict[str, Any]]) -> None:
    if not events:
        return
    response = client.post(
        f"{api}/api/v1/runner/jobs/{job_id}/events",
        headers={"Authorization": f"Bearer {token}"},
        json={"events": events},
    )
    if response.status_code == 401:
        raise RuntimeError("设备令牌失效")


def _execute_one(client: httpx.Client, cfg: RunnerConfig, job: dict[str, Any], *, allow_commands: bool) -> None:
    api = cfg.api
    token = cfg.device_token
    job_id = job["id"]
    pending_logs: list[dict[str, Any]] = []
    started = time.time()

    def log(level: str, text: str) -> None:
        pending_logs.append({"type": "log", "payload": {"level": level, "text": str(text)[:19000]}})
        if len(pending_logs) >= 20:
            _flush_logs()

    def _flush_logs() -> None:
        nonlocal pending_logs
        batch, pending_logs = pending_logs, []
        try:
            _post_events(client, api, token, job_id, batch)
        except Exception as exc:
            _print(f"[{job_id}] 日志回传失败：{exc}")

    _print(f"[{job_id}] 领取任务 {job.get('kind')}，开始执行")
    status = "succeeded"
    result: dict[str, Any] = {}
    error = ""
    try:
        result = execute_job(job, log, allow_commands=allow_commands)
        log("info", f"任务完成，用时 {time.time() - started:.2f}s")
    except Exception as exc:
        status = "failed"
        error = f"{type(exc).__name__}: {exc}"
        log("error", error)
    _flush_logs()
    if job.get("kind") == "experiment":
        # Post an early progress/metric event before completion for a responsive UI.
        try:
            metrics = result.get("metrics") if isinstance(result, dict) else None
            if metrics:
                _post_events(
                    client,
                    api,
                    token,
                    job_id,
                    [
                        {
                            "type": "metric",
                            "payload": {
                                "variant": (job.get("payload") or {}).get("variant"),
                                "dataset": (job.get("payload") or {}).get("dataset"),
                                "seed": (job.get("payload") or {}).get("seed"),
                                "metrics": metrics,
                            },
                        }
                    ],
                )
        except Exception:
            pass
    try:
        response = client.post(
            f"{api}/api/v1/runner/jobs/{job_id}/complete",
            headers={"Authorization": f"Bearer {token}"},
            json={"status": status, "result": result, "error": error},
            timeout=60.0,
        )
        if response.status_code >= 400:
            _print(f"[{job_id}] 结果提交失败（HTTP {response.status_code}）：{response.text[:500]}")
        else:
            _print(f"[{job_id}] {status}")
    except Exception as exc:
        _print(f"[{job_id}] 结果提交异常：{exc}")


def run_command(args: argparse.Namespace) -> int:
    path = Path(args.config) if args.config else default_config_path()
    if not path.exists():
        _print(f"找不到 Runner 配置 {path}；请先执行 paper2exp-runner pair --api ... --code ...")
        return 2
    cfg = RunnerConfig.load(path)
    if args.api:
        cfg.api_url = _normalize_api(args.api)
    stop = threading.Event()
    hb = threading.Thread(target=_heartbeat_loop, args=(cfg.api, cfg.device_token, stop), daemon=True)
    hb.start()
    headers = {"Authorization": f"Bearer {cfg.device_token}"}
    _print(f"Runner 已启动：{cfg.name}（{cfg.device_id}） -> {cfg.api}")
    if args.once:
        _print("单次模式：最多领取 1 个任务后退出")
    try:
        with httpx.Client(timeout=httpx.Timeout(55.0, connect=10.0)) as client:
            while not stop.is_set():
                try:
                    response = client.get(
                        f"{cfg.api}/api/v1/runner/jobs",
                        headers=headers,
                        params={"wait": 20},
                    )
                except httpx.HTTPError as exc:
                    _print(f"连接服务端失败：{exc}；5 秒后重试")
                    time.sleep(5)
                    continue
                if response.status_code == 401:
                    _print("设备认证失败，可能已被移除。请重新配对。")
                    return 1
                if response.status_code >= 400:
                    _print(f"领取任务失败（HTTP {response.status_code}）：{response.text[:300]}")
                    time.sleep(3)
                    continue
                job = (response.json() or {}).get("job")
                if not job:
                    if args.once:
                        _print("当前没有待执行任务。")
                        break
                    continue
                _execute_one(client, cfg, job, allow_commands=args.allow_commands)
                if args.once:
                    break
    except KeyboardInterrupt:
        _print("收到中断，Runner 退出。")
    finally:
        stop.set()
        hb.join(timeout=2)
    return 0


def status_command(args: argparse.Namespace) -> int:
    path = Path(args.config) if args.config else default_config_path()
    if not path.exists():
        _print("尚未配对。")
        return 1
    cfg = RunnerConfig.load(path)
    try:
        with httpx.Client(timeout=10.0) as client:
            caps = capabilities()
            response = client.post(
                f"{cfg.api}/api/v1/runner/heartbeat",
                headers={"Authorization": f"Bearer {cfg.device_token}"},
                json={"capabilities": caps, "status": "online"},
            )
        _print(json.dumps({"api": cfg.api, "device_id": cfg.device_id, "name": cfg.name, "reachable": response.status_code == 200, "gpus": caps.get("gpus")}, ensure_ascii=False, indent=2))
        return 0 if response.status_code == 200 else 1
    except Exception as exc:
        _print(f"无法连接 {cfg.api}: {exc}")
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="paper2exp-runner", description="Paper2Exp Local Runner")
    parser.add_argument("--version", action="version", version="paper2exp-runner 0.3.0")
    sub = parser.add_subparsers(dest="command")

    pair = sub.add_parser("pair", help="使用 8 位配对码换取长期设备令牌")
    pair.add_argument("--api", required=True, help="Paper2Exp API 地址，例如 http://127.0.0.1:8000")
    pair.add_argument("--code", required=True, help="网页生成的 8 位配对码")
    pair.add_argument("--name", default="Local Runner", help="设备显示名")
    pair.add_argument("--config", default="", help="配置文件路径")
    pair.set_defaults(func=pair_command)

    run = sub.add_parser("run", help="启动心跳与任务执行循环")
    run.add_argument("--api", default="", help="覆盖配置中的 API 地址")
    run.add_argument("--config", default="", help="配置文件路径")
    run.add_argument("--once", action="store_true", help="最多执行一个任务后退出")
    run.add_argument("--allow-commands", action="store_true", help="允许执行服务端下发的 command 任务（有风险）")
    run.set_defaults(func=run_command)

    status = sub.add_parser("status", help="检查配置与连通性")
    status.add_argument("--config", default="", help="配置文件路径")
    status.set_defaults(func=status_command)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())

