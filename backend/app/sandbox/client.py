"""HTTP client for one in-container exec server."""

from __future__ import annotations

import httpx

from app.sandbox.protocol import ExecRequest, ExecResult


class ExecutorClient:
    def __init__(self, base_url: str):
        self.base_url = base_url

    async def health(self, timeout_s: float = 3.0) -> bool:
        try:
            async with httpx.AsyncClient(timeout=timeout_s) as client:
                r = await client.get(f"{self.base_url}/health")
                return r.status_code == 200
        except httpx.HTTPError:
            return False

    async def execute(self, request: ExecRequest) -> ExecResult:
        # generous HTTP timeout on top of the in-container kill timer
        timeout = request.timeout_s + 10.0
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.post(f"{self.base_url}/exec", json=request.model_dump())
            r.raise_for_status()
            return ExecResult.model_validate(r.json())
