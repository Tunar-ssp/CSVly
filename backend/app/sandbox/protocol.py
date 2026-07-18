"""Wire protocol between backend and the in-container exec server."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class ExecRequest(BaseModel):
    code: str
    df_path: str  # path *inside* the container (/data/...)
    timeout_s: float = 15.0


class ExecResult(BaseModel):
    ok: bool
    result: Any | None = None  # the `result` dict assigned by the code
    chart: dict[str, Any] | None = None  # the `chart` dict, unvalidated
    stdout: str = ""
    error: str | None = None  # traceback / kill reason
    timed_out: bool = False
    duration_ms: int = 0
