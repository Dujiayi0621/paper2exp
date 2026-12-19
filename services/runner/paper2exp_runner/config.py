from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict
from pathlib import Path


def default_config_path() -> Path:
    override = os.environ.get("PAPER2EXP_RUNNER_CONFIG")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".paper2exp" / "runner.json"


@dataclass
class RunnerConfig:
    api_url: str
    device_id: str
    device_token: str
    name: str = "Local Runner"

    @property
    def api(self) -> str:
        return self.api_url.rstrip("/")

    def save(self, path: Path | None = None) -> Path:
        path = path or default_config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            if os.name == "posix":
                os.chmod(path, 0o600)
        except OSError:
            pass
        return path

    @classmethod
    def load(cls, path: Path | None = None) -> "RunnerConfig":
        path = path or default_config_path()
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            api_url=str(data["api_url"]).rstrip("/"),
            device_id=str(data["device_id"]),
            device_token=str(data["device_token"]),
            name=str(data.get("name") or "Local Runner"),
        )

