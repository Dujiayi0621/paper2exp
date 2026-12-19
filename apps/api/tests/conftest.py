from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest


# Configure the application before any paper2exp module is imported: the settings object is
# instantiated at import time, so environment variables must win here.
_TEST_ROOT = Path(tempfile.mkdtemp(prefix="paper2exp-tests-"))
os.environ["PAPER2EXP_DATA_DIR"] = str(_TEST_ROOT / "data")
os.environ["PAPER2EXP_DATABASE_URL"] = "sqlite:///" + str(_TEST_ROOT / "paper2exp-test.db").replace("\\", "/")
os.environ["PAPER2EXP_DEMO_AUTO_APPROVE"] = "true"
os.environ["PAPER2EXP_RUN_RETRY_BASE_SECONDS"] = "0.03"
os.environ["PAPER2EXP_RUNNER_JOB_TIMEOUT_SECONDS"] = "30"
os.environ["PAPER2EXP_ALLOW_NETWORK"] = "false"

from fastapi.testclient import TestClient  # noqa: E402

from paper2exp.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client


def login(client: TestClient) -> tuple[dict[str, str], str]:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "demo@paper2exp.local", "password": "paper2exp"},
    )
    assert response.status_code == 200, response.text
    csrf = response.json()["csrf_token"]
    return {"X-CSRF-Token": csrf}, csrf
