"""Typed application error hierarchy.

Every user-facing error carries an i18n `message_key` plus `params` so the
frontend renders it in the session language. `status_code` maps to HTTP.
"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    status_code: int = 500
    message_key: str = "error.internal"

    def __init__(self, message_key: str | None = None, params: dict[str, Any] | None = None):
        self.message_key = message_key or type(self).message_key
        self.params = params or {}
        super().__init__(self.message_key)

    def to_payload(self) -> dict[str, Any]:
        return {"error": {"key": self.message_key, "params": self.params}}


class NotFoundError(AppError):
    status_code = 404
    message_key = "error.not_found"


class SessionNotFoundError(NotFoundError):
    message_key = "error.session_not_found"


class VersionNotFoundError(NotFoundError):
    message_key = "error.version_not_found"


class ActionNotFoundError(NotFoundError):
    message_key = "error.action_not_found"


class ConflictError(AppError):
    status_code = 409
    message_key = "error.conflict"


class StaleActionError(ConflictError):
    message_key = "error.stale_action"


class ConcurrentMutationError(ConflictError):
    message_key = "error.concurrent_mutation"


class BadRequestError(AppError):
    status_code = 400
    message_key = "error.bad_request"


class NothingToUndoError(BadRequestError):
    message_key = "error.nothing_to_undo"


class EmptyFileError(BadRequestError):
    message_key = "error.empty_file"


class FileTooLargeError(BadRequestError):
    message_key = "error.file_too_large"


class UnsupportedFormatError(BadRequestError):
    message_key = "error.unsupported_format"


class IngestionError(BadRequestError):
    message_key = "error.ingestion_failed"


class NoDataUploadedError(BadRequestError):
    message_key = "error.no_data_uploaded"


class LLMError(AppError):
    status_code = 502
    message_key = "error.llm"


class NoValidKeysError(LLMError):
    """Every configured key was rejected by the API (invalid/revoked)."""

    status_code = 502
    message_key = "error.no_valid_keys"


class AllKeysExhaustedError(LLMError):
    status_code = 503
    message_key = "error.all_keys_exhausted"

    def __init__(self, retry_after_s: float):
        import math

        finite = retry_after_s if math.isfinite(retry_after_s) else 0.0
        super().__init__(params={"retry_after_s": round(finite)})
        self.retry_after_s = finite


class LLMBlockedError(LLMError):
    message_key = "error.llm_blocked"


class LLMParseError(LLMError):
    message_key = "error.llm_parse"


class SandboxError(AppError):
    status_code = 500
    message_key = "error.sandbox"


class SandboxTimeoutError(SandboxError):
    message_key = "error.sandbox_timeout"


class SandboxUnavailableError(SandboxError):
    status_code = 503
    message_key = "error.sandbox_unavailable"
