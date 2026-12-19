from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from .config import settings
from .errors import AppError


class LocalStorage:
    """Content-addressed local artifact store. An S3 adapter can implement the same methods."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root or settings.storage_path)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        key = key.replace("\\", "/").lstrip("/")
        if ".." in key.split("/"):
            raise AppError("E_PERM", "非法存储路径", 403)
        return self.root / key

    def put_bytes(self, data: bytes, *, suffix: str = "") -> tuple[str, int, str]:
        sha = hashlib.sha256(data).hexdigest()
        key = f"sha256/{sha[:2]}/{sha}{suffix}"
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, path)
        return sha, len(data), key

    def put_text(self, text: str, *, suffix: str = ".txt") -> tuple[str, int, str]:
        return self.put_bytes(text.encode("utf-8"), suffix=suffix)

    def put_json(self, obj: Any, *, suffix: str = ".json") -> tuple[str, int, str]:
        return self.put_text(json.dumps(obj, ensure_ascii=False, indent=2), suffix=suffix)

    def read_bytes(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def read_text(self, key: str) -> str:
        return self._path(key).read_text(encoding="utf-8")

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def size(self, key: str) -> int:
        try:
            return self._path(key).stat().st_size
        except FileNotFoundError:
            return 0

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink()
        except FileNotFoundError:
            pass


storage = LocalStorage()
