from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Domain error carrying the stable error-code contract from the design document."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


class StageError(Exception):
    """A classified stage failure. The workflow coordinator decides whether to retry."""

    def __init__(
        self,
        message: str,
        category: str = "internal",
        *,
        retryable: bool = True,
        hint: str = "",
        details: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.category = category
        self.hint = hint
        self.details = details
        self.retryable = retryable


ERROR_STATUS = {
    "E_INVALID_ARGS": 400,
    "E_AUTH": 401,
    "E_PERM": 403,
    "E_NOT_FOUND": 404,
    "E_STATE": 409,
    "E_TOO_LARGE": 413,
    "E_BUDGET": 429,
    "E_INTERNAL": 500,
}


def error_payload(code: str, message: str, details: Any | None, trace_id: str) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details,
            "trace_id": trace_id,
        }
    }
