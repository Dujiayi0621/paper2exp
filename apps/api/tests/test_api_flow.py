from __future__ import annotations

import time
from pathlib import Path

import pytest

from paper2exp.config import settings

from conftest import login


SMALL_MATRIX = {
    "variants": [
        {"id": "full", "desc": "Full model"},
        {"id": "wo_spdrl", "desc": "w/o SPDRL"},
    ],
    "datasets": ["screen"],
    "seeds": [0],
    "metrics": ["psnr", "ssim"],
    "primary_metric": "psnr",
}


def wait_for(client, run_id: str, predicate, timeout: float = 30.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        response = client.get(f"/api/v1/runs/{run_id}")
        assert response.status_code == 200, response.text
        last = response.json()
        if predicate(last):
            return last
        time.sleep(0.1)
    raise AssertionError(f"run {run_id} did not reach expected state in {timeout}s: {last and (last['status'], last['current_stage'], last['error'])}")


def create_demo_project(client, headers, *, auto_approve: bool = True, config: dict | None = None, budget: dict | None = None, faults: dict | None = None) -> str:
    payload = {
        "title": "pytest demo",
        "scenario": "demo",
        "target_dirs": ["models"],
        "execution_mode": "builtin",
        "budget": budget or {"usd": 8, "gpu_hours": 8, "max_tokens": 6000000},
        "auto_approve": auto_approve,
        "experiment_config": config if config is not None else SMALL_MATRIX,
        "fault_injection": faults or {},
    }
    response = client.post("/api/v1/projects", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["id"]


@pytest.fixture(scope="session")
def completed_run(client):
    headers, _ = login(client)
    project_id = create_demo_project(client, headers, auto_approve=True)
    response = client.post("/api/v1/runs", json={"project_id": project_id}, headers=headers)
    assert response.status_code == 200, response.text
    run_id = response.json()["run_id"]
    final = wait_for(client, run_id, lambda r: r["status"] in {"succeeded", "failed", "canceled"}, timeout=45)
    assert final["status"] == "succeeded", final["error"]
    return {"project_id": project_id, "run_id": run_id, "headers": headers}


def test_health_auth_csrf(client):
    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/projects").status_code == 401
    bad = client.post("/api/v1/auth/login", json={"email": "demo@paper2exp.local", "password": "wrong"})
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "E_AUTH"
    headers, csrf = login(client)
    assert client.get("/api/v1/auth/me").status_code == 200
    assert csrf
    missing = client.post("/api/v1/projects", json={"title": "no csrf"}, headers={})
    assert missing.status_code == 403
    assert missing.json()["error"]["code"] == "E_PERM"


def test_small_demo_pipeline_report_and_mcp(client, completed_run):
    headers = completed_run["headers"]
    run_id = completed_run["run_id"]
    project_id = completed_run["project_id"]
    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["status"] == "succeeded"
    assert len(run["stages"]) == 12
    assert all(s["status"] in {"succeeded", "skipped"} for s in run["stages"])
    assert len(run["approvals"]) == 2
    assert run["spent"]["tokens"] == 0
    assert run["spent"]["gpu_hours"] > 0
    assert run["grade"] == "A"
    project = client.get(f"/api/v1/projects/{project_id}").json()
    assert project["latest_run"]["status"] == "succeeded"
    innovations = client.get(f"/api/v1/projects/{project_id}/innovations").json()
    assert len(innovations) == 3
    by_hint = {i["module_hint"]: i for i in innovations}
    assert "spdrl" in (by_hint["SPDRL"]["equation"] or "").lower()
    assert "rcca" in (by_hint["RCCA"]["equation"] or "").lower()
    assert "y_anchor" in (by_hint["AGP"]["equation"] or "")

    diff = client.get(f"/api/v1/runs/{run_id}/diff").json()
    assert diff["available"] is True
    assert {f["path"] for f in diff["files"]} == {
        "models/__init__.py",
        "models/innovation.py",
        "tests/test_innovation.py",
    }
    assert diff["tests"] and all(t["passed"] for t in diff["tests"])
    assert len(diff["changeset"]["files"]) == 3
    # The S6 patch applies only inside its whitelist.
    innovation_file = next(f for f in diff["files"] if f["path"] == "models/innovation.py")
    assert innovation_file["new_content"]
    assert innovation_file["hunks"]

    summary = client.get(f"/api/v1/runs/{run_id}/experiments/summary").json()
    assert summary["total"] == 2 and summary["completed"] == 2 and summary["failed"] == 0
    assert summary["missing"] == []
    assert len(summary["significance"]) == 1
    assert summary["significance"][0]["variant"] == "wo_spdrl"
    assert summary["significance"][0]["abs_diff"] < 0
    exp_id = summary["experiments"][0]["id"]
    points = client.get(f"/api/v1/experiments/{exp_id}/metrics").json()["points"]
    assert any(p["name"] == "loss" for p in points)

    report = client.get(f"/api/v1/runs/{run_id}/report")
    assert report.status_code == 200, report.text
    bundle = report.json()
    assert "## 4. 主表与消融表" in bundle["markdown"]
    assert r"\begin{table}" in bundle["latex"]
    assert "PSNR (dB)$\\uparrow$" in bundle["latex"]
    assert not any("\u4e00" <= ch <= "\u9fff" for ch in bundle["latex"])
    assert "full/screen/0" in bundle["reproducibility"]["variant_config_hashes"]
    md_art = bundle["artifact_ids"]["markdown"]
    meta = client.get(f"/api/v1/artifacts/{md_art}").json()
    download = client.get(meta["download_url"])
    assert download.status_code == 200
    assert download.text.startswith("# Paper2Exp")

    # SSE replays history and terminates for a terminal run.
    with client.stream("GET", f"/api/v1/runs/{run_id}/events") as stream:
        assert stream.status_code == 200
        body = "".join(chunk for chunk in stream.iter_text())
    assert "event: run.finished" in body
    assert "event: stage.completed" in body

    # MCP stage whitelist and audit trail.
    token_response = client.post(
        f"/api/v1/runs/{run_id}/mcp-token", json={"stage": "S9"}, headers=headers
    )
    assert token_response.status_code == 200
    token = token_response.json()["token"]
    rpc_headers = {"X-MCP-Token": token}

    def rpc(server: str, method: str, params: dict | None = None):
        return client.post(
            f"/api/v1/mcp/{server}",
            headers=rpc_headers,
            json={"jsonrpc": "2.0", "id": 7, "method": method, "params": params or {}},
        )

    tools = rpc("mcp-eval", "tools/list")
    assert tools.status_code == 200
    assert {t["name"] for t in tools.json()["result"]["tools"]} == {
        "compute_metrics",
        "compare_runs",
        "significance",
    }
    result = rpc("mcp-eval", "tools/call", {"name": "significance", "arguments": {"iterations": 100}})
    assert result.status_code == 200
    assert result.json()["result"]["isError"] is False
    denied = rpc("mcp-paper", "tools/call", {"name": "search", "arguments": {"query": "x"}})
    assert denied.status_code == 403
    assert denied.json()["error"]["data"]["code"] == "E_PERM"
    # S2 token can use mcp-paper.search but not mcp-code.index_repo.
    paper_token = client.post(
        f"/api/v1/runs/{run_id}/mcp-token", json={"stage": "S2"}, headers=headers
    ).json()["token"]
    paper_headers = {"X-MCP-Token": paper_token}
    search = client.post(
        "/api/v1/mcp/mcp-paper",
        headers=paper_headers,
        json={
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": "search", "arguments": {"query": "learning rate", "limit": 3}},
        },
    )
    assert search.status_code == 200
    assert search.json()["result"]["isError"] is False
    results = search.json()["result"]["structuredContent"]["results"]
    assert results and all("page" in r and "chunk_id" in r for r in results)
    denied2 = client.post(
        "/api/v1/mcp/mcp-code",
        headers=paper_headers,
        json={"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "index_repo", "arguments": {}}},
    )
    assert denied2.status_code == 403


def test_manual_gates_rework_idempotency_and_cancel(client):
    headers, _ = login(client)
    project_id = create_demo_project(client, headers, auto_approve=False)
    started = client.post(
        "/api/v1/runs",
        json={"project_id": project_id, "idempotency_key": "gate-flow-1"},
        headers=headers,
    )
    assert started.status_code == 200, started.text
    run_id = started.json()["run_id"]
    # idempotent retry returns the same run; a different key is rejected while active.
    again = client.post(
        "/api/v1/runs",
        json={"project_id": project_id, "idempotency_key": "gate-flow-1"},
        headers=headers,
    )
    assert again.json()["run_id"] == run_id
    conflict = client.post(
        "/api/v1/runs",
        json={"project_id": project_id, "idempotency_key": "gate-flow-2"},
        headers=headers,
    )
    assert conflict.status_code == 409
    waiting_g1 = wait_for(client, run_id, lambda r: r["status"] == "waiting_human" and r["current_stage"] == "G1")
    assert waiting_g1["pending_approval"]["gate"] == "G1"
    estimate = waiting_g1["pending_approval"]["payload"]["estimate"]
    assert estimate["matrix_tasks"] == 2, estimate
    assert estimate["estimated_gpu_hours"] == pytest.approx(0.1, abs=1e-6), estimate
    rejected = client.post(
        f"/api/v1/runs/{run_id}/approvals",
        json={"decision": "reject", "note": ""},
        headers=headers,
    )
    assert rejected.status_code == 400
    accepted = client.post(
        f"/api/v1/runs/{run_id}/approvals",
        json={"decision": "accept", "note": "范围与预算确认"},
        headers=headers,
    )
    assert accepted.status_code == 200
    waiting_g2 = wait_for(client, run_id, lambda r: r["status"] == "waiting_human" and r["current_stage"] == "G2", timeout=30)
    assert waiting_g2["pending_approval"]["gate"] == "G2"
    diff = client.get(f"/api/v1/runs/{run_id}/diff").json()
    hunk_id = diff["files"][0]["hunks"][0]["id"]
    rejected_g2 = client.post(
        f"/api/v1/runs/{run_id}/approvals",
        json={
            "decision": "reject",
            "note": "请补充边界形状说明后重新生成补丁。",
            "hunk_decisions": {hunk_id: "reject"},
        },
        headers=headers,
    )
    assert rejected_g2.status_code == 200
    waiting_g2_again = wait_for(
        client,
        run_id,
        lambda r: r["status"] == "waiting_human" and r["current_stage"] == "G2" and r["pending_approval"] and r["pending_approval"]["id"] != waiting_g2["pending_approval"]["id"],
        timeout=30,
    )
    approved = client.post(
        f"/api/v1/runs/{run_id}/approvals",
        json={"decision": "accept", "note": "审查通过", "hunk_decisions": {hunk_id: "accept"}},
        headers=headers,
    )
    assert approved.status_code == 200
    final = wait_for(client, run_id, lambda r: r["status"] in {"succeeded", "failed", "canceled"}, timeout=45)
    assert final["status"] == "succeeded", final["error"]
    assert [a["decision"] for a in final["approvals"]] == ["accept", "reject", "accept"]
    assert final["approvals"][1]["hunk_decisions"] == {hunk_id: "reject"}

    # Start a separate run and cancel it while it is waiting at G1.
    project2 = create_demo_project(client, headers, auto_approve=False)
    run2 = client.post("/api/v1/runs", json={"project_id": project2}, headers=headers).json()["run_id"]
    wait_for(client, run2, lambda r: r["status"] == "waiting_human")
    cancelled = client.post(f"/api/v1/runs/{run2}/cancel", headers=headers)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "canceled"
    # Canceling a canceled run is idempotent; starting another active run in the same project is blocked.
    assert client.post(f"/api/v1/runs/{run2}/cancel", headers=headers).status_code == 200
    # Resume is only valid for failed runs.
    assert client.post(f"/api/v1/runs/{run2}/resume", headers=headers).status_code == 409


def test_self_heal_and_budget_trimming(client):
    headers, _ = login(client)
    small_budget = {"usd": 8, "gpu_hours": 0.18, "max_tokens": 6000000}
    project_id = create_demo_project(
        client,
        headers,
        auto_approve=True,
        budget=small_budget,
        faults={"S1": "transient:once", "S4": "environment:once"},
    )
    started = client.post("/api/v1/runs", json={"project_id": project_id}, headers=headers).json()
    run_id = started["run_id"]
    final = wait_for(client, run_id, lambda r: r["status"] in {"succeeded", "failed", "canceled"}, timeout=45)
    assert final["status"] == "succeeded", final["error"]
    repairs = final["repairs"]
    assert {(r["stage_key"], r["category"], r["level"], r["outcome"]) for r in repairs} >= {
        ("S1", "transient", "L1", "recovered"),
        ("S4", "environment", "L2", "recovered"),
    }
    attempts = {s["key"]: s["attempts_count"] for s in final["stages"]}
    assert attempts["S1"] == 2 and attempts["S4"] == 2
    summary = client.get(f"/api/v1/runs/{run_id}/experiments/summary").json()
    # Baseline S5 consumes GPU budget; S7 trims the remaining matrix instead of overspending.
    assert summary["total"] == 1
    assert summary["missing"] == []
    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["spent"]["gpu_hours"] <= small_budget["gpu_hours"]
    report = client.get(f"/api/v1/runs/{run_id}/report").json()
    assert "裁剪" in report["markdown"] or "未完成" in report["markdown"]
    latex = report["latex"]
    assert "---" in latex or "\\begin{table}" in latex


def test_device_pairing_and_revocation(client):
    headers, _ = login(client)
    code_response = client.post("/api/v1/devices/pairing-codes", headers=headers)
    assert code_response.status_code == 200, code_response.text
    code = code_response.json()["code"]
    pair = client.post(
        "/api/v1/runner/pair",
        json={"code": code, "name": "pytest-runner", "capabilities": {"gpus": [{"name": "Test GPU", "mem_gb": 24}]}},
    )
    assert pair.status_code == 200, pair.text
    token = pair.json()["device_token"]
    device_id = pair.json()["device_id"]
    auth = {"Authorization": f"Bearer {token}"}
    heartbeat = client.post("/api/v1/runner/heartbeat", headers=auth, json={"capabilities": {}, "status": "online"})
    assert heartbeat.status_code == 200
    devices = client.get("/api/v1/devices").json()
    assert any(d["id"] == device_id and d["online"] for d in devices)
    # Pairing code is one-time.
    reuse = client.post("/api/v1/runner/pair", json={"code": code, "name": "again", "capabilities": {}})
    assert reuse.status_code == 401
    # Polling with no jobs and wait=0 returns an empty claim.
    poll = client.get("/api/v1/runner/jobs?wait=0", headers=auth)
    assert poll.status_code == 200 and poll.json()["job"] is None
    removed = client.delete(f"/api/v1/devices/{device_id}", headers=headers)
    assert removed.status_code == 200
    after = client.post("/api/v1/runner/heartbeat", headers=auth, json={"capabilities": {}, "status": "online"})
    assert after.status_code == 401
