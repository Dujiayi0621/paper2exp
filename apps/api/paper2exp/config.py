from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Runtime configuration. All values can be overridden with PAPER2EXP_* env vars."""

    model_config = SettingsConfigDict(
        env_prefix="PAPER2EXP_",
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Paper2Exp"
    version: str = "0.3.0"
    environment: str = "development"
    debug: bool = False

    data_dir: Path | None = None
    project_root: Path | None = None
    database_url: str = ""
    storage_driver: str = "local"

    secret_key: str = "dev-only-change-me-paper2exp-local-secret"
    access_token_minutes: int = 7 * 24 * 60
    artifact_token_minutes: int = 30
    cookie_secure: bool = False
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # LLM / coding agent integration (optional)
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    embedding_model: str = ""
    coding_agent: str = "demo"
    codex_command: str = "codex"
    codex_model: str = "gpt-5-codex"

    # Network / repositories
    allow_network: bool = True
    github_token: str = ""

    # Budgets and economics
    default_budget_usd: float = 8.0
    default_gpu_hours: float = 8.0
    default_max_tokens: int = 6_000_000
    gpu_cost_per_hour: float = 0.35
    token_cost_per_1k: float = 0.01
    run_retry_base_seconds: float = 0.25

    # Runner
    runner_job_timeout_seconds: int = 900
    runner_heartbeat_timeout_seconds: int = 60

    # Demo fixture behaviour
    demo_auto_approve: bool = True
    demo_email: str = "demo@paper2exp.local"
    demo_password: str = "paper2exp"

    @property
    def base_path(self) -> Path:
        """Directory holding fixtures/, services/ and .env.

        Editable installs resolve to the repository root. Container builds set
        PAPER2EXP_PROJECT_ROOT=/app so a regular (non-editable) pip install still finds fixtures.
        """
        path = self.project_root or ROOT_DIR
        if not path.is_absolute():
            path = ROOT_DIR / path
        return path

    @property
    def data_path(self) -> Path:
        path = self.data_dir or (self.base_path / "data")
        if not path.is_absolute():
            path = self.base_path / path
        return path

    @property
    def storage_path(self) -> Path:
        return self.data_path / "storage"

    @property
    def workspaces_path(self) -> Path:
        return self.data_path / "workspaces"

    @property
    def fixture_path(self) -> Path:
        return self.base_path / "fixtures"

    @property
    def database_uri(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.data_path / 'paper2exp.db').as_posix()}"

    @property
    def cors_origin_list(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
