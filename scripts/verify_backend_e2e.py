"""End-to-end backend verification against a throw-away database.

Runs the full built-in demo (7 variants × 4 datasets × 3 seeds = 84 experiments) through the
FastAPI app with TestClient and prints a compact acceptance summary. No external services needed.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="paper2exp-e2e-"))
os.environ.setdefault("PAPER2EXP_DATA_DIR", str(TMP / "data"))
os.environ.setdefault("PAPER2EXP_DATABASE_URL", "sqlite:///" + str(TMP / "e2e.db").replace("\\", "/"))
os.environ.setdefault("PAPER2EXP_DEMO_AUTO_APPROVE", "true")
os.environ.setdefault("PAPER2EXP_RUN_RETRY_BASE_SECONDS", "0.05")
os.environ.setdefault("PAPER2EXP_ALLOW_NETWORK", "false")

from fastapi.testclient import TestClient  # noqa: E402

from paper2exp.main import app  # noqa: E402


def main() -> int:
    failed: list[str] = []
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "demo@paper2exp.local", "password": "paper2exp"},
        )
        assert login.status_code == 200, login.text
        headers = {"X-CSRF-Token": login.json()["csrf_token"]}
        response = client.post("/api/v1/demo/projects", headers=headers)
        assert response.status_code == 200, response.text
        project = response.json()
        run_id = project["latest_run"]["id"]
        deadline = time.time() + 120
        final = None
        while time.time() < deadline:
            time.sleep(0.25)
            final = client.get(f"/api/v1/runs/{run_id}").json()
            if final["status"] in {"succeeded", "failed", "canceled"}:
                break
        checks = {
            "run_succeeded": bool(final and final["status"] == "succeeded"),
            "stages_completed": bool(final and all(s["status"] in {"succeeded", "skipped"} for s in final["stages"])),
            "two_gates_approved": bool(final and len([a for a in final["approvals"] if a["decision"] == "accept"]) == 2),
            "innovations_three": client.get(f"/api/v1/projects/{project['id']}/innovations").status_code == 200
            and len(client.get(f"/api/v1/projects/{project['id']}/innovations").json()) == 3,
            "diff_available": client.get(f"/api/v1/runs/{run_id}/diff").status_code == 200
            and client.get(f"/api/v1/runs/{run_id}/diff").json()["available"],
            "tests_passed": all(t["passed"] for t in client.get(f"/api/v1/runs/{run_id}/diff").json().get("tests", [])),
        }
        summary = client.get(f"/api/v1/runs/{run_id}/experiments/summary").json()
        checks["matrix_84"] = summary.get("total") == 84
        checks["all_84_completed"] = summary.get("completed") == 84 and summary.get("failed") == 0
        checks["significance_rows"] = len(summary.get("significance", [])) == 24
        report = client.get(f"/api/v1/runs/{run_id}/report")
        checks["report_ready"] = report.status_code == 200
        if report.status_code == 200:
            bundle = report.json()
            checks["latex_present"] = r"\begin{table}" in bundle["latex"]
            checks["pdf_exported"] = "pdf" in bundle["artifact_ids"]
            checks["markdown_tables"] = "## 4. 主表与消融表" in bundle["markdown"]
        for name, ok in checks.items():
            print(f"[{'PASS' if ok else 'FAIL'}] {name}")
            if not ok:
                failed.append(name)
        print(
            json.dumps(
                {
                    "run_id": run_id,
                    "status": final and final["status"],
                    "error": final and final.get("error"),
                    "spent": final and final.get("spent"),
                    "grade": final and final.get("grade"),
                    "experiments": {
                        "total": summary.get("total"),
                        "completed": summary.get("completed"),
                        "failed": summary.get("failed"),
                    },
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

